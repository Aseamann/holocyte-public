"""Measure the myofilament lattice in a published tomogram of a heart cell, and cut the pictures of the evidence page.

Data: EMD-12572, a cryo-electron tomogram of myofibrils inside a heart muscle cell of a newborn Wistar rat
(Burbaum et al. 2021, doi 10.1038/s41467-021-24049-0). Download the map from EMDB and unpack it first.

    python -I scripts/measure_heart_em.py emd_12572.map OUT_FOLDER

It looks down one myofibril: the volume is averaged along the filaments, so each filament becomes a dot. Thick
filaments are the strong dots. The distance between neighbors is read from the triangles they form, and every
triangle is laid over the others to show what lies between them.
"""
import json
import pathlib
import sys

import numpy as np
from PIL import Image
from scipy.ndimage import affine_transform, gaussian_filter, map_coordinates, maximum_filter
from scipy.spatial import Delaunay

ANGLE, TILT = 109.0, 0.7               # the direction in which the filaments run straightest, degrees
LENGTH, WIDE, HIGH = 88, 200, 78       # binned voxels along, across and through the slab, per stretch
STRETCHES = [(43, y, 262 - (y - 130) * .344) for y in (48, 134, 220, 306)]   # end to end, no overlap


def load(path):
    head = np.fromfile(path, "<i4", 10)
    nx, ny, nz, mode = head[:4]
    cell = np.fromfile(path, "<f4", 3, offset=40)
    assert mode == 1, "expected 16-bit data"
    v = np.memmap(path, "<i2", "r", offset=1024, shape=(nz, ny, nx)).astype(np.float32)
    v = v[:nz // 2 * 2].reshape(nz // 2, 2, ny // 2, 2, nx // 2, 2).mean((1, 3, 5))
    return v, float(cell[0] / nx * 2 / 10)


def picture(a, path, scale, low=.5, high=99.5):
    l, h = np.percentile(a, [low, high])
    g = Image.fromarray((np.clip((a - l) / (h - l), 0, 1) * 255).astype(np.uint8))
    g.resize((round(a.shape[1] * scale), round(a.shape[0] * scale)), Image.LANCZOS).save(path, quality=88)


def down_the_filaments(v, center, angle=ANGLE, tilt=TILT):
    a, t = np.radians(angle), np.radians(tilt)
    u = np.array([np.sin(t), np.cos(t) * np.sin(a), np.cos(t) * np.cos(a)])       # z, y, x
    w = np.array([0, np.cos(a), -np.sin(a)])
    M = np.column_stack([np.cross(u, w), w, u])
    off = np.array(center) - M @ np.array([HIGH / 2, WIDE / 2, LENGTH / 2])
    return affine_transform(v, M, off, (HIGH, WIDE, LENGTH), order=1).mean(2)


def main(path, out):
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    v, px = load(path)
    flat = v - gaussian_filter(v, (0, 40, 40))
    picture(gaussian_filter(flat, 1.1)[28], out / "em_slice.jpg", 3)
    v = v - gaussian_filter(v, 25)
    std = np.array([[0, 0], [0, 1], [np.sqrt(3) / 2, .5]])
    S = 121
    gy, gx = np.mgrid[0:S, 0:S] / (S - 1) * 1.6 - .33
    ab = np.einsum("ij,jkl->ikl", np.linalg.inv(np.column_stack([std[1] - std[0], std[2] - std[0]])), np.stack([gy, gx]))
    r = round(26 / px)
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    unit, n, d, thick, best = np.zeros((S, S)), 0, [], 0, None
    for c in STRETCHES:
        end = down_the_filaments(v, c)
        end = (end - end.mean()) / end.std()
        dots = -gaussian_filter(end, 2.1)           # protein is dark
        peak = (dots == maximum_filter(dots, footprint=yy ** 2 + xx ** 2 <= r * r)) & (dots > .6 * np.percentile(dots, 99.5))
        y, x = np.nonzero(peak)
        keep = (y > 5) & (y < HIGH - 5) & (x > 5) & (x < WIDE - 5)
        p = np.column_stack([y, x])[keep].astype(float)
        for i, (a, b) in enumerate(p.astype(int)):  # to a fraction of a voxel
            w = np.clip(dots[a - 3:a + 4, b - 3:b + 4], 0, None)
            p[i] += (np.mgrid[-3:4, -3:4] * w).sum((1, 2)) / w.sum()
        tri = []
        for t in Delaunay(p).simplices:             # whole, nearly even triangles only
            e = np.linalg.norm(p[t] - p[np.roll(t, 1)], axis=1) * px
            if e.max() < 58 and e.min() > 34 and e.max() / e.min() < 1.4:
                tri.append(t)
        edges = {tuple(sorted((t[i], t[i - 1]))) for t in tri for i in range(3)}
        here = [float(np.linalg.norm(p[a] - p[b]) * px) for a, b in edges]
        used = len({i for t in tri for i in t})
        print(c, "dots", len(p), "in triangles", used, "triangles", len(tri), "spacing", round(float(np.mean(here)), 1) if here else None)
        d += here
        thick += used
        if best is None or len(tri) > len(best["tri"]):
            best = {"end": end, "p": p, "tri": np.array(tri)}
        raw = gaussian_filter(end, .7)
        for t in tri:                               # each in its three turns and both hands
            for k in ([0, 1, 2], [1, 2, 0], [2, 0, 1], [0, 2, 1], [2, 1, 0], [1, 0, 2]):
                q = p[t[k]]
                at = q[0][:, None, None] + (q[1] - q[0])[:, None, None] * ab[0] + (q[2] - q[0])[:, None, None] * ab[1]
                unit += map_coordinates(raw, at, order=1, mode="nearest")
                n += 1
    unit /= n
    d = np.array(d)
    at = lambda u: float(unit[tuple(np.round((np.array(u) + .33) / 1.6 * (S - 1)).astype(int))])
    result = {"entry": "EMD-12572", "pixel_nm": round(px, 3), "stretches": len(STRETCHES), "averaged_along_nm": round(LENGTH * px),
              "thick_filament_crossings": thick, "triangles": n // 6, "neighbor_pairs": len(d), "spacing_nm": {"median": round(float(np.median(d)), 1),
              "mean": round(float(d.mean()), 1), "sd": round(float(d.std()), 1), "error_of_mean": round(float(d.std() / np.sqrt(thick)), 1)},
              "density": {"thick": round(at(std[0]), 2), "middle_of_three": round(at(std.mean(0)), 2), "middle_of_two": round(at((std[0] + std[1]) / 2), 2)}}
    print(json.dumps(result, indent=1))
    (out / "heart_em.json").write_text(json.dumps(result, indent=1) + "\n")
    picture(gaussian_filter(best["end"], .9), out / "em_end_on.jpg", 8)
    picture(unit, out / "em_unit.jpg", 6, 0, 100)
    np.savez(out / "points.npz", px=px, **best)


if __name__ == "__main__":
    main(*sys.argv[1:3])
