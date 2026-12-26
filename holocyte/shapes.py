"""Shape library: coarse, residue and atom models per manifest entry (structure-modeling step).

For each entry: fetch coordinates (PDB chain(s) or AlphaFold model), trim disordered termini,
orient membrane proteins (OPM frame when available, else TM-span axes), and build three levels
of detail that share one local frame:

- coarse:  4 to 160 k-means spheres (far field, packing)
- residue: one sphere per residue or nucleotide (focus regions in the viewer)
- atom:    every heavy atom at its van der Waals radius (host renders)

Low-confidence (pLDDT < cut) regions are pulled toward the folded core by the same displacement
in all three levels, so levels blend without jumps. Results are cached per entry in
data/build/<org>/shapes/<id>.json (coarse + metadata) and <id>.npz (residue, atom).
"""
from __future__ import annotations

import json
import math
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import structure as S
from .http import CachedClient
from .sources import opm
from . import assemblies

SHAPE_VERSION = 7
VDW_NM = {"C": 0.170, "N": 0.155, "O": 0.152, "S": 0.180, "P": 0.180, "SE": 0.190}
RES_VOL_NM3 = 0.135
NUC_VOL_NM3 = 0.30
MEMBRANE_COMPARTMENTS = ("membrane", "attachment_organelle_membrane", "plasma_membrane", "er_membrane",
                         "mito_inner_membrane", "mito_outer_membrane", "golgi_membrane")
MEMBRANE_COMPARTMENTS = MEMBRANE_COMPARTMENTS + ("golgi", "dense", "granule_membrane", "lysosome", "endosome", "peroxisome", "caveola", "joint", "dyad")  # Golgi enzymes: oriented by TM spans and topology


def _atoms_for(client: CachedClient, st: dict) -> tuple[list[dict], str]:
    if st["source"] in ("AlphaFold DB", "AlphaFold DB (complex)"):
        return S.parse_mmcif_atoms(client.get_text(st["url"])), "af"
    if st["source"] == "PDB":
        chains = None if st.get("chain") in (None, "*") else {st["chain"]}
        atoms = S.parse_mmcif_atoms(client.get_text(st["url"]), chains)
        if st.get("assembly"):  # assembly files carry ligands, lipids and detergent as extra residues
            atoms = [a for a in atoms if not a["het"]]
        if st.get("keep_chains"):
            keep = set(st["keep_chains"])
            atoms = [a for a in atoms if assemblies.base_chain(a["chain"]) in keep]
        return atoms, "pdb"
    return [], "none"


def kmeans_np(X: np.ndarray, k: int, iters: int = 30, seed: int = 7) -> tuple[np.ndarray, np.ndarray]:
    """k-means++ then Lloyd iterations (numpy)."""
    rng = np.random.default_rng(seed)
    n = len(X)
    k = max(1, min(k, n))
    C = [X[rng.integers(n)]]
    d2 = np.full(n, np.inf)
    for _ in range(1, k):
        d2 = np.minimum(d2, ((X - C[-1]) ** 2).sum(1))
        tot = d2.sum()
        C.append(X[rng.choice(n, p=d2 / tot)] if tot > 0 else X[rng.integers(n)])
    C = np.array(C, float)
    lab = np.full(n, -1)
    for _ in range(iters):
        D = ((X[:, None, :] - C[None, :, :]) ** 2).sum(2)
        new = D.argmin(1)
        if (new == lab).all():
            break
        lab = new
        for j in range(k):
            m = lab == j
            if m.any():
                C[j] = X[m].mean(0)
    return C, lab


def build_levels(atoms: list[dict], kind: str, cfg: dict, n_cap: int, frame_fn=None) -> dict:
    """Coarse, residue and atom spheres in one frame. frame_fn(points_nm) -> points_nm moves the
    structure into its oriented frame (None = centroid frame)."""
    cut = cfg["structures"]["plddt_disorder_cut"]
    xyz = np.array([[a["x"], a["y"], a["z"]] for a in atoms], float) / 10.0  # Angstrom -> nm
    b = np.array([a["b"] for a in atoms], float)
    el = [a["element"].upper() for a in atoms]
    rid: dict = {}
    res_index = np.array([rid.setdefault((a["chain"], a["resi"]), len(rid)) for a in atoms])
    nres = len(rid)
    nuc_atom = np.array([a["kind"] == "nuc" for a in atoms], float)
    cnt = np.bincount(res_index, minlength=nres).astype(float)
    if frame_fn is not None:
        xyz = frame_fn(xyz)
    rc = np.stack([np.bincount(res_index, xyz[:, i], nres) for i in range(3)], 1) / cnt[:, None]
    rb = np.bincount(res_index, b, nres) / cnt
    rnuc = np.bincount(res_index, nuc_atom, nres) / cnt > 0.5
    low = (rb < cut) if kind == "af" else np.zeros(nres, bool)

    k = int(max(4, min(n_cap, round(nres / 12))))
    C, lab = kmeans_np(rc, k)
    spheres, members = [], []
    for j in range(len(C)):
        m = lab == j
        if not m.any():
            continue
        nn = int(rnuc[m].sum())
        vol = (m.sum() - nn) * RES_VOL_NM3 + nn * NUC_VOL_NM3
        r_vol = (3 * vol / (4 * math.pi)) ** (1 / 3)
        spread = math.sqrt(((rc[m] - C[j]) ** 2).sum(1).mean())
        flag = 3 if nn * 2 > m.sum() else (1 if low[m].sum() * 2 > m.sum() else 0)
        spheres.append([*C[j], max(0.45, 0.65 * r_vol + 0.55 * spread), flag])
        members.append(np.where(m)[0])
    spheres = np.array(spheres, float)
    # pull low-confidence clusters toward the core; move their residues and atoms by the same amount
    core = spheres[spheres[:, 4] != 1, :3]
    core_c = core.mean(0) if len(core) else spheres[:, :3].mean(0)
    shift = np.zeros((nres, 3))
    for s, idx in zip(spheres, members):
        if s[4] == 1:
            new = core_c + (s[:3] - core_c) * 0.55
            shift[idx] = new - s[:3]
            s[:3] = new
    rc = rc + shift
    xyz = xyz + shift[res_index]
    if frame_fn is None:  # centroid frame
        o = spheres[:, :3].mean(0)
        spheres[:, :3] -= o
        rc -= o
        xyz -= o
    d2 = ((xyz - rc[res_index]) ** 2).sum(1)
    rg = np.sqrt(np.bincount(res_index, d2, nres) / cnt)
    r_res = np.clip(np.sqrt(rg ** 2 + 0.06), 0.30, 0.62)
    rflag = np.where(rnuc, 3, np.where(low, 1, 0))
    residue = np.column_stack([rc, r_res, rflag]).astype(np.float32)
    rad = np.array([VDW_NM.get(e, 0.17) for e in el])
    atom = np.column_stack([xyz, rad, rflag[res_index]]).astype(np.float32)
    resi = np.array([int(re.sub(r"[^0-9-]", "", k[1]) or 0) for k in rid], np.int32)
    chains = np.array([k[0] for k in rid])
    return {"coarse": spheres, "residue": residue, "atom": atom, "resi": resi, "chains": chains,
            "n_residues": int((~rnuc).sum()), "n_nucleotides": int(rnuc.sum()),
            "rg_nm": float(math.sqrt(((rc - rc.mean(0)) ** 2).sum(1).mean()))}


def shade_chains(lv: dict) -> None:
    """Tell the viewer which chain each bead belongs to: flag + 8 * shade, five shades in turn.
    Only protein beads take a shade. Nucleotides keep their own tint."""
    chains = lv["chains"]
    order = {c: i for i, c in enumerate(dict.fromkeys(chains.tolist()))}
    if len(order) < 2:
        return
    res = lv["residue"]
    shade = np.array([order[c] % 5 for c in chains.tolist()], float)
    protein = res[:, 4] < 1.5
    res[protein, 4] += 8 * shade[protein]
    # A far bead averages about a dozen residues, usually from one chain.
    from scipy.spatial import cKDTree
    near = cKDTree(res[:, :3]).query(lv["coarse"][:, :3])[1]
    co = lv["coarse"]
    cp = (co[:, 4] < 1.5) & protein[near]
    co[cp, 4] += 8 * shade[near[cp]]
    lv["chain_count"] = len(order)


# Kyte and Doolittle hydropathy
HYDROPATHY = dict(ALA=1.8, ARG=-4.5, ASN=-3.5, ASP=-3.5, CYS=2.5, GLN=-3.5, GLU=-3.5, GLY=-.4, HIS=-3.2, ILE=4.5,
                  LEU=3.8, LYS=-3.9, MET=1.9, PHE=2.8, PRO=-1.6, SER=-.8, THR=-.7, TRP=-.9, TYR=-1.3, VAL=4.2)


def tm_helices(atoms: list[dict], chains: list[str]) -> list[tuple]:
    """Ends of the greasiest 19-residue helix in each chain: mean hydropathy above 1.6 and a rise of
    at least 20 of the ideal 27 Angstrom."""
    out = []
    for ch in chains:
        ca = [a for a in atoms if a["chain"] == ch and a["atom"] == "CA"]
        if len(ca) < 19:
            continue
        h = np.convolve([HYDROPATHY.get(a["resn"], 0.) for a in ca], np.ones(19) / 19, "valid")
        i = int(h.argmax())
        a, b = (np.mean([[q["x"], q["y"], q["z"]] for q in ca[j:j + 4]], 0) for j in (i, i + 15))
        if h[i] > 1.6 and np.linalg.norm(b - a) > 16:
            out.append((a, b))
    return out


def ring_axis(atoms: list[dict], chains: list[str]):
    """Axis of a ring of three or more equal chains: the normal of the plane their centers lie in.
    None when the chains do not stand in a flat, even ring."""
    of = {}
    for a in atoms:
        if a["atom"] == "CA" and a["chain"] in chains:
            of.setdefault(a["chain"], {})[a["resi"]] = (a["x"], a["y"], a["z"])
    best = None
    names = list(of)
    for first in names:
        ring = [c for c in names if len(of[c].keys() & of[first].keys()) > .9 * max(len(of[c]), len(of[first]))]
        if len(ring) < 3 or (best and len(ring) <= best[0]):
            continue
        shared = sorted(set.intersection(*(set(of[c]) for c in ring)))
        mid = np.array([np.mean([of[c][r] for r in shared], 0) for c in ring])
        d = mid - mid.mean(0)
        r = np.linalg.norm(d, axis=1)
        n = np.linalg.svd(d)[2][2]
        if r.std() < .05 * r.mean() and abs(d @ n).max() < 3:
            best = (len(ring), n, mid.mean(0), ring)
    return best


def orient_complex(atoms: list[dict], membrane_chains: list[str], bulk_outer: bool = False) -> dict | None:
    """Membrane complex: normal = long axis, midplane at the membrane chains' centroid, soluble
    bulk on the -Z (inner) side."""
    P = np.array([[a["x"], a["y"], a["z"]] for a in atoms if a["atom"] in ("CA", "P")])
    M = np.array([[a["x"], a["y"], a["z"]] for a in atoms if a["atom"] == "CA" and a["chain"] in membrane_chains])
    if len(M) < 20:
        return None
    c = P.mean(0)
    if bulk_outer:
        # A receptor is mostly outside, so neither its centroid nor its long axis marks the
        # membrane. Its transmembrane helices do.
        spans = tm_helices(atoms, membrane_chains)
        if spans:
            mc = np.mean([(a + b) / 2 for a, b in spans], 0)
            axes = [(b - a) / np.linalg.norm(b - a) for a, b in spans]
            axes = [x if np.dot(x, c - mc) > 0 else -x for x in axes]
            n = np.mean(axes, 0)
            n /= np.linalg.norm(n)
            return {"R": S.rotation_to_z(tuple(float(x) for x in n)), "center": tuple(float(x) for x in mc),
                    "method": f"axis of {len(spans)} transmembrane helices"}
    # A ring stands with its own axis across the membrane. The long axis of a wide, flat channel such as the
    # ryanodine receptor lies in the plane of the ring and would lay it on its side.
    ring, spans = ring_axis(atoms, membrane_chains), tm_helices(atoms, membrane_chains)
    if ring and len(spans) >= 3:
        n, on = ring[1], ring[2]
        mc = on + n * np.mean([np.dot((a + b) / 2 - on, n) for a, b in spans])
        if (np.dot(c - mc, n) > 0) != bulk_outer:
            n = -n
        return {"R": S.rotation_to_z(tuple(float(x) for x in n)), "center": tuple(float(x) for x in mc),
                "method": f"axis of a ring of {ring[0]} equal chains, midplane from {len(spans)} transmembrane helices"}
    _, v = np.linalg.eigh(np.cov((P - c).T))
    n = v[:, -1]
    mc = M.mean(0)
    if (np.dot(c - mc, n) > 0) != bulk_outer:
        n = -n
    return {"R": S.rotation_to_z(tuple(float(x) for x in n)), "center": tuple(float(x) for x in mc),
            "method": "complex long axis + membrane chains"}


def _anchor_frame(trace: list[dict], at_c_terminus: bool):
    a = trace[-1] if at_c_terminus else trace[0]
    a0 = np.array([a["x"], a["y"], a["z"]]) / 10.0
    cen = np.array([[t["x"], t["y"], t["z"]] for t in trace]).mean(0) / 10.0
    R = np.array(S.rotation_to_z(tuple(float(x) for x in cen - a0)))
    return lambda p: (p - a0) @ R.T + np.array([0.0, 0.0, 0.8])  # 0.8 nm linker above the headgroups


def build_one(args) -> dict:
    """Worker: coarse shape record (JSON) plus residue/atom arrays (npz) for one entry."""
    entry, cache_dir, out_dir, cfg = args
    eid = entry.get("accession") or entry["id"]
    out = Path(out_dir) / f"{eid}.json"
    comp = entry.get("localization", {}).get("compartment", entry.get("compartment", ""))
    st = entry["structure"]
    use_opm = ((entry.get("membrane") or {}).get("orientation") or {}).get("source") == "OPM"
    assembly = bool(st.get("assembly"))
    if out.exists() and out.with_suffix(".npz").exists():
        d = json.loads(out.read_text())
        cached_opm = (d.get("orientation") or {}).get("method") == "OPM"
        if (d.get("shape_version") == SHAPE_VERSION and d.get("compartment") == comp
                and d.get("structure_id") == st.get("id") and bool(d.get("graft")) == bool(st.get("graft"))
                and d.get("assembly", assembly) == assembly and (assembly or use_opm == cached_opm)):
            return d
    client = CachedClient(cache_dir, offline=cfg.get("offline", False))
    rec = {"id": eid, "shape_version": SHAPE_VERSION, "frame": "centroid", "orientation": None,
           "compartment": comp, "structure_id": st.get("id"), "assembly": assembly, "graft": (st.get("graft") or {}).get("pdb")}
    try:
        atoms, kind = _atoms_for(client, st)
    except Exception as e:  # missing file or parse failure
        atoms, kind = [], "none"
        rec["error"] = str(e)
    trace = [a for a in atoms if a["atom"] in ("CA", "P")]
    if kind == "af" and trace:
        kept = S.trim_disordered_tails(trace, cfg["structures"]["plddt_disorder_cut"])
        keep = {(a["chain"], a["resi"]) for a in kept}
        atoms = [a for a in atoms if (a["chain"], a["resi"]) in keep]
        trace = kept
    if st.get("graft") and atoms:
        # The trace keeps the host only, so membrane spans are still read from its own numbering.
        atoms = assemblies.add_partners(client, atoms, st["graft"])
    frame_fn = None
    if trace and comp in MEMBRANE_COMPARTMENTS:
        o = None
        if assembly:
            txt = opm.oriented_pdb(client, st["id"])
            fit = assemblies.opm_transform(atoms, S.parse_pdb_atoms(txt), text=txt) if txt else None
            if fit:
                R, t, rmsd, _ = fit
                if st.get("flip"):       # +z is always the side away from the cytosol
                    R, t = np.diag([1., -1., -1.]) @ R, np.array([1., -1., -1.]) * t
                frame_fn = lambda p, R=R, t=t / 10.0: p @ R.T + t  # noqa: E731
                o = {"method": "OPM", "rmsd_A": round(rmsd, 3)}
        elif use_opm:
            txt = opm.oriented_pdb(client, st["id"])
            chains = None if st.get("chain") == "*" else {st.get("chain", "A")}
            oa = S.parse_pdb_atoms(txt, chains) if txt else []
            if chains is None and {a["chain"] for a in oa} != {a["chain"] for a in atoms}:
                oa = []  # A partial OPM assembly must never replace the full complex.
            if len(oa) > 50:
                atoms = oa
                trace = [a for a in atoms if a["atom"] in ("CA", "P")]
                frame_fn = lambda p: p  # noqa: E731  OPM coordinates are already in the membrane frame
                o = {"method": "OPM"}
        if o is None:
            f = entry.get("features", {})
            o = S.orient_by_tm_spans(trace, f.get("transmembrane", []), f.get("topological_domains", []))
            if o is None and entry.get("kind") == "complex" and entry.get("membrane_chains"):
                o = orient_complex(atoms, entry["membrane_chains"], entry.get("bulk_side") == "outer")
            if o:
                R = np.array(o["R"])
                c = np.array(o["center"]) / 10.0
                frame_fn = lambda p, R=R, c=c: (p - c) @ R.T  # noqa: E731
        if o:
            rec["orientation"] = {"method": o["method"], "n_tm": o.get("n_tm")}
            if frame_fn is not None and assembly and o["method"] != "OPM":
                # The span fit centers on one chain. Put the whole assembly on its own axis.
                P = frame_fn(np.array([[a["x"], a["y"], a["z"]] for a in trace]) / 10.0)
                off = np.array([*P[:, :2].mean(0), 0.0])
                frame_fn = lambda p, g=frame_fn, off=off: g(p) - off  # noqa: E731
            rec["frame"] = "membrane"
    elif trace and comp in ("lipoprotein", "gpi_anchored"):
        frame_fn = _anchor_frame(trace, at_c_terminus=(comp == "gpi_anchored"))
        rec["frame"] = "anchor"
        rec["orientation"] = {"method": "C-terminal GPI anchor at origin, body +Z" if comp == "gpi_anchored"
                              else "N-terminal lipid anchor at origin, body +Z"}

    if not atoms:
        L = entry.get("length") or 300
        r = (3 * L * RES_VOL_NM3 / (4 * math.pi)) ** (1 / 3)
        sph = np.array([[0, 0, 0, r, 1]], float)
        lv = {"coarse": sph, "residue": sph.astype(np.float32), "atom": sph.astype(np.float32),
              "n_residues": 0, "n_nucleotides": 0, "rg_nm": r}
        rec["placeholder"] = True
    else:
        cap = 160 if entry.get("kind") == "complex" else min(160, 48 * int(st.get("oligomer", 1)))
        lv = build_levels(atoms, kind, cfg, cap, frame_fn)
        shade_chains(lv)
        rec["placeholder"] = False
    co = lv["coarse"]
    rec.update({"spheres": [[round(float(v), 3) for v in s] for s in co],
                "radius": round(float(np.max(np.linalg.norm(co[:, :3], axis=1) + co[:, 3])), 3),
                "n_residues": lv["n_residues"], "n_nucleotides": lv["n_nucleotides"],
                "rg_nm": round(lv["rg_nm"], 3), "n_residue_spheres": int(len(lv["residue"])),
                "n_atoms": int(len(lv["atom"])), "n_chains": lv.get("chain_count", 1)})
    if "error" not in rec:  # failed downloads are retried on the next run
        out.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(out.with_suffix(".npz"), residue=lv["residue"], atom=lv["atom"],
                            resi=lv.get("resi", np.zeros(0, np.int32)), chains=lv.get("chains", np.zeros(0, "U1")))
        out.write_text(json.dumps(rec))
    return rec


def load_levels(out_dir, eid: str) -> dict | None:
    p = Path(out_dir) / f"{eid}.npz"
    if not p.exists():
        return None
    z = np.load(p)
    out = {"residue": z["residue"], "atom": z["atom"]}
    if "resi" in z:
        out["resi"] = z["resi"]
    return out


def dna_levels(seg_len: float, bp: int) -> dict:
    """B-DNA segment (local +Z = helix axis) at nucleotide and atom-ish detail: two phosphate
    strands with base pairs filling the core."""
    rise, twist = seg_len / bp, math.radians(36.0)
    res, atom = [], []
    for i in range(bp):
        z = (i - (bp - 1) / 2) * rise
        a = i * twist
        for strand, off in ((0, 0.0), (1, 2.2)):  # minor/major groove offset
            ang = a + off
            px, py = 0.89 * math.cos(ang), 0.89 * math.sin(ang)
            res.append([px, py, z, 0.38, 4])
            atom.append([px, py, z, 0.30, 4])
            atom.append([0.6 * px, 0.6 * py, z, 0.26, 4])
        bx, by = 0.2 * math.cos(a + 1.1), 0.2 * math.sin(a + 1.1)
        res.append([bx, by, z, 0.42, 4])
        atom.append([bx, by, z, 0.33, 4])
    return {"residue": np.array(res, np.float32), "atom": np.array(atom, np.float32)}


def build_library(manifest: dict, cfg: dict, root: Path, workers: int = 12, log=print) -> dict:
    org = cfg["organism"]["slug"]
    out_dir = root / cfg["paths"]["build"] / org / "shapes"
    cache = root / cfg["paths"]["cache"]
    todo = [e for e in manifest["entries"] if e["localization"]["compartment"] not in ("ribosome", "excluded")]
    todo += manifest.get("complexes", [])
    # Download coordinates here, in one process, so the per-host rate limits hold; the
    # workers then read only from the cache.
    client = CachedClient(cache, offline=cfg.get("offline", False))
    for i, e in enumerate(todo):
        st = e["structure"]
        if st.get("url"):
            try:
                client.get_bytes(st["url"], allow_404=True, timeout=300)
                comp = (e.get("localization") or {}).get("compartment") or e.get("compartment", "")
                if st.get("assembly") and comp in MEMBRANE_COMPARTMENTS:
                    opm.oriented_pdb(client, st["id"])
                if e.get("id") == "CLATHRIN":        # the whole cage, for macro.cage()
                    client.get_bytes(assemblies.URL.format(st["id"]), timeout=300)
                if st.get("graft"):
                    client.get_bytes(assemblies.URL.format(st["graft"]["pdb"]))
            except Exception as ex:
                log(f"  download failed {st['url']}: {ex}")
        mem = e.get("membrane") or {}
        if (mem.get("orientation") or {}).get("source") == "OPM":
            opm.oriented_pdb(client, st["id"])
        if (i + 1) % 100 == 0:
            log(f"  coordinates {i + 1}/{len(todo)} (fetched {client.stats['fetches']})")
    wcfg = dict(cfg, offline=True)
    args = [(e, str(cache), str(out_dir), wcfg) for e in todo]
    lib = {}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for i, rec in enumerate(ex.map(build_one, args, chunksize=2)):
            lib[rec["id"]] = rec
            if (i + 1) % 100 == 0:
                log(f"  shapes {i + 1}/{len(args)}")
    lib["_dir"] = str(out_dir)
    return lib
