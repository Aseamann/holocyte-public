#!/usr/bin/env python3
"""Microtubules, centrosome, lysosomes and endosomes of whole human cells, from public scans.

    python3 scripts/measure_tracks.py

Writes config/shapes/tracks.json, which holocyte/macro.py reads. Needs numpy, scipy and scikit-image, which the
scene builder itself does not use.

Data: Janelia OpenOrganelle, CC BY 4.0 (Heinrich et al. 2021 Nature, doi 10.1038/s41586-021-03977-3; Xu et al.
2021 Nature, doi 10.1038/s41586-021-03992-4). jrc_jurkat-1 is a human T cell line, jrc_hela-2 a human carcinoma
line. Each voxel was labeled by a trained network, not by a person. It misses stretches of microtubule and breaks
others, so lengths are lower bounds and the length of one microtubule is not read from here.

How each number is found
- Cells. Space that is neither outside nor membrane, divided between the labeled nuclei. The cell measured is the
  one with a pair of centrioles and the least of its outline cut off by the block.
- Length of microtubule. Labeled voxels over the voxels per nanometer of long, straight pieces.
- Density at a distance. Length in a shell around the centrosome over the cytoplasm in that shell.
- Turn. How far the direction changes along a piece: persistence length from pieces over 1 um.
- Centrioles. The two largest centriole labels of the cell and the distance between their middles.
- Lysosomes and endosomes. Volumes of labeled bodies wholly inside the cell, as the sphere of that volume.
"""
import concurrent.futures as cf
import gzip
import json
import struct
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
from scipy import ndimage as nd
from skimage.segmentation import watershed

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data/cache/openorganelle"
BASE = "https://janelia-cosem-datasets.s3.amazonaws.com"
SCANS = {"jrc_jurkat-1": "human T cell line (Jurkat)", "jrc_hela-2": "human carcinoma cell line (HeLa)"}
SHELLS = [500, 1000, 2000, 3000, 4000, 6000, 8000, 11000]


def get(url):
    for _ in range(5):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "generic-client"}), timeout=120).read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
        except OSError:
            pass
    raise OSError(url)


def label(scan, name, level):
    """Labeled voxels as (positions in nm, label, voxel size nm, grid), x y z."""
    f = CACHE / f"{scan}_{name}_s{level}.npz"
    if not f.exists():
        u = f"{BASE}/{scan}/{scan}.n5/labels/{name}/s{level}/"
        a = json.loads(get(u + "attributes.json"))
        dim, b = a["dimensions"], a["blockSize"]

        def block(k):
            d = get(u + "/".join(map(str, k)))
            if d is None:
                return None
            n = struct.unpack(">H", d[2:4])[0]
            size = struct.unpack(f">{n}I", d[4:4 + 4 * n])
            v = np.frombuffer(gzip.decompress(d[4 + 4 * n:]), np.dtype(a["dataType"]).newbyteorder(">")).reshape(size[::-1])
            q = np.argwhere(v)
            return ((q[:, ::-1] + np.array(k) * b).astype(np.int32), v[tuple(q.T)].astype(np.uint32)) if len(q) else None
        with cf.ThreadPoolExecutor(24) as ex:
            got = [r for r in ex.map(block, np.ndindex(*(-(-d // s) for d, s in zip(dim, b)))) if r]
        CACHE.mkdir(parents=True, exist_ok=True)
        np.savez(f, p=np.concatenate([g[0] for g in got]), l=np.concatenate([g[1] for g in got]),
                 res=a["pixelResolution"]["dimensions"], dim=dim)
    d = np.load(f)
    return d["p"] * d["res"], d["l"], d["res"], tuple(int(x) for x in d["dim"])


def runs(p, l, least):
    """Voxels of each label with at least `least` of them."""
    o = np.argsort(l, kind="stable")
    p, l = p[o], l[o]
    ids, at, n = np.unique(l, return_index=True, return_counts=True)
    return [(i, p[a:a + k]) for i, a, k in zip(ids, at, n) if k >= least]


def cells(scan):
    p, l, res, dim = label(scan, "nucleus_seg", 4)
    near = lambda q: tuple(np.minimum((q / res).astype(int), np.array(dim) - 1).T)  # noqa: E731
    out = np.zeros(dim, bool)
    out[near(label(scan, "ecs_seg", 4)[0])] = True
    out[near(label(scan, "pm_seg", 3)[0])] = True
    seeds = np.zeros(dim, np.int32)
    v = res.prod() / 1e9
    for i, q in runs(p, l, int(40 / v)):
        seeds[near(q)] = i
    # Bare resin beside a cell can be labeled as neither. Thin leaks into it close when the space is shrunk by 130 nm.
    core, _ = nd.label(nd.binary_erosion(~out, iterations=2))
    held = np.unique(core[(seeds > 0) & (core > 0)])
    room = nd.binary_dilation(np.isin(core, held), iterations=2) & ~out
    land = watershed(nd.gaussian_filter(-nd.distance_transform_edt(~out, sampling=res), 2), seeds, mask=room)
    return land, seeds > 0, res, near, v


def profile(points, weight, center, land, nucleus, k, res, v):
    q = np.argwhere((land == k) & ~nucleus) * res
    rq, r = np.linalg.norm(q - center, axis=1), np.linalg.norm(points - center, axis=1)
    rows = []
    for a, b in zip([150] + SHELLS, SHELLS):
        vol = ((rq > a) & (rq <= b)).sum() * v
        if vol > .15:
            rows.append([a, b, round(float(weight[(r > a) & (r <= b)].sum() / 1e3 / vol), 2)])
    return rows


def persistence(pieces):
    """Persistence length from how the direction decays along pieces over 1 um."""
    lags, decay = {}, {}
    for q in pieces:
        c = q - q.mean(0)
        u = np.linalg.svd(c, full_matrices=False)[2][0]
        t = c @ u
        if np.ptp(t) < 1000:
            continue
        s = np.arange(t.min(), t.max(), 100)
        mid = np.array([c[(t >= a) & (t < a + 100)].mean(0) if ((t >= a) & (t < a + 100)).any() else [np.nan] * 3 for a in s])
        d = mid[2:] - mid[:-2]
        d /= np.linalg.norm(d, axis=1)[:, None]
        for k in range(3, min(len(d), 25)):
            w = (d[k:] * d[:-k]).sum(1)
            w = w[~np.isnan(w)]
            lags[k] = lags.get(k, 0) + len(w)
            decay[k] = decay.get(k, 0.) + w.sum()
    x = np.array([k * 100 for k in sorted(lags) if lags[k] > 100])
    y = np.array([decay[k] / lags[k] for k in sorted(lags) if lags[k] > 100])
    return float(-1 / np.polyfit(x, np.log(np.maximum(y, .05)), 1)[0])


def bodies(scan, name, land, k, near, dim):
    p, l, res, _ = label(scan, name, 3)
    out = []
    for _, q in runs(p, l, 12):
        if (land[near(q)] == k).mean() > .9:
            out.append((3 * len(q) * res.prod() / 4 / np.pi) ** (1 / 3))
    r = np.array(out)
    return {"count": len(r), "radius_nm": [round(float(x)) for x in np.percentile(r, [10, 50, 90])],
            "um3": round(float((4 / 3 * np.pi * r ** 3).sum() / 1e9), 2)}, r


def measure(scan):
    land, nucleus, res, near, v = cells(scan)
    p, l, mr, _ = label(scan, "mt-out_seg", 2)
    pieces = runs(p, l, 25)
    size = [(q, np.ptp((q - q.mean(0)) @ np.linalg.svd(q - q.mean(0), full_matrices=False)[2][0])) for _, q in pieces]
    straight = [(q, L) for q, L in size if L > 400]
    per_nm = sum(len(q) for q, _ in straight) / sum(L for _, L in straight)
    cp, cl, _, _ = label(scan, "cent_seg", 2)
    cent = [(q.mean(0), len(q)) for _, q in runs(cp, cl, 600)]
    edge = np.zeros(land.shape, bool)
    for ax in range(3):
        edge[tuple(slice(None) if a != ax else [0, -1] for a in range(3))] = True
    best = None
    for k in np.unique(land)[1:]:
        mine = [c for c in cent if land[near(c[0][None])][0] == k]
        pair = [(np.linalg.norm(a[0] - b[0]), a, b) for i, a in enumerate(mine) for b in mine[i + 1:] if np.linalg.norm(a[0] - b[0]) < 1600]
        cell = land == k
        cut = (cell & edge).sum() / max(1, (cell & ~nd.binary_erosion(cell)).sum())
        print(f"  {scan} cell {k}: {cell.sum() * v:.0f} um3, nucleus {(cell & nucleus).sum() * v:.0f}, {len(mine)} centrioles, {cut:.0%} of outline cut")
        if pair and (best is None or cut < best[0]):
            best = (cut, k, min(pair, key=lambda x: x[0]))
    cut, k, (gap, a, b) = best
    inside = land[near(p)] == k
    weight = np.full(inside.sum(), 1 / per_nm)
    center = (a[0] + b[0]) / 2
    cyt = ((land == k) & ~nucleus).sum() * v
    mine = [q for q, _ in size if (land[near(q)] == k).mean() > .8]
    away, w = 0., 0.
    for q, L in size:
        if L > 150 and 1500 < np.linalg.norm(q.mean(0) - center) < 5000 and (land[near(q)] == k).mean() > .8:
            u = np.linalg.svd(q - q.mean(0), full_matrices=False)[2][0]
            away += L * abs(u @ (q.mean(0) - center)) / np.linalg.norm(q.mean(0) - center)
            w += L
    out = {"species": SCANS[scan], "cell_um3": round(float((land == k).sum() * v)), "cytoplasm_um3": round(float(cyt)),
           "outline_cut_off": round(float(cut), 2),
           "microtubule_um": round(float(weight.sum() / 1e3)), "microtubule_um_per_um3": round(float(weight.sum() / 1e3 / cyt), 2),
           "microtubules_by_distance": profile(p[inside], weight, center, land, nucleus, k, res, v),
           "radial_cosine": round(float(away / w), 2), "persistence_um": round(persistence(mine) / 1e3, 1),
           "centriole_gap_nm": round(float(gap))}
    for name in ("lyso", "endo"):
        out[{"lyso": "lysosomes", "endo": "endosomes"}[name]] = bodies(scan, name + "_seg", land, k, near, land.shape)[0]
    return out


if __name__ == "__main__":
    made = {"source": {"url": "https://openorganelle.janelia.org", "license": "CC BY 4.0",
                       "cite": "Heinrich et al. 2021 Nature 599:141, doi 10.1038/s41586-021-03977-3; Xu et al. 2021 Nature 599:147, doi 10.1038/s41586-021-03992-4"},
            "method": "Labels made by a network on FIB-SEM scans. They miss and break microtubules, so lengths are lower bounds.",
            "cells": {s: measure(s) for s in SCANS}}
    (ROOT / "config/shapes/tracks.json").write_text(json.dumps(made, indent=1) + "\n")
    print(json.dumps(made["cells"], indent=1))
