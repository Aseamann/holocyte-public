#!/usr/bin/env python3
"""Shape, nucleus, insulin granules and mitochondria of one beta cell, from a public scan.

    python3 scripts/measure_beta_em.py [--check folder]

Writes config/shapes/beta_cell.json, which the beta cell scene build reads. Needs numpy, scipy,
scikit-image and zstandard, which the scene builder itself does not use.

Data: jrc_mus-pancreas-1, a mouse islet kept in 16.7 mM glucose, frozen under high pressure and
scanned by FIB-SEM at 4 nm (Xu et al. 2021 Nature, doi 10.1038/s41586-021-03992-4; data doi
10.25378/janelia.13114499, CC BY 4.0). It is read here at 32 nm. There is no such scan of a human islet.

What is measured and how:
- Outline. The scan comes with labeled nuclei but no labeled cells. The membrane of this cell was
  traced by eye on the 12 sections in TRACE, about 1.3 um apart, and the outline runs smoothly
  between them. The cell leaves the block at one end. That end is closed with a plain rounded cap,
  and the granules and mitochondria in it mirror the ones next to it.
- Nucleus. The label published with the scan.
- Insulin cores. Small bright bodies found by brightness and size.
- Halo. The brightness around the average core dips and is back at the level of the cytosol about
  80 nm outside its edge, so every granule's membrane is put there.
- Mitochondria. Bodies wider than any insulin core.
"""
import argparse
import concurrent.futures as cf
import gzip
import json
import struct
import sys
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
from scipy import ndimage as nd
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import measure_cell_shapes as M  # noqa: E402

BASE = "https://janelia-cosem-datasets.s3.amazonaws.com/jrc_mus-pancreas-1/jrc_mus-pancreas-1"
CACHE = ROOT / "data/cache/openorganelle"
VOX = np.array([27.2, 32.0, 32.0])       # nm, z y x
NUCLEUS = 11                             # its label in the scan
Z1, Y0, Y1, X0, X1 = 575, 165, 465, 210, 640
CAP = 75                                 # sections of drawn cap where the cell leaves the block
HALO = 82.0                              # nm from the edge of a core to the granule's membrane
GOLGI = (155, 342, 440)                  # middle of the stacks seen in sections 130 to 180

# section: outline as x, y in 32 nm pixels
TRACE = json.loads("""{
"10": [[275.0,200.0],[300.0,200.0],[370.0,185.0],[430.0,205.0],[510.0,237.5],[560.0,250.0],[565.0,300.0],[580.0,340.0],[585.0,375.0],[470.0,376.0],[360.0,374.0],[345.0,365.0],[305.0,320.0],[285.0,280.0],[277.5,240.0]],
"45": [[251.0,201.0],[305.0,199.0],[370.0,185.0],[420.0,200.0],[470.0,222.5],[535.0,245.0],[580.0,267.5],[615.0,290.0],[625.0,340.0],[637.5,381.5],[470.0,382.5],[340.0,380.0],[330.0,365.0],[295.0,325.0],[275.0,280.0],[262.5,240.0]],
"85": [[240.0,220.0],[305.0,201.0],[370.0,190.0],[425.0,200.0],[480.0,220.0],[550.0,246.0],[580.0,270.0],[605.0,310.0],[630.0,350.0],[647.5,385.0],[470.0,388.5],[350.0,385.0],[320.0,365.0],[295.0,330.0],[265.0,285.0]],
"130": [[240.8,206.7],[307.5,192.1],[386.7,183.8],[436.7,202.5],[490.8,221.2],[540.8,237.9],[553.3,248.3],[557.5,277.5],[586.7,319.2],[611.7,369.2],[620.0,395.4],[515.8,394.2],[403.3,406.7],[345.0,397.5],[307.5,331.7],[278.3,290.0],[253.3,240.0]],
"180": [[224.2,203.3],[295.0,190.8],[353.3,186.7],[415.8,186.7],[461.7,206.7],[524.2,225.4],[549.2,244.2],[563.8,290.0],[563.8,337.9],[586.7,369.2],[620.0,410.0],[515.8,409.2],[428.3,421.2],[386.7,417.1],[353.3,406.7],[332.5,373.3],[307.5,331.7],[282.5,285.8],[259.6,240.0]],
"230": [[267.9,205.8],[336.7,185.8],[420.0,185.8],[461.7,200.4],[528.3,223.3],[549.2,256.7],[553.3,310.8],[570.0,356.7],[597.1,421.2],[503.3,423.3],[432.5,435.8],[370.0,429.6],[353.3,415.0],[311.7,356.7],[295.0,315.0],[278.3,265.0]],
"280": [[272.1,208.8],[324.2,183.8],[420.0,183.8],[482.5,200.4],[532.5,217.1],[551.2,260.8],[553.3,306.7],[555.4,348.3],[582.5,390.0],[623.3,428.3],[622.1,435.8],[524.2,440.0],[403.3,446.2],[370.0,442.1],[349.2,402.5],[324.2,369.2],[305.4,340.0],[295.0,294.2],[282.5,248.3]],
"330": [[259.6,212.9],[299.2,202.5],[353.3,185.8],[457.5,187.9],[503.3,204.6],[547.1,219.2],[557.5,248.3],[550.0,298.3],[542.9,331.7],[555.4,369.2],[586.7,402.5],[603.3,437.9],[524.2,444.2],[420.0,448.3],[355.4,447.5],[351.2,423.3],[330.4,373.3],[311.7,340.0],[299.2,294.2],[282.5,244.2]],
"380": [[251.2,204.6],[295.0,200.4],[457.5,192.1],[515.8,204.6],[565.8,214.2],[575.0,273.3],[567.9,327.5],[572.1,369.2],[595.0,398.3],[611.7,427.5],[570.0,433.8],[532.5,450.4],[453.3,458.8],[403.3,450.4],[353.3,435.8],[345.0,406.7],[330.4,356.7],[311.7,315.0],[295.0,273.3],[280.4,240.0]],
"430": [[270.0,212.9],[336.7,200.4],[461.7,196.2],[528.3,206.7],[588.8,227.5],[609.6,256.7],[607.5,285.8],[572.1,310.8],[561.7,348.3],[570.0,394.2],[582.5,425.4],[524.2,444.2],[470.0,456.7],[420.0,450.4],[370.0,427.5],[349.2,406.7],[336.7,356.7],[324.2,331.7],[307.5,306.7],[290.8,273.3],[274.2,235.8]],
"480": [[288.8,233.8],[370.0,225.4],[428.3,212.9],[486.7,200.4],[524.2,210.8],[570.0,235.8],[561.7,260.8],[526.2,306.7],[516.7,331.7],[520.0,365.0],[490.8,410.8],[457.5,431.7],[436.7,433.8],[395.0,429.6],[357.5,402.5],[336.7,369.2],[328.3,331.7],[311.7,285.8]],
"530": [[309.6,263.8],[370.0,250.4],[436.7,242.9],[442.9,273.3],[440.8,331.7],[436.7,369.2],[415.8,394.2],[390.8,415.0],[361.7,402.5],[336.7,348.3],[324.2,298.3]]}""")


def get(url):
    for _ in range(4):
        try:
            return urllib.request.urlopen(url, timeout=60).read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
        except OSError:
            pass
    raise OSError(url)


def scan(level=3):
    """The electron microscopy, z y x (N5, gzip blocks)."""
    f = CACHE / f"jrc_mus-pancreas-1_n5_em_fibsem-uint16_s{level}.npy"
    if f.exists():
        return np.load(f, mmap_mode="r")
    u = f"{BASE}.n5/em/fibsem-uint16/s{level}/"
    a = json.loads(get(u + "attributes.json"))
    X, Y, Z = a["dimensions"]
    b = a["blockSize"][0]
    out = np.zeros((Z, Y, X), np.uint16)

    def block(k):
        i, j, l = k
        d = get(f"{u}{i}/{j}/{l}")
        if d is None:
            return
        n = struct.unpack(">H", d[2:4])[0]
        size = struct.unpack(f">{n}I", d[4:4 + 4 * n])
        v = np.frombuffer(gzip.decompress(d[4 + 4 * n:]), ">u2").reshape(size[::-1])
        t = out[l * b:(l + 1) * b, j * b:(j + 1) * b, i * b:(i + 1) * b]
        t[:] = v[:t.shape[0], :t.shape[1], :t.shape[2]]
    with cf.ThreadPoolExecutor(24) as ex:
        list(ex.map(block, [(i, j, l) for i in range(-(-X // b)) for j in range(-(-Y // b)) for l in range(-(-Z // b))]))
    CACHE.mkdir(parents=True, exist_ok=True)
    np.save(f, out)
    return out


def nuclei():
    """Labeled nuclei at 64 nm (zarr, zstd chunks)."""
    f = CACHE / "jrc_mus-pancreas-1_labels_nuc_s0.npy"
    if f.exists():
        return np.load(f)
    import zstandard
    u = f"{BASE}.zarr/recon-1/labels/inference/segmentations/nuc/s0/"
    a = json.loads(get(u + ".zarray"))
    shape, b = a["shape"], a["chunks"][0]
    out = np.zeros(shape, np.uint16)
    for k in np.ndindex(*(-(-s // b) for s in shape)):
        d = get(u + "/".join(map(str, k)))
        if d is None:
            continue
        v = np.frombuffer(zstandard.ZstdDecompressor().decompress(d, max_output_size=2 * b ** 3), "<u2").reshape(b, b, b)
        z, y, x = (q * b for q in k)
        t = out[z:z + b, y:y + b, x:x + b]
        t[:] = v[:t.shape[0], :t.shape[1], :t.shape[2]]
    np.save(f, out)
    return out


def traced():
    """The cell as voxels, with the cap in front. Index 0 is section -CAP."""
    from PIL import Image, ImageDraw

    def depth(p):
        im = Image.new("L", (X1 - X0, Y1 - Y0))
        ImageDraw.Draw(im).polygon([(x - X0, y - Y0) for x, y in p], fill=1)
        m = np.array(im) > 0
        return nd.distance_transform_edt(m) - nd.distance_transform_edt(~m)
    sd = {int(z): depth(p) for z, p in TRACE.items()}
    first, last = min(sd), max(sd)
    sd[0] = sd[first]
    sd[last + 26] = sd[last] - sd[last].max() - 4        # gone by section 556
    ks = sorted(sd)
    cell = np.zeros((CAP + Z1, Y1 - Y0, X1 - X0), bool)
    for z in range(ks[-1]):
        b = next(k for k in ks if k > z)
        a = max(k for k in ks if k <= z)
        t = (z - a) / (b - a)
        cell[CAP + z] = sd[a] * (1 - t) + sd[b] * t > 0
    wide = sd[0].max()
    for i in range(CAP):
        t = (i + 1) / CAP
        cell[CAP - 1 - i] = sd[0] > wide * (1 - np.sqrt(1 - t * t))
    return cell


def organelles(g, cell, nucleus):
    """Insulin cores (center, diameter) and mitochondria (voxels) in the scanned part."""
    from skimage.segmentation import watershed
    v = VOX.prod() / 1e9
    cytosol = nd.binary_dilation(cell) & ~nd.binary_dilation(nucleus, iterations=3)
    body = (nd.gaussian_filter(g, 1.6) > 560) & cytosol
    wide = nd.distance_transform_edt(body, sampling=VOX) > 138
    mito = (nd.distance_transform_edt(~wide, sampling=VOX) < 141) & body
    lab, n = nd.label(mito)
    mito = np.isin(lab, np.flatnonzero(nd.sum(mito, lab, range(1, n + 1)) * v > .04) + 1)
    near = nd.binary_dilation(mito, iterations=3)
    bright = (nd.gaussian_filter(g, .8) > 1150) & cytosol & ~nd.binary_dilation(mito)
    hill = nd.gaussian_filter(np.where(mito, 0, np.clip(g, 0, 2600)), 2.0)
    seeds, k = nd.label((hill == nd.maximum_filter(hill, 5)) & bright)
    lab = watershed(-hill, seeds, mask=bright)
    idx = np.arange(1, k + 1)
    d = (nd.sum(bright, lab, idx) * v * 6 / np.pi) ** (1 / 3) * 1000
    c = np.array(nd.center_of_mass(bright, lab, idx))
    at = tuple(np.round(c).astype(int).T)
    peak = nd.maximum(nd.gaussian_filter(g, .8), lab, idx)
    # the dim rims of mitochondria are not cores
    ok = (d > 110) & (d < 420) & (peak > np.where(near[at], 1900, 1500)) & cell[at]
    return c[ok], d[ok], mito, np.isin(lab, idx[ok])


def ring(g, centers, n=3000):
    """Mean brightness around cores, by distance from the center."""
    rng = np.random.default_rng(0)
    u = rng.normal(size=(96, 3))
    u /= np.linalg.norm(u, axis=1)[:, None]
    r = np.arange(0, 420, 10.0)
    out = np.zeros(len(r))
    for i in rng.choice(len(centers), min(n, len(centers)), False):
        p = centers[i][:, None, None] + (u[:, None] * r[None, :, None]).transpose(2, 0, 1) / VOX[:, None, None]
        out += np.median(nd.map_coordinates(g, p.reshape(3, -1), order=1, mode="nearest").reshape(len(u), -1), 0)
    return r, out / min(n, len(centers))


def seat(cell):
    """Where the flat molecular region sits: a flat spot on the long bottom face, with an interior
    point below it from which nearly all of the outline can be seen. Works in cubic 64 nm voxels."""
    v = 64.0
    small = nd.zoom(cell.astype(np.float32), VOX / v, order=1) > .5
    small = np.pad(small, 4)
    soft = nd.gaussian_filter(small.astype(np.float32), 4)
    grad = np.stack([-nd.sobel(soft, i) for i in range(3)], -1)
    face = np.argwhere(small & ~nd.binary_erosion(small)).astype(float)
    normal = grad[tuple(face.astype(int).T)]
    normal /= np.linalg.norm(normal, axis=1)[:, None] + 1e-9
    face, normal = face[normal[:, 1] > .9], normal[normal[:, 1] > .9]
    tree = cKDTree(face)
    depth = nd.distance_transform_edt(small) * v
    q = np.argwhere(np.ones(small.shape, bool))
    q = q[np.random.default_rng(0).choice(len(q), 60000, False)]
    real = small[tuple(q.T)]
    best = None
    for k in np.random.default_rng(1).choice(len(face), 160, False):
        p, n = face[k], normal[k]
        near = face[tree.query_ball_point(p, 800 / v)] - p
        rough = np.abs(near @ n).mean() * v
        if len(near) < 150 or rough > 40:
            continue
        for reach in (3600, 4400, 5200):
            c = p - n * reach / v
            if (c < 0).any() or (c >= small.shape).any() or depth[tuple(c.astype(int))] < 2200:
                continue
            x = np.array([1.0, 0, 0]) - n[0] * n          # the long axis lies across the picture
            x /= np.linalg.norm(x)
            basis = np.stack([x, n, np.cross(x, n)])
            r = M.smooth(M.outline(small, c, basis, v), 3)
            w = (q - c) @ basis.T
            l = np.linalg.norm(w, axis=1) + 1e-9
            inside = l * v < r.reshape(-1)[cKDTree(M.directions().reshape(-1, 3)).query(w / l[:, None])[1]]
            fit = (inside & real).sum() / (inside | real).sum()
            score = fit - rough / 1500
            if best is None or score > best[0]:
                best = (score, c, basis, r, fit, rough)
    _, c, basis, r, fit, rough = best
    print(f"region seat: {rough:.0f} nm from flat within 800 nm, outline overlap {fit:.3f}")
    return (c - 4) * v, basis, r, fit                     # nm in the frame of the traced block


def islet(center, basis):
    """Where the other nuclei of the scan lie around this cell, for the islet drawn around it. The scan holds only
    the nearest cells, so more are drawn outside it at the spacing its own cells have."""
    lab, v = nuclei(), VOX * 2
    ids, n = np.unique(lab[lab > 0], return_counts=True)
    pos = {int(i): np.array(nd.center_of_mass(lab == i)) * v for i in ids}
    edge = {int(i) for f in (0, -1) for ax in range(3) for i in np.unique(np.take(lab, f, ax))} - {0}
    size = {int(i): 2 * (3 * k * v.prod() / 4 / np.pi) ** (1 / 3) for i, k in zip(ids, n)}
    whole = float(np.median([size[i] for i in size if i not in edge]))
    rows = [dict(center_nm=pos[i].round(1).tolist(), axes_nm=[round(max(size[i], .8 * whole), 1)] * 3, whole=i not in edge) for i in pos if size[i] > .3 * whole]
    own = next(k for k, i in enumerate([i for i in pos if size[i] > .3 * whole]) if i == NUCLEUS)
    home = pos[NUCLEUS]
    # cells are 930 um3 on average (Pfeifer et al. 2015), which sets how far apart they stand
    rng, step = np.random.default_rng(3), (930e9 * np.sqrt(2)) ** (1 / 3)
    seen = np.array([basis @ (np.array(r["center_nm"]) - home) for r in rows])
    grid = np.array([[i, j, k] for i in range(-6, 7) for j in range(-4, 5) for k in range(-6, 5) if (i + j + k) % 2 == 0], float) * step / np.sqrt(2)
    grid += rng.normal(size=grid.shape) * step * .10
    for p in grid:
        if np.linalg.norm(p / [40000, 21000, 32000]) < 1 and np.linalg.norm(seen - p, axis=1).min() > .84 * step:
            rows.append(dict(center_nm=(home + basis.T @ p).round(1).tolist(), axes_nm=[round(whole * float(rng.uniform(.94, 1.06)), 1)] * 3, drawn=True))
    out = dict(source=dict(dataset="jrc_mus-pancreas-1", license="CC BY 4.0", species="mouse islet", url="https://openorganelle.janelia.org/datasets/jrc_mus-pancreas-1",
                           cite="Xu et al. 2021 Nature 599:147, doi 10.1038/s41586-021-03992-4"),
               method="Centers and volumes of the nuclei labeled in the scan. Rows marked drawn stand outside it, at the spacing of cells of 930 um3.",
               volumes={"islet": dict(voxel_nm=v.tolist(), share_of_imaged_volume=round(float((lab > 0).mean()), 4),
                                      imaged_nm=(np.array(lab.shape) * v).round().tolist(), own=own, frame=basis[:, ::-1].round(5).tolist(), nuclei=rows)})
    (ROOT / "config/shapes/beta_islet.json").write_text(json.dumps(out, separators=(",", ":")) + "\n")
    print(f"islet: {sum('drawn' not in r for r in rows)} nuclei from the scan, {sum('drawn' in r for r in rows)} drawn, median nucleus {whole:.0f} nm")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--islet", action="store_true", help="write only the neighbors, config/shapes/beta_islet.json")
    a.add_argument("--check", help="folder for pictures of the segmentation")
    a = a.parse_args()
    M.grid(48, 96)
    cell = traced()
    if a.islet:
        center, basis, _, _ = seat(cell)
        return islet(center, basis)
    part = cell[CAP:]
    um3 = VOX.prod() / 1e9
    nucleus = np.kron(nuclei(), np.ones((2, 2, 2), np.uint16))[:Z1, Y0:Y1, X0:X1] == NUCLEUS
    g = np.asarray(scan()[:Z1, Y0:Y1, X0:X1]).astype(np.float32)
    level = np.array([np.median(g[z][part[z]]) if part[z].any() else np.nan for z in range(len(g))])
    g -= np.where(np.isnan(level), np.nanmedian(level), level)[:, None, None]
    c, d, mito, cores = organelles(g, part, nucleus)
    r, halo = ring(g, c)
    dip = int(np.argmin(halo[:34]))
    print("brightness around the average core:", dict(zip(r[::2].astype(int).tolist(), halo[::2].round().astype(int).tolist())))
    print(f"darkest at {r[dip]:.0f} nm from the center, {d.mean() / 2:.0f} nm mean core radius")

    center, basis, surface, fit = seat(cell)
    local = lambda p: (np.asarray(p) * VOX + [CAP * VOX[0], 0, 0] - center) @ basis.T  # noqa: E731
    # the cap mirrors its neighborhood
    f = c[:, 0] < CAP
    mirror = c[f] * [-1, 1, 1] - [1, 0, 0]
    ok = cell[tuple(np.round(mirror + [CAP, 0, 0]).astype(int).T)]
    drawn = int(ok.sum())
    c, d = np.vstack([c, mirror[ok]]), np.concatenate([d, d[f][ok]])
    whole = np.zeros(cell.shape, bool)
    whole[CAP:] = mito
    whole[:CAP] = mito[:CAP][::-1] & cell[:CAP]
    cubic = nd.zoom(whole.astype(np.float32), VOX / 32.0, order=1) > .5
    pieces = M.capsules(cubic, 32.0, longest=1500, smallest=400)

    # Membranes: a fixed halo, less where another granule or the outline is closer than that. Two cores
    # with no room for two membranes between them count as one granule, and the larger core stays.
    P = local(c)
    rc = d / 2
    pairs = lambda P, rc: ((i, j, np.linalg.norm(P[i] - P[j]) - rc[i] - rc[j]) for i, j in  # noqa: E731
                           sorted(cKDTree(P).query_pairs(2 * (rc.max() + HALO))))
    single = np.ones(len(P), bool)
    for i, j, gap in pairs(P, rc):
        if gap < 30 and single[i] and single[j]:
            single[j if rc[i] >= rc[j] else i] = False
    P, rc = P[single], rc[single]
    ways = cKDTree(M.directions().reshape(-1, 3))

    def room(p):          # distance from the center to the outline in this direction
        return surface.reshape(-1)[ways.query(p / np.linalg.norm(p, axis=1)[:, None])[1]] - 14
    # The stored outline is smoother than the traced one. Cores just outside it move in, up to 350 nm.
    l = np.linalg.norm(P, axis=1)
    fit_l = np.minimum(l, room(P) - rc - 14)
    inside = l - fit_l < 350
    moved = int((l[inside] - fit_l[inside] > 1).sum())
    P, rc = (P * (fit_l / l)[:, None])[inside], rc[inside]
    # A core sits off center where its granule touches another. Slide the membranes apart around their cores.
    Q, R = P.copy(), rc + HALO
    for _ in range(300):
        ij = cKDTree(Q).query_pairs(2 * R.max() + 6, output_type="ndarray")
        v = Q[ij[:, 0]] - Q[ij[:, 1]]
        s = np.linalg.norm(v, axis=1) + 1e-6
        over = np.maximum(0, R[ij].sum(1) + 6 - s)
        push = v / s[:, None] * over[:, None] * .3
        np.add.at(Q, ij[:, 0], push)
        np.add.at(Q, ij[:, 1], -push)
        l = np.linalg.norm(Q, axis=1)
        Q *= np.minimum(1, (room(Q) - R) / l)[:, None]
        off = Q - P
        far = np.linalg.norm(off, axis=1) + 1e-6
        Q = P + off * np.minimum(1, (R - rc - 12) / far)[:, None]
    # What still overlaps gets a smaller membrane.
    for _ in range(40):
        ij = cKDTree(Q).query_pairs(2 * R.max() + 4, output_type="ndarray")
        over = R[ij].sum(1) + 4 - np.linalg.norm(Q[ij[:, 0]] - Q[ij[:, 1]], axis=1)
        if over.max() <= 0:
            break
        for (i, j), o in zip(ij[over > 0], over[over > 0]):
            R[i], R[j] = R[i] - o * .52, R[j] - o * .52
    R = np.minimum(R, room(Q) - np.linalg.norm(Q, axis=1))
    off = P - Q
    far = np.linalg.norm(off, axis=1) + 1e-6
    off *= np.minimum(1, np.maximum(0, R - rc - 8) / far)[:, None]
    keep = R > rc + 10
    print(f"{len(d)} cores, {drawn} of them mirrored into the cap; {(~single).sum()} share a granule, {(~inside).sum()} fall outside "
          f"the smoothed outline, {moved} moved in to fit it, {(~keep).sum()} had no room for a membrane")
    P, rc, R, off = Q[keep], rc[keep], R[keep], off[keep]

    np_ = np.argwhere(nucleus).astype(float)
    nc = np_.mean(0)
    pts = np_[nucleus[tuple(np_.astype(int).T)] & ~nd.binary_erosion(nucleus)[tuple(np_.astype(int).T)]]
    ns = M.smooth(M.shell(pts * VOX, nc * VOX, basis), 5)
    share = float((4 / 3 * np.pi * R ** 3).sum() / 1e9 / (cell.sum() * um3))
    out = dict(
        source=dict(dataset="jrc_mus-pancreas-1", title="Mouse pancreatic islet in high glucose, FIB-SEM",
                    url="https://openorganelle.janelia.org/datasets/jrc_mus-pancreas-1", license="CC BY 4.0",
                    cite="Xu et al. 2021 Nature 599:147, doi 10.1038/s41586-021-03992-4", species="mouse beta cell", voxel_nm=[32, 32, 27.2]),
        method="Membrane traced by eye on 12 sections of one cell, nucleus as labeled in the scan, insulin cores and mitochondria "
               "found by brightness and width. One end lies outside the scan and is closed with a drawn cap.",
        fit=dict(overlap=round(float(fit), 3)),
        measured=dict(cell_um3=round(float(cell.sum() * um3)), cell_in_scan_um3=round(float(part.sum() * um3)),
                      nucleus_um3=round(float(nucleus.sum() * um3)), mitochondria_um3=round(float(mito.sum() * um3), 1),
                      mitochondria_share=round(float(mito.sum() / part.sum()), 3), granules_in_scan=int(len(d) - drawn),
                      granules_drawn=int(len(P)), core_diameter_nm=[round(float(d.mean())), round(float(d.std()))],
                      granule_diameter_nm=round(float(2 * R.mean())), granule_share=round(share, 3)),
        grid=[M.LAT, M.LON], surface=surface.round().astype(int).tolist(),
        nucleus=dict(center=local(nc).round().tolist(), surface=ns.round().astype(int).tolist()),
        mitochondria=[dict(p=((basis @ (q - center))).round().tolist(), d=(basis @ x).round(3).tolist(), L=round(length), r=round(rad))
                      for q, x, length, rad in pieces],
        golgi=local(np.array(GOLGI) - [0, Y0, X0]).round().tolist(),
        insulin=np.column_stack([P, R, rc, off]).round().astype(int).tolist())      # x, y, z, membrane radius, core radius, core offset
    path = ROOT / "config/shapes/beta_cell.json"
    path.write_text(json.dumps(out, separators=(",", ":")) + "\n")
    print(out["measured"], len(pieces), "mitochondrion pieces", path.stat().st_size, "bytes")
    if a.check:
        from PIL import Image
        t = []
        for z in (45, 180, 330, 430):
            s = np.repeat(np.clip((g[z] + 1500) / 4000 * 255, 0, 255).astype(np.uint8)[..., None], 3, -1)
            for m, col in ((mito[z], (255, 70, 0)), (cores[z], (0, 220, 255)), (part[z], (255, 220, 0))):
                s[m & ~nd.binary_erosion(m)] = col
            t.append(np.kron(s, np.ones((2, 2, 1), np.uint8)))
        Image.fromarray(np.vstack([np.hstack(t[:2]), np.hstack(t[2:])])).save(Path(a.check) / "beta_segmented.png")


if __name__ == "__main__":
    main()
