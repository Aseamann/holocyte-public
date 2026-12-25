#!/usr/bin/env python3
"""Measure real scans again for the evidence pages, and write config/evidence/measured.json.

    python3 scripts/evidence_measure.py [ecoli neuron plant]

Each result says how many things were measured and how. The scans are the ones named in
config/evidence/<cell>.toml, so a page and its numbers come from the same picture.
"""
import json
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy import ndimage as nd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evidence_scans import emdb, tomogram  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "config/evidence/measured.json"


def scan(cell, out):
    return next(s for s in tomllib.loads((ROOT / f"config/evidence/{cell}.toml").read_text())["scan"] if s["out"] == out)


def across(im, v, x, y, angle, length, depth, step=.5):
    """Brightness along a line across a membrane, averaged over `length` nm of it."""
    t, d = np.arange(-length / 2, length / 2, v / 2), np.arange(-depth / 2, depth / 2, step)
    a = np.radians(angle)
    u, n = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
    p = np.array([x, y]) + (t[None, :, None] * u + d[:, None, None] * n) / v
    return d, nd.map_coordinates(im, [p[..., 1], p[..., 0]], order=1, mode="nearest").mean(1), n


def dips(p, n):
    """The n darkest valleys, in order of position."""
    i = [i for i in range(1, len(p) - 1) if p[i] < p[i - 1] and p[i] < p[i + 1]]
    return sorted(sorted(i, key=lambda i: p[i])[:n])


def ecoli():
    """Distance between the two membranes, and the width of the cell between its outer membranes."""
    im, v = tomogram(scan("ecoli", "scan.jpg"))
    h, w = im.shape
    gaps, walls = [], []
    for side, spots in enumerate(([(.55, .27), (.6, .315), (.65, .36), (.7, .405), (.75, .45), (.8, .5)],
                                  [(.25, .57), (.3, .63), (.35, .7), (.4, .76), (.45, .82)])):
        wall = []
        for x, y in spots:
            angle = max(np.arange(30, 60, 1.), key=lambda a: across(im, v, x * w, y * h, a, 120, 120)[1].std())
            d, p, n = across(im, v, x * w, y * h, angle, 120, 120)
            p = nd.gaussian_filter1d(p, 3)
            two = [d[i] for i in dips(p, 2)]
            gaps.append(two[1] - two[0])
            wall.append(np.array([x * w, y * h]) * v + n * (two[0] if side == 0 else two[1]))
        walls.append(np.array(wall))
    mid = walls[0].mean(0)
    u = np.linalg.svd(walls[0] - mid)[2][0]
    n = np.array([-u[1], u[0]])
    width = np.abs((walls[1] - mid) @ n)
    return dict(membrane_gap_nm=dict(mean=round(np.mean(gaps), 1), low=float(min(gaps)), high=float(max(gaps)), places=len(gaps)),
                width_nm=dict(mean=round(float(width.mean())), low=round(float(width.min())), high=round(float(width.max()))),
                how="Middle of the outer membrane to the middle of the inner one, at places along both sides of one cell, "
                    "each averaged over 120 nm of wall. Width is between the outer membranes in the same slice.")


VESICLES = {"scan.jpg": [(.522, .244), (.516, .332), (.662, .35), (.746, .384), (.716, .468)],
            "scan2.jpg": [(.584, .188), (.826, .798), (.82, .694), (.934, .794)]}


def neuron():
    """Width of small synaptic vesicles, to the middle of the membrane, at the depth where each is widest."""
    angles, radii = np.arange(0, 2 * np.pi, np.pi / 48), np.arange(8, 36, .5)
    found = []
    for name, spots in VESICLES.items():
        s = scan("neuron", name)
        with ThreadPoolExecutor(6) as pool:
            slabs = list(pool.map(lambda k: tomogram({**s, "slices": 5, "depth": .5 + k * 12 / 370}), range(-5, 6)))
        slabs = [(nd.gaussian_filter(im, 1.5), v) for im, v in slabs]
        for sx, sy in spots:
            widths = []
            for im, v in slabs:
                best = (0, 0)
                for dx in range(-14, 15, 2):
                    for dy in range(-14, 15, 2):
                        x, y = sx * im.shape[1] + dx, sy * im.shape[0] + dy
                        p = nd.map_coordinates(im, [y + radii[:, None] * np.sin(angles) / v, x + radii[:, None] * np.cos(angles) / v],
                                               order=1, mode="nearest").mean(1)
                        i = int(p[6:-6].argmin()) + 6
                        best = max(best, ((p[max(0, i - 12):i + 13].mean() - p[i]) / im.std(), 2 * radii[i]))
                if best[0] >= .8:             # a clear ring, not noise
                    widths.append(float(best[1]))
            if widths:
                found.append(max(widths))
    return dict(vesicle_width_nm=dict(median=float(np.median(found)), low=min(found), high=max(found), vesicles=len(found), each=found),
                how="Middle of the membrane on one side to the middle on the other, at the depth where a clear ring is widest.")


STACKS = [(.29, .28), (.33, .3), (.36, .27), (.47, .8), (.75, .75)]    # five places in the scan picture


def plant():
    """How often a thylakoid repeats in a stack."""
    im, v = emdb(scan("plant", "scan.jpg"))
    h, w = im.shape
    out = []
    for x, y in STACKS:
        angle = max(np.arange(0, 180, 1.), key=lambda a: across(im, v, x * w, y * h, a, 90, 150)[1].std())
        d, p, _ = across(im, v, x * w, y * h, angle, 90, 150, .25)
        p = p - nd.gaussian_filter1d(p, 60)
        lag = np.arange(60, 160)                                 # 15 to 40 nm
        r = [np.corrcoef(p[:-k], p[k:])[0, 1] for k in lag]
        out.append(dict(at=[x, y], angle=float(angle), repeat_nm=float(lag[int(np.argmax(r))] * .25), match=round(float(max(r)), 2)))
    return dict(stacks=out, how="Brightness across a stack, averaged over 90 nm along it, matched against itself.")


if __name__ == "__main__":
    data = json.loads(OUT.read_text()) if OUT.exists() else {}
    for name in sys.argv[1:] or ["ecoli", "neuron", "plant"]:
        data[name] = globals()[name]()
        print(name, json.dumps(data[name]))
        OUT.write_text(json.dumps(data, indent=1) + "\n")
