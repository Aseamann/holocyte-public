"""Molecular template tiles for compartments outside the region box.

The viewer streams these tiles wherever the camera (or a focus box) goes, so any part of the cell can be
seen at molecular detail. Tiles are cubes of side T (nm, viewer frame, y up) holding instances in the same
format as instances.bin: x, y, z, qx, qy, qz, qw, type.

Nucleus: interphase chromatin as irregular chains of nucleosomes (PDB 1KX5, 147 bp on a histone octamer)
joined by linker DNA, folded into clutches with interchromatin space between them (super-resolution and
ChromEMT studies show a disordered 5 to 24 nm fiber, not a regular 30 nm solenoid), plus the cell's most
abundant nucleoplasmic proteins at their PaxDb share of the nuclear protein mass.
"""
from __future__ import annotations

import math

import numpy as np

from .pack import quat_mul, quat_random, quat_z_to

AVOGADRO = 6.02214076e23


class PeriodicGrid:
    """Spatial hash of spheres in a periodic cube."""

    def __init__(self, T: float, cell: float):
        self.T, self.cell, self.n = T, cell, max(1, int(T // cell))
        self.cell = T / self.n
        self.bins: dict[tuple, list] = {}

    def _key(self, p):
        return tuple(int(math.floor((v % self.T) / self.cell)) % self.n for v in p)

    def add(self, p, r):
        self.bins.setdefault(self._key(p), []).append((np.asarray(p, float), r))

    def clear_of(self, p, r, reach: int = 1, skip=None) -> bool:
        k = self._key(p)
        T = self.T
        for dx in range(-reach, reach + 1):
            for dy in range(-reach, reach + 1):
                for dz in range(-reach, reach + 1):
                    for q, rq in self.bins.get(((k[0] + dx) % self.n, (k[1] + dy) % self.n, (k[2] + dz) % self.n), ()):
                        if skip is not None and any(q is s for s in skip):
                            continue
                        d = np.asarray(p) - q
                        d -= T * np.round(d / T)
                        if d @ d < (r + rq) ** 2:
                            return False
        return True


def _rotate(q, v):
    x, y, z, w = q
    u = np.array([x, y, z])
    v = np.asarray(v, float)
    return v + 2 * np.cross(u, np.cross(u, v) + w * v)


def chromatin_tile(rng, T: float, n_target: int, nuc_type: int, linker_type: int, nuc_r: float = 5.4,
                   step: float = 15.5, linker_len: float = 5.0):
    """Nucleosome chains in a periodic cube. Each chain is a persistent random walk that turns back on
    itself into clutches; returns instances and the collision spheres for later protein filling."""
    rnd = __import__("random").Random(int(rng.integers(1 << 30)))
    grid = PeriodicGrid(T, 2 * nuc_r + 1)
    inst, spheres = [], []
    placed = 0
    chains = 0
    while placed < n_target and chains < 400:
        chains += 1
        p = rng.uniform(0, T, 3)
        if not grid.clear_of(p, nuc_r):
            continue
        d = rng.normal(size=3)
        d /= np.linalg.norm(d)
        clutch_c = p.copy()
        length = int(rng.integers(30, 120))
        prev = None
        for k in range(length):
            if prev is not None:
                ok = False
                for _ in range(24):
                    # zigzag: sharp alternating turns, pulled back toward the clutch center
                    nd = d + rng.normal(size=3) * 0.9
                    pull = clutch_c - prev
                    pull -= T * np.round(pull / T)
                    if np.linalg.norm(pull) > 28:
                        nd += pull / np.linalg.norm(pull) * 0.8
                    nd /= np.linalg.norm(nd)
                    cand = prev + nd * step
                    if grid.clear_of(cand, nuc_r):
                        ok = True
                        break
                if not ok:
                    break
                if rng.random() < 0.04:  # leave this clutch for a new one nearby
                    clutch_c = cand + rng.normal(size=3) * 30
                d = nd
                mid = (prev + cand) / 2
                qz = quat_z_to(tuple(nd))
                inst.append([*(mid % T), *qz, linker_type])
                p = cand
            q = quat_random(rnd)
            inst.append([*(p % T), *q, nuc_type])
            grid.add(p % T, nuc_r)
            spheres.append((p % T, nuc_r))
            placed += 1
            prev = p
            if placed >= n_target:
                break
    return inst, grid, placed


def fill_proteins(rng, T: float, grid: PeriodicGrid, types: list, counts: dict, tries: int = 60):
    """Random sequential insertion of proteins (largest first) into the free space of the tile."""
    rnd = __import__("random").Random(int(rng.integers(1 << 30)))
    order = sorted(counts.items(), key=lambda kv: -types[kv[0]]["r_eff"])
    inst, missed = [], 0
    for t, n in order:
        r = max(1.2, types[t]["r_eff"] * 0.92)
        c0 = np.array(types[t].get("centroid", [0, 0, 0]), float)
        for _ in range(int(n)):
            for _ in range(tries):
                p = rng.uniform(0, T, 3)
                if grid.clear_of(p, r, reach=2 if r > grid.cell / 2 else 1):
                    q = quat_random(rnd)
                    o = p - _rotate(q, c0)
                    inst.append([*(o % T), *q, t])
                    grid.add(p, r)
                    break
            else:
                missed += 1
    return inst, missed


def nucleus_tile(rng, types: list, nuc_type: int, linker_type: int, protein_types: list, cfg: dict, log=print) -> dict:
    T = float(cfg.get("tile_nm", 160.0))
    V = T ** 3
    # nucleosome density from the genome: diploid human ~6.4e9 bp, ~1 nucleosome per 190 bp, spread over the
    # nuclear volume; the config fraction leaves room for the interchromatin space seen in EM
    nuc_vol = float(cfg["nucleus_volume_nm3"])
    per_nm3 = 6.4e9 / 190.0 / nuc_vol
    n_nuc = int(per_nm3 * V * cfg.get("chromatin_fraction", 0.55))
    inst, grid, placed = chromatin_tile(rng, T, n_nuc, nuc_type, linker_type)
    log(f"  nucleus tile {T:.0f} nm: {placed} nucleosomes (target {n_nuc}, genome density x{cfg.get('chromatin_fraction', 0.55)})")
    # proteins: nuclear protein mass density (g/L) over the tile, split by PaxDb share
    tot = sum(s for _, s, _ in protein_types)
    counts = {}
    if tot > 0:
        mbar = sum(s / tot * m for _, s, m in protein_types)
        n = cfg.get("protein_g_per_l", 90.0) * V * 1e-24 / (mbar / AVOGADRO)
        for t, s, _ in protein_types:
            counts[t] = rng.poisson(n * s / tot)
    pinst, missed = fill_proteins(rng, T, grid, types, counts)
    log(f"  nucleus tile: {len(pinst)} proteins of {len(counts)} types ({missed} did not fit)")
    return {"T": T, "instances": inst + pinst, "nucleosomes": placed, "proteins": len(pinst),
            "nucleosome_target": n_nuc, "per_tile_counts": {int(k): int(v) for k, v in counts.items()}}


def granule_tile(rng, types: list, protein_types: list, cfg: dict, log=print) -> dict:
    """Dense lumen of a secretory granule: the configured cargo proteins at their abundance share."""
    T = float(cfg.get("tile_nm", 100.0))
    V = T ** 3
    grid = PeriodicGrid(T, 8.0)
    tot = sum(s for _, s, _ in protein_types)
    counts = {}
    if tot > 0:
        mbar = sum(s / tot * m for _, s, m in protein_types)
        n = cfg.get("protein_g_per_l", 250.0) * V * 1e-24 / (mbar / AVOGADRO)
        for t, s, _ in protein_types:
            counts[t] = rng.poisson(n * s / tot)
    inst, chains = [], 0
    core = cfg.get("_core_type")   # serglycin core protein: placed first, then its chondroitin sulfate chains
    gag = cfg.get("_gag_type")
    if core is not None and gag is not None and counts.get(core):
        cinst, _ = fill_proteins(rng, T, grid, types, {core: counts.pop(core)}, tries=120)
        inst += cinst
        rnd = __import__("random").Random(int(rng.integers(1 << 30)))
        per = int(cfg.get("gag_chains_per_core", 8))
        seg = 10.0
        for ci in cinst:
            c0 = np.array(ci[:3], float)
            for _ in range(per):
                d = rng.normal(size=3)
                d /= np.linalg.norm(d)
                p = c0 + d * (types[core]["r_eff"] + 1.0)
                for _k in range(int(rng.integers(4, 8))):   # 40-70 nm: ~40-70 disaccharides
                    nd = d + rng.normal(size=3) * 0.45
                    nd /= np.linalg.norm(nd)
                    mid = p + nd * seg / 2
                    if not grid.clear_of(mid % T, 1.6):
                        break
                    inst.append([*(mid % T), *quat_z_to(tuple(nd)), gag])
                    grid.add(mid % T, 1.4)
                    p, d = p + nd * seg, nd
                    chains += 1
    pinst, missed = fill_proteins(rng, T, grid, types, counts, tries=120)
    inst += pinst
    log(f"  granule tile {T:.0f} nm: {len(inst)} molecules of {len(counts) + 1} types, {chains} chondroitin sulfate segments ({missed} did not fit)")
    return {"T": T, "instances": inst, "proteins": len(inst)}
