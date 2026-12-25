"""Insulin granules of a pancreatic beta cell: a crystal of insulin hexamers, a clear halo, a membrane.

The core is not packed at random. Each hexamer stands on the lattice of a crystal of human insulin
(PDB 1MSO, space group R3), where neighbors touch as they do in the crystal. Asai et al. 2022 (doi
10.1098/rsob.220322) found such a lattice in the cores of granules taken from beta cells, with cells of
about 8.4 by 3.5 nm in one core and a larger one in the other nineteen. Which way a crystal points, and its
round outline, are drawn.

How many of the other granule proteins one granule holds comes from their copies per cell, shared out
over the granules counted in the same scan as the outline (config/shapes/beta_cell.json).
"""
from __future__ import annotations

import math

import numpy as np

from . import templates as TP
from .region import quat_from_matrix, rot_about, rot_z_to


def lattice(a: float, c: float, radius: float) -> np.ndarray:
    """Hexamer centers (nm) of an R3 crystal in the hexagonal setting, within `radius` of the origin."""
    A = np.array([[a, 0, 0], [-a / 2, a * math.sqrt(3) / 2, 0], [0, 0, c]])
    n, m = math.ceil(radius / a * 1.2) + 1, math.ceil(radius / c) + 1
    g = np.array([[i, j, k] for i in range(-n, n + 1) for j in range(-n, n + 1) for k in range(-m, m + 1)], float)
    out = np.concatenate([(g + f) @ A for f in ([0, 0, 0], [2 / 3, 1 / 3, 1 / 3], [1 / 3, 2 / 3, 2 / 3])])
    return out[np.linalg.norm(out, axis=1) <= radius]


def hexamers_per_core(cfg: dict, radius: float) -> float:
    c = cfg["templates"]["insulin"]
    return 4 / 3 * math.pi * radius ** 3 / (c["cell_a_nm"] ** 2 * math.sqrt(3) / 2 * c["cell_c_nm"] / 3)


def orientation(cfg: dict) -> np.ndarray:
    """The region granule's crystal: its threefold axis points out of the front face, a little off."""
    g = cfg["region"]["granule"]
    return rot_z_to(np.array(g.get("crystal_axis", [0.05, -1.0, 0.04]), float)) @ rot_about(np.array([0, 0, 1.0]), g.get("crystal_turn", 0.2))


def crystal(cfg: dict, reg, type_id: int) -> list[tuple]:
    """The part of the docked granule's crystal inside the region. The viewer continues the same lattice
    outside the box, up to 10 nm within its walls, so this stops there."""
    c, g = cfg["templates"]["insulin"], reg.granule
    R = orientation(cfg)
    q = quat_from_matrix(R)
    P = lattice(c["cell_a_nm"], c["cell_c_nm"], g["core_r"] - c["hexamer_radius_nm"]) @ R.T + g["core"]
    P = P[np.all((P > reg.lo + 10) & (P < reg.hi - 10), axis=1)]
    return [(*p, *q, type_id) for p in P]


def mean_granule(shape: dict) -> dict:
    """Averages over the granules drawn from the scan: count, halo volume and membrane area of one."""
    G = np.array(shape["insulin"], float)
    R, r = G[:, 3], G[:, 4]
    return {"n": len(G), "halo_nm3": float((4 / 3 * math.pi * (R ** 3 - r ** 3)).mean()), "area_nm2": float((4 * math.pi * R ** 2).mean()),
            "core_nm3": float((4 / 3 * math.pi * r ** 3).mean())}


def halo_density(e: dict, cfg: dict, shape: dict) -> float:
    """Molecules of one halo protein per nm3 of halo."""
    m = mean_granule(shape)
    if e.get("id") == "c_peptide":       # one is cut from every insulin, and stays outside the crystal
        core = m["core_nm3"] / (4 / 3 * math.pi)
        return hexamers_per_core(cfg, core ** (1 / 3)) * 6 * cfg["templates"]["insulin"]["c_peptide_shown"] / m["halo_nm3"]
    return (e["abundance"].get("measured_copies_per_cell") or 0.0) / m["n"] / m["halo_nm3"] / (e["structure"].get("oligomer") or 1)


def budget(by_comp: dict, copies: dict, cfg: dict, reg, shape: dict, volume, log=print) -> dict:
    """Copies of the granule's proteins that belong inside the region box."""
    m, g = mean_granule(shape), reg.granule
    key = lambda e: e.get("accession") or e["id"]  # noqa: E731
    halo = volume(reg, "granule")
    rng = np.random.default_rng(4)
    u = rng.normal(size=(40000, 3))
    u /= np.linalg.norm(u, axis=1, keepdims=True)
    area = 4 * math.pi * g["r"] ** 2 * float(reg.in_box(g["c"] + u * g["r"]).mean())
    per = {c["id"]: c["per_granule"] for c in cfg.get("complexes", []) if c.get("per_granule")}
    for e in by_comp.get("granule", []):
        copies[key(e)] = halo_density(e, cfg, shape) * halo
    for e in by_comp.get("granule_membrane", []):
        n = per.get(e.get("id")) or (e["abundance"].get("measured_copies_per_cell") or 0.0) / m["n"]
        copies[key(e)] = n * area / m["area_nm2"] / (e["structure"].get("oligomer") or 1)
    for e in by_comp.get("granule_core", []):
        copies[key(e)] = 1.0
    out = {"granules": m["n"], "halo_nm3": round(halo), "membrane_nm2": round(area),
           "hexamers_in_mean_core": round(hexamers_per_core(cfg, (m["core_nm3"] * 3 / 4 / math.pi) ** (1 / 3)))}
    log(f"  insulin granule: {out}")
    return out


def halo_tile(rng, types: list, entry_of: dict, cfg: dict, shape: dict, log=print) -> dict:
    """The halo's soluble proteins in a repeating cube, for the granules outside the region."""
    T = float(cfg["templates"]["insulin"].get("tile_nm", 130.0))
    grid = TP.PeriodicGrid(T, 8.0)
    counts = {t["id"]: int(rng.poisson(halo_density(entry_of[t["id"]], cfg, shape) * T ** 3)) for t in types if t["compartment"] == "granule"}
    inst, missed = TP.fill_proteins(rng, T, grid, types, counts, tries=60)
    log(f"  halo tile {T:.0f} nm: {len(inst)} molecules ({missed} did not fit)")
    return {"T": T, "instances": inst}
