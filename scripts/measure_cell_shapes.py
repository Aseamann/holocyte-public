#!/usr/bin/env python3
"""Measure cell and organelle geometry from public volume electron microscopy.

    python3 scripts/measure_cell_shapes.py [tcell fibroblast lung neuron]

Writes config/shapes/<cell>.json, which scene builds read. Needs numpy, scipy, zarr, s3fs and
trimesh, which the scene builder itself does not use. Data: Janelia OpenOrganelle (CC BY 4.0),
NeuroMorpho.org and the NIST 3D cell shape collection (US government work).

A surface is stored as its distance from an interior point in every direction (lat x lon). That
keeps the outline of a cell but not folds that double back, such as an overhanging ruffle.
"""
import json
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage as nd
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
BUCKET = "s3://janelia-cosem-datasets/"
LAT, LON = 48, 96
NIST = "https://isg.nist.gov/deepzoomweb/stemcells3d/scaffolds/"


def volume(path):
    import zarr
    cache = ROOT / "data/cache/openorganelle" / (path.replace("/", "_") + ".npy")
    if not cache.exists():
        store = zarr.storage.FsspecStore.from_url(BUCKET + path, storage_options=dict(anon=True), read_only=True)
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.save(cache, zarr.open_array(store, mode="r", zarr_format=2)[:])
    return np.load(cache)


def grid(lat, lon):
    global LAT, LON
    LAT, LON = lat, lon


def directions():
    """Grid used by the viewer: latitude about the view axis z, longitude in the cut plane."""
    lat = (np.arange(LAT) + .5) / LAT * np.pi - np.pi / 2
    lon = np.arange(LON) / LON * 2 * np.pi
    a, b = np.meshgrid(lat, lon, indexing="ij")
    return np.stack([np.cos(a) * np.cos(b), np.cos(a) * np.sin(b), np.sin(a)], -1)


def smooth(r, degrees):
    """Average over a cone, so rows near the poles are not over-weighted."""
    d = directions().reshape(-1, 3)
    area = np.repeat(np.cos((np.arange(LAT) + .5) / LAT * np.pi - np.pi / 2), LON)
    w = np.exp(-(np.arccos(np.clip(d @ d.T, -1, 1)) / np.radians(degrees)) ** 2 / 2) * area
    v = r.reshape(-1)
    ok = ~np.isnan(v)
    return (w[:, ok] @ v[ok] / w[:, ok].sum(1)).reshape(r.shape)


def outline(mask, center, basis, voxel, crack=300):
    """Distance to the first lasting exit from the mask. Cracks narrower than `crack` nm are ignored."""
    d = directions().reshape(-1, 3) @ basis          # viewer directions in voxel axes
    step = .5
    t = np.arange(0, 1.8 * max(mask.shape), step)[:, None]
    n = max(3, int(crack / voxel / step))
    out = np.zeros(len(d))
    m = mask.astype(np.float32)
    for i in range(0, len(d), 400):
        p = center + d[i:i + 400, None] * t[None]
        v = nd.map_coordinates(m, p.reshape(-1, 3).T, order=1).reshape(-1, len(t)) < .5
        run = nd.uniform_filter1d(v.astype(float), n, axis=1, origin=-(n // 2)) > .97
        out[i:i + 400] = run.argmax(1) * step * voxel
    return out.reshape(LAT, LON)


def shell(points, center, basis, q=70):
    """Radius of a closed envelope given only as surface voxels, which may have gaps."""
    p = (points - center) @ basis.T
    r = np.linalg.norm(p, axis=1)
    near = cKDTree(directions().reshape(-1, 3)).query(p / r[:, None])[1]
    out = np.full(LAT * LON, np.nan)
    for k in np.unique(near):
        out[k] = np.percentile(r[near == k], q)
    return out.reshape(LAT, LON)


def capsules(mask, voxel, longest=1500, smallest=20):
    """Split each connected organelle into straight pieces that follow it."""
    lab, _ = nd.label(mask, np.ones((3, 3, 3)))
    found = []

    def piece(p):
        c = p.mean(0)
        axis = np.linalg.svd(p - c, full_matrices=False)[2][0]
        t = (p - c) @ axis
        off = np.linalg.norm(p - c - t[:, None] * axis, axis=1)
        length = np.ptp(t) + voxel
        radius = np.sqrt(len(p) * voxel ** 3 / (np.pi * max(length, voxel)))
        if len(p) > 2 * smallest and (length > longest or np.percentile(off, 90) > 1.7 * radius):
            cut = np.median(t)
            piece(p[t <= cut])
            piece(p[t > cut])
        elif len(p) >= smallest:
            found.append((c, axis, length, radius))
    for i, s in enumerate(nd.find_objects(lab), 1):
        p = (np.argwhere(lab[s] == i) + [a.start for a in s]) * voxel
        if len(p) >= smallest:
            piece(p)
    return found


def spheres(mask, voxel, smallest=150):
    """Touching round organelles, separated at the peaks of the distance map."""
    d = nd.gaussian_filter(nd.distance_transform_edt(mask), .8) * voxel
    peak = np.argwhere((d == nd.maximum_filter(d, 5)) & (d > smallest))
    out = []
    for p in sorted(peak.tolist(), key=lambda p: -d[tuple(p)]):
        r = d[tuple(p)] + voxel / 2
        q = np.array(p) * voxel
        if all(np.linalg.norm(q - c) > .82 * (r + s) for c, s in out):
            out.append((q, r))
    return out


def seat(cell, face, voxel, reach=3300, patch=700):
    """Choose where the flat molecular region sits: the flattest spot of the given face, with the
    interior point straight below it. Returns that point and the viewer axes (x, up, toward viewer)."""
    soft = nd.gaussian_filter(cell.astype(np.float32), 5)
    grad = np.stack([-nd.sobel(soft, i) for i in range(3)], -1)
    depth = nd.distance_transform_edt(cell) * voxel
    tree = cKDTree(face)
    middle = face.mean(0)
    best = None
    for p in face[np.random.default_rng(1).choice(len(face), min(900, len(face)), False)]:
        n = grad[tuple(p.astype(int))]
        n = n / (np.linalg.norm(n) + 1e-9)
        c = p - n * reach / voxel
        if (c < 0).any() or (c >= cell.shape).any() or abs(n[1]) > .45 or depth[tuple(c.astype(int))] < 1900:
            continue
        near = face[tree.query_ball_point(p, patch / voxel)] - p
        if len(near) < 60:
            continue
        rough = np.abs(near @ n).mean() * voxel
        score = rough + np.linalg.norm(p - middle) * voxel * .02
        if best is None or score < best[0]:
            best = (score, c, n, rough)
    if not best:
        raise ValueError("no flat spot with room below it")
    _, c, y, rough = best
    print(f"  region seat: mean deviation from flat {rough:.0f} nm within {patch} nm")
    z = np.array([0., 1., 0.])
    z = z - (z @ y) * y
    z /= np.linalg.norm(z)
    return c, np.stack([np.cross(y, z), y, z])


def tcell():
    base = "jrc_ctl-id8-2/jrc_ctl-id8-2.zarr/recon-1/labels/inference/{}_seg/s3"
    v = 64.
    cells = volume(base.format("cell"))
    cell = nd.binary_fill_holes(nd.binary_closing(np.pad(cells == 2, 4), iterations=2)[4:-4, 4:-4, 4:-4])
    lab, n = nd.label(cell)
    cell = lab == 1 + np.argmax(nd.sum(cell, lab, range(1, n + 1)))
    near = nd.binary_dilation(cell, iterations=1)
    part = {k: (volume(base.format(k)) > 0) & near for k in ("nucleus", "mito", "lyso", "golgi", "cent")}
    points = {k: np.argwhere(m).astype(float) for k, m in part.items()}
    # The middle of the face pressed against the tumor cell becomes "up", where the molecular
    # region sits. The thin axis of the specimen faces the viewer.
    touching = np.argwhere(cell & (nd.distance_transform_edt(cells != 1) < 3)).astype(float)
    center, basis = seat(cell, touching, v)
    local = lambda p: ((np.asarray(p) - center) @ basis.T) * v  # noqa: E731

    surface = smooth(outline(cell, center, basis, v), 3.2)
    nuc_center = points["nucleus"].mean(0)
    nucleus = smooth(shell(points["nucleus"], nuc_center, basis) * v, 6)
    mitos = capsules(part["mito"], v)
    grans = spheres(part["lyso"], v)
    q = np.argwhere(np.ones(cell.shape, bool))
    q = q[np.random.default_rng(0).choice(len(q), 300000, False)]
    p = (q - center) @ basis.T
    r = np.linalg.norm(p, axis=1) + 1e-9
    k = cKDTree(directions().reshape(-1, 3)).query(p / r[:, None])[1]
    inside, real = r * v < surface.reshape(-1)[k], cell[tuple(q.T)]
    vol = lambda m: round(float(m.sum()) * v ** 3 / 1e9, 1)  # noqa: E731
    return dict(
        source=dict(
            dataset="jrc_ctl-id8-2", title="Killer T cell attacking an ovarian cancer cell, FIB-SEM",
            url="https://openorganelle.janelia.org/datasets/jrc_ctl-id8-2", license="CC BY 4.0",
            cite="Ritter et al. 2022 Science; Xu et al. 2021 Nature",
            species="mouse OT-I cytotoxic T cell", voxel_nm=v),
        method="Radial outline of the segmented cell and nucleus. Mitochondria follow the segmentation as straight "
               "pieces. Lytic granules are spheres at the peaks of its distance map.",
        fit=dict(overlap=round(float((inside & real).sum() / (inside | real).sum()), 3)),
        measured=dict(cell_um3=vol(cell), mitochondria_um3=vol(part["mito"]), granules_um3=vol(part["lyso"]),
                      nucleus_um3=round(float((nucleus ** 3 * np.cos((np.arange(LAT) + .5) / LAT * np.pi - np.pi / 2)[:, None]).sum()
                                              * (np.pi / LAT) * (2 * np.pi / LON) / 3 / 1e9), 1)),
        grid=[LAT, LON], surface=surface.round().astype(int).tolist(),
        nucleus=dict(center=local(nuc_center).round().tolist(), surface=nucleus.round().astype(int).tolist()),
        mitochondria=[dict(p=local(c / v).round().tolist(), d=(basis @ a).round(3).tolist(), L=round(length), r=round(rad))
                      for c, a, length, rad in mitos],
        granules=[dict(p=local(c / v).round().tolist(), r=round(rad)) for c, rad in grans],
        golgi=local(points["golgi"].mean(0)).round().tolist(),
        centrosome=local(points["cent"].mean(0)).round().tolist())


def nist_mesh(path):
    """One mesh from NIST's public 3D viewer, in micrometers."""
    import time
    import urllib.parse
    import urllib.request
    import trimesh
    f = ROOT / "data/cache/nist" / path.replace("/", "_").replace(" ", "_")
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        q = urllib.request.Request(NIST + urllib.parse.quote(path), headers={"User-Agent": "holocyte-build"})
        f.write_bytes(urllib.request.urlopen(q, timeout=60).read())
        time.sleep(.5)
    return trimesh.load(f, process=True)


def solid(mesh, origin, basis, pitch):
    """Filled voxels of a watertight mesh in viewer axes, and the position of voxel zero."""
    m = mesh.copy()
    m.vertices = (np.asarray(m.vertices) - origin) @ basis.T
    v = m.voxelized(pitch).fill()
    return np.pad(v.matrix, 3), np.asarray(v.translation) - 3 * pitch


# Cells whose volume, area and three extents all sit closest to the median of about 100 cells.
TYPICAL = [("CollagenGel", n) for n in (
    "050214_SJF_Collagen Gel_1d_63x_06", "050514_SJF_Collagen Gel_1d_63x_02", "041014_SJF_Collagen Gel_1d_63x_01",
    "042314_SJF_Collagen Gel_1d_63x_11", "041414_SJF_Collagen Gel_1d_63x_11", "050514_SJF_Collagen Gel_1d_63x_04")] + [
    ("CollagenFibril", n) for n in (
        "011514_SJF_Coll Fib_1d_63x_06", "042114_SJF_Collagen Fibrils_1d_63x_12", "010914_SJF_Coll_Fibrils_1d_63x_2_06",
        "011514_SJF_Coll Fib_1d_63x_02", "042114_SJF_Collagen Fibrils_1d_63x_03", "010914_SJF_Coll_Fibrils_1d_63x_01")]


# Highest overlap between the segmented cell and its stored outline when all of TYPICAL were compared.
PICKED = [("CollagenFibril", "011514_SJF_Coll Fib_1d_63x_06")]


def fibroblast(candidates=None):
    grid(64, 128)
    tree = cKDTree(directions().reshape(-1, 3))
    best = None
    for group, name in candidates or PICKED:
        cell = nist_mesh(f"{group}_actin/{name}/down4.obj")
        nuc = nist_mesh(f"{group}_nucleus/{name}/down4.obj")
        p = np.asarray(cell.vertices)
        origin = p.mean(0)
        u = np.linalg.svd(p - origin, full_matrices=False)[2]        # long, middle, thin
        basis = np.stack([u[0], u[2], np.cross(u[0], u[2])])
        size = np.ptp((p - origin) @ basis.T, axis=0)
        # Work in a frame stretched so the spindle is roughly round. Equal angles then sample the
        # tips as well as the middle. The viewer undoes the same scale.
        scale = size / 2
        squash = basis / scale[:, None]
        pitch = .022
        mask, zero = solid(cell, origin, squash, pitch)
        lab, k = nd.label(mask)
        mask = nd.binary_closing(lab == 1 + np.argmax(nd.sum(mask, lab, range(1, k + 1))), iterations=1)
        nc = ((np.asarray(nuc.vertices).mean(0) - origin) @ basis.T)
        depth = nd.distance_transform_edt(mask)
        q = np.argwhere(np.ones(mask.shape, bool))
        q = q[np.random.default_rng(0).choice(len(q), min(len(q), 150000), False)]
        inside = mask[tuple(q.T)]
        cand = np.argwhere(depth > .6 * depth.max()) * pitch + zero
        cand = cand[np.abs(cand[:, 0] * scale[0] - nc[0]) > 11]      # clear of the nucleus
        if not len(cand):
            continue
        for c in cand[np.random.default_rng(3).choice(len(cand), min(16, len(cand)), False)]:
            r = smooth(outline(mask, (c - zero) / pitch, np.eye(3), pitch, crack=.05), 2.2)
            d = q * pitch + zero - c
            rr = np.linalg.norm(d, axis=1) + 1e-9
            fit = rr < r.reshape(-1)[tree.query(d / rr[:, None])[1]]
            overlap = (fit & inside).sum() / (fit | inside).sum()
            up = r[LAT // 2 - 1:LAT // 2 + 1, LON // 4 - 5:LON // 4 + 6]
            score = overlap - .1 * np.ptp(up) / up.mean()
            if best is None or score > best[0]:
                best = (score, group, name, c * scale, r, overlap, float(mask.sum()) * pitch ** 3 * scale.prod(), size, scale, nuc, basis, origin)
        print(f"  {name}: best overlap so far {best[5]:.3f}", flush=True)
    _, group, name, c, r, overlap, volume_um3, size, scale, nuc, basis, origin = best
    print("  chosen", name)
    nmask, nzero = solid(nuc, origin, basis, .4)
    center = np.argwhere(nmask).mean(0) * .4 + nzero
    n = smooth(outline(nmask, (center - nzero) / .4, np.eye(3), .4, crack=1.), 7)
    # Blur along the optical axis swells both channels. Keep cytoplasm between the two surfaces.
    d = directions().reshape(-1, 3)
    flat = n.reshape(-1).copy()
    for _ in range(60):
        w = (d * (flat[:, None] + .9) + center - c) / scale
        l = np.linalg.norm(w, axis=1)
        tight = l > r.reshape(-1)[tree.query(w / l[:, None])[1]]
        if not tight.any():
            break
        flat[tight] *= .96
    n = smooth(flat.reshape(LAT, LON), 5)
    nm = lambda v: (np.asarray(v) * 1000).round().astype(int).tolist()  # noqa: E731
    print("  size um", size.round(1), "nucleus um3 before fitting", round(float(nmask.sum() * .4 ** 3)))
    return dict(
        source=dict(dataset=name, title="Human bone marrow stromal cell in collagen, confocal microscopy",
                    url="https://isg.nist.gov/deepzoomweb/data/stemcellmaterialinteractions", license="US government work",
                    cite="Florczyk et al. 2017 Biomedical Materials; Simon et al., NIST",
                    species="primary human stromal cell, a close relative of the dermal fibroblast", voxel_nm=[240, 240, 713]),
        method=f"Radial outline of NIST's segmented actin and nucleus channels. Chosen among the cells closest to the "
               f"median volume, area and extents of their group ({group}).",
        fit=dict(overlap=round(float(overlap), 3)),
        measured=dict(cell_um3=round(volume_um3), size_um=size.round(1).tolist()),
        grid=[LAT, LON], scale=scale.round(3).tolist(), surface=nm(r),     # surface is in nm once each axis is multiplied by scale
        nucleus=dict(center=nm(center - c), surface=nm(n)))


def lung():
    """Nucleus of one ciliated cell and its depth below the airway surface. Neighboring cells
    interlock and are not segmented, so the side walls stay a drawing."""
    v = 128.
    nuclei = volume("jrc_hum-airway-14953vc/jrc_hum-airway-14953vc.zarr/recon-1/labels/inference/segmentations/nucleus/s0")
    em = volume("jrc_hum-airway-14953vc/jrc_hum-airway-14953vc.zarr/recon-1/em/fibsem-uint8/s4")
    seed = (485, 402, 1308)          # a ciliated cell seen in section, nucleus free of its neighbors
    label = nuclei[seed]
    if not label:
        raise ValueError("no nucleus at the chosen position")
    pts = np.argwhere(nuclei == label).astype(float)
    c = pts.mean(0)
    # Tissue is darker than the empty resin of the airway. The first lasting bright run is outside.
    block = nd.gaussian_filter(em[int(c[0]) - 12:int(c[0]) + 13, int(c[1]) - 12:int(c[1]) + 13].astype(float), (3, 3, 2)).mean((0, 1))
    bright = np.percentile(block[-300:-60], 50)
    dark = np.percentile(block[int(c[2]):int(c[2]) + 60], 50)
    outside = nd.uniform_filter1d((block > (bright + dark) / 2).astype(float), 9) > .9
    top = int(c[2]) + int(np.argmax(outside[int(c[2]):]))
    basis = np.array([[1., 0, 0], [0, 0, 1.], [0, -1., 0]])       # x, up toward the airway, toward the viewer
    mask = np.pad(nuclei[tuple(slice(int(a) - 1, int(b) + 2) for a, b in zip(pts.min(0), pts.max(0)))] == label, 2)
    r = smooth(outline(mask, np.argwhere(mask).mean(0), basis, v, crack=500), 4)
    return dict(
        source=dict(dataset="jrc_hum-airway-14953vc", title="Human airway wall, FIB-SEM",
                    url="https://openorganelle.janelia.org/datasets/jrc_hum-airway-14953vc", license="CC BY 4.0",
                    species="human", voxel_nm=v),
        method="Nucleus outline and its depth below the airway surface from one ciliated cell. Side walls are drawn.",
        fit=dict(overlap=None),
        measured=dict(nucleus_um3=round(len(pts) * v ** 3 / 1e9, 1), nucleus_depth_um=round((top - c[2]) * v / 1000, 2),
                      nucleus_size_um=[round(float(np.ptp(pts @ b) * v / 1000), 1) for b in basis]),
        grid=[LAT, LON], nucleus=dict(surface=r.round().astype(int).tolist(), depth=round((top - c[2]) * v)))


def neuron():
    """Dendrites of two human CA1 pyramidal neurons (NeuroMorpho.org), out to 75 um from the soma."""
    import ssl
    import urllib.parse
    import urllib.request
    names = ["5-human-hcca1-idab1-porta5-cel11-soma-corr1-7z", "12-human-hcca1-idab1-porta5-sec1-cel9-soma-corr1-7z"]
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE       # the archive's certificate chain is incomplete
    cells = []
    for name in names:
        f = ROOT / "data/cache/neuromorpho" / f"{name}.swc"
        if not f.exists():
            f.parent.mkdir(parents=True, exist_ok=True)
            u = "https://neuromorpho.org/dableFiles/defelipe/CNG%20version/" + urllib.parse.quote(name) + ".CNG.swc"
            f.write_bytes(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "holocyte-build"}), timeout=60, context=ctx).read())
        rows = [r.split() for r in f.read_text(errors="ignore").splitlines() if r.strip() and not r.startswith("#")]
        node = {int(r[0]): (int(r[1]), np.array(r[2:5], float), float(r[5]), int(r[6])) for r in rows}
        soma = np.mean([v[1] for v in node.values() if v[0] == 1], axis=0)
        kids = {}
        for i, v in node.items():
            kids.setdefault(v[3], []).append(i)
        # The thickest far-reaching apical branch gives the cell's axis.
        apical = np.array([v[1] - soma for v in node.values() if v[0] == 4] or [v[1] - soma for v in node.values() if v[0] == 3])
        up = apical.mean(0) / np.linalg.norm(apical.mean(0))
        flat = np.linalg.svd(np.array([v[1] - soma for v in node.values()]), full_matrices=False)[2]
        z = flat[2] - (flat[2] @ up) * up
        z /= np.linalg.norm(z)
        basis = np.stack([np.cross(up, z), up, z])
        branches = []

        def follow(i, path):
            while True:
                kind, p, r, _ = node[i]
                q = basis @ (p - soma)
                if np.linalg.norm(q) > 75:
                    break
                if kind in (3, 4):
                    path.append([*q.round(2).tolist(), round(r, 3)])
                nxt = kids.get(i, [])
                if len(nxt) != 1:
                    for k in nxt:
                        follow(k, [path[-1]] if path else [])
                    break
                i = nxt[0]
            if len(path) > 1:
                branches.append(path)
        sys.setrecursionlimit(20000)
        for i in kids.get(-1, []):
            follow(i, [])
        length = sum(np.linalg.norm(np.diff(np.array(b)[:, :3], axis=0), axis=1).sum() for b in branches)
        print(f"  {name}: {len(branches)} branches, {length:.0f} um of dendrite within 75 um")
        cells.append(dict(name=name, branches=branches))
    return dict(
        source=dict(dataset=", ".join(names), title="Human hippocampal CA1 pyramidal neurons, intracellular injection and confocal microscopy",
                    url="https://neuromorpho.org", license="NeuroMorpho.Org, cite the archive and the paper",
                    cite="Benavides-Piccione et al. 2020 Cereb Cortex 30:730; Ascoli et al. 2007 J Neurosci", species="human, adult"),
        method="Traced dendrites with their measured thickness, cut 75 um from the soma.",
        fit=dict(overlap=None), measured=dict(dendrites=[len(c["branches"]) for c in cells]), cells=cells)


if __name__ == "__main__":
    for name in sys.argv[1:] or ["tcell", "fibroblast", "lung", "neuron"]:
        grid(48, 96)
        out = globals()[name]()
        path = ROOT / "config/shapes" / f"{name}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(out, separators=(",", ":")) + "\n")
        print(name, out["fit"], out["measured"], {k: len(out[k]) for k in ("mitochondria", "granules") if k in out},
              path.stat().st_size, "bytes")
