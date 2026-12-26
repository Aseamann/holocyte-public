"""Large structures of the airway cell: microtubules, keratin, small bodies, belts, coated vesicles and the lamina.

The airway scene has no packed region of its own to read them from. The models and the layout rules are those of the
gut cell, the other standing epithelial cell here. [macro] in config/lung.toml says what is taken over and what is drawn.
"""
import json
import tomllib
from pathlib import Path

import numpy as np

from . import macro as MA

ROOT = Path(__file__).resolve().parents[1]
DONOR = ROOT / "data/build/human_colon_normal/scene"
KEEP = ("name", "kind", "gene", "uniprot", "components", "note", "structure", "color", "frame", "orientation", "r_eff",
        "body_role", "joints", "wall")
PIECES = ("lysosome", "endosome", "peroxisome", "joint", "coated_vesicle", "cytoskeleton", "lamina")
MESH = ("LMNA", "LMNB1", "LMNB2")      # stand in the mesh under the envelope, so none float in the nucleus
DIMERS_PER_UM = 13 / 8.1 * 1000        # 13 protofilaments, one dimer every 8.1 nm


def config() -> dict:
    return tomllib.loads((ROOT / "config/lung.toml").read_text())


def append(types: list, shapes: list, detail: list, templates: dict) -> dict:
    """Add the models to the airway scene and return its context.macro."""
    cfg = config()
    donor = json.loads((DONOR / "scene.json").read_text())
    coarse = np.fromfile(DONOR / "shapes.bin", "<f4").reshape(-1, 5)
    fine = np.fromfile(DONOR / "shapes_residue.bin", "<f4").reshape(-1, 5)
    ids = {}
    for t in donor["types"]:
        if t["compartment"] not in PIECES:
            continue
        ids[t["id"]] = len(types)
        a, n = t["sphere_offset"], t["sphere_count"]
        b, m = t["lod"]["residue"]
        types.append(dict(id=len(types), placed=0, compartment=t["compartment"], sphere_offset=len(shapes), sphere_count=n,
                          lod=dict(residue=[len(detail), m]), template=t["compartment"],
                          provenance=dict(Geometry="Same model as in the gut cell", placement="Placed by the viewer, see docs/MACROSTRUCTURE_PLAN.md"),
                          **{k: t[k] for k in KEEP if t.get(k)}))
        shapes.extend(map(tuple, coarse[a:a + n].tolist()))
        detail.extend(map(tuple, fine[b:b + m].tolist()))
    lib = json.loads(json.dumps(donor["templates"]["bodies"]))
    for d in lib["kinds"].values():
        for row in d["types"]:
            row["type"] = ids[row["type"]]
    templates["bodies"] = lib

    spec = MA.macro_spec(cfg, None)
    given = donor["context"]["macro"]
    spec["yarn"] = {**given["yarn"], "type": ids[given["yarn"]["type"]]}
    spec["cage"] = {**given["cage"], "type": ids[given["cage"]["type"]]}
    spec["lamina"] = {**spec["lamina"], "type": ids[given["lamina"]["type"]]}
    spec["wall"] = wall(donor, ids)
    return spec


def wall(donor: dict, ids: dict) -> list:
    """One 8.1 nm repeat of a microtubule, read off the one packed in the donor scene: 13 rows of alpha and beta
    tubulin as (along, across, across, quaternion, type). The viewer reads the same from a scene that holds one."""
    rows = np.fromfile(DONOR / "instances.bin", "<f4").reshape(-1, 8)
    kind = {t["id"]: t["wall"] for t in donor["types"] if t.get("wall")}
    y0, z0 = donor["context"]["macro"]["region_mt"]
    x0 = min(donor["region"]["box"][0][0], donor["region"]["box"][1][0]) + 2
    best = {}
    for r in rows[np.isin(rows[:, 7].astype(int), list(kind))]:
        y, z = r[1] - y0, r[2] - z0
        if abs(np.hypot(y, z) - 11.2) > 1.5:
            continue
        key = (int(np.floor(np.arctan2(z, y) / (2 * np.pi) * 13 + .5)) % 13, kind[int(r[7])])
        x = float(r[0]) - x0
        if key not in best or x < best[key][0]:
            best[key] = [x, float(y), float(z), *map(float, r[3:7]), ids[int(r[7])]]
    if len(best) != 26:
        raise ValueError(f"found {len(best)} of 26 tubulins in the wall")
    return [[[round(v, 4) for v in best[k, w][:7]] + [best[k, w][7]] for w in ("alpha", "beta")] for k in range(13)]


def shares(scene: dict) -> None:
    """What each small body holds, from this tissue's own measurements. Called once they are known."""
    types = scene["types"]
    for d in scene["templates"]["bodies"]["kinds"].values():
        ppm = [(types[r["type"]].get("abundance") or {}).get("ppm") or 0 for r in d["types"]]
        total = sum(ppm)
        if not total:
            raise ValueError("no measured share for " + d["name"])
        for r, v in zip(d["types"], ppm):
            r["share"] = round(v / total, 5)
    scene["templates"]["bodies"]["provenance"] = "Residents of each body (config/bodies.toml) at their share of lung tissue. Densities are drawn."


def loose(t: dict) -> bool:
    """False for proteins of this scene that a drawn structure holds, or that come from other cells of the tissue."""
    return t.get("gene") not in (*MESH, *config()["macro"]["other_cells"])


def debit(ts: list, volume_nm3: float) -> int:
    """Take the tubulin of the microtubules out of the loose pool of one tile. Returns the dimers taken."""
    um = MA.macro_spec(config(), None)["microtubules"]["um_per_um3"]
    own = [t for t in ts if (t.get("gene") or "").startswith("TUBA")]
    want = min(round(um * DIMERS_PER_UM * volume_nm3 / 1e9), sum(t["copies"] for t in own))
    for _ in range(want):
        max(own, key=lambda t: t["copies"])["copies"] -= 1
    return want
