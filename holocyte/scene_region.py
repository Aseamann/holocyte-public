"""Region scenes (human): copy numbers from compartment density, glycan shells, actin cortex,
packing (holocyte.region) and scene format v2 output."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from . import beta_cell as BC
from . import dense_store as DS
from . import macro as MA
from . import templates as TP
from . import region as RG
from . import shapes as SH
from . import structure as S
from .http import CachedClient
from .scene import SCENE_VERSION, color_for, category, footprint_nm2, r_eff

AVOGADRO = 6.02214076e23


def volume_count(density_g_per_l, volume_nm3, mean_mass_da):
    """Expected copies before rounding and model stoichiometry corrections."""
    return density_g_per_l * volume_nm3 * 1e-24 / (mean_mass_da / AVOGADRO)


def area_count(fraction, area_nm2, mean_footprint_nm2):
    """Expected membrane copies for one accessible face."""
    return fraction * area_nm2 / max(mean_footprint_nm2, 1.0)

# The region is modeled with the membrane normal along +z; viewers are y-up, so scenes are written
# rotated by -90 degrees about x: (x, y, z) -> (x, z, -y).
YUP = np.array([[1.0, 0, 0], [0, 0, 1.0], [0, -1.0, 0]])
YUP_Q = np.array([-math.sqrt(0.5), 0.0, 0.0, math.sqrt(0.5)])


def qmul(a, b):
    x1, y1, z1, w1 = a
    x2, y2, z2, w2 = b
    return [w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2, w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2, w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2]


def yup(v):
    return (YUP @ np.asarray(v, float)).tolist()
COMP_HUE = {"plasma_membrane": "membrane", "gpi_anchored": "lipoprotein", "pm_inner": "membrane_peripheral",
            "cortex": "attachment_organelle", "cytosol": "cytoplasm", "extracellular": "surface",
            "er_membrane": "membrane", "er_lumen": "nucleoid", "mito_outer_membrane": "membrane",
            "mito_inner_membrane": "membrane", "mito_matrix": "attachment_organelle_membrane", "mito_ims": "nucleoid",
            "nucleus": "nucleoplasm", "chromatin": "nucleoid", "granule": "ribosome", "golgi": "golgi", "dense": "membrane",
            "myofibril": "cytoplasm", "z_disk": "z_disk", "m_band": "m_band", "granule_membrane": "membrane", "granule_core": "ribosome",
            "lysosome": "lysosome", "endosome": "endosome", "peroxisome": "peroxisome",
            "coated_vesicle": "coated_vesicle", "caveola": "caveola", "joint": "joint", "dyad": "dyad"}
COMPARTMENTS = [
    ("extracellular", "Glycocalyx and extracellular space", [0.70, 0.86, 0.72]),
    ("plasma_membrane", "Plasma membrane", [0.55, 0.80, 0.45]),
    ("cortex", "Actin cortex", [0.90, 0.55, 0.40]),
    ("cytosol", "Cytosol", [0.45, 0.55, 0.85]),
    ("er_membrane", "ER membrane", [0.65, 0.78, 0.40]),
    ("er_lumen", "ER lumen", [0.88, 0.72, 0.45]),
    ("mito_outer_membrane", "Mitochondrial outer membrane", [0.60, 0.75, 0.50]),
    ("mito_ims", "Intermembrane space", [0.95, 0.70, 0.55]),
    ("mito_inner_membrane", "Mitochondrial inner membrane", [0.50, 0.70, 0.40]),
    ("mito_matrix", "Mitochondrial matrix", [0.85, 0.45, 0.45]),
    ("nucleus", "Nucleoplasm", [0.55, 0.47, 0.80]),
    ("chromatin", "Chromatin", [0.95, 0.78, 0.42]),
    ("granule", "Cytotoxic granule lumen", [0.86, 0.42, 0.56]),
    ("golgi", "Golgi apparatus", [0.95, 0.72, 0.35]),
    ("dense", "Dense granule", [0.97, 0.67, 0.30]),
    ("myofibril", "Myofibril filaments", [0.84, 0.40, 0.36]),
    ("z_disk", "Z-disk", [0.42, 0.66, 0.70]),
    ("m_band", "M-band", [0.70, 0.50, 0.72]),
    ("granule_membrane", "Granule membrane", [0.88, 0.58, 0.68]),
    ("granule_core", "Granule core", [0.98, 0.78, 0.32]),
    ("cytoskeleton", "Cytoskeleton", [1.0, 0.84, 0.42]),
    ("lysosome", "Lysosome", [0.93, 0.47, 0.40]),
    ("endosome", "Endosome", [0.36, 0.80, 0.80]),
    ("peroxisome", "Peroxisome", [0.62, 0.86, 0.40]),
    ("lamina", "Nuclear lamina", [0.60, 0.66, 0.98]),
    ("coated_vesicle", "Clathrin-coated vesicle", [0.80, 0.62, 0.96]),
    ("caveola", "Caveola", [0.96, 0.60, 0.78]),
    ("joint", "Cell joint", [0.94, 0.46, 0.42]),
    ("dyad", "Calcium release site", [0.66, 0.90, 0.50]),
]


def mc_volume(reg: RG.Region, comp: str, n: int = 60000, seed: int = 1) -> float:
    rng = np.random.default_rng(seed)
    P = rng.uniform(reg.lo, reg.hi, (n, 3))
    ok = sum(reg.compartment_ok(comp, p, 0.0) for p in P[:n])
    return float(ok / n * np.prod(reg.hi - reg.lo))


def membrane_area(reg: RG.Region, comp: str) -> float:
    L = reg.hi - reg.lo
    if comp in ("plasma_membrane",):
        return float(L[0] * L[1])
    rng = np.random.default_rng(2)
    if comp == "er_membrane":
        return float(sum(2 * math.pi * r * min(Ln, 1e9) for c, a, r, Ln in reg.er))
    shrink = 0.0 if comp == "mito_outer_membrane" else reg.ims
    a, b, c = reg.mito_r - shrink
    p = 1.6075  # Knud Thomsen's ellipsoid surface approximation
    area = 4 * math.pi * (((a * b) ** p + (a * c) ** p + (b * c) ** p) / 3) ** (1 / p)
    # fraction of the surface inside the region box
    u = rng.normal(size=(40000, 3))
    u /= np.linalg.norm(u, axis=1, keepdims=True)
    R = np.array([a, b, c])
    w = np.sqrt((u[:, 0] * b * c) ** 2 + (u[:, 1] * a * c) ** 2 + (u[:, 2] * a * b) ** 2)
    pts = reg.mito_c + u * R
    inside = reg.in_box(pts)
    if comp == "mito_inner_membrane":
        area += sum(2 * math.pi * rr * rr for _, _, _, rr in reg.cristae)      # both faces of each fold
    return float(area * (w * inside).sum() / w.sum())


GAG_TERMS = ("chondroitin", "heparan", "dermatan", "keratan")


def glycan_spheres(res: np.ndarray, resi: np.ndarray, sites: list, rng, bias=None) -> np.ndarray:
    """Generic glycan shells (flag 2): a branched N-glycan (~3 nm), a small O-glycan, or a
    glycosaminoglycan chain (~40 disaccharides, ~40 nm, semiflexible) at proteoglycan sites."""
    out = []
    if not len(res):
        return np.zeros((0, 5), np.float32)
    core = res[:, :3].mean(0)
    for s in sites:
        idx = np.where(resi == int(s["position"]))[0]
        if not len(idx):
            continue
        p = res[idx[0], :3]
        d = p - core
        d = d / (np.linalg.norm(d) + 1e-6) + rng.normal(scale=0.25, size=3)
        d /= np.linalg.norm(d)
        n_linked = "N-linked" in (s.get("type") or "")
        if any(g in (s.get("type") or "").lower() for g in GAG_TERMS):
            q = p.copy()
            dd = d if bias is None else (d + 1.5 * np.asarray(bias)) / np.linalg.norm(d + 1.5 * np.asarray(bias))
            for _ in range(40):
                dd = dd + rng.normal(scale=0.22, size=3)
                if bias is not None:
                    dd += 0.08 * np.asarray(bias)
                dd /= np.linalg.norm(dd)
                q = q + dd * 1.0
                out.append([*q, 0.55, 2])
            continue
        if n_linked:
            steps = [(0.9, 0.65), (1.8, 0.75), (2.7, 0.8)]
            for dist, r in steps:
                out.append([*(p + d * dist), r, 2])
            side = np.cross(d, rng.normal(size=3))
            side /= np.linalg.norm(side) + 1e-6
            for sgn in (1, -1):
                out.append([*(p + d * 3.3 + side * sgn * 0.9), 0.7, 2])
        else:
            out.append([*(p + d * 0.7), 0.55, 2])
            out.append([*(p + d * 1.4), 0.5, 2])
    return np.array(out, np.float32) if out else np.zeros((0, 5), np.float32)


def collagen_fibril_segment(R: float = 25.0, D: float = 67.0, rb: float = 1.3) -> np.ndarray:
    """One D-period of a collagen I fibril (local +Z = fibril axis): tilted surface strands with the
    gap/overlap banding (gap zone 0.54 D, slightly narrower and sparser) and a filled core."""
    out = []
    n_lines = int(2 * math.pi * R / 2.6)
    for k in range(n_lines):
        for j in range(int(D / 2.4)):
            z = -D / 2 + (j + 0.5) * 2.4
            in_gap = ((z + D / 2) % D) < 0.54 * D
            if in_gap and (k + j) % 4 == 0:
                continue  # missing molecule ends in the gap zone
            r = R - (1.4 if in_gap else 0.0)
            th = 2 * math.pi * k / n_lines + z * 0.012  # slight left-handed supertwist
            out.append([r * math.cos(th), r * math.sin(th), z, rb, 0])
    for j, z in enumerate(np.arange(-D / 2 + 3.5, D / 2 - 2, 7.0)):  # densely packed core, reads solid when cut
        out.append([0, 0, z, 9.0, 0])
        tw = (j % 2) * math.pi / 6
        for i in range(6):
            th = i * math.pi / 3 + tw
            out.append([11.5 * math.cos(th), 11.5 * math.sin(th), z, 7.5, 0])
        for i in range(12):
            th = i * math.pi / 6 + tw / 2
            out.append([19.5 * math.cos(th), 19.5 * math.sin(th), z, 5.2, 0])
    return np.array(out, np.float32)


def intermediate_filament_segment(L: float = 20.0) -> np.ndarray:
    """20 nm of a mature intermediate filament (~10 nm wide): four protofibrils twisted around the
    axis, each a bead chain of coiled-coil dimers (local +Z = filament axis)."""
    out = []
    for k in range(4):
        for j in range(int(L / 1.4)):
            z = -L / 2 + (j + 0.5) * 1.4
            th = k * math.pi / 2 + z * 0.06
            for dr, dth in ((0.0, 0.0), (1.6, 0.55)):
                r = 3.2 + dr * 0.5
                out.append([r * math.cos(th + dth), r * math.sin(th + dth), z, 1.25, 0])
    return np.array(out, np.float32)


def measured_by_state(e: dict) -> dict:
    a = e["abundance"]
    return {"copies": a["measured_copies_per_cell"], "state": a["state"], "by_state": a["copies_by_state"], "source": a["source"]}


def filaments_by_state(types: list, entries: list) -> None:
    """A drawn filament carries what was measured for its protein, like the loose copies do."""
    of = {e["gene"]: e for e in entries if e.get("gene") and (e.get("abundance") or {}).get("copies_by_state")}
    for t in types:
        if t.get("kind") == "filament" and not t.get("measured") and t.get("gene") in of:
            t["measured"] = measured_by_state(of[t["gene"]])


def lamin_segment(L: float = 20.0) -> np.ndarray:
    """20 nm of a lamin filament (3.5 nm wide): two strands along z and a pair of globular tail domains."""
    out = [[.75 * math.cos(z * .5 + k * math.pi), .75 * math.sin(z * .5 + k * math.pi), z, 1.0, 0]
           for k in (0, 1) for z in np.arange(-L / 2 + .5, L / 2, 1.0)]
    return np.array(out + [[2.6, 0, -3.0, 1.7, 0], [-2.6, 0, 3.0, 1.7, 0]], np.float32)


def hyaluronan_segment(n: int = 10, step: float = 1.0, rb: float = 0.5) -> np.ndarray:
    """10 nm of hyaluronan (local +Z along the chain), one bead per disaccharide; flag 2 (glycan)."""
    return np.array([[0, 0, (i - (n - 1) / 2) * step, rb, 2] for i in range(n)], np.float32)


def _rot_to(u, v):
    """Rotation matrix taking unit vector u onto unit vector v."""
    u, v = np.asarray(u, float), np.asarray(v, float)
    c = float(u @ v)
    if c < -0.999999:
        a = np.cross(u, [1, 0, 0]) if abs(u[0]) < 0.9 else np.cross(u, [0, 1, 0])
        a /= np.linalg.norm(a)
        return 2 * np.outer(a, a) - np.eye(3)
    w = np.cross(u, v)
    K = np.array([[0, -w[2], w[1]], [w[2], 0, -w[0]], [-w[1], w[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


def _mat_to_quat(R):
    t = np.trace(R)
    if t > 0:
        s = math.sqrt(t + 1) * 2
        q = [(R[2, 1] - R[1, 2]) / s, (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s, 0.25 * s]
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        s = math.sqrt(1 + R[0, 0] - R[1, 1] - R[2, 2]) * 2
        q = [0.25 * s, (R[0, 1] + R[1, 0]) / s, (R[0, 2] + R[2, 0]) / s, (R[2, 1] - R[1, 2]) / s]
    elif R[1, 1] > R[2, 2]:
        s = math.sqrt(1 + R[1, 1] - R[0, 0] - R[2, 2]) * 2
        q = [(R[0, 1] + R[1, 0]) / s, 0.25 * s, (R[1, 2] + R[2, 1]) / s, (R[0, 2] - R[2, 0]) / s]
    else:
        s = math.sqrt(1 + R[2, 2] - R[0, 0] - R[1, 1]) * 2
        q = [(R[0, 2] + R[2, 0]) / s, (R[1, 2] + R[2, 1]) / s, 0.25 * s, (R[1, 0] - R[0, 1]) / s]
    q = np.array(q)
    return (q / np.linalg.norm(q)).tolist()


def _quat_to_mat(q):
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def dock_lectin(entry, hcfg, lib, sdir, client, types, shapes, LOD, off, inst, rng, log=print):
    """Hero scene: dock a lectin crystal structure with its bound glycan (e.g. galectin-1 with lactose,
    PDB 1GZW) onto N-glycan tips of the cell's surface glycoproteins. The bound sugar in the structure marks
    the binding site; the lectin is placed with that site on a glycan tip, its body pointing away from the
    membrane, spun randomly about that axis, and kept clear of other molecules."""
    from scipy.spatial import cKDTree
    eid = entry["id"]
    sh = lib[eid]
    lv = SH.load_levels(sdir, eid)
    atoms = S.parse_mmcif_atoms(client.get_text(entry["structure"]["url"]))
    sugars = set(hcfg.get("ligand_resn", ["GAL", "BGC", "GLC", "NAG", "LAT", "LBT", "NDG"]))
    rid = {}
    for a in atoms:
        rid.setdefault((a["chain"], a["resi"]), len(rid))
    site_res = sorted({rid[(a["chain"], a["resi"])] for a in atoms if a["het"] and a["resn"] in sugars})
    res = lv["residue"]
    if not site_res or len(res) < max(site_res) + 1:
        log(f"  hero: no bound sugar found in {entry['structure']['id']}; skipping docking")
        return []
    sites = res[site_res, :3].astype(float)
    # group sugar residues into binding sites (one per carbohydrate-recognition domain)
    groups = []
    for p in sites:
        for g in groups:
            if np.linalg.norm(g[0] - p) < 1.2:
                g.append(p)
                break
        else:
            groups.append([p])
    site_pts = [np.mean(g, axis=0) for g in groups]
    body = np.array(sh["spheres"], float)[:, :3].mean(0)
    co = np.array(sh["spheres"], np.float32)
    # type for the docked lectin
    t = {"id": len(types), "name": entry["name"], "gene": hcfg.get("gene", ""), "uniprot": hcfg.get("uniprot", ""),
         "kind": "complex", "compartment": "extracellular", "category": "lectin", "color": hcfg.get("color", [0.96, 0.42, 0.30]),
         "radius": float(np.max(np.linalg.norm(co[:, :3], axis=1) + co[:, 3])), "sphere_offset": int(sum(len(x) for x in shapes)), "sphere_count": int(len(co)),
         "lod": {"residue": [int(sum(len(x) for x in LOD["residue"])), int(len(lv["residue"]))], "atom": [int(sum(len(x) for x in LOD["atom"])), int(len(lv["atom"]))]},
         "copies": 0, "placed": 0, "confidence": 0.95, "frame": sh["frame"], "orientation": None,
         "structure": {"source": "PDB", "id": entry["structure"]["id"]},
         "localization_method": "hero scene: docked on glycan tips (config hero)",
         "provenance": {"copies": f"{hcfg.get('copies', 60)} docked (config hero)", "localization": "bound to N-glycans of surface glycoproteins",
                        "structure": f"PDB {entry['structure']['id']} with its bound sugar marking the binding site"},
         "centroid": body.tolist(), "r_eff": r_eff({"spheres": co.tolist(), "radius": sh["radius"], "n_residues": sh.get("n_residues", 0),
                                                     "n_nucleotides": sh.get("n_nucleotides", 0)}), "hero": True}
    types.append(t)
    shapes.append(co); LOD["residue"].append(lv["residue"]); LOD["atom"].append(lv["atom"])
    # candidate glycan tips: the outermost glycan bead of each glycosylated surface protein
    P = np.array([i[:3] for i in inst], float)
    tree = cKDTree(P)
    cands = []
    for k, ins in enumerate(inst):
        ty = types[int(ins[7])]
        if ty["compartment"] not in ("plasma_membrane", "gpi_anchored", "extracellular") or not ty.get("glycans"):
            continue
        sp = shapes[ty["id"]]
        gl = sp[sp[:, 4] == 2]
        if not len(gl):
            continue
        R = _quat_to_mat(ins[3:7])
        world = gl[:, :3] @ R.T + np.array(ins[:3])
        tip = world[np.argmax(world[:, 2])]   # region frame: z points out of the cell
        cands.append((k, tip))
    rng.shuffle(cands)
    out, placed_c = [], []
    want = int(hcfg.get("copies", 60))
    rad = t["r_eff"]
    for k, tip in cands:
        if len(out) >= want:
            break
        s0 = site_pts[int(rng.integers(len(site_pts)))]
        u = body - s0
        u /= np.linalg.norm(u)
        Rb = _rot_to(u, [0, 0, 1.0])
        a = rng.uniform(0, 2 * math.pi)
        Rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
        R = Rz @ Rb
        pos = np.asarray(tip) - R @ s0
        cen = pos + R @ body
        near = [j for j in tree.query_ball_point(cen, rad * 1.1) if j != k]
        if near or any(np.linalg.norm(cen - c) < 2 * rad for c in placed_c):
            continue
        placed_c.append(cen)
        out.append([*pos.tolist(), *_mat_to_quat(R), t["id"]])
    log(f"  hero: docked {len(out)} {entry['structure']['id']} lectins on glycan tips ({len(site_pts)} binding sites per molecule)")
    return out


def context_spec(cfg: dict, reg: "RG.Region", lo, hi) -> dict | None:
    """Whole-cell context for viewers (generated procedurally there). Viewer frame: y up, the plasma
    membrane plane at y = pm_z, the molecular region box [lo, hi]."""
    c = cfg.get("context")
    if not c:
        return None
    # A cell measured in more than one state can differ at cell scale too, where that difference was
    # measured: [context.states.<state>] overrides the shared values.
    state = cfg.get("abundance", {}).get("state")
    if c.get("states") and state in c["states"]:
        c = {**c, **c["states"][state]}
    R = c["cell_radii"]
    shape = None
    if c.get("measured"):
        # Outline and organelles of a real cell (scripts/measure_cell_shapes.py)
        shape = json.loads((Path(__file__).resolve().parents[1] / "config/shapes" / f"{c['measured']}.json").read_text())
        nlat, nlon = shape["grid"]
        lat = (np.arange(nlat) + .5) / nlat * np.pi - np.pi / 2
        lon = np.arange(nlon) / nlon * 2 * np.pi
        r = np.array(shape["surface"], float)

        def extent(r):
            xyz = [r * np.cos(lat)[:, None] * np.cos(lon), r * np.cos(lat)[:, None] * np.sin(lon), r * np.sin(lat)[:, None]]
            return [float(np.abs(v).max()) for v in xyz]
        stretch = shape.get("scale", [1, 1, 1])
        R = [a * b for a, b in zip(extent(r), stretch)]
    # The cell is placed so its surface meets the region's plasma membrane plane. For a plain ellipsoid
    # that is one half-thickness below; a biconcave disc is pressed in, so the surface above the region
    # sits lower and the cell must rise to meet it. Same profile the viewer uses (shape.kind/dimple).
    off_x = c.get("cell_offset_x", 0.0)
    half = R[1]
    if c.get("shape_kind") == "biconcave":
        rho = min(1.0, math.hypot(off_x / R[0], 0.0))          # where the region sits across the disc
        t = 1.0 - c.get("dimple", 0.6) * (1 - rho ** 2) * (1 - 0.45 * rho ** 2)
        if c.get("profile_um"):
            c0, c2, c4 = c["profile_um"]
            t = (c0 + c2 * rho ** 2 + c4 * rho ** 4) * 500 / R[1]
        half = R[1] * t * math.sqrt(max(0.0, 1 - rho ** 2))
    center = [-off_x, reg.pm_z - half, 0.0]
    if shape:
        # The surface straight up from the center meets the region's plasma membrane.
        top = r[[nlat // 2 - 1, nlat // 2], nlon // 4].mean() * stretch[1]
        center = [0.0, reg.pm_z - float(top), 0.0]
        nuc = shape["nucleus"]
        measured = {
            "nucleus": {"center": [center[i] + nuc["center"][i] for i in range(3)],
                        "radii": extent(np.array(nuc["surface"], float)), "surface": nuc["surface"]},
            "shape": {"kind": shape.get("kind", "measured"), "surface": shape["surface"], **({"scale": stretch} if "scale" in shape else {}), "source": shape["source"], "measured": shape["measured"],
                      "fit": shape["fit"], "method": shape["method"]},
            **{k: {"items": shape[k]} for k in ("mitochondria", "granules") if k in shape},
            **({"golgi": {"position": shape["golgi"]}} if "golgi" in shape else {})}
    spec = {
        "version": 1, "seed": 7,
        "cell": {"shape": "ellipsoid", "center": center, "radii": R, "color": [0.93, 0.87, 0.74]},
        "nucleus": {"center": [center[i] + c.get("nucleus_offset", [0, 0, 0])[i] for i in range(3)],
                    "radii": c["nucleus_radii"], "color": [0.55, 0.47, 0.78], "pores_per_um2": 10},
        "mitochondria": {"count": c.get("mitochondria", 0), "radius": 140.0, "length": [500.0, 1800.0],
                         "color": [0.86, 0.42, 0.40]},
        "granules": {"count": c.get("granules", 0), "radius": [110.0, 230.0], "color": [0.62, 0.20, 0.32],
                     "name": c.get("granule_name", "Granules")},
        "golgi": {"on": bool(c.get("golgi", False)), "color": [0.95, 0.72, 0.35]},
        "ecm_fibrils": {"count": c.get("ecm_fibrils", 0), "radius": 25.0, "color": [0.93, 0.80, 0.62]},
        "cytoplasm_color": c.get("cytoplasm_color", [0.42, 0.50, 0.82]),
        "region": {"box": [lo.tolist(), hi.tolist()], "pm_y": reg.pm_z},
        # the region's own organelles continue beyond its box (viewer frame)
        "region_organelles": {
            **({"mito": {"center": yup(reg.mito_c), "radii": [float(reg.mito_r[0]), float(reg.mito_r[2]), float(reg.mito_r[1])],
                         "axis": [1.0, 0.0, 0.0], "ims": reg.ims}} if reg.has_mito else {}),
            "er": [{"center": yup(cc), "axis": yup(ax), "radius": float(rad), "extend": c.get("er_extend", 2500.0)} for cc, ax, rad, L in reg.er],
            **({"granule": {"center": yup(reg.granule["c"]), "radius": reg.granule["r"], "core": yup(reg.granule["core"]),
                            "core_radius": reg.granule["core_r"], "turn": [round(v, 6) for v in qmul(YUP_Q, RG.quat_from_matrix(BC.orientation(cfg)))]}}
               if reg.granule else {}),
        },
        # irregular cell outline (electron microscopy: lymphocytes are not spheres and carry microvilli;
        # fibroblasts are flat and lobed)
        "shape": {"kind": c.get("shape_kind", "lobed"), "dimple": c.get("dimple", 0.0), **({"taper": c["taper"]} if c.get("taper") else {}), **({"profile_um": c["profile_um"], "source": c["shape_source"]} if c.get("profile_um") else {}),
                  "seed": c.get("shape_seed", 3), "noise": c.get("shape_noise", 0.06), "terms": 7,
                  "microvilli": c.get("microvilli", 0), "microvillus_length": c.get("microvillus_length", [250.0, 700.0]),
                  **({"apical_microvilli": c["apical_microvilli"]} if c.get("apical_microvilli") else {}),
                  "microvillus_radius": 45.0, "nucleus_noise": c.get("nucleus_noise", 0.05),
                  "nucleus_indent": c.get("nucleus_indent", 0.0)},
    }
    if shape:
        for k, v in measured.items():
            spec[k].update(v)
        if "insulin" in shape:      # rows of x, y, z, membrane radius, core radius, core offset x, y, z
            spec["insulin"] = {"items": shape["insulin"]}
    # Where real cells of this kind sat, for the neighborhood drawn around this one. The viewer
    # stands a cell on each measured nucleus instead of inventing an arrangement.
    if c.get("arrangement"):
        src = json.loads((Path(__file__).resolve().parents[1] / "config/shapes" / f"{c['arrangement']}.json").read_text())
        vol = next((v for k, v in src["volumes"].items() if v.get("nuclei")), None)
        if vol:
            spec["arrangement"] = {"nuclei": vol["nuclei"], "imaged_nm": vol["imaged_nm"],
                                   "nucleus_share": vol["share_of_imaged_volume"],
                                   "source": src["source"], "method": src["method"]}
            if shape and "own" in shape:       # which of those nuclei is this cell's, and how the block is turned
                spec["arrangement"].update(own=shape["own"], frame=shape["frame"])
            elif "own" in vol:
                spec["arrangement"].update(own=vol["own"], frame=vol["frame"])
    if c.get("layout") == "cardiomyocyte":
        from . import cardiomyocyte
        L = cardiomyocyte.layout(c, cfg, np.array(center), [lo, hi], spec["nucleus"])
        spec["rod"] = L
        spec["er_tubules"] = 0
        spec["er_sheets"] = 0
    if c.get("layout") == "platelet":
        from . import platelet
        L = platelet.layout({**c, "_region_er": spec["region_organelles"]["er"]}, np.array(center), [lo, hi])
        spec["mitochondria"]["items"] = L["mitochondria"]
        spec["granules"]["items"] = L["granules"]
        spec["er_tubules"] = 0
        spec["er_sheets"] = 0
        spec["platelet"] = {k: L[k] for k in ("dense", "canals", "tubules", "coil", "drawn")}
        spec["shape"]["source"] = c["shape_source"]
    m = MA.macro_spec(cfg, reg)
    if m:
        spec["macro"] = m
    return spec


def build_region_scene(m: dict, cfg: dict, root: Path, out_dir: Path, workers: int = 12, log=print) -> dict:
    reg = RG.Region(cfg)
    rng = np.random.default_rng(cfg["packing"]["seed"])
    cxcfg = {c["id"]: c for c in cfg.get("complexes", [])}
    for cx in m.get("complexes", []):  # config is the source of truth for orientation hints
        cx["bulk_side"] = cxcfg.get(cx["id"], {}).get("bulk_side", cx.get("bulk_side", "inner"))
        cx["localization"]["compartment"] = cx["compartment"]

    # actin subunit from the F-actin filament structure (8A2R chain A)
    actin_entry = {"id": "FACTIN_8A2R", "kind": "complex", "compartment": "filament",
                   "localization": {"compartment": "filament"},
                   "structure": {"source": "PDB", "id": "8A2R", "chain": "A",
                                 "url": "https://files.rcsb.org/download/8A2R.cif.gz", "confidence": 0.95}}
    hero_cfg = cfg.get("hero") or {}
    hero_entry = None
    if hero_cfg.get("lectin_pdb"):
        pid = hero_cfg["lectin_pdb"]
        hero_entry = {"id": f"HERO_{pid}", "kind": "complex", "compartment": "extracellular", "name": hero_cfg.get("name", pid),
                      "localization": {"compartment": "extracellular"},
                      "structure": {"source": "PDB", "id": pid, "chain": "*", "url": f"https://files.rcsb.org/download/{pid}.cif.gz",
                                    "confidence": 0.95}}
    # The filaments of a myofibril are cut from their structures and built into a lattice, not packed.
    lattice = [c for c in m["complexes"] if c["compartment"] == "myofibril"]
    if lattice:
        m = dict(m, complexes=[c for c in m["complexes"] if c not in lattice])
    m2 = dict(m, entries=m["entries"], complexes=m["complexes"] + [actin_entry] + ([hero_entry] if hero_entry else []))
    lib = SH.build_library(m2, cfg, root, workers=workers, log=log)
    sdir = lib["_dir"]

    # helix of F-actin from chains A -> B (nm), and the subunit frame origin
    client = CachedClient(root / cfg["paths"]["cache"], offline=True)
    fa_atoms = S.parse_mmcif_atoms(client.get_text(actin_entry["structure"]["url"]), {"A", "B"})
    Rh, th = RG.helix_from_chains(fa_atoms, "A", "B")
    a_atoms = np.array([[a["x"], a["y"], a["z"]] for a in fa_atoms if a["chain"] == "A"]) / 10.0
    lvA = SH.load_levels(sdir, "FACTIN_8A2R")
    origin = a_atoms.mean(0) - lvA["atom"][:, :3].mean(0)
    rise = float(np.linalg.norm(th - (np.eye(3) - Rh) @ np.zeros(3)))
    twist = math.degrees(math.acos(max(-1, min(1, (np.trace(Rh) - 1) / 2))))
    log(f"F-actin helix from 8A2R: rotation {twist:.1f} deg per subunit")

    # compartment budgets
    entries = [e for e in m["entries"]] + m["complexes"]
    by_comp: dict[str, list] = {}
    for e in entries:
        c = e["localization"]["compartment"]
        by_comp.setdefault(c, []).append(e)
    vol_comps = ("cytosol", "cortex", "extracellular", "mito_matrix", "mito_ims", "er_lumen")
    mem_group = {"plasma_membrane": ("plasma_membrane", "gpi_anchored", "pm_inner"), "er_membrane": ("er_membrane",),
                 "mito_outer_membrane": ("mito_outer_membrane",), "mito_inner_membrane": ("mito_inner_membrane",)}
    dens = cfg["abundance"]["density_g_per_l"]
    mfrac = cfg["abundance"]["membrane_area_fraction"]
    copies = {}
    budget_log = {}

    def share(e):
        return e["abundance"].get("ppm_in_compartment") or 0.0

    def mass(e):
        if e.get("kind") == "complex":
            sh = lib.get(e["id"], {})
            return (sh.get("n_residues", 0) * 110 + sh.get("n_nucleotides", 0) * 330) or 1e6
        return e.get("mass_da") or 50000

    for c in vol_comps:
        es = by_comp.get(c, [])
        tot = sum(share(e) for e in es)
        if not es or tot <= 0:
            continue
        V = mc_volume(reg, c)
        mbar = sum(share(e) / tot * mass(e) for e in es)
        n = volume_count(dens.get(c, 200.0), V, mbar)
        for e in es:  # monomer counts; an n-mer model stands for n monomers
            copies[e.get("accession") or e["id"]] = n * share(e) / tot / (e["structure"].get("oligomer") or 1)
        budget_log[c] = {"volume_nm3": round(V), "molecules": round(n)}
        log(f"  {c:14s} volume {V:,.0f} nm3 -> {n:,.0f} molecules")
    for mc, comps in mem_group.items():
        es = [e for cc in comps for e in by_comp.get(cc, [])]
        tot = sum(share(e) for e in es)
        if not es or tot <= 0:
            continue
        A = membrane_area(reg, mc)
        foot = 0.0
        for e in es:
            sh = lib.get(e.get("accession") or e["id"])
            if sh:
                foot += share(e) / tot * footprint_nm2(sh["spheres"], sh["frame"])
        n = area_count(mfrac.get(mc, 0.25), A, foot)
        for e in es:
            copies[e.get("accession") or e["id"]] = n * share(e) / tot / (e["structure"].get("oligomer") or 1)
        budget_log[mc] = {"area_nm2": round(A), "molecules": round(n)}
        log(f"  {mc:20s} area {A:,.0f} nm2 -> {n:,.0f} molecules")
    # Proteins given as copies per cell (config [[proteins]]): the region holds the same share of them as
    # it does of the cell's volume, or of its membrane area for anything in or on the bilayer.
    cell_V = (cfg["abundance"].get("cell_volume_fl") or 0) * 1e9        # fL -> nm3
    cell_A = (cfg["abundance"].get("cell_area_um2") or 0) * 1e6         # um2 -> nm2
    cpc_log = {}
    for e in entries:
        cpc = (e.get("abundance") or {}).get("copies_per_cell")
        if not cpc:
            continue
        c = e["localization"]["compartment"]
        by_area = (e["abundance"].get("scale") or "volume") == "area"
        if by_area and cell_A > 0:
            mc = next((g for g, cs in mem_group.items() if c in cs), "plasma_membrane")
            frac = membrane_area(reg, mc) / cell_A
        elif cell_V > 0:
            frac = mc_volume(reg, "cortex" if c == "cortex" else c) / cell_V
        else:
            nm = e.get("gene") or e["id"]
            log(f"  copies per cell need [abundance] cell_volume_fl and cell_area_um2; {nm} skipped")
            continue
        n = max(cpc * frac / (e["structure"].get("oligomer") or 1), e["abundance"].get("region_min") or 0)
        copies[e.get("accession") or e["id"]] = n
        cpc_log[e.get("gene") or e["id"]] = round(n, 1)
    if cpc_log:
        log(f"  copies per cell -> region: {dict(sorted(cpc_log.items(), key=lambda kv: -kv[1])[:8])} ...")
        budget_log["copies_per_cell"] = {"cell_volume_fl": cfg["abundance"].get("cell_volume_fl"),
                                         "cell_area_um2": cfg["abundance"].get("cell_area_um2"),
                                         "proteins": len(cpc_log)}
    # nucleus: types only (copies come from the template tile below)
    tcfg = (cfg.get("templates") or {}).get("nucleus")
    for e in by_comp.get("nucleus", []) + by_comp.get("chromatin", []):
        copies[e.get("accession") or e["id"]] = 1.0 if tcfg else 0.0
    gcfg = (cfg.get("templates") or {}).get("granule")
    for e in by_comp.get("granule", []):
        copies[e.get("accession") or e["id"]] = 1.0 if gcfg else 0.0
    small = MA.bodies(cfg)       # lysosomes, endosomes, peroxisomes: types only, the viewer fills them
    for b in small:
        for e in by_comp.get(b, []):
            copies[e.get("accession") or e["id"]] = 1.0
    for c in ("coated_vesicle", "caveola", "joint", "dyad"):
        for e in by_comp.get(c, []):
            copies[e.get("accession") or e["id"]] = 1.0
    lamina = (cfg.get("macro") or {}).get("lamina")
    if lamina:                   # lamins stand in the mesh under the envelope, so none float in the nucleus
        for e in by_comp.get("nucleus", []):
            if e.get("gene") in ("LMNA", "LMNB1", "LMNB2"):
                copies[e.get("accession") or e["id"]] = 0.0
    golcfg = (cfg.get("templates") or {}).get("golgi")
    for e in by_comp.get("golgi", []):
        copies[e.get("accession") or e["id"]] = 1.0 if golcfg else 0.0

    for e in by_comp.get("z_disk", []) + by_comp.get("m_band", []):
        copies[e.get("accession") or e["id"]] = 1.0 if lattice else 0.0

    dencfg = (cfg.get("templates") or {}).get("dense")
    for e in by_comp.get("dense", []):
        copies[e.get("accession") or e["id"]] = 1.0 if dencfg else 0.0

    inscfg = (cfg.get("templates") or {}).get("insulin")
    if inscfg:      # a beta cell's insulin granules, one of them docked in the region
        em = json.loads((root / "config/shapes" / f"{cfg['context']['measured']}.json").read_text())
        budget_log["insulin_granule"] = BC.budget(by_comp, copies, cfg, reg, em, mc_volume, log)

    # types, shapes and levels of detail (with glycan shells)
    types, shapes = [], []
    LOD = {"residue": [], "atom": []}
    off = {"coarse": 0, "residue": 0, "atom": 0}
    crng = np.random.default_rng(11)
    grng = np.random.default_rng(5)
    t_entry = {}
    order = sorted(entries, key=lambda e: -copies.get(e.get("accession") or e["id"], 0))
    for rank, e in enumerate(order):
        eid = e.get("accession") or e["id"]
        sh = lib.get(eid)
        cp = copies.get(eid, 0.0)
        if e.get("wall_part"):
            cp = 1.0  # kept only as a part of the microtubule wall, emptied once that is built
        # A protein measured in every state of this cell keeps its type even where this patch holds
        # none of it. Its absence here is a measurement too, and both states then carry the same list.
        if not sh or (cp < 0.5 and not e["abundance"].get("copies_by_state")):
            continue
        lv = SH.load_levels(sdir, eid) or {}
        co = np.array(sh["spheres"], np.float32)
        res = lv.get("residue", co)
        atom = lv.get("atom", co)
        sites = (e.get("glycans") or {}).get("sites", [])
        comp = e["localization"]["compartment"]
        gly = np.zeros((0, 5), np.float32)
        if sites and "resi" in lv and comp in ("plasma_membrane", "gpi_anchored", "extracellular", "er_lumen",
                                               "er_membrane", "dense", "granule_membrane", "lysosome"):
            gly = glycan_spheres(res, lv["resi"], sites, grng, bias=[0, 0, 1.0] if sh["frame"] in ("membrane", "anchor") else None)
        if comp == "chromatin":  # nucleotides here are DNA: flag 4 (DNA tint) instead of 3 (RNA)
            co, res, atom = (np.where(np.isclose(a[:, 4:5], 3), np.concatenate([a[:, :4], np.full((len(a), 1), 4.0)], 1), a).astype(np.float32)
                             for a in (co, res, atom))
        co2 = np.vstack([co, gly]) if len(gly) else co
        res2 = np.vstack([res, gly]) if len(gly) else res
        atom2 = np.vstack([atom, gly]) if len(gly) else atom
        st = e["structure"]
        kind = ("complex" if e.get("kind") == "complex" else
                "glycoprotein" if len(gly) else
                "membrane_protein" if sh["frame"] == "membrane" else
                "lipoprotein" if comp == "gpi_anchored" else "protein")
        t = {"id": len(types), "name": e["name"], "gene": e.get("gene", ""), "uniprot": e.get("uniprot", ""),
             "kind": kind, "compartment": comp,
             "membrane": {"plasma_membrane": "pm", "gpi_anchored": "pm", "er_membrane": "er",
                          "mito_outer_membrane": "mito_outer", "mito_inner_membrane": "mito_inner",
                          "granule_membrane": "granule"}.get(comp),
             "category": "translation" if e.get("id") == "ribosome80S" else category(e),
             "color": (cfg.get("colors") or {}).get(e.get("gene") or e["id"]) or color_for(COMP_HUE.get(comp, "cytoplasm"), crng),
             "radius": float(np.max(np.linalg.norm(co2[:, :3], axis=1) + co2[:, 3])),
             "sphere_offset": off["coarse"], "sphere_count": int(len(co2)),
             "lod": {"residue": [off["residue"], int(len(res2))], "atom": [off["atom"], int(len(atom2))]},
             "copies": round(cp, 1), "placed": 0, "abundance_rank": rank + 1,
             "confidence": st.get("confidence", 0.0),
             "structure": {k: st[k] for k in ("source", "id", "chain", "version", "method", "resolution_A",
                                              "mean_plddt", "coverage", "oligomer", "oligomeric_state", "iptm",
                                              "assembly", "state_source") if k in st},
             "frame": sh["frame"], "orientation": sh.get("orientation"),
             "glycans": {"sites": len(sites), "source": "UniProt CARBOHYD, generic shells"} if len(gly) else None,
             "localization_method": e["localization"].get("source", ""),
             "provenance": {"copies": f"{e['abundance']['source']} share x {comp} density/area budget",
                            "localization": e["localization"].get("source", ""),
                            "structure": f"{st.get('source')} {st.get('id', '')}".strip()},
             "centroid": [float(v) for v in co[:, :3].mean(0)],
             "r_eff": r_eff({"spheres": co.tolist(), "radius": sh["radius"], "n_residues": sh.get("n_residues", 0),
                             "n_nucleotides": sh.get("n_nucleotides", 0)})}
        # A cell measured in more than one state (the colon cell: healthy and cancer) carries what
        # every state measured, so the viewer can name the change without loading the other scene.
        if e["abundance"].get("copies_by_state"):
            t["measured"] = measured_by_state(e)
        if e.get("id") == "ribosome80S":
            t["color"] = [0.88, 0.45, 0.62]
        if e.get("kind") == "complex":
            t["structure"].setdefault("oligomer", sh.get("n_chains") or 1)
            if e.get("components"):
                t["components"] = e["components"]
                if e.get("detected"):
                    t["detected"] = e["detected"]
            if e.get("note"):
                t["note"] = e["note"]
            if e["structure"].get("keep_chains"):
                t["structure"]["chain"] = "listed subunits only"
        if st.get("graft") and not sh.get("placeholder"):
            g = st["graft"]
            t["structure"].update(oligomer=sh.get("n_chains") or 1, partner=g["pdb"])
            t["components"] = [{"accession": e["uniprot"], "gene": e["gene"], "n": 1}, *g["components"]]
            t["note"] = g["note"]
        types.append(t)
        t_entry[t["id"]] = e
        shapes.append(co2); LOD["residue"].append(res2); LOD["atom"].append(atom2)
        off["coarse"] += len(co2); off["residue"] += len(res2); off["atom"] += len(atom2)
    # actin subunit type
    shA = lib["FACTIN_8A2R"]
    coA = np.array(shA["spheres"], np.float32)
    actin_t = {"id": len(types), "name": "Actin (F-actin subunit)", "gene": "ACTB", "uniprot": "P60709",
               "kind": "filament", "compartment": "cortex", "category": "cytoskeleton", "color": [0.93, 0.55, 0.38],
               "radius": shA["radius"], "sphere_offset": off["coarse"], "sphere_count": int(len(coA)),
               "lod": {"residue": [off["residue"], int(len(lvA["residue"]))], "atom": [off["atom"], int(len(lvA["atom"]))]},
               "copies": 0, "placed": 0, "confidence": 0.95, "frame": "centroid", "orientation": None,
               "structure": {"source": "PDB", "id": "8A2R", "chain": "A"},
               "localization_method": "cortex filaments (config)",
               "provenance": {"copies": f"{cfg['region'].get('actin_filaments', 140)} cortical filaments (config)",
                              "localization": "actin cortex under the plasma membrane",
                              "structure": f"PDB 8A2R chain A; helix {twist:.1f} deg per subunit from chains A->B"},
               "centroid": [0, 0, 0], "r_eff": 2.6}
    types.append(actin_t)
    shapes.append(coA); LOD["residue"].append(lvA["residue"]); LOD["atom"].append(lvA["atom"])

    # glycolipid head groups (gangliosides and other glycosphingolipids) in the outer leaflet
    gl_sph = np.array([[0, 0, 0.45, 0.45, 2], [0.35, 0.1, 1.15, 0.42, 2], [-0.25, 0.25, 1.8, 0.4, 2], [0.1, -0.3, 2.35, 0.36, 2]], np.float32)
    glyco_t = {"id": len(types), "name": "Glycolipid head group (glycosphingolipid)", "gene": "", "uniprot": "",
                "kind": "glycolipid", "compartment": "glycolipid", "category": "glycan", "color": [0.80, 0.92, 0.82],
                "radius": 2.9, "sphere_offset": int(sum(len(x) for x in shapes)), "sphere_count": 4,
                "lod": {"residue": [int(sum(len(x) for x in LOD["residue"])), 4], "atom": [int(sum(len(x) for x in LOD["atom"])), 4]},
                "copies": 0, "placed": 0, "confidence": 0.5, "frame": "anchor", "orientation": None,
                "structure": {"source": "procedural", "id": "generic glycosphingolipid head (4 sugar beads)"},
                "localization_method": "outer leaflet of the plasma membrane",
                "provenance": {"copies": f"{cfg['region'].get('glycolipid_fraction', 0.04):.0%} of outer-leaflet lipids (config)",
                               "localization": "plasma membrane outer leaflet", "structure": "procedural"},
                "centroid": [0, 0, 1.2], "r_eff": 0.8}
    types.append(glyco_t)
    shapes.append(gl_sph); LOD["residue"].append(gl_sph); LOD["atom"].append(gl_sph)
    # extracellular matrix: collagen I fibrils and hyaluronan (procedural, see functions above)
    ecm = None
    if cfg["region"].get("collagen_fibrils") or cfg["region"].get("hyaluronan_chains"):
        ecm = {}
        if cfg["region"].get("collagen_fibrils"):
            fs = collagen_fibril_segment()
            col_t = {"id": len(types), "name": "Collagen I fibril (one 67 nm D-period)", "gene": "COL1A1", "uniprot": "P02452",
                     "kind": "filament", "compartment": "extracellular", "category": "extracellular matrix",
                     "color": [0.93, 0.80, 0.62], "radius": float(np.max(np.linalg.norm(fs[:, :2], axis=1) + fs[:, 3]) + 34),
                     "sphere_offset": int(sum(len(x) for x in shapes)), "sphere_count": int(len(fs)),
                     "lod": {"residue": [int(sum(len(x) for x in LOD["residue"])), int(len(fs))],
                             "atom": [int(sum(len(x) for x in LOD["atom"])), int(len(fs))]},
                     "copies": 0, "placed": 0, "confidence": 0.6, "frame": "segment", "orientation": None,
                     "structure": {"source": "procedural", "id": "collagen I fibril, 50 nm diameter, D = 67 nm (gap 0.54 D)"},
                     "localization_method": "extracellular matrix (config)",
                     "provenance": {"copies": f"{cfg['region']['collagen_fibrils']} fibrils (config); COL1A1/COL1A2 are the most abundant dermal matrix proteins (PaxDb deep dermis)",
                                    "localization": "extracellular matrix", "structure": "procedural banded rod (D-period, gap/overlap zones)"},
                     "centroid": [0, 0, 0], "r_eff": 8.5}
            types.append(col_t)
            shapes.append(fs); LOD["residue"].append(fs); LOD["atom"].append(fs)
            ecm["collagen"] = {"type": col_t["id"], "n": cfg["region"]["collagen_fibrils"], "R": 25.0, "D": 67.0}
        if cfg["region"].get("hyaluronan_chains"):
            hs = hyaluronan_segment()
            ha_t = {"id": len(types), "name": "Hyaluronan (10 nm of chain)", "gene": "HAS2", "uniprot": "",
                    "kind": "filament", "compartment": "extracellular", "category": "glycan", "color": [0.75, 0.90, 0.85],
                    "radius": 5.6, "sphere_offset": int(sum(len(x) for x in shapes)), "sphere_count": int(len(hs)),
                    "lod": {"residue": [int(sum(len(x) for x in LOD["residue"])), int(len(hs))],
                            "atom": [int(sum(len(x) for x in LOD["atom"])), int(len(hs))]},
                    "copies": 0, "placed": 0, "confidence": 0.5, "frame": "segment", "orientation": None,
                    "structure": {"source": "procedural", "id": "hyaluronan bead chain, 1 nm per disaccharide"},
                    "localization_method": "extracellular matrix (config)",
                    "provenance": {"copies": f"{cfg['region']['hyaluronan_chains']} chains (config)",
                                   "localization": "extracellular matrix", "structure": "procedural worm-like chain"},
                    "centroid": [0, 0, 0], "r_eff": 1.0}
            types.append(ha_t)
            shapes.append(hs); LOD["residue"].append(hs); LOD["atom"].append(hs)
            ecm["hyaluronan"] = {"type": ha_t["id"], "n": cfg["region"]["hyaluronan_chains"]}

    # intermediate filaments: the cell's vimentin (or other IF protein) becomes filament length
    ifil = None
    gene_if = cfg["region"].get("intermediate_filament_gene")
    if gene_if:
        genes = [gene_if] if isinstance(gene_if, str) else gene_if       # keratins pair up: several genes, one filament
        pool = [t for t in types if t.get("gene") in genes and t["compartment"] in ("cytosol", "cortex")]
        gene_if = " and ".join(sorted({t["gene"] for t in pool}, key=genes.index)) if pool else ""
        # A keratin filament is half type I and half type II. A cell where only one kind was measured says so here.
        n_mono = sum(t["copies"] * (t["structure"].get("oligomer") or 1) for t in pool) * cfg["region"].get("intermediate_filament_partner", 1)
        src = pool[0] if pool else None
        if src and n_mono > 10:
            per_nm = 0.75  # monomers per nm of mature filament (32 per ~43 nm unit-length filament)
            total_nm = n_mono / per_nm
            fs = intermediate_filament_segment()
            if_t = {"id": len(types), "name": f"Intermediate filament ({gene_if}, 20 nm segment)", "gene": src["gene"],
                    "uniprot": src.get("uniprot", ""), "kind": "filament", "compartment": "cytosol", "category": "cytoskeleton",
                    "color": [0.62, 0.80, 0.55], "radius": 10.5, "sphere_offset": int(sum(len(x) for x in shapes)),
                    "sphere_count": int(len(fs)),
                    "lod": {"residue": [int(sum(len(x) for x in LOD["residue"])), int(len(fs))],
                            "atom": [int(sum(len(x) for x in LOD["atom"])), int(len(fs))]},
                    "copies": 0, "placed": 0, "confidence": 0.5, "frame": "segment", "orientation": None,
                    "structure": {"source": "procedural", "id": "4 protofibrils, ~10 nm filament"},
                    "localization_method": "cytoskeleton (length from the cell's own abundance, paths drawn)",
                    "provenance": {"copies": f"{n_mono:.0f} {gene_if} monomers / {per_nm} per nm = {total_nm / 1000:.1f} um of filament",
                                   "localization": "cytosol", "structure": "procedural"},
                    "centroid": [0, 0, 0], "r_eff": 5.0}
            types.append(if_t)
            shapes.append(fs); LOD["residue"].append(fs); LOD["atom"].append(fs)
            for t in pool:
                t["copies"] = 0.0  # its monomers are now in filaments
            made = MA.cytosol_yarn(total_nm, mc_volume(reg, "cytosol"), lambda q: reg.compartment_ok("cytosol", q, 5.5), reg.lo, reg.hi)
            ifil = {"type": if_t["id"], "total_nm": total_nm, "all": made, "rows": MA.in_box(made, reg.lo, reg.hi)}
            log(f"intermediate filaments: {total_nm / 1000:.1f} um of {gene_if}")

    # microtubule from alpha/beta tubulin models (13 protofilaments, B lattice)
    walls = [t for t in types if t_entry.get(t["id"], {}).get("wall_part")] or [t for t in types if t.get("gene") in ("TUBA1B", "TUBB")]
    tub = {k: next((t for t in walls if t["gene"].startswith(k)), None) for k in ("TUBA", "TUBB")}
    mt = None
    if all(tub.values()):
        mt = {"alpha": tub["TUBA"], "beta": tub["TUBB"], "shapes": shapes}
        for t in tub.values():
            if t_entry.get(t["id"], {}).get("wall_part"):
                t["copies"] = 0.0  # free tubulin is packed as the dimer
        log("microtubule: " + " / ".join(t["gene"] for t in tub.values()))

    # nuclear lamina: a mesh of 3.5 nm filaments under the envelope, laid out by the viewer
    lamin_t = None
    if lamina:
        e = next((e for e in by_comp.get("nucleus", []) if e.get("gene") in ("LMNA", "LMNB1", "LMNB2")), {})
        ls = lamin_segment()
        lamin_t = {"id": len(types), "name": "Lamin filament (20 nm segment)", "gene": e.get("gene", "LMNB1"), "uniprot": e.get("uniprot", "P20700"),
                   "kind": "filament", "compartment": "lamina", "category": "cytoskeleton", "color": [0.60, 0.66, 0.98], "radius": 10.2,
                   "sphere_offset": int(sum(len(x) for x in shapes)), "sphere_count": int(len(ls)),
                   "lod": {k: [int(sum(len(x) for x in LOD[k])), int(len(ls))] for k in ("residue", "atom")},
                   "copies": 0, "placed": 0, "confidence": 0.5, "frame": "segment", "orientation": None, "template": "lamina",
                   "structure": {"source": "procedural", "id": "3.5 nm filament with pairs of globular domains every 20 nm"},
                   "localization_method": "nuclear lamina (config macro.lamina)",
                   "note": "Thickness of the filament and of the layer are measured in mouse fibroblasts. The paths are drawn.",
                   "provenance": {"copies": "mesh density drawn", "localization": "inner nuclear membrane",
                                  "structure": "procedural, after Turgay et al. 2017, doi 10.1038/nature21382"},
                   "centroid": [0, 0, 0], "r_eff": 1.8}
        types.append(lamin_t)
        shapes.append(ls); LOD["residue"].append(ls); LOD["atom"].append(ls)

    # linker DNA between nucleosomes (procedural B-DNA, 5 nm, local +Z along the helix)
    linker_t = None
    if tcfg:
        dl = SH.dna_levels(5.0, 15)
        linker_t = {"id": len(types), "name": "Linker DNA (15 bp)", "gene": "", "uniprot": "",
                    "kind": "dna", "compartment": "chromatin", "category": "DNA", "color": [0.98, 0.80, 0.40],
                    "radius": 2.8, "sphere_offset": int(sum(len(x) for x in shapes)), "sphere_count": int(len(dl["residue"])),
                    "lod": {"residue": [int(sum(len(x) for x in LOD["residue"])), int(len(dl["residue"]))],
                            "atom": [int(sum(len(x) for x in LOD["atom"])), int(len(dl["atom"]))]},
                    "copies": 0, "placed": 0, "confidence": 0.7, "frame": "segment", "orientation": None,
                    "structure": {"source": "procedural", "id": "B-DNA, 0.34 nm per bp, 36 deg twist"},
                    "localization_method": "between nucleosomes (template tile)",
                    "provenance": {"copies": "one per nucleosome link in the nucleus template tile",
                                   "localization": "chromatin", "structure": "procedural B-DNA"},
                    "centroid": [0, 0, 0], "r_eff": 1.0}
        types.append(linker_t)
        shapes.append(dl["residue"]); LOD["residue"].append(dl["residue"]); LOD["atom"].append(dl["atom"])

    fibril = None
    if lattice:
        from . import sarcomere as SA
        scfg = cfg["templates"]["sarcomere"]
        log("sarcomere: cutting filament repeats from 8G4L and 6KN7 ...")
        seg = SA.segments(client, cfg)
        ids = SA.add_types(seg, lattice, types, shapes, LOD)
        heavy_ppm = sum(v for k, v in lattice[0]["member_ppm"].items() if k.startswith("MYH"))

        def part(t):
            return t["id"], max(1.0, t["r_eff"] * .92), t["centroid"]
        n_mer = lambda t: t_entry[t["id"]]["structure"].get("oligomer") or 1  # noqa: E731
        loose = [(*part(t), share(t_entry[t["id"]]) / n_mer(t), mass(t_entry[t["id"]]) * n_mer(t)) for t in types
                 if t["compartment"] == "cytosol" and t["id"] in t_entry and t["r_eff"] < scfg.get("soluble_max_radius", 4.2)]
        extra = {c: [(*part(t), share(t_entry[t["id"]]) / n_mer(t) / heavy_ppm) for t in types if t["compartment"] == c]
                 for c in ("z_disk", "m_band")}
        fibril = SA.build_tile(scfg, seg, ids, [x for x in loose if x[3] > 0], extra, np.random.default_rng(cfg["packing"]["seed"] + 23), log=log)
        measured = lattice[-1]["member_ppm"].get("ACTN2", 0) / heavy_ppm * fibril["heavy"] / 2
        log(f"  alpha-actinin: {fibril['actinin']} dimers drawn, {measured:.0f} expected from its abundance against myosin")
        budget_log["sarcomere"] = {k: fibril[k] for k in ("heavy", "actinin", "thick", "thin")} | {"actinin_expected": round(measured), "free_share": round(fibril["free"], 3)}

    log(f"{len(types)} types; packing region ...")
    proc_ids = {t["id"] for t in types if t.get("frame") == "segment" or t["compartment"] in ("nucleus", "chromatin", "golgi", "dense", "myofibril", "z_disk", "m_band", "granule_core", "lamina", *MA.PLACED)
                or (t["compartment"] == "granule" and not reg.granule)}
    inst, stats = RG.pack_region([t for t in types if t is not actin_t and t is not glyco_t and t["id"] not in proc_ids], reg, rng, log=log,
                                 ecm=ecm, ifil=ifil,
                                 glycolipid={"type": glyco_t["id"], "fraction": cfg["region"].get("glycolipid_fraction", 0.04)},
                                 microtubule=mt,
                                 actin={"type": actin_t["id"], "R": Rh, "t": th, "origin": origin,
                                        "r_eff": 2.6, "filaments": cfg["region"].get("actin_filaments", 140)})
    if fibril:
        rows = SA.place(fibril, cfg, reg)
        inst += [tuple(r) for r in rows]
        stats["myofibril"] = {"placed": len(rows), "requested": len(rows)}
        log(f"  myofibril in the region: {len(rows)} pieces")
    hexamer = next((t for t in types if t["compartment"] == "granule_core"), None) if inscfg else None
    if hexamer:
        rows = BC.crystal(cfg, reg, hexamer["id"])
        inst += rows
        stats["insulin crystal"] = {"placed": len(rows), "requested": len(rows)}
        log(f"  insulin crystal in the region: {len(rows)} hexamers")
    if hero_entry and hero_entry["id"] in lib:
        inst += dock_lectin(hero_entry, hero_cfg, lib, sdir, client, types, shapes, LOD, off, inst, rng, log)
    for i in inst:
        types[int(i[7])]["placed"] += 1
    if mt:                       # everything built from these two is wall: their free form is the dimer
        for t, warm in zip(tub.values(), ([1.0, 0.84, 0.42], [0.96, 0.70, 0.30])):
            if not t["copies"]:
                t["compartment"] = "cytoskeleton"
                t["wall"] = "alpha" if t is tub["TUBA"] else "beta"
                if t["gene"] not in (cfg.get("colors") or {}):
                    t["color"] = warm    # a track has to stand out of the blue cytosol around it
    if ifil:
        types[ifil["type"]]["compartment"] = "cytoskeleton"
    filaments_by_state(types, m["entries"])
    actin_t["copies"] = actin_t["placed"]
    glyco_t["copies"] = glyco_t["placed"]
    for t in types:
        if t["id"] in proc_ids:
            t["copies"] = t["placed"]

    out_dir.mkdir(parents=True, exist_ok=True)
    templates = {}
    # granule lumen tile, streamed inside the context's granules
    if gcfg:
        prot = [(t["id"], share(t_entry[t["id"]]) / (t_entry[t["id"]]["structure"].get("oligomer") or 1),
                 mass(t_entry[t["id"]]) * (t_entry[t["id"]]["structure"].get("oligomer") or 1))
                for t in types if t["compartment"] == "granule" and t["id"] in t_entry]
        if prot:
            # chondroitin sulfate on serglycin: the granule's sugar scaffold (procedural, glycan beads)
            core = next((t for t in types if t["compartment"] == "granule" and t.get("gene") == "SRGN"), None)
            if core is not None:
                cs = hyaluronan_segment()
                gag_t = {"id": len(types), "name": "Chondroitin sulfate chain on serglycin (10 nm)", "gene": "SRGN", "uniprot": core.get("uniprot", ""),
                         "kind": "filament", "compartment": "granule", "category": "glycan", "color": [0.78, 0.92, 0.70],
                         "radius": 5.6, "sphere_offset": int(sum(len(x) for x in shapes)), "sphere_count": int(len(cs)),
                         "lod": {"residue": [int(sum(len(x) for x in LOD["residue"])), int(len(cs))],
                                 "atom": [int(sum(len(x) for x in LOD["atom"])), int(len(cs))]},
                         "copies": 0, "placed": 0, "confidence": 0.5, "frame": "segment", "orientation": None,
                         "structure": {"source": "procedural", "id": "sulfated GAG bead chain, 1 nm per disaccharide"},
                         "localization_method": "granule matrix (serglycin proteoglycan)",
                         "provenance": {"copies": f"{gcfg.get('gag_chains_per_core', 8)} chains of 40-70 nm per serglycin core (Kolset & Pejler 2011, Serglycin: a structural and functional chameleon)",
                                        "localization": f"{gcfg.get('label', 'cytotoxic granule')} core", "structure": "procedural worm-like chain"},
                         "centroid": [0, 0, 0], "r_eff": 1.0, "template": "granule"}
                types.append(gag_t)
                shapes.append(cs); LOD["residue"].append(cs); LOD["atom"].append(cs)
                gcfg = dict(gcfg, _core_type=core["id"], _gag_type=gag_t["id"])
            tile = TP.granule_tile(np.random.default_rng(cfg["packing"]["seed"] + 11), types, prot, gcfg, log=log)
            GI = np.array(tile["instances"], float).reshape(-1, 8)
            GI.astype("<f4").tofile(out_dir / "template_granule.bin")
            cx = cfg["context"]
            gr = cx.get("granule_radius", [120.0, 220.0])
            vol = (cx.get("granules", 0) or 0) * 4 / 3 * math.pi * (sum(gr) / 2) ** 3
            for t in types:
                if t["compartment"] == "granule":
                    t["copies"] = round(int((GI[:, 7] == t["id"]).sum()) * vol / tile["T"] ** 3)
                    t["placed"] = 0
                    t["template"] = "granule"
            templates["granule"] = {"file": "template_granule.bin", "tile_nm": tile["T"], "count": int(len(GI)),
                                    "proteins": tile["proteins"],
                                    "provenance": f"holocyte/templates.py: granule cargo at {gcfg.get('protein_g_per_l', 250)} g/L by PaxDb share"}
    if hexamer:
        hexamer["copies"] = hexamer["placed"]
        tile = BC.halo_tile(np.random.default_rng(cfg["packing"]["seed"] + 13), types, t_entry, cfg, em, log=log)
        GI = np.array(tile["instances"], float).reshape(-1, 8)
        GI.astype("<f4").tofile(out_dir / "template_halo.bin")
        templates["halo"] = {"file": "template_halo.bin", "tile_nm": tile["T"], "count": int(len(GI)),
                             "provenance": "holocyte/beta_cell.py: copies per cell shared over the granules counted in the scan"}
        templates["insulin"] = {"library": True, "type": hexamer["id"], "cell_a_nm": inscfg["cell_a_nm"], "cell_c_nm": inscfg["cell_c_nm"],
                                "hexamer_radius_nm": inscfg["hexamer_radius_nm"], "provenance": inscfg["source"]}
    # Golgi: a library, not a tile. The viewer docks membrane enzymes on its cisternae (shape frame z = normal,
    # +z toward the lumen, the topological outside) and fills the lumens with the soluble ones, by abundance share.
    if golcfg:
        gol = [t for t in types if t["compartment"] == "golgi" and t["id"] in t_entry]
        tot = sum(share(t_entry[t["id"]]) for t in gol) or 1.0
        for t in gol:
            t["template"] = "golgi"; t["placed"] = 0; t["copies"] = 0
            t["golgi_share"] = round(share(t_entry[t["id"]]) / tot, 5)
            f = t_entry[t["id"]].get("features") or {}
            # membrane enzymes (TM spans), lumen cargo (signal peptide only), or cytosolic coat and traffic proteins
            t["golgi_role"] = "membrane" if f.get("transmembrane") else "lumen" if f.get("signal") else "cytosolic"
        templates["golgi"] = {"library": True, "types": [t["id"] for t in gol],
                              "membrane_per_nm2": golcfg.get("membrane_per_nm2", 0.004), "lumen_g_per_l": golcfg.get("lumen_g_per_l", 120.0),
                              "provenance": "Golgi-resident proteins (UniProt/HPA location) by PaxDb share; densities from config templates.golgi"}
    # Lysosomes, endosomes, peroxisomes: libraries as well, one per kind. Shares are the cell's own.
    if small:
        lib_b = {}
        for b, d in small.items():
            own = [t for t in types if t["compartment"] == b and t["id"] in t_entry]
            tot = sum(share(t_entry[t["id"]]) for t in own) or 1.0
            rows = []
            for t in own:
                f = t_entry[t["id"]].get("features") or {}
                role = ("membrane" if f.get("transmembrane") else "lumen") if b != "endosome" else ("membrane" if f.get("transmembrane") else "face")
                if b == "peroxisome" and t["gene"] in ("PEX14", "PEX16"):
                    role = "membrane"
                t.update(template=b, placed=0, copies=0, body_role=role)
                rows.append({"type": t["id"], "role": role, "share": round(share(t_entry[t["id"]]) / tot, 5), "mass": round(mass(t_entry[t["id"]]) * (t_entry[t["id"]]["structure"].get("oligomer") or 1))})
            lib_b[b] = {"name": d["name"], "color": d["color"], "types": rows, "membrane_per_nm2": 0.004, "lumen_g_per_l": d["lumen_g_per_l"]}
        templates["bodies"] = {"library": True, "kinds": lib_b,
                               "provenance": "Residents of each body (config/bodies.toml) at this cell's own shares. Densities are drawn."}
    for t in types:
        if t["compartment"] in ("coated_vesicle", "caveola", "joint", "dyad"):
            t.update(template=t["compartment"], placed=0, copies=0)
            if t["compartment"] == "joint":
                f = t_entry[t["id"]].get("features") or {}
                t["body_role"] = "membrane" if f.get("transmembrane") or t["kind"] == "complex" else "face"
                t["joints"] = MA.joint_genes(cfg).get(t.get("gene")) or ["gap_junction"]
    # Dense granules: a library too. The viewer packs the core with clumps of the stored small molecules and
    # docks these proteins on the membrane. `shared` names proteins the region already holds.
    if dencfg:
        cx = cfg["context"]
        n_gran, vol = cx.get("dense_granules", 6), cx.get("dense_volume_um3", .009) * 1e9
        spacing, fill = dencfg.get("clump_spacing_nm", 4.2), dencfg.get("core_share", .48)
        own = [t for t in types if t["compartment"] == "dense" and t["id"] in t_entry]
        also = [next((t for t in types if t["gene"] == g and t["compartment"] in ("plasma_membrane", "pm_inner")), None)
                for g in dencfg.get("shared", [])]
        also = [t for t in also if t]
        area = n_gran * 4 * math.pi * (vol * 3 / 4 / math.pi) ** (2 / 3)
        dens = dencfg.get("membrane_per_nm2", .004)
        tot = sum(share(t_entry[t["id"]]) for t in own + also) or 1.0
        membrane = [{"type": t["id"], "share": round(share(t_entry[t["id"]]) / tot, 5)} for t in own + also]
        for t, mm in zip(own, membrane):
            t.update(template="dense", membrane="dense", placed=0, copies=round(area * dens * mm["share"]))
        core = []
        for d in DS.types(client, dencfg["millimolar"]):
            lv = d["levels"]
            n = round(d["share"] * n_gran * vol * fill / spacing ** 3)
            t = {"id": len(types), "name": d["name"], "gene": "", "uniprot": "", "kind": "small_molecule", "compartment": "dense",
                 "category": "small molecule", "color": d["color"], "radius": 2.6,
                 "sphere_offset": int(sum(len(x) for x in shapes)), "sphere_count": int(len(lv["coarse"])),
                 "lod": {k: [int(sum(len(x) for x in LOD[k])), int(len(lv[k]))] for k in ("residue", "atom")},
                 "copies": n, "placed": 0, "confidence": 0.5, "frame": "centroid", "orientation": None,
                 "structure": {"source": "procedural", "id": f"{d['made']}. {d['source']}"},
                 "localization_method": "dense granule core",
                 "note": f"One clump holds {d['made']}. The clump and its place are drawn. Its share follows the measured {d['mM']} mM.",
                 "provenance": {"copies": f"share of the core by volume, from {d['mM']} mM ({dencfg['source']})",
                                "localization": "dense granule core", "structure": "procedural packing of real molecules"},
                 "centroid": [0, 0, 0], "r_eff": 2.1, "template": "dense"}
            types.append(t)
            shapes.append(lv["coarse"]); LOD["residue"].append(lv["residue"]); LOD["atom"].append(lv["atom"])
            core.append({"type": t["id"], "share": d["share"]})
        templates["dense"] = {"library": True, "core": core, "spacing_nm": spacing, "rim": dencfg.get("rim", .05),
                              "membrane": membrane, "membrane_per_nm2": dens, "provenance": dencfg["source"]}
        log(f"dense granule: {len(core)} stores, {len(membrane)} membrane proteins")
    # nucleus template tile, streamed by the viewer anywhere inside the nucleus
    if tcfg:
        cx = cfg["context"]
        nr = cx.get("nucleus_radii", [2500, 2300, 2500])
        ncfg = dict(tcfg, nucleus_volume_nm3=4 / 3 * math.pi * nr[0] * nr[1] * nr[2])
        nuc_t = next((t for t in types if t["compartment"] == "chromatin" and t["kind"] == "complex"), None)
        if nuc_t is not None:
            prot = [(t["id"], share(t_entry[t["id"]]) / (t_entry[t["id"]]["structure"].get("oligomer") or 1), mass(t_entry[t["id"]]) * (t_entry[t["id"]]["structure"].get("oligomer") or 1))
                    for t in types if t["compartment"] == "nucleus" and t["id"] in t_entry and not (lamina and t.get("gene") in ("LMNA", "LMNB1", "LMNB2"))]
            tile = TP.nucleus_tile(np.random.default_rng(cfg["packing"]["seed"] + 7), types, nuc_t["id"], linker_t["id"], prot, ncfg, log=log)
            TI = np.array(tile["instances"], float).reshape(-1, 8)
            TI.astype("<f4").tofile(out_dir / "template_nucleus.bin")
            scale = ncfg["nucleus_volume_nm3"] / tile["T"] ** 3
            for t in types:
                if t["compartment"] in ("nucleus", "chromatin"):
                    n_tile = int((TI[:, 7] == t["id"]).sum())
                    t["copies"] = round(n_tile * scale)
                    t["placed"] = 0
                    t["template"] = "nucleus"
            templates["nucleus"] = {"file": "template_nucleus.bin", "tile_nm": tile["T"], "count": int(len(TI)),
                                    "nucleosomes": tile["nucleosomes"], "proteins": tile["proteins"],
                                    "provenance": "holocyte/templates.py: nucleosome chains (genome density x "
                                                  f"{tcfg.get('chromatin_fraction', 0.55)}) + nuclear proteins at "
                                                  f"{tcfg.get('protein_g_per_l', 90)} g/L by PaxDb share"}

    if fibril:      # the same sarcomere, for every myofibril the viewer streams. Viewer frame: y up
        T, (L, Ly, Lz) = fibril["instances"].copy(), fibril["size"]
        T[:, 3:7] = np.array([qmul(YUP_Q, q) for q in T[:, 3:7]])
        T[:, 1], T[:, 2] = fibril["instances"][:, 2], Ly - fibril["instances"][:, 1]
        T = T[np.argsort(T[:, 0])]
        T.astype("<f4").tofile(out_dir / "template_sarcomere.bin")
        f = cfg["region"]["myofibril"]
        templates["sarcomere"] = {"file": "template_sarcomere.bin", "size_nm": [L, float(Lz), float(Ly)], "tile_nm": L, "count": len(T),
                                  "origin": [float(f["z_disk_x"]), float(f["center"][2]), -float(f["center"][1]) - float(Ly)],
                                  "provenance": "holocyte/sarcomere.py: filament lattice of Burbaum et al. 2021, structures 8G4L and 6KN7, "
                                                f"soluble protein at {scfg['soluble_g_per_l']:.0f} g/L of free space (assumed)"}

    np.concatenate(shapes).astype("<f4").tofile(out_dir / "shapes.bin")
    I = np.array(inst, float)
    I[:, :3] = I[:, :3] @ YUP.T
    I[:, 3:7] = np.array([qmul(YUP_Q, q) for q in I[:, 3:7]])
    I.astype("<f4").tofile(out_dir / "instances.bin")
    lods = []
    for name in ("residue", "atom"):
        arr = np.concatenate(LOD[name]).astype("<f4")
        arr.tofile(out_dir / f"shapes_{name}.bin")
        lods.append({"name": name, "file": f"shapes_{name}.bin", "stride": 5, "spheres": int(len(arr))})
        log(f"LOD {name}: {len(arr):,} spheres")
    lo, hi = reg.lo, reg.hi
    labels = [
        {"text": "Extracellular matrix" if ecm else "Glycocalyx", "position": [0, 0, (reg.pm_z + reg.top) / 2], "kind": "compartment", "priority": 0.9},
        {"text": "Plasma membrane", "position": [lo[0] + 40, 0, reg.pm_z], "kind": "compartment", "priority": 0.95},
        {"text": "Actin cortex", "position": [0, lo[1] + 60, reg.pm_z - reg.cortex_depth / 2], "kind": "compartment", "priority": 0.85},
        {"text": "Cytosol", "position": [-150, 150, -60], "kind": "compartment", "priority": 0.7},
    ]
    if reg.has_mito:
        labels.append({"text": "Mitochondrion", "position": reg.mito_c.tolist(), "kind": "compartment", "priority": 0.9})
    if reg.er:
        labels.append({"text": cfg.get("names", {}).get("er", "Endoplasmic reticulum"), "position": reg.er[0][0].tolist(), "kind": "compartment", "priority": 0.8})
    if reg.granule:
        labels.append({"text": "Insulin granule", "position": reg.granule["core"].tolist(), "kind": "compartment", "priority": 0.92})
    rename = cfg.get("names", {})
    comps = [{"id": c, "name": rename.get(c, n), "color": col} for c, n, col in COMPARTMENTS]
    for lb in labels:
        lb["position"] = yup(lb["position"])
    mems = reg.membranes()
    for mm in mems:
        mm["center"] = yup(mm["center"])
        mm["axis"] = yup(mm["axis"])
    corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]) @ YUP.T
    lo, hi = corners.min(0), corners.max(0)
    ctx = context_spec(cfg, reg, lo, hi)
    if ctx and ctx.get("macro") is not None:
        if ifil:
            ctx["macro"]["yarn"] = {"type": ifil["type"], "period": MA.PERIOD, "pieces": MA.yarn_viewer(ifil["all"], MA.PERIOD)}
        if lamin_t:
            ctx["macro"]["lamina"] = {**lamina, "type": lamin_t["id"]}
        coat = next((t for t in types if t["compartment"] == "coated_vesicle"), None)
        if coat:
            spots = MA.cage(client, SH.load_levels(sdir, t_entry[coat["id"]]["id"])["residue"][:, :3])
            ctx["macro"]["cage"] = {"type": coat["id"], "spots": [[round(float(v), 4) for v in (*t, *_mat_to_quat(R))] for R, t in spots]}
    scene = {
        "format": "holocyte-scene", "version": 2, "scene_version": "2.6",
        "organism": {"name": m["organism"]["name"], "taxid": 9606}, "units": "nm",
        # Which state of the cell this is, for a cell measured in more than one (the colon cell).
        **({"state": cfg["abundance"]["state"]} if len(cfg["abundance"].get("copies_table") or {}) > 1 else {}),
        "region": {"box": [lo.tolist(), hi.tolist()]},
        "bounds": [lo.tolist(), hi.tolist()],
        "membranes": mems, "compartments": comps, "labels": labels, "up_axis": "y",
        "context": ctx, "templates": templates,
        "files": {"shapes": "shapes.bin", "instances": "instances.bin"}, "lods": lods,
        "counts": {"types": len(types), "instances": len(inst), "shape_spheres": int(sum(len(x) for x in shapes))},
        "packing": stats, "budgets": budget_log, "built": m["built"],
        "sources": {k: v if isinstance(v, str) else {kk: vv for kk, vv in v.items() if isinstance(vv, (str, int, float))}
                    for k, v in m["sources"].items() if v is not None},
        "types": types,
    }
    (out_dir / "scene.json").write_text(json.dumps(scene, separators=(",", ":")))
    return scene
