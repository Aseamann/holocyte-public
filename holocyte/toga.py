"""The envelope of Thermotoga: everything outside the inner membrane of a rod-shaped cell.

A loose outer sheath, the toga, surrounds the cell and balloons over both ends. Cryo-electron tomography
(Sexton et al. 2023, doi 10.1073/pnas.2303275120) shows it as a sheet of barrel proteins in threes on a
hexagonal lattice, with patches of lipid bilayer in between. Fibers about 50 nm long tie it to a thin cell
wall. Sizes come from the [toga] table of the config, which says where each number is from.

Three things happen here:
- localize() decides which side of which membrane a protein belongs to,
- assemble() builds the threes and the flagellum from predicted single chains (their contacts are drawn),
- Envelope lays out the sheath, the wall, the fibers and the space between the membranes.
"""
from __future__ import annotations

import json
import math
import random
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

COMPARTMENTS = [  # id, name, color
    ("mem:cell", "Inner membrane", [0.52, 0.76, 0.44]),   # the viewer's name for the procedural bilayer
    ("toga", "Toga (outer sheath)", [0.86, 0.47, 0.33]),
    ("periplasm", "Space under the toga", [0.36, 0.72, 0.62]),
    ("spacer", "Toga anchors", [0.86, 0.45, 0.63]),
    ("cell_wall", "Cell wall", [0.80, 0.78, 0.45]),
    ("lipoprotein", "Lipoproteins on the inner membrane", [0.85, 0.72, 0.40]),
    ("membrane", "Inner membrane", [0.52, 0.76, 0.44]),
    ("membrane_peripheral", "Inner membrane, inside face", [0.38, 0.70, 0.72]),
    ("cytoplasm", "Cytoplasm", [0.50, 0.60, 0.86]),
    ("nucleoid", "DNA and the proteins on it", [0.93, 0.80, 0.38]),
    ("flagellum", "Flagellum", [0.66, 0.50, 0.85]),
    ("cytoskeleton", "Cell skeleton", [1.0, 0.60, 0.24]),
]


# ---------------------------------------------------------------- where a protein belongs
def localize(p: dict, loc: dict, t: dict) -> dict:
    """Compartment in a cell with two membranes. UniProt runs its own signal peptide and membrane span
    predictions on every entry, so a protein without either stays inside."""
    places = {k: place for place, ks in t["places"].items() for k in ks}
    comp, src = loc["compartment"], loc["source"]
    spans = [s for s in p["transmembrane"] if "predicted" not in str(s[2:])]
    signal = bool(p["signal"])
    lipid = signal and loc["lipidated"]
    if p["locus"] in places:
        comp, src = places[p["locus"]].replace("toga_inside", "toga"), t["source"]
    elif comp == "ribosome":
        pass
    elif lipid:
        comp = "lipoprotein"
    elif spans and comp in ("membrane", "surface", "lipoprotein", "membrane_peripheral"):
        comp = "membrane"
    elif signal:
        comp, src = "periplasm", "UniProt signal peptide, no membrane span"
    elif comp in ("membrane", "surface", "lipoprotein"):
        comp, src = "cytoplasm", "no signal peptide or membrane span in UniProt"
    if comp != "membrane":
        p["transmembrane"] = spans
    return dict(loc, compartment=comp, source=src)


# ---------------------------------------------------------------- building threes and the flagellum
def _xyz(atoms):
    return np.array([[a["x"], a["y"], a["z"]] for a in atoms]) / 10.0


def _moved(atoms, X, chain):
    return [dict(a, x=float(x[0] * 10), y=float(x[1] * 10), z=float(x[2] * 10), chain=chain) for a, x in zip(atoms, X)]


def _to_z(v):
    from . import structure as S
    return np.array(S.rotation_to_z(tuple(float(c) for c in v / np.linalg.norm(v))))


def _turn(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])


def three(X: np.ndarray, ca: np.ndarray) -> tuple[list[np.ndarray], dict]:
    """Three copies around z. Every turn of the chain about its own axis is tried, each at the closest
    distance without a clash, and the one with the most contacts wins."""
    best = None
    C = X[ca]
    for th in np.arange(0, 360, 8):
        P = C @ _turn(math.radians(th)).T
        lo, hi = 0.0, 12.0
        for _ in range(12):
            d = (lo + hi) / 2
            Q = P + [d, 0, 0]
            near = cKDTree(Q).query(Q @ _turn(2 * math.pi / 3).T)[0]
            lo, hi = (d, hi) if (near < .5).sum() > 2 else (lo, d)
        Q = P + [hi, 0, 0]
        n = int((cKDTree(Q).query(Q @ _turn(2 * math.pi / 3).T)[0] < .9).sum())
        score = n - 4 * hi
        if best is None or score > best[0]:
            best = (score, th, hi, n)
    _, th, d, n = best
    Y = X @ _turn(math.radians(th)).T + [d, 0, 0]
    return [Y @ _turn(2 * math.pi * k / 3).T for k in range(3)], {"contacts": n, "offset_nm": round(d, 2)}


def barrel_frame(atoms) -> np.ndarray:
    """Barrel axis on z, outer end up, greasy belt at z = 0. In known outer-membrane barrels both ends of the chain sit on
    the inner side."""
    from .shapes import HYDROPATHY
    X = _xyz(atoms)
    ca = np.array([i for i, a in enumerate(atoms) if a["atom"] == "CA"])
    C = X[ca]
    d = C[2:] - C[:-2]
    L = np.linalg.norm(d, axis=1)
    strand = np.where(L > .6)[0] + 1            # stretched, so part of a strand
    e = d[strand - 1] / L[strand - 1][:, None]
    _, v = np.linalg.eigh(e.T @ e)
    X = (X - C[strand].mean(0)) @ _to_z(v[:, -1]).T
    C = X[ca]
    ends = (C[:4].mean(0)[2] + C[-4:].mean(0)[2]) / 2
    if ends > 0:
        X = X * [1, -1, -1]
        C = X[ca]
    h = np.array([HYDROPATHY.get(atoms[i]["resn"], 0) for i in ca])
    r = np.linalg.norm(C[:, :2], axis=1)
    skin = r > np.median(r)
    zs = np.arange(-2, 2.1, .25)
    belt = [h[skin & (np.abs(C[:, 2] - z) < 1.3)].sum() for z in zs]
    return X - [0, 0, zs[int(np.argmax(belt))]]


def rod_frame(atoms) -> np.ndarray:
    """Long axis on z with the start of the chain (the end that holds the wall) at the bottom. z = 0 at the top."""
    X = _xyz(atoms)
    C = X[[i for i, a in enumerate(atoms) if a["atom"] == "CA"]]
    _, v = np.linalg.eigh(np.cov((C - C.mean(0)).T))
    a = v[:, -1]
    if (C[-20:].mean(0) - C[:20].mean(0)) @ a < 0:
        a = -a
    X = (X - C.mean(0)) @ _to_z(a).T
    return X - [0, 0, X[:, 2].max()]


def align(a: str, b: str) -> list[tuple[int, int]]:
    """Global alignment with a small similarity table, enough for two flagellins."""
    groups = ["ILVM", "FYW", "KR", "DE", "NQ", "ST", "AG"]
    g = {c: i for i, s in enumerate(groups) for c in s}
    m, n = len(a), len(b)
    S = np.zeros((m + 1, n + 1))
    T = np.zeros((m + 1, n + 1), np.int8)
    gap = -1.5
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            s = 4 if a[i - 1] == b[j - 1] else 1 if g.get(a[i - 1], -1) == g.get(b[j - 1], -2) else -1
            # end gaps are free
            c = (S[i - 1, j - 1] + s, S[i - 1, j] + (0 if j == n else gap), S[i, j - 1] + (0 if i == m else gap))
            T[i, j] = int(np.argmax(c))
            S[i, j] = c[T[i, j]]
    out, i, j = [], m, n
    while i and j:
        if T[i, j] == 0:
            out.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif T[i, j] == 1:
            i -= 1
        else:
            j -= 1
    return out[::-1]


THREE = dict(ALA="A", ARG="R", ASN="N", ASP="D", CYS="C", GLN="Q", GLU="E", GLY="G", HIS="H", ILE="I", LEU="L", LYS="K",
             MET="M", PHE="F", PRO="P", SER="S", THR="T", TRP="W", TYR="Y", VAL="V")


def filament(atoms, ref) -> tuple[list[dict], dict]:
    """The predicted chain laid onto every chain of a solved flagellar filament, axis on z."""
    from .assemblies import superpose
    ca = [a for a in atoms if a["atom"] == "CA"]
    chains = {}
    for a in ref:
        if a["atom"] == "CA" and not a["het"]:
            chains.setdefault(a["chain"], []).append(a)
    first = next(iter(chains.values()))
    pairs = align("".join(THREE.get(a["resn"], "X") for a in ca), "".join(THREE.get(a["resn"], "X") for a in first))
    M = _xyz(ca)
    keep = np.arange(len(pairs))
    F = _xyz(first)
    for _ in range(12):                          # drop pairs that do not fit, from both ends of the chain
        i, j = np.array(pairs)[keep].T
        r, t, rms = superpose(M[i], F[j])
        miss = np.linalg.norm(M[np.array(pairs)[:, 0]] @ r.T + t - F[np.array(pairs)[:, 1]], axis=1)
        new = np.where(miss < max(.35, 1.5 * rms))[0]
        if len(new) == len(keep) and (new == keep).all():
            break
        keep = new
    X = _xyz(atoms)
    out = []
    for ch, rows in chains.items():
        G = _xyz(rows)
        if len(G) != len(F):
            continue
        r2, t2, _ = superpose(F, G)
        out += _moved(atoms, (X @ r.T + t) @ r2.T + t2, ch)
    # filament axis: chains lie on a helix, so centers of all chains scatter evenly around it
    P = _xyz(out)
    cen = np.array([_xyz(rows).mean(0) for rows in chains.values()])
    _, v = np.linalg.eigh(np.cov((cen - cen.mean(0)).T))
    P = (P - cen.mean(0)) @ _to_z(v[:, -1]).T
    rad = np.linalg.norm(P[:, :2], axis=1)
    info = {"matched": len(keep), "rmsd_nm": round(rms, 3), "chains": len(chains),
            "diameter_nm": round(2 * float(np.percentile(rad, 98)), 1), "length_nm": round(float(np.ptp(((cen - cen.mean(0)) @ _to_z(v[:, -1]).T)[:, 2])), 1)}
    return [dict(a, x=float(x[0] * 10), y=float(x[1] * 10), z=float(x[2] * 10)) for a, x in zip(out, P)], info


def assemble(manifest: dict, lib: dict, cfg: dict, client, log=print) -> None:
    """Replace the single chains of the sheath and the flagellum by their assemblies, in the library and the
    manifest record. Everything else about the entry stays."""
    from . import assemblies, shapes as SH, structure as S
    t = cfg["toga"]
    by = {e["locus"]: e for e in manifest["entries"]}
    out = Path(lib["_dir"])
    jobs = [(k, "barrel") for k in t["barrels"]] + [(k, "rod") for k in t["spacers"]] + [(t["flagellin"], "filament")]
    for locus, how in jobs:
        e = by[locus]
        st = e["structure"]
        atoms = S.parse_mmcif_atoms(client.get_text(st["url"]))
        trace = [a for a in atoms if a["atom"] == "CA"]
        cut = float(e["features"]["signal"][0][1]) if e["features"]["signal"] else 0      # the signal peptide is cut off on export
        kept = {a["resi"] for a in S.trim_disordered_tails(trace, 55.0)}
        atoms = [a for a in atoms if a["resi"] in kept and int(a["resi"]) > cut]
        if how == "filament":
            ref = S.parse_mmcif_atoms(client.get_text(f"https://files.rcsb.org/download/{t['filament_pdb']}.cif.gz"))
            atoms, info = filament(atoms, ref)
            n = len({a["chain"] for a in atoms})
            note = (f"{n} copies of the predicted chain laid onto the flagellum of another bacterium ({t['filament_pdb']}). "
                    "No flagellum of this species has been solved.")
        else:
            X = barrel_frame(atoms) if how == "barrel" else rod_frame(atoms)
            ca = np.array([i for i, a in enumerate(atoms) if a["atom"] == "CA"])
            copies, info = three(X if how == "barrel" else X - [*X[ca].mean(0)[:2], 0], ca)
            atoms = [a for k, Y in enumerate(copies) for a in _moved(atoms, Y, "ABC"[k])]
            P = _xyz(atoms)
            info.update(width_nm=round(2 * float(np.percentile(np.linalg.norm(P[:, :2], axis=1), 98)), 1), height_nm=round(float(np.ptp(P[:, 2])), 1))
            n, note = 3, "Three copies of the predicted chain. That it forms threes follows the published tomography and predictions; how the copies touch is drawn."
        lv = SH.build_levels(atoms, "af", cfg, 48 if how == "barrel" else 60 if how == "rod" else 160, lambda p: p)
        SH.shade_chains(lv)
        co = lv["coarse"]
        eid = e["accession"]
        rec = {"id": eid, "shape_version": "toga", "frame": "anchor", "orientation": {"method": note}, "compartment": e["localization"]["compartment"],
               "structure_id": st["id"], "assembly": False, "graft": None, "placeholder": False, "info": info,
               "spheres": [[round(float(v), 3) for v in s] for s in co],
               "radius": round(float(np.max(np.linalg.norm(co[:, :3], axis=1) + co[:, 3])), 3),
               "n_residues": lv["n_residues"], "n_nucleotides": 0, "rg_nm": round(lv["rg_nm"], 3)}
        np.savez_compressed(out / f"{eid}.npz", residue=lv["residue"], atom=lv["atom"], resi=lv["resi"], chains=lv["chains"])
        (out / f"{eid}.json").write_text(json.dumps(rec))
        lib[eid] = rec
        st.update(oligomer=n, state_source=note)
        log(f"  {how} {locus} {e['name'][:36]}: {info}")


# ---------------------------------------------------------------- drawn parts
def lipid_tile(size: float) -> tuple[list, dict]:
    """A hexagonal piece of lipid bilayer, 7 nm across its two rows of heads as seen in the tomograms."""
    rnd = random.Random(5)
    R = size / math.sqrt(3)

    def inside(x, y, pad=0.0):
        return all(abs(x * math.cos(a) + y * math.sin(a)) <= size / 2 - pad for a in (0, math.pi / 3, 2 * math.pi / 3))
    res, atom = [], []
    step = .84
    rows = int(R / step) + 2
    for i in range(-rows, rows + 1):
        for j in range(-rows, rows + 1):
            x, y = (i + .5 * (j % 2)) * step, j * step * .866
            if not inside(x, y):
                continue
            for s in (1, -1):
                dx, dy, dz = rnd.uniform(-.1, .1), rnd.uniform(-.1, .1), rnd.uniform(-.12, .12)
                res.append([x + dx, y + dy, s * (3.1 + dz), .40, 5])
                for k, z in enumerate((2.45, 1.85, 1.25, .65)):
                    res.append([x + dx + rnd.uniform(-.12, .12), y + dy + rnd.uniform(-.12, .12), s * z, .27, 1])
                atom.append([x + dx, y + dy, s * (3.1 + dz), .34, 5])
                for k in range(9):
                    for q in (-.16, .16):
                        atom.append([x + dx + q + rnd.uniform(-.05, .05), y + dy + rnd.uniform(-.06, .06), s * (2.55 - .27 * k), .17, 1])
    coarse = [[0, 0, s * 2.4, 1.5, 5] for s in (1, -1)]
    for k in range(6):
        a = math.pi / 6 + k * math.pi / 3
        coarse += [[size * .33 * math.cos(a - math.pi / 6), size * .33 * math.sin(a - math.pi / 6), s * 2.4, 1.5, 5] for s in (1, -1)]
    return coarse, {"residue": np.array(res, np.float32), "atom": np.array(atom, np.float32)}


def glycan(length: float) -> tuple[list, dict]:
    """One strand of cell wall along z: sugars 0.52 nm apart with a short peptide on every second one."""
    n = round(length / .52)
    res, atom = [], []
    for i in range(n):
        z = (i - (n - 1) / 2) * .52
        a = i * math.pi / 2
        res.append([.12 * math.cos(a), .12 * math.sin(a), z, .32, 2])
        for k in range(6):
            b = k * math.pi / 3
            atom.append([.12 * math.cos(a) + .2 * math.cos(b), .12 * math.sin(a) + .2 * math.sin(b) * math.cos(a), z + .1 * math.sin(b), .16, 2])
        if i % 2:
            for k in range(1, 5):
                p = [(.25 + .34 * k) * math.cos(a), (.25 + .34 * k) * math.sin(a), z + .05 * k]
                res.append([*p, .26, 0])
                atom += [[p[0], p[1], p[2], .17, 0], [p[0] + .1, p[1] + .1, p[2] + .1, .16, 0]]
    m = 9
    coarse = [[0, 0, (i - (m - 1) / 2) * length / m, .85, 2] for i in range(m)]
    return coarse, {"residue": np.array(res, np.float32), "atom": np.array(atom, np.float32)}


def tube(length: float, width: float) -> tuple[list, dict]:
    """Hollow tube along z. Its proteins are not known, so it is a plain wall of beads."""
    def ring(r, dz, bead, per):
        out, nz = [], int(length / dz)
        for i in range(nz):
            for k in range(per):
                a = 2 * math.pi * (k + .5 * (i % 2)) / per
                out.append([r * math.cos(a), r * math.sin(a), (i - (nz - 1) / 2) * dz, bead, 0])
        return out
    r = width / 2
    return ring(r - 1.3, 4.4, 1.55, 6), {"residue": np.array(ring(r - .9, 1.5, .85, 15), np.float32),
                                         "atom": np.array(ring(r - .7, .8, .45, 28), np.float32)}


# ---------------------------------------------------------------- layout
def _q(z: np.ndarray, x: np.ndarray) -> tuple:
    """Quaternion of the frame whose z axis is z and whose x axis points along x."""
    z = z / np.linalg.norm(z)
    x = x - z * (x @ z)
    x = x / np.linalg.norm(x)
    y = np.cross(z, x)
    m = np.stack([x, y, z], 1)
    t = np.trace(m)
    if t > 0:
        s = math.sqrt(t + 1) * 2
        return ((m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s, s / 4)
    i = int(np.argmax(np.diag(m)))
    j, k = (i + 1) % 3, (i + 2) % 3
    s = math.sqrt(1 + m[i, i] - m[j, j] - m[k, k]) * 2
    q = [0.0] * 4
    q[i], q[j], q[k], q[3] = s / 4, (m[j, i] + m[i, j]) / s, (m[k, i] + m[i, k]) / s, (m[k, j] - m[j, k]) / s
    return tuple(q)


class Envelope:
    compartments = ("toga", "periplasm", "spacer", "cell_wall", "flagellum")

    def __init__(self, t: dict, cell: dict, log=print):
        self.t, self.log = t, log
        self.R, self.h = cell["radius"], cell["length"] / 2          # outer face of the inner membrane
        self.mid = self.R + t["side_gap"] + t["thickness"] / 2         # middle of the protein sheet, sides
        self.end = self.h + self.R + t["pole_gap"] + t["thickness"] / 2  # and at the tips
        self.power = t.get("end_shape", 2.4)
        self.lattice = []

    # the sheath is a tube with a rounded cap at each end
    def radius(self, x: float) -> float:
        u = (abs(x) - self.h) / (self.end - self.h)
        return self.mid if u <= 0 else self.mid * max(0.0, 1 - u ** self.power) ** (1 / self.power)

    def outline(self, step=.25) -> np.ndarray:
        """x, r and arc length from the middle to one tip."""
        # even steps in angle keep the tip as finely divided as the side
        a = np.linspace(0, math.pi / 2, 20000)
        c = 2 / self.power
        x = np.concatenate([np.linspace(0, self.h, 4000)[:-1], self.h + (self.end - self.h) * np.sin(a) ** c])
        r = np.concatenate([np.full(3999, self.mid), self.mid * np.cos(a) ** c])
        s = np.concatenate([[0], np.cumsum(np.hypot(np.diff(x), np.diff(r)))])
        return np.stack([x, r, s], 1)

    def normal(self, x: float, a: float) -> np.ndarray:
        d = .05
        lo, hi = max(-self.end + 1e-6, x - d), min(self.end - 1e-6, x + d)
        slope = (self.radius(hi) - self.radius(lo)) / (hi - lo)
        n = np.array([-slope, math.cos(a), math.sin(a)])
        return n / np.linalg.norm(n)

    def inside(self, p, pad: float) -> bool:
        """Under the sheath, at least pad away from it."""
        rho = math.hypot(p[1], p[2])
        u = max(0.0, abs(p[0]) - self.h) / (self.end - self.h - pad)
        return u < 1 and rho < (self.mid - pad) * (1 - u ** self.power) ** (1 / self.power)

    def cell_depth(self, p) -> float:
        """Distance outside the inner membrane."""
        x = max(-self.h, min(self.h, p[0]))
        return math.sqrt((p[0] - x) ** 2 + p[1] ** 2 + p[2] ** 2) - self.R

    # ---- types
    def types(self, made: list, next_id: int, offset: int):
        """Drawn types, and the number of copies of the measured ones that this module sets."""
        t = self.t
        ppm = {x["locus"]: x for x in made}
        # Everything but the sheet itself keeps the copy number this cell's own proteome gives it. The number of
        # barrel threes is set by the measured lattice instead, because the sheet is a surface and not a solution,
        # and their shares in the isolated toga only decide which barrel sits at a given point.
        missing = [k for k in (*t["barrels"], *t["spacers"], t["flagellin"]) if k not in ppm]
        if missing:
            raise ValueError(f"the envelope needs {', '.join(missing)}, and the scene has no such type")
        for k in t["barrels"]:
            ppm[k]["provenance"]["copies"] = ("fills the measured lattice, " + t["source"]
                                              + "; which barrel sits where: " + t["fraction_source"])
        for x in made:
            if x["compartment"] in ("toga", "spacer", "flagellum") and x["locus"] in (*t["barrels"], *t["spacers"], t["flagellin"]):
                x["anchored"] = True
                x["note"] = x["orientation"]["method"]
                x["structure"]["source"] = "AlphaFold DB"
        drawn = [("wall", "Cell wall strand (peptidoglycan)", "cell_wall", glycan(t["strand"]), [0.78, 0.76, 0.42], "filament",
                  "The thin wall is seen in tomograms. Its strands are drawn, wider apart than in life."),
                 ("lipid", "Outer lipid patch", "toga", lipid_tile(t["tile"]), [0.90, 0.83, 0.66], "polymer",
                  "Round patches of lipid bilayer sit in the protein sheet. Their size is measured and their places are drawn."),
                 ("tube", "Tube across the envelope", "periplasm", tube(t["tube_length"], t["tube_width"]), [0.62, 0.66, 0.78], "filament",
                  "Tubes of this size are seen in tomograms. Their proteins are not known. They may be a pilus or secretion machine.")]
        self.ids = {}
        for key, name, comp, (sph, lv), col, kind, note in drawn:
            rad = max(math.sqrt(s[0] ** 2 + s[1] ** 2 + s[2] ** 2) + s[3] for s in sph)
            self.ids[key] = next_id
            yield ({"id": next_id, "name": name, "gene": "", "locus": "", "uniprot": "", "kind": kind, "compartment": comp, "category": "envelope",
                    "color": col, "radius": round(rad, 3), "r_eff": 2.0, "sphere_offset": offset, "sphere_count": len(sph), "copies": 0, "placed": 0,
                    "confidence": .3, "structure": {"source": "Drawn by Holocyte", "id": ""}, "frame": "segment", "orientation": None,
                    "placeholder": False, "anchored": True, "note": note,
                    "provenance": {"copies": "set by the layout", "localization": t["source"], "structure": "drawn"}, "centroid": [0, 0, 0]}, sph, lv)
            next_id += 1
            offset += len(sph)

    # ---- packing
    def pack(self, types: list, inst: list, grid, rnd: random.Random, stats) -> None:
        t, log = self.t, self.log
        by = {x["locus"]: x for x in types if x["locus"]}
        out = self.outline()
        total = out[-1, 2]

        def at(s, a):
            """Point, outward normal and the direction around the cell, at arc length s from the middle."""
            x, r = np.interp(abs(s), out[:, 2], out[:, 0]) * (1 if s >= 0 else -1), np.interp(abs(s), out[:, 2], out[:, 1])
            return np.array([x, r * math.cos(a), r * math.sin(a)]), self.normal(x, a), np.array([0, -math.sin(a), math.cos(a)])

        def put(kind, p, q, asked=1):
            inst.append((*[float(v) for v in p], *[float(v) for v in q], kind))

        def tally(name, k=1, n=1):
            stats[name][0] += k
            stats[name][1] += n

        # lipid patches: most of them over the poles
        side = np.interp(self.h, out[:, 0], out[:, 2])
        patches = []
        while len(patches) < t["patches"]:
            s = (rnd.uniform(side, total * .985) if len(patches) < t["patches"] * t["patches_at_poles"] else rnd.uniform(0, side)) * rnd.choice((1, -1))
            p, n, e = at(s, rnd.uniform(0, 2 * math.pi))
            r = rnd.uniform(*t["patch_diameter"]) / 2
            # as likely in the narrow tip as its area allows
            if rnd.random() > math.hypot(p[1], p[2]) / self.mid or any(np.linalg.norm(p - q) < r + r2 + 25 for q, r2 in patches):
                continue
            patches.append((p, r))
        holes = []                                              # where a tube or the flagellum goes through the sheet

        # tubes from the inner membrane to the sheet
        made = 0
        for _ in range(5000):
            if made == t["tubes"]:
                break
            s, a = rnd.uniform(-side, side), rnd.uniform(0, 2 * math.pi)
            p, n, e = at(s, a)
            if any(np.linalg.norm(p - q) < 45 for q, _ in holes) or any(np.linalg.norm(p - q) < r + 8 for q, r in patches):
                continue
            c = p + n * (t["thickness"] / 2 + 1 - t["tube_length"] / 2)
            line = [c + n * (k / 9 - .5) * t["tube_length"] for k in range(10)]
            if not all(grid.free(tuple(q), 3.2, slack=1.2) for q in line[2:]):
                continue
            for q in line[1:]:
                grid.add(tuple(q), 3.6)
            put(self.ids["tube"], c, _q(n, e))
            holes.append((p, 6.5))
            made += 1
        tally("envelope tubes", made, t["tubes"])

        # one flagellum, from beside a pole, trailing behind the cell
        fl = by[t["flagellin"]]
        step = t["filament_step"]
        a0 = math.radians(t["flagellum_angle"])
        x0 = -self.h - 25.0
        n = np.array([-.25, math.cos(a0), math.sin(a0)])
        n /= np.linalg.norm(n)
        p = np.array([x0, 0, 0]) + n * (self.R + 8)
        crossed = False
        d, k, path = n.copy(), 0, 0.0
        back = np.array([-1.0, 0, 0])
        side_v = np.cross(back, n)
        while path < t["flagellum_length"] or not crossed:
            c = p + d * step / 2
            put(fl["id"], c, _q(d, side_v + .01 * back))
            for j in range(4):
                grid.add(tuple(p + d * step * j / 4), 8.5)
            if not crossed and not self.inside(tuple(p + d * step), 0):
                holes.append((p + d * step * .5, 14.0))
                crossed = True
            elif crossed:
                path += step
                w = 2 * math.pi * path / 1500               # a loose left-handed wave, about 1.5 um a turn
                aim = back + .42 * (math.cos(w) * n + math.sin(w) * side_v)
                aim /= np.linalg.norm(aim)
                bend = min(1.0, step / 70)
                d = d * (1 - bend) + aim * bend
                d /= np.linalg.norm(d)
            p = p + d * step
            k += 1
        fl["copies"] = k
        fl["provenance"]["copies"] = "one flagellum, cut short"
        tally("flagellum", k, k)

        # the protein sheet: rings half a step out of register make a hexagonal lattice
        a_nm, dz = t["lattice"], t["lattice"] * math.sqrt(3) / 2
        names, w = zip(*[(by[k], t["fraction"][k]) for k in t["barrels"]])
        hp, hr = np.array([q for q, _ in holes]), np.array([r for _, r in holes])
        pp, pr = np.array([q for q, _ in patches]), np.array([r for _, r in patches])
        spots, tiles = [], 0
        rings = int(total / dz)
        for i in range(-rings, rings + 1):
            s = i * dz
            r = np.interp(abs(s), out[:, 2], out[:, 1])
            m = round(2 * math.pi * r / a_nm)
            if m < 3:
                continue
            for j in range(m):
                a = 2 * math.pi * (j + .5 * (i % 2)) / m
                p, n, e = at(s, a)
                if (np.linalg.norm(pp - p, axis=1) < pr + 1.5).any() or (np.linalg.norm(hp - p, axis=1) < hr + 4).any():
                    continue
                x = rnd.choices(names, w)[0]
                put(x["id"], p, _q(n, e))
                x["copies"] = x["copies"] + 1 if x.get("_laid") else 1
                x["_laid"] = True
                spots.append((p, n, e, s))
        for x in names:
            x.pop("_laid", None)
        self.lattice = [q[0] for q in spots if abs(q[0][0]) < self.h]
        tally("toga trimers", len(spots), len(spots))

        # tiles of bilayer inside each patch
        for c, r in patches:
            s0 = np.sign(c[0]) * np.interp(abs(c[0]), out[:, 0], out[:, 2])
            size = t["tile"]
            m = int(r / (size * .866)) + 1
            for i in range(-m, m + 1):
                for j in range(-m - 1, m + 2):
                    u, v = (j + .5 * (i % 2)) * size, i * size * .866
                    rr = np.interp(abs(s0 + v), out[:, 2], out[:, 1])
                    if math.hypot(u, v) > r - size * .3 or rr < 12:
                        continue
                    p, n, e = at(s0 + v, math.atan2(c[2], c[1]) + u / rr)
                    if np.linalg.norm(p - c) > r - size * .25:
                        continue
                    put(self.ids["lipid"], p, _q(n, e))
                    tiles += 1
        tally("toga lipid tiles", tiles, tiles)

        # fibers: hung from the sheet, long enough to reach the wall along the sides
        wall_r = self.R + t["wall_gap"]
        todo = [x for k in t["spacers"] for x in [by[k]] * round(by[k]["copies"])]
        rnd.shuffle(todo)
        for x in todo:
            tally("toga anchors", 0)
            for _ in range(40):
                p, n, e = spots[rnd.randrange(len(spots))][:3]
                top = p - n * (t["thickness"] / 2 + .3)
                tilt = n + .10 * np.array([rnd.gauss(0, 1) for _ in range(3)])
                tilt /= np.linalg.norm(tilt)
                line = [top - tilt * q for q in range(3, int(x["radius"]), 4)]
                if self.cell_depth(line[-1]) < t["wall_gap"] - 6 or not all(grid.free(tuple(q), 1.4) for q in line):
                    continue
                for q in line:
                    grid.add(tuple(q), 1.6)
                put(x["id"], top, _q(tilt, e))
                stats["toga anchors"][0] += 1
                break

        # wall strands run around the cell
        L, gap = t["strand"], t["strand_gap"]
        laid = 0
        half = self.h + wall_r * math.pi / 2
        for i in range(-int(half / gap), int(half / gap) + 1):
            s = i * gap
            if abs(s) <= self.h:
                x, r = s, wall_r
            else:
                el = (abs(s) - self.h) / wall_r
                x, r = math.copysign(self.h + wall_r * math.sin(el), s), wall_r * math.cos(el)
            m = int(2 * math.pi * r / (L * 1.03))
            if m < 3:
                continue
            for j in range(m):
                a = 2 * math.pi * (j + rnd.random() * .3 + (i * .381 % 1)) / m
                n = np.array([(x - max(-self.h, min(self.h, x))) / wall_r, r / wall_r * math.cos(a), r / wall_r * math.sin(a)])
                e = np.array([0, -math.sin(a), math.cos(a)])
                p = np.array([max(-self.h, min(self.h, x)), 0, 0]) + n * (wall_r + rnd.gauss(0, .5))
                e = e + rnd.gauss(0, .06) * np.cross(n, e)
                e /= np.linalg.norm(e)
                if not all(grid.free(tuple(p + e * q), .7, slack=.5) for q in (-L * .4, -L * .2, 0, L * .2, L * .4)):
                    continue
                put(self.ids["wall"], p, _q(e, n))
                laid += 1
        for i in inst[-laid:]:
            q = np.array(i[3:7])
            z = np.array([2 * (q[0] * q[2] + q[1] * q[3]), 2 * (q[1] * q[2] - q[0] * q[3]), 1 - 2 * (q[0] ** 2 + q[1] ** 2)])
            for k in (-.33, 0, .33):
                grid.add(tuple(np.array(i[:3]) + z * L * k), .9)
        tally("cell wall strands", laid, laid)

        # enzymes on the sheet, outside or inside
        for place, sign in (("toga", 1), ("toga_inside", -1)):
            for k in t["places"].get(place, []):
                x = by.get(k)
                if not x or k in t["barrels"]:
                    if not x:
                        log(f"  {k} is named in [toga.places] and is not in the scene")
                    continue
                for _ in range(max(1, round(x["copies"]))):
                    tally("enzymes on the toga", 0)
                    for _ in range(60):
                        p, n, e = spots[rnd.randrange(len(spots))][:3]
                        c = p + sign * n * (t["thickness"] / 2 + x["r_eff"] + .4)
                        if grid.free(tuple(c), x["r_eff"], slack=.4):
                            grid.add(tuple(c), x["r_eff"])
                            put(x["id"], c, _rand(rnd))
                            stats["enzymes on the toga"][0] += 1
                            break

        # loose proteins between the membranes
        loose = [x for x in types if x["compartment"] == "periplasm" and x["id"] not in self.ids.values()]
        loose.sort(key=lambda x: -x["r_eff"])
        for x in loose:
            c = x["copies"]
            for _ in range(int(c) + (rnd.random() < c - int(c))):
                tally("periplasm", 0)
                for _ in range(120):
                    p = (rnd.uniform(-self.end, self.end), rnd.uniform(-self.mid, self.mid), rnd.uniform(-self.mid, self.mid))
                    if self.cell_depth(p) < x["r_eff"] + .5 or not self.inside(p, x["r_eff"] + t["thickness"] / 2 + .5):
                        continue
                    if grid.free(p, x["r_eff"], slack=.3):
                        grid.add(p, x["r_eff"])
                        put(x["id"], p, _rand(rnd))
                        stats["periplasm"][0] += 1
                        break
        log(f"  sheath: {len(spots)} threes, {len(patches)} lipid patches, {made} tubes, {laid} wall strands")

    # ---- scene record
    def describe(self, scene: dict, types: list, inst: list) -> None:
        t = self.t
        for x in types:
            if x["id"] in self.ids.values():
                x["copies"] = x["placed"]
        P = np.array(self.lattice)
        d = np.sort(cKDTree(P).query(P[:4000], k=7)[0][:, 1:], axis=1)
        scene["bounds"] = [[-self.end, -self.mid - 2, -self.mid - 2], [self.end, self.mid + 2, self.mid + 2]]
        scene["compartments"] = [{"id": i, "name": n, "color": c} for i, n, c in COMPARTMENTS]
        scene["envelope"] = {"kind": "toga", "radius": round(self.mid, 1), "half_length": round(self.end, 1), "straight": self.h, "power": self.power,
                             "thickness": t["thickness"], "lattice_nm": round(float(np.median(d)), 2), "lattice_measured_nm": t["lattice"], "source": t["source"]}
        loci = {x["locus"]: x["id"] for x in types if x["locus"]}
        named = {x["name"]: x["id"] for x in types}
        A = np.array(inst)

        def place(g):
            """A stop names a point, or a protein and roughly where to look for it."""
            g = dict(g)
            f = g.pop("find", None)
            if f:
                if f not in loci and f not in named:
                    raise ValueError(f"[toga.show] {g.get('title') or g.get('key')}: this cell has no {f}")
                rows = A[A[:, 7] == (loci[f] if f in loci else named[f])]
                if not len(rows):
                    raise ValueError(f"[toga.show] {g.get('title') or g.get('key')}: no copy of {f} was placed")
                b = rows[np.argmin(np.linalg.norm(rows[:, :3] - np.array(g["target"]), axis=1))]
                g["target"] = [round(float(v), 1) for v in b[:3] + np.array(g.pop("shift", [0, 0, 0]))]
                if g.get("cut"):
                    g["plane"] = round(float(b["xyz".index(g.get("axis", "z"))]) + g.get("ahead", 1.0), 1)
            g.pop("ahead", None)
            return g
        for key in ("guide", "destinations"):
            scene[key] = [place(g) for g in t["show"].get(key, [])]
        scene["journeys"] = t["show"].get("journeys", [])


def _rand(rnd):
    from .pack import quat_random
    return quat_random(rnd)
