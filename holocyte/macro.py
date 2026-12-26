"""Large structures of a cell: microtubules, centrosome, filament networks, small bodies, pits and joints.

[macro] in a cell's config says which it has and how many. macro_spec() turns that into scene.json context.macro.
The viewer (layMacro in viewer/viewer.js) lays them out once per cell, and both the whole-cell painting and the
molecules read that one layout. Numbers read from scans come from config/shapes/tracks.json
(scripts/measure_tracks.py). What is measured and what is drawn is listed in docs/MACROSTRUCTURE_PLAN.md.
"""
import json
import math
import tomllib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SEG = 20.0            # length of one piece of intermediate filament, nm
BODIES = ("lysosome", "endosome", "peroxisome")
PLACED = (*BODIES, "coated_vesicle", "caveola", "joint", "dyad")      # compartments the viewer fills, never the packer
PERIOD = 800.0        # side of the cube of filaments that repeats through the cytoplasm
KEYS = ("microtubules", "centrosome", "bodies", "bundles", "microvillus_core", "lamina", "pits", "joints", "dyads", "cristae")


def scan(name: str) -> dict:
    return json.loads((ROOT / "config/shapes/tracks.json").read_text())["cells"][name]


def spec(cfg: dict) -> dict:
    """[macro] with the parts that this state of the cell draws differently."""
    m = json.loads(json.dumps(cfg.get("macro") or {}))
    state = (cfg.get("abundance") or {}).get("state")
    return {**m, **((m.get("states") or {}).get(state) or {})}


def macro_spec(cfg: dict, reg) -> dict | None:
    m = spec(cfg)
    if not m:
        return None
    out = {k: m[k] for k in KEYS if k in m}
    if reg is not None and cfg["region"].get("microtubule", True):
        y, z = reg.mt_yz
        out["region_mt"] = [float(z), -float(y)]          # viewer frame: y up, z toward the reader
    measured = scan(m["scan"]) if m.get("scan") else None
    t = out.get("microtubules")
    if t and "um_per_um3" not in t and "total_um" not in t:
        t["um_per_um3"] = measured["microtubule_um_per_um3"]
        t["source"] = f"{measured['species']}, OpenOrganelle"
    counted = {"lysosome": "lysosomes", "endosome": "endosomes"}
    out["bodies"] = [dict(b) for b in out.get("bodies", [])]
    for b in out["bodies"]:                                # numbers the config leaves out come from the scan
        row = measured and measured.get(counted.get(b["kind"], ""))
        if row:
            b.setdefault("per_um3", round(row["count"] / measured["cytoplasm_um3"], 3))
            b.setdefault("radius_nm", row["radius_nm"])
    c = out.get("centrosome")
    if c is not None:
        c.setdefault("length_nm", 450)
        c.setdefault("gap_nm", measured["centriole_gap_nm"] if measured else 530)
        shape = (cfg.get("context") or {}).get("measured")
        if shape and "position" not in c:
            at = json.loads((ROOT / "config/shapes" / f"{shape}.json").read_text()).get("centrosome")
            if at:
                c["position"] = at
    if reg is not None and reg.cristae:
        out["region_cristae"] = [[*map(lambda v: round(float(v), 2), q)] for q in reg.cristae_viewer()]
    return out


def parts(cfg: dict) -> set:
    """Structures of this cell that need a model of their own (`macro` in config/assemblies.toml)."""
    m = spec(cfg)
    return {*(m.get("pits") or {}), *(j["kind"] for j in m.get("joints") or [])}


def joint_genes(cfg: dict) -> dict:
    """gene -> kinds of joint it belongs to, over every state of the cell, so both states hold the same proteins."""
    m = cfg.get("macro") or {}
    out: dict = {}
    for part in (m, *(m.get("states") or {}).values()):
        for j in part.get("joints") or []:
            for g in j["genes"]:
                if j["kind"] not in out.setdefault(g, []):
                    out[g].append(j["kind"])
    return out


def cage(client, residues: np.ndarray, pdb: str = "1XI4") -> list:
    """Where the 36 triskelions of a clathrin cage stand, as a rotation and a middle point in nm from the middle of
    the cage. Fitted to the biological assembly, chain for chain. `residues` is the residue model of one."""
    from . import assemblies as A
    from . import structure as S
    atoms = {}
    for a in S.parse_mmcif_atoms(client.get_text(A.URL.format(pdb), timeout=300)):
        if a["atom"] == "CA":
            atoms.setdefault(a["chain"], []).append((a["x"], a["y"], a["z"]))
    copies = sorted({c.split("-")[1] if "-" in c else "" for c in atoms}, key=lambda v: int(v or 1))
    sets = [np.concatenate([np.array(atoms[n + ("-" + copy if copy else "")]) for n in names]) / 10
            for copy in copies for names in ("ABCJKL", "DEFMNO", "GHIPQR")]
    mid = np.concatenate(sets).mean(0)
    out = []
    for q in sets:
        R, t, rmsd = A.superpose(residues, q - mid)
        if rmsd > 1.0:
            raise ValueError(f"triskelion does not fit its place in the cage: {rmsd:.2f} nm")
        out.append((R, t))
    return out


def yarn(nm_per_nm3: float, rng, period: float = PERIOD, persistence: float = 1000.0, r: float = 5.2) -> np.ndarray:
    """Intermediate filaments in a cube that repeats without a seam. Rows of middle x, y, z and direction of each
    20 nm piece. The detailed region and the viewer cut their filaments out of the same repeating cube, so a
    filament that leaves the region goes on outside it."""
    target = int(nm_per_nm3 * period ** 3 / SEG)
    cell = 12.0
    n = int(period // cell)
    size = period / n
    grid: dict = {}
    rows, chain = [], 0

    def near(q, own):
        k = np.floor(q / size).astype(int)
        for a in (-1, 0, 1):
            for b in (-1, 0, 1):
                for c in (-1, 0, 1):
                    for p, who in grid.get(((k[0] + a) % n, (k[1] + b) % n, (k[2] + c) % n), ()):
                        if who == own:
                            continue
                        d = np.abs(q - p)
                        d = np.minimum(d, period - d)
                        if d @ d < (2 * r) ** 2:
                            return True
        return False
    spread = math.sqrt(SEG / persistence)
    while len(rows) < target and chain < target * 4:
        chain += 1
        p = rng.uniform(0, period, 3)
        t = rng.normal(size=3)
        t /= np.linalg.norm(t)
        for _ in range(int(rng.integers(40, 160))):
            for _try in range(14):
                u = t + rng.normal(scale=spread * (1 + .15 * _try), size=3)
                u /= np.linalg.norm(u)
                mid = (p + u * SEG / 2) % period
                if not near(mid, chain):
                    break
            else:
                break
            grid.setdefault(tuple(np.floor(mid / size).astype(int) % n), []).append((mid, chain))
            rows.append([*mid, *u])
            p, t = (p + u * SEG) % period, u
            if len(rows) >= target:
                break
    return np.array(rows)


def yarn_viewer(rows: np.ndarray, period: float) -> list:
    """The cube in the viewer's frame (x, z, -y), flat: middles in tenths of a nanometer, directions in thousandths."""
    p = np.stack([rows[:, 0], rows[:, 2], (-rows[:, 1]) % period], 1)
    d = np.stack([rows[:, 3], rows[:, 5], -rows[:, 4]], 1)
    return np.concatenate([np.round(p * 10), np.round(d * 1000)], 1).astype(int).ravel().tolist()


def flat_sacs(center, radii, inner: float, rule: dict, rng) -> list:
    """Cristae: folds of the inner membrane as flat round sacs across the long axis (x) of a mitochondrion.
    Each is (center, unit axis, half thickness, radius). Its rim meets the inner membrane on one side. The narrow
    openings that join a real fold to the space between the two membranes are not drawn."""
    out, x, L, R = [], -radii[0] + inner, radii[0] - inner, min(radii[1], radii[2]) - inner
    while x < L:
        x += rule["spacing_nm"] * rng.uniform(.8, 1.2)
        f = 1 - (x / L) ** 2
        if f <= .14:
            continue
        w, k, a = R * math.sqrt(f), rng.uniform(.74, .93), rng.uniform(0, 2 * math.pi)
        lean = rng.normal(scale=.05, size=2)
        ax = np.array([1.0, *lean])
        ax /= np.linalg.norm(ax)
        c = np.array(center, float) + np.array([x, math.cos(a) * w * (1 - k), math.sin(a) * w * (1 - k)])
        out.append((c, ax, float(rule["half_thickness_nm"]), float(w * k)))
    return out


def bodies(cfg: dict) -> dict:
    """The small bodies this cell draws, with their proteins (config/bodies.toml)."""
    want = [b["kind"] for b in (cfg.get("macro") or {}).get("bodies", [])]
    if not want:
        return {}
    known = tomllib.loads((ROOT / "config/bodies.toml").read_text())
    return {k: known[k] for k in want}


def in_box(rows: np.ndarray, lo, hi) -> np.ndarray:
    """Every copy of the cube's pieces whose middle lies in the box."""
    out = []
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    a, b = np.floor(lo / PERIOD).astype(int), np.floor(hi / PERIOD).astype(int)
    for i in range(a[0], b[0] + 1):
        for j in range(a[1], b[1] + 1):
            for k in range(a[2], b[2] + 1):
                q = rows.copy()
                q[:, :3] += np.array([i, j, k]) * PERIOD
                out.append(q[np.all((q[:, :3] >= lo) & (q[:, :3] <= hi), 1)])
    return np.concatenate(out)


def cytosol_yarn(total_nm: float, cytosol_nm3: float, accept, lo, hi, seed: int = 41) -> np.ndarray:
    """The cube of filaments, dense enough that the region ends up with the length its proteins make.
    accept(point) says whether the region has room for a piece there."""
    density = total_nm / cytosol_nm3
    for _ in range(2):
        rows = yarn(density, np.random.default_rng(seed), PERIOD)
        got = sum(bool(accept(r[:3])) for r in in_box(rows, lo, hi)) * SEG
        if not got or .93 < got / total_nm < 1.07:
            break
        density *= total_nm / got
    return rows
