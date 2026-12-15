"""Structure parsing and coarse-graining (standard library only).

- Minimal mmCIF (atom_site) and PDB readers that keep C-alpha / phosphate traces plus B-factor
  (pLDDT for AlphaFold models).
- Coarse-graining of a residue trace into a small set of spheres with k-means, the same idea
  as cellPACK / cellVIEW proxies: each sphere covers a cluster of residues; radius from residue
  volume plus the spread of the cluster.
- Membrane orientation from transmembrane spans (a simple stand-in for PPM).
"""
from __future__ import annotations

import math
import random
import shlex

Vec = tuple[float, float, float]


# ---------------------------------------------------------------- parsing
def parse_mmcif_trace(text: str, chains: set[str] | None = None, model: int = 1) -> list[dict]:
    """Residue trace from mmCIF atom_site: CA for protein, P for nucleic acids.

    Returns [{"chain", "resi", "resn", "x","y","z", "b", "kind"}] in file order.
    """
    return [a for a in parse_mmcif_atoms(text, chains, model) if a["atom"] in ("CA", "P")
            and not (a["het"] and a["atom"] == "CA")]


def parse_mmcif_atoms(text: str, chains: set[str] | None = None, model: int = 1) -> list[dict]:
    """All polymer heavy atoms from mmCIF atom_site (no hydrogens, waters or ligands except
    modified residues). Each atom: chain, resi, resn, atom, element, x, y, z, b, kind, het."""
    lines = text.splitlines()
    cols: list[str] = []
    out = []
    i = 0
    n = len(lines)
    while i < n:
        ln = lines[i]
        if ln.startswith("_atom_site."):
            cols = []
            while i < n and lines[i].startswith("_atom_site."):
                cols.append(lines[i].split(".", 1)[1].strip())
                i += 1
            idx = {c: k for k, c in enumerate(cols)}
            need = ["label_atom_id", "Cartn_x", "Cartn_y", "Cartn_z"]
            if not all(c in idx for c in need):
                return out
            a_atom = idx["label_atom_id"]
            a_x, a_y, a_z = idx["Cartn_x"], idx["Cartn_y"], idx["Cartn_z"]
            a_b = idx.get("B_iso_or_equiv")
            a_ch = idx.get("auth_asym_id", idx.get("label_asym_id"))
            a_rs = idx.get("auth_seq_id", idx.get("label_seq_id"))
            a_rn = idx.get("label_comp_id")
            a_mod = idx.get("pdbx_PDB_model_num")
            a_grp = idx.get("group_PDB")
            a_el = idx.get("type_symbol")
            while i < n:
                ln = lines[i]
                if not ln or ln.startswith("#") or ln.startswith("_") or ln.startswith("loop_"):
                    break
                f = ln.split() if '"' not in ln and "'" not in ln else shlex.split(ln)
                i += 1
                if len(f) < len(cols):
                    continue
                atom = f[a_atom].strip('"')
                el = f[a_el] if a_el is not None else atom[0]
                if el in ("H", "D"):
                    continue
                if a_mod is not None and f[a_mod] != str(model):
                    continue
                het = a_grp is not None and f[a_grp] == "HETATM"
                resn0 = f[a_rn] if a_rn is not None else ""
                if het and resn0 in ("HOH", "WAT", "DOD"):
                    continue
                ch = f[a_ch] if a_ch is not None else "A"
                if chains and ch not in chains:
                    continue
                resn = resn0
                kind = "nuc" if resn in NUCS else "aa"
                out.append({"chain": ch, "resi": f[a_rs] if a_rs is not None else "",
                            "resn": resn, "atom": atom, "element": el, "het": het,
                            "x": float(f[a_x]), "y": float(f[a_y]),
                            "z": float(f[a_z]),
                            "b": float(f[a_b]) if a_b is not None and f[a_b] not in ("?", ".") else 0.0,
                            "kind": kind})
            return out
        i += 1
    return out


NUCS = {"A", "C", "G", "U", "T", "DA", "DC", "DG", "DT", "DU", "I", "PSU", "5MC", "OMG", "OMC", "1MA", "7MG", "2MG", "H2U", "M2G"}


def parse_pdb_atoms(text: str, chains: set[str] | None = None) -> list[dict]:
    out = []
    for ln in text.splitlines():
        if ln.startswith("ENDMDL"):
            break
        if not ln.startswith("ATOM"):
            continue
        atom = ln[12:16].strip()
        el = (ln[76:78].strip() or atom[0]) if len(ln) > 76 else atom[0]
        if el in ("H", "D"):
            continue
        ch = ln[21]
        if chains and ch not in chains:
            continue
        resn = ln[17:20].strip()
        out.append({"chain": ch, "resi": ln[22:27].strip(), "resn": resn, "atom": atom,
                    "element": el, "het": False,
                    "x": float(ln[30:38]), "y": float(ln[38:46]), "z": float(ln[46:54]),
                    "b": float(ln[60:66] or 0), "kind": "nuc" if resn in NUCS else "aa"})
    return out


def parse_pdb_trace(text: str, chains: set[str] | None = None) -> list[dict]:
    return [a for a in parse_pdb_atoms(text, chains) if a["atom"] in ("CA", "P")]


def parse_pdb_dummies(text: str) -> list[float]:
    """OPM writes membrane boundary planes as DUM atoms; return their z values."""
    zs = set()
    for ln in text.splitlines():
        if ln.startswith("HETATM") and ln[17:20] == "DUM":
            zs.add(round(float(ln[46:54]), 1))
    return sorted(zs)


# ---------------------------------------------------------------- geometry helpers
def centroid(pts: list[Vec]) -> Vec:
    n = len(pts)
    return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n, sum(p[2] for p in pts) / n)


def sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a: Vec) -> Vec:
    l = math.sqrt(dot(a, a)) or 1.0
    return (a[0] / l, a[1] / l, a[2] / l)


def principal_axis(pts: list[Vec]) -> Vec:
    """Largest-variance direction by power iteration on the covariance matrix."""
    c = centroid(pts)
    cxx = cxy = cxz = cyy = cyz = czz = 0.0
    for p in pts:
        x, y, z = p[0] - c[0], p[1] - c[1], p[2] - c[2]
        cxx += x * x; cxy += x * y; cxz += x * z; cyy += y * y; cyz += y * z; czz += z * z
    v = (1.0, 0.7, 0.3)
    for _ in range(50):
        v = norm((cxx * v[0] + cxy * v[1] + cxz * v[2],
                  cxy * v[0] + cyy * v[1] + cyz * v[2],
                  cxz * v[0] + cyz * v[1] + czz * v[2]))
    return v


def rotation_to_z(axis: Vec) -> list[list[float]]:
    """3x3 matrix rotating unit vector `axis` onto +Z (Rodrigues)."""
    a = norm(axis)
    z = (0.0, 0.0, 1.0)
    v = cross(a, z)
    c = dot(a, z)
    if c < -0.999999:
        return [[1, 0, 0], [0, -1, 0], [0, 0, -1]]
    k = 1.0 / (1.0 + c)
    vx, vy, vz = v
    return [[vx * vx * k + c, vx * vy * k - vz, vx * vz * k + vy],
            [vy * vx * k + vz, vy * vy * k + c, vy * vz * k - vx],
            [vz * vx * k - vy, vz * vy * k + vx, vz * vz * k + c]]


def apply(m, p: Vec) -> Vec:
    return (m[0][0] * p[0] + m[0][1] * p[1] + m[0][2] * p[2],
            m[1][0] * p[0] + m[1][1] * p[1] + m[1][2] * p[2],
            m[2][0] * p[0] + m[2][1] * p[1] + m[2][2] * p[2])


# ---------------------------------------------------------------- membrane orientation
def orient_by_tm_spans(trace: list[dict], tm_spans: list[list], topo: list[list]) -> dict | None:
    """Orient a membrane protein from its UniProt transmembrane spans (a PPM stand-in).

    Normal = average TM helix axis (helices flipped to agree), center = mean of TM C-alphas.
    Sign: the end of the protein annotated "Extracellular" points to +Z (out of the cell).
    Returns {"R": 3x3, "center": Vec, "method": str} mapping coordinates into a frame where
    z = 0 is the bilayer midplane and +Z points out of the cell.
    """
    byres = {}
    for r in trace:
        try:
            byres[int(r["resi"])] = (r["x"], r["y"], r["z"])
        except ValueError:
            pass
    axes, tm_pts = [], []
    for lo, hi, _ in tm_spans:
        if lo is None or hi is None:
            continue
        pts = [byres[i] for i in range(lo, hi + 1) if i in byres]
        if len(pts) < 8:
            continue
        ax = norm(sub(pts[-1], pts[0]))
        axes.append(ax)
        tm_pts += pts
    if not axes:
        return None
    ref = axes[0]
    acc = (0.0, 0.0, 0.0)
    for ax in axes:
        s = 1.0 if dot(ax, ref) >= 0 else -1.0
        acc = (acc[0] + s * ax[0], acc[1] + s * ax[1], acc[2] + s * ax[2])
    normal = norm(acc)
    center = centroid(tm_pts)
    # Decide which side is outside: use topological domains if annotated, else the
    # "positive-inside" rule (Lys/Arg-rich loops face the cytoplasm).
    out_score = 0.0
    for lo, hi, desc in topo:
        if lo is None or hi is None:
            continue
        pts = [byres[i] for i in range(lo, hi + 1) if i in byres]
        if not pts:
            continue
        side = dot(sub(centroid(pts), center), normal)
        d = desc.lower()
        if "extracellular" in d or "periplasmic" in d or "lumenal" in d:
            out_score += side * len(pts)
        elif "cytoplasmic" in d:
            out_score -= side * len(pts)
    method = "TM-span axis + UniProt topology"
    if out_score == 0.0:
        method = "TM-span axis + positive-inside rule"
        for r in trace:
            if r["resn"] in ("LYS", "ARG"):
                p = (r["x"], r["y"], r["z"])
                h = dot(sub(p, center), normal)
                if 5.0 < abs(h) < 25.0:  # loops near the membrane
                    out_score -= h
    if out_score < 0:
        normal = (-normal[0], -normal[1], -normal[2])
    return {"R": rotation_to_z(normal), "center": center, "method": method, "n_tm": len(axes)}


# ---------------------------------------------------------------- coarse-graining
def kmeans(pts: list[Vec], k: int, iters: int = 25, seed: int = 7) -> tuple[list[Vec], list[int]]:
    rnd = random.Random(seed)
    n = len(pts)
    k = max(1, min(k, n))
    # k-means++ init
    cents = [pts[rnd.randrange(n)]]
    d2 = [float("inf")] * n
    while len(cents) < k:
        c = cents[-1]
        tot = 0.0
        for i, p in enumerate(pts):
            dd = (p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2 + (p[2] - c[2]) ** 2
            if dd < d2[i]:
                d2[i] = dd
            tot += d2[i]
        r = rnd.random() * tot
        acc = 0.0
        for i in range(n):
            acc += d2[i]
            if acc >= r:
                cents.append(pts[i])
                break
        else:
            cents.append(pts[rnd.randrange(n)])
    lab = [0] * n
    for _ in range(iters):
        moved = False
        for i, p in enumerate(pts):
            best, bj = float("inf"), 0
            for j, c in enumerate(cents):
                dd = (p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2 + (p[2] - c[2]) ** 2
                if dd < best:
                    best, bj = dd, j
            if lab[i] != bj:
                lab[i] = bj
                moved = True
        sums = [[0.0, 0.0, 0.0, 0] for _ in cents]
        for i, p in enumerate(pts):
            s = sums[lab[i]]
            s[0] += p[0]; s[1] += p[1]; s[2] += p[2]; s[3] += 1
        cents = [(s[0] / s[3], s[1] / s[3], s[2] / s[3]) if s[3] else cents[j]
                 for j, s in enumerate(sums)]
        if not moved:
            break
    return cents, lab


RES_VOL_NM3 = 0.135  # mean volume per amino acid, nm^3
NUC_VOL_NM3 = 0.30   # per nucleotide (with backbone)


def coarse_grain(trace: list[dict], n_spheres: int | None = None, plddt_cut: float = 50.0,
                 is_af: bool = False) -> list[list[float]]:
    """Spheres [x, y, z, r, flag] in nm, centered on the trace's mass center.

    flag 1 marks spheres whose residues are mostly low confidence (pLDDT < plddt_cut),
    flag 3 marks nucleic acid.
    """
    pts = [(r["x"] / 10.0, r["y"] / 10.0, r["z"] / 10.0) for r in trace]  # Angstrom -> nm
    n = len(pts)
    if n == 0:
        return []
    if n_spheres is None:
        n_spheres = int(max(4, min(48, round(n / 12))))
    cents, lab = kmeans(pts, n_spheres)
    members: list[list[int]] = [[] for _ in cents]
    for i, l in enumerate(lab):
        members[l].append(i)
    spheres = []
    for j, idx in enumerate(members):
        if not idx:
            continue
        c = cents[j]
        nuc = sum(1 for i in idx if trace[i]["kind"] == "nuc")
        vol = (len(idx) - nuc) * RES_VOL_NM3 + nuc * NUC_VOL_NM3
        r_vol = (3 * vol / (4 * math.pi)) ** (1 / 3)
        spread = math.sqrt(sum((pts[i][0] - c[0]) ** 2 + (pts[i][1] - c[1]) ** 2 +
                               (pts[i][2] - c[2]) ** 2 for i in idx) / len(idx))
        r = max(0.45, 0.65 * r_vol + 0.55 * spread)
        flag = 0
        if nuc * 2 > len(idx):
            flag = 3
        elif is_af and sum(1 for i in idx if trace[i]["b"] < plddt_cut) * 2 > len(idx):
            flag = 1
        spheres.append([c[0], c[1], c[2], r, flag])
    cx, cy, cz = centroid([(s[0], s[1], s[2]) for s in spheres])
    for s in spheres:
        s[0] -= cx; s[1] -= cy; s[2] -= cz
    return spheres


def trim_disordered_tails(trace: list[dict], plddt_cut: float = 50.0, keep: int = 6) -> list[dict]:
    """Drop long low-pLDDT termini (spaghetti in AlphaFold models), keeping a short stub
    so the tail still shows as a soft blob."""
    i, j = 0, len(trace)
    while i < j and trace[i]["b"] < plddt_cut:
        i += 1
    while j > i and trace[j - 1]["b"] < plddt_cut:
        j -= 1
    i = max(0, i - keep)
    j = min(len(trace), j + keep)
    return trace[i:j] if j - i >= 10 else trace


def compact_disorder(spheres: list[list[float]], factor: float = 0.55) -> None:
    """Pull low-confidence spheres toward the folded core so floppy AlphaFold loops read as
    a soft halo instead of long sticks (in place)."""
    core = [s for s in spheres if s[4] != 1] or spheres
    cx, cy, cz = centroid([(s[0], s[1], s[2]) for s in core])
    for s in spheres:
        if s[4] == 1:
            s[0] = cx + (s[0] - cx) * factor
            s[1] = cy + (s[1] - cy) * factor
            s[2] = cz + (s[2] - cz) * factor


def bounding_radius(spheres: list[list[float]]) -> float:
    return max((math.sqrt(s[0] ** 2 + s[1] ** 2 + s[2] ** 2) + s[3] for s in spheres), default=1.0)


def rg_nm(trace: list[dict]) -> float:
    pts = [(r["x"] / 10, r["y"] / 10, r["z"] / 10) for r in trace]
    c = centroid(pts)
    return math.sqrt(sum(dot(sub(p, c), sub(p, c)) for p in pts) / len(pts))
