#!/usr/bin/env python3
"""Give the colon cancer cell the outline its own nucleus claims in a scanned tumor organoid.

    .venv/bin/python scripts/shape_tumor_cell.py

Reads config/shapes/colon_tumor.json (nuclei labeled in EMPIAR-11380) and writes
config/shapes/colon_tumor_cell.json, which [context.states.tumor] in config/human_colon.toml names.

The scan labels nuclei and not cell borders. The space is therefore divided between the nuclei, with a
larger nucleus claiming more, and this cell is one of the shares. The viewer draws the neighbors with
the same rule (the 'tumor' surroundings in viewer/viewer.js), so the constants here must match it.
"""
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SRC, OUT = ROOT / "config/shapes/colon_tumor.json", ROOT / "config/shapes/colon_tumor_cell.json"
# Shared with the viewer: how far a cell reaches where no neighbor stops it, the smooth minimum that
# rounds the edges, and the thin gap between cells.
LIMIT, POWER, GAP, NEAREST = 8600.0, 16, .985, 1500.0
CELL_NM3 = 1400e9                              # the cell volume the proteomics assumed
NUCLEUS = np.array([3300.0, 5709.0])           # short and long radius, as in config/human_colon.toml
GRID = (48, 96)
CLEAR = 500.0                                  # least cytoplasm between nucleus and membrane


def sphere(n):
    k = np.arange(n) + .5
    y, a = 1 - 2 * k / n, np.pi * (1 + 5 ** .5) * k
    q = np.sqrt(1 - y * y)
    return np.c_[q * np.cos(a), y, q * np.sin(a)]


src = json.loads(SRC.read_text())
block = next(v for v in src["volumes"].values() if v.get("nuclei"))
nuclei = block["nuclei"]
at = np.array([n["center_nm"][::-1] for n in nuclei], float)          # stored z, y, x
claim = np.array([np.prod(n["axes_nm"]) for n in nuclei]) ** (2 / 3) / 4
middle = np.array(block["imaged_nm"][::-1]) / 2


def reach(i, dirs):
    """Distance from nucleus i to the edge of its share, along unit directions."""
    total = np.full(len(dirs), LIMIT ** -POWER)
    for j in range(len(nuclei)):
        if j == i:
            continue
        d = at[j] - at[i]
        l = np.linalg.norm(d)
        wall = max(NEAREST, (l * l + claim[i] - claim[j]) / (2 * l))
        c = dirs @ (d / l)
        total[c > .02] += (wall / c[c > .02]) ** -POWER
    return total ** (-1 / POWER) * GAP


def ellipsoid(dirs, axis):
    c = dirs @ axis
    return 1 / np.sqrt((c / NUCLEUS[1]) ** 2 + (1 - c * c) / NUCLEUS[0] ** 2)


# The cell: a whole nucleus, whose share is within a fifth of the assumed volume and holds the nucleus
# measured in patients, nearest the middle of the block.
D = sphere(6000)
found = []
for i, n in enumerate(nuclei):
    if not n["whole"]:
        continue
    r = reach(i, D)
    share = (r ** 3).mean() * 4 / 3 * np.pi
    scale = (CELL_NM3 / share) ** (1 / 3)
    axis = np.array(n["long_axis"][::-1], float)
    axis /= np.linalg.norm(axis)
    clear = (r * scale - ellipsoid(D, axis)).min()
    if abs(share / CELL_NM3 - 1) < .2 and clear > CLEAR:
        found.append((np.linalg.norm(at[i] - middle), i, share, scale, axis, clear))
_, own, share, scale, axis, clear = min(found, key=lambda f: f[0])

# Measure the outline from the cell's own middle, not from its nucleus.
r = reach(own, D)
mid = .75 * (D * (r ** 4)[:, None]).mean(0) / (r ** 3).mean()


def outline(dirs):
    """The same surface seen from the middle, before scaling."""
    lo, hi = np.zeros(len(dirs)), np.full(len(dirs), 2 * LIMIT)
    for _ in range(32):
        m = (lo + hi) / 2
        p = mid + dirs * m[:, None]
        l = np.linalg.norm(p, axis=1)
        inside = l < reach(own, p / l[:, None])
        lo, hi = np.where(inside, m, lo), np.where(inside, hi, m)
    return lo


# The molecular patch is level, so it needs a place where the surface faces straight out from the
# middle. Those are the places where the distance neither grows nor shrinks. Take the one closest to
# the long axis of the nucleus, on the side away from it.
r = outline(D)
near = D @ D.T > np.cos(.12)
level = []
for k in range(len(D)):
    q = near[k]
    basis = np.linalg.svd(D[k][None])[2][1:]
    fit = np.linalg.lstsq(np.c_[np.ones(q.sum()), (D[q] - D[k]) @ basis.T], r[q], rcond=None)[0]
    level.append(np.hypot(*fit[1:]) / r[k])
level = np.array(level)
room = np.array([(r[k] * scale - ((at[own] * 0 - mid) * scale) @ D[k]) for k in range(len(D))]) - ellipsoid(D, axis)
flat = np.flatnonzero((level < .03) & (room > 1000))
top = D[flat[np.argmax(np.abs(D[flat] @ axis))]]

# Stand that place up, and turn the cell so the long axis of the nucleus lies in the plane of the cut.
x = axis - (axis @ top) * top
x /= np.linalg.norm(x)
frame = np.array([x, top, np.cross(x, top)])   # rows: the block's directions along the cell's x, y, z

lat = (np.arange(GRID[0]) + .5) / GRID[0] * np.pi - np.pi / 2
lon = np.arange(GRID[1]) / GRID[1] * 2 * np.pi
u = np.stack([np.cos(lat)[:, None] * np.cos(lon), np.cos(lat)[:, None] * np.sin(lon),
              np.repeat(np.sin(lat)[:, None], GRID[1], 1)], -1).reshape(-1, 3)
surface = outline(u @ frame) * scale
nucleus = ellipsoid(u @ frame, axis)
weight = np.repeat(np.cos(lat), GRID[1])
volume = (surface ** 3 * weight).sum() / weight.sum() * 4 / 3 * np.pi
seat = frame @ (-mid) * scale

OUT.write_text(json.dumps({
    "kind": "divided",
    "source": src["source"],
    "method": "The scan labels nuclei, not cell borders. The space is divided between the nuclei, a larger "
              "nucleus claiming more, and this is one nucleus's share, scaled to the cell volume the protein "
              "counts assumed. The nucleus has the size measured in patients and the direction it had in the scan.",
    "fit": {"share_um3": round(share / 1e9), "scale": round(scale, 3)},
    "measured": {"cell_um3": round(volume / 1e9), "nucleus_clearance_nm": round(clear)},
    "own": int(own), "frame": np.round(frame, 5).tolist(),
    "grid": list(GRID),
    "surface": np.round(surface.reshape(GRID)).astype(int).tolist(),
    "nucleus": {"center": np.round(seat).astype(int).tolist(),
                "surface": np.round(nucleus.reshape(GRID)).astype(int).tolist()},
}, separators=(",", ":")) + "\n")
print(f"nucleus {own}: share {share / 1e9:.0f} um3, drawn at {scale:.3f}, {volume / 1e9:.0f} um3, "
      f"radius {surface.min():.0f} to {surface.max():.0f} nm, nucleus clear by {clear:.0f} nm, "
      f"top tilts {level[flat].min():.3f}, long axis {np.degrees(np.arccos(abs(axis @ top))):.0f} deg from upright")
