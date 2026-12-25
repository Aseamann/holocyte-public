#!/usr/bin/env python3
"""Make the pictures of real cells on the evidence pages, from the public scans themselves.

    python3 scripts/evidence_scans.py [tcell lung mpneumoniae ecoli neuron plant fibroblast rbc beta_cell tmaritima]

Reads [[scan]] entries in config/evidence/<cell>.toml and writes viewer/evidence/<cell>/. Only the slices
a picture needs are downloaded. Each picture gets a scale bar computed from the scan's own pixel size.
Needs numpy, scipy, pillow, zarr and s3fs, and trimesh for the skin cell. Nothing is retouched: slices
are averaged, cropped, turned and stretched in contrast, and the page says so.
"""
import struct
import sys
import tomllib
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage as nd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import measure_cell_shapes as shapes  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data/cache/evidence"
FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/System/Library/Fonts/Helvetica.ttc")
PORTAL = "https://files.cryoetdataportal.cziscience.com/"

MODES = {0: "i1", 1: "<i2", 2: "<f4", 6: "<u2", 12: "<f2"}      # how an MRC file stores a pixel


def fetch(url, a, b):
    """Bytes a to b of a file, kept on disk so a picture can be redone without the network."""
    f = CACHE / f"{url.rsplit('/', 1)[1]}_{a}_{b}"
    if not f.exists():
        q = urllib.request.Request(url, headers={"User-Agent": "holocyte-build", "Range": f"bytes={a}-{b}"})
        raw = urllib.request.urlopen(q, timeout=180).read()
        if len(raw) != b - a + 1:
            raise ValueError(f"{url}: asked for {b - a + 1} bytes, got {len(raw)}")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(raw)
    return f.read_bytes()


def tomogram(s):
    """Average of a few neighboring slices of a CryoET Data Portal volume, and its pixel size in nm."""
    url = PORTAL + s["file"]
    head = fetch(url, 0, 1023)
    nx, ny, nz, mode = struct.unpack("<4i", head[:16])
    skip = 1024 + struct.unpack("<i", head[92:96])[0]
    kind = np.dtype(MODES[mode])
    n, size = s.get("slices", 7), nx * ny * kind.itemsize
    first = int(s.get("depth", .5) * nz) - n // 2
    raw = fetch(url, skip + size * first, skip + size * (first + n) - 1)
    im = np.frombuffer(raw, kind).reshape(n, ny, nx).astype("f4").mean(0)
    return im[::-1], s["voxel_nm"]            # row 0 of an MRC slice is its bottom edge


def leveled(vol, n):
    """The sample often lies tilted in its scan, so a flat slice leaves it. Follow the sample instead: at each
    height in the picture find the depth with the most detail, fit a straight plane, and cut along that."""
    nz, ny, nx = vol.shape
    fine = vol[:, :, nx // 5:-nx // 5]
    detail = np.stack([(np.abs(np.diff(a, axis=1)).mean(1)) for a in fine])        # depth by height
    detail = nd.gaussian_filter(detail, (4, 8))
    rows = np.arange(ny // 8, ny - ny // 8)
    w = np.clip(detail[:, rows] - np.percentile(detail[:, rows], 60, axis=0), 0, None)
    mid = (w * np.arange(nz)[:, None]).sum(0) / w.sum(0)
    a, b = np.polyfit(rows, mid, 1)
    print(f"  the sample tilts by {np.degrees(np.arctan(a)):.1f} degrees")
    y, x = np.mgrid[:ny, :nx].astype("f4")
    return np.mean([nd.map_coordinates(vol, [a * y + b + k - n // 2, y, x], order=1, mode="nearest") for k in range(n)], axis=0)


def emdb(s):
    """The same from a packed EMDB map. It has to be read from the start, so the slices are kept."""
    import gzip
    e, n = s["entry"], s.get("slices", 7)
    f = CACHE / f"emd_{e}_{s.get('depth', .5)}_{n}{'_level' if s.get('level_out') else ''}.npy"
    if not f.exists():
        import subprocess
        packed = CACHE / f"emd_{e}.map.gz"
        packed.parent.mkdir(parents=True, exist_ok=True)
        get = ["curl", "-fsSL", "-C", "-", "-o", packed, f"https://ftp.ebi.ac.uk/pub/databases/emdb/structures/EMD-{e}/map/emd_{e}.map.gz"]
        for _ in range(60):                   # the server drops long downloads, so carry on where it stopped
            if subprocess.run(get).returncode == 0:
                break
        else:
            raise OSError(f"EMD-{e} could not be downloaded")
        with gzip.open(packed) as z:
            head = z.read(1024)
            nx, ny, nz, mode = struct.unpack("<4i", head[:16])
            kind = np.dtype(MODES[mode])
            size, left = nx * ny * kind.itemsize, struct.unpack("<i", head[92:96])[0]
            if s.get("level_out"):
                z.seek(1024 + left)
                im = leveled(np.stack([np.frombuffer(z.read(size), kind).reshape(ny, nx).astype("f4") for _ in range(nz)]), n)
                np.save(f, im)
                packed.unlink()
                return im[::-1], s["voxel_nm"]
            z.seek(1024 + left + size * (int(s.get("depth", .5) * nz) - n // 2))
            im = np.frombuffer(z.read(size * n), kind).reshape(n, ny, nx).astype("f4").mean(0)
        np.save(f, im)
        packed.unlink()                       # 1.5 GB, and one slab is all that is used
    return np.load(f)[::-1], s["voxel_nm"]


def plane(path, level, base_nm, center_nm, right, up, width, height, step):
    """One flat picture through a zarr volume, at any angle. Lengths in nm."""
    import zarr
    store = zarr.storage.FsspecStore.from_url(shapes.BUCKET + path + f"/s{level}", storage_options=dict(anon=True), read_only=True)
    vol = zarr.open_array(store, mode="r", zarr_format=2)
    v = base_nm * 2 ** level
    x = (np.arange(round(width / step)) + .5) * step - width / 2
    y = height / 2 - (np.arange(round(height / step)) + .5) * step
    p = (center_nm + x[None, :, None] * right + y[:, None, None] * up) / v - .5 + .5 / 2 ** level
    out = np.full(p.shape[:2], np.nan, "f4")
    inside = ((p >= 0) & (p < np.array(vol.shape) - 1)).all(-1)
    box = (p // 64).astype(int)
    keys = np.unique(box[inside], axis=0)

    def one(k):
        lo = k * 64
        block = vol[tuple(slice(a, min(a + 66, n)) for a, n in zip(lo, vol.shape))].astype("f4")
        m = inside & (box == k).all(-1)
        return m, nd.map_coordinates(block, (p[m] - lo).T, order=1, mode="nearest")
    with ThreadPoolExecutor(16) as pool:
        for m, val in pool.map(one, keys):
            out[m] = val
    return out


def tcell_plane(s):
    """The killer T cell, cut where the model is cut. The outline drawn on it is the one the model uses."""
    base = "jrc_ctl-id8-2/jrc_ctl-id8-2.zarr/recon-1/labels/inference/{}_seg/s3"
    v = 64.
    cells = shapes.volume(base.format("cell"))
    cell = nd.binary_fill_holes(nd.binary_closing(np.pad(cells == 2, 4), iterations=2)[4:-4, 4:-4, 4:-4])
    lab, n = nd.label(cell)
    cell = lab == 1 + np.argmax(nd.sum(cell, lab, range(1, n + 1)))
    touching = np.argwhere(cell & (nd.distance_transform_edt(cells != 1) < 3)).astype(float)
    center, basis = shapes.seat(cell, touching, v)
    cx, cy, cz = s["center"]
    mid = (center + .5) * v + cx * basis[0] + cy * basis[1] + cz * basis[2]
    im = plane("jrc_ctl-id8-2/jrc_ctl-id8-2.zarr/recon-1/em/fibsem-uint8", 1, 8., mid, basis[0], basis[1],
               s["field"], s["field"], s["step"])
    return im, s["step"]


def beta_plane(s):
    """The beta cell, cut where the model is cut. `center` is measured from the middle of the cell, as the model is."""
    import gzip
    import json
    import measure_beta_em as beta
    keep = CACHE / "beta_seat.npz"
    if not keep.exists():
        shapes.grid(48, 96)
        center, basis, _, _ = beta.seat(beta.traced())
        keep.parent.mkdir(parents=True, exist_ok=True)
        np.savez(keep, center=center, basis=basis)
    seat = np.load(keep)
    basis, level = seat["basis"], s.get("level", 3)
    base, v = beta.VOX / 8, beta.VOX / 8 * 2 ** level                # z y x
    first = seat["center"] + [-beta.CAP, beta.Y0, beta.X0] * beta.VOX       # the tracing holds a drawn cap and a crop of the scan
    n = round(s["field"] / s["step"])
    x = (np.arange(n) + .5) * s["step"] - s["field"] / 2
    mid = first + np.array(s["center"]) @ basis
    p = mid + x[None, :, None] * basis[0] + x[::-1][:, None, None] * basis[1]
    p = (p + (3.5 - (2 ** level - 1) / 2) * base) / v
    u = f"{beta.BASE}.n5/em/fibsem-uint16/s{level}/"
    a = json.loads(beta.get(u + "attributes.json"))
    shape, b = np.array(a["dimensions"][::-1]), a["blockSize"][0]
    out = np.full(p.shape[:2], np.nan, "f4")
    q = np.round(p).astype(int)
    inside = ((q >= 0) & (q < shape)).all(-1)

    def one(k):
        f = CACHE / f"beta_s{level}_{k[0]}_{k[1]}_{k[2]}"
        if not f.exists():
            f.write_bytes(beta.get(f"{u}{k[2]}/{k[1]}/{k[0]}") or b"")
        d = f.read_bytes()
        m = inside & (q // b == k).all(-1)
        if not d:
            return m, 0
        m3 = struct.unpack(">H", d[2:4])[0]
        size = struct.unpack(f">{m3}I", d[4:4 + 4 * m3])
        block = np.frombuffer(gzip.decompress(d[4 + 4 * m3:]), ">u2").reshape(size[::-1])
        return m, block[tuple((q[m] - np.array(k) * b).T)]
    with ThreadPoolExecutor(16) as pool:
        for m, val in pool.map(one, np.unique(q[inside] // b, axis=0)):
            out[m] = val
    out[out == 0] = np.nan
    return out, s["step"]


def airway(s):
    """The ciliated cell whose nucleus the model carries, cut upright through the middle of that nucleus."""
    c = np.array(s["nucleus"], float)
    mid = (c + .5) * 128. + np.array([s["center"][0], 0, s["center"][1]])
    im = plane("jrc_hum-airway-14953vc/jrc_hum-airway-14953vc.zarr/recon-1/em/fibsem-uint8", s.get("level", 2), 8., mid,
               np.array([1., 0, 0]), np.array([0, 0, 1.]), s["field"], s["field"], s["step"])
    return im, s["step"]


def skin(s):
    """NIST's outline of a real cell, seen from above and shaded, with its nucleus in blue."""
    group, name = shapes.PICKED[0]
    cell, nuc = (shapes.nist_mesh(f"{group}_{part}/{name}/down4.obj") for part in ("actin", "nucleus"))
    p = np.asarray(cell.vertices)
    origin = p.mean(0)
    u = np.linalg.svd(p - origin, full_matrices=False)[2]
    basis = np.stack([u[0], u[2], np.cross(u[0], u[2])])          # the axes the model uses
    box = (p - origin) @ basis.T
    mid = (box.max(0) + box.min(0)) / 2
    w, h = 1500, round(1500 * s["height"] / s["field"])
    k = w / s["field"] * 1000                                     # pixels per um
    rng = np.random.default_rng(0)
    out = np.full((h, w, 3), (14, 18, 30), float)
    for mesh, color, clear in ((cell, (226, 205, 170), 1.), (nuc, (96, 120, 214), .62)):
        tri = (np.asarray(mesh.triangles).reshape(-1, 3) - origin) @ basis.T
        tri = tri.reshape(-1, 3, 3) - mid
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        area = np.linalg.norm(n, axis=1)
        pick = rng.choice(len(tri), 6_000_000, p=area / area.sum())
        a, b = np.sqrt(rng.random(len(pick))), rng.random(len(pick))
        q = tri[pick, 0] * (1 - a)[:, None] + tri[pick, 1] * (a * (1 - b))[:, None] + tri[pick, 2] * (a * b)[:, None]
        n = n[pick] / area[pick, None]
        n *= np.sign(n[:, 1:2] + 1e-9)                            # seen from above
        light = .35 + .65 * np.clip(n @ (np.array([-.45, .75, -.48])), 0, 1)
        x, y = (w / 2 + q[:, 0] * k).astype(int), (h / 2 + q[:, 2] * k).astype(int)
        ok = (x >= 0) & (x < w) & (y >= 0) & (y < h)
        order = np.argsort(q[ok, 1])                              # highest point drawn last
        shade = np.zeros((h, w))
        shade[y[ok][order], x[ok][order]] = light[ok][order]
        hit = shade > 0
        shade = nd.gaussian_filter(shade, 1.2) / np.maximum(nd.gaussian_filter(hit.astype(float), 1.2), 1e-6)
        out[hit] = out[hit] * (1 - clear) + clear * shade[hit][:, None] * color
    return Image.fromarray(np.clip(out, 0, 255).astype("u1")).resize((1000, round(1000 * h / w)), Image.LANCZOS), s["field"]


def trace(s):
    """A traced human neuron. The part near the cell body, which the model uses, is colored."""
    rows = [r.split() for r in (ROOT / "data/cache/neuromorpho" / s["file"]).read_text(errors="ignore").splitlines()]
    node = {int(r[0]): (int(r[1]), np.array(r[2:5], float), float(r[5]), int(r[6])) for r in rows if r and r[0][0] != "#"}
    p = np.array([v[1] for v in node.values()])
    soma = np.mean([v[1] for v in node.values() if v[0] == 1], axis=0)
    apical = np.array([v[1] - soma for v in node.values() if v[0] == 4])
    up = apical.mean(0) / np.linalg.norm(apical.mean(0))
    z = np.linalg.svd(p - soma, full_matrices=False)[2][2]
    z = z - (z @ up) * up
    basis = np.stack([np.cross(up, z / np.linalg.norm(z)), up])
    flat = (p - soma) @ basis.T
    mid, field = (flat.max(0) + flat.min(0)) / 2, s["field"] / 1000
    im = Image.new("RGB", (3000, 3000), (14, 18, 30))
    d, k = ImageDraw.Draw(im), 3000 / field
    at = lambda q: (1500 + (basis[0] @ (q - soma) - mid[0]) * k, 1500 - (basis[1] @ (q - soma) - mid[1]) * k)  # noqa: E731
    for kind, q, r, parent in node.values():
        if parent in node:
            near = np.linalg.norm(q - soma) < s["near_um"]
            d.line([at(node[parent][1]), at(q)], fill=(84, 214, 178) if near else (150, 158, 178),
                   width=max(3, round(2 * r * k)), joint="curve")
    r = np.mean([v[2] for v in node.values() if v[0] == 1])
    x, y = at(soma)
    d.ellipse((x - r * k, y - r * k, x + r * k, y + r * k), fill=(84, 214, 178))
    return im.resize((1000, 1000), Image.LANCZOS), s["field"]


def photo(s):
    """A finished picture from someone else's page, only resized. It has no scale of its own."""
    f = CACHE / s["url"].rsplit("/", 1)[1]
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(urllib.request.urlopen(urllib.request.Request(s["url"], headers={"User-Agent": "holocyte-build/1.0"}), timeout=60).read())
    im = Image.open(f).convert("RGB")
    if "box" in s:
        im = im.crop(s["box"])
    return im.resize((1000, round(1000 * im.height / im.width)), Image.LANCZOS), None


def bar(im, field, nm, label):
    """Scale bar, sized from the real width of the picture."""
    im = im.convert("RGB")
    d, (w, h) = ImageDraw.Draw(im), im.size
    k = w / 1000
    font = next((ImageFont.truetype(f, 26 * k) for f in FONTS if Path(f).exists()), None) or ImageFont.load_default(26 * k)
    length, text = w * nm / field, d.textlength(label, font=font)
    x = w - 28 * k - max(length, text) / 2
    half = max(length, text) / 2 + 12 * k
    d.rounded_rectangle((x - half, h - 76 * k, x + half, h - 14 * k), 8 * k, fill=(8, 12, 24))
    d.rectangle((x - length / 2, h - 30 * k, x + length / 2, h - 24 * k), fill="white")
    d.text((x - text / 2, h - 70 * k), label, font=font, fill="white")
    return im


def finish(im, nm, s, out):
    """Crop, contrast, size, scale bar."""
    if isinstance(im, Image.Image):           # already drawn, and nm is the width of the whole picture
        (bar(im, nm, *s["bar"]) if nm else im).save(out, quality=86)
        print(out.relative_to(ROOT))
        return
    if s.get("angle"):
        im = nd.rotate(im, s["angle"], reshape=False, order=1, mode="reflect")
    if s.get("turn"):
        im = np.rot90(im, s["turn"])
    if "crop" in s:                           # x, y of the middle and the width, as shares of the picture
        x, y, w = (np.array(s["crop"]) * im.shape[1]).astype(int)
        im = im[max(0, y - w // 2):y + w // 2, max(0, x - w // 2):x + w // 2]
    if s.get("smooth"):
        im = nd.gaussian_filter(im, s["smooth"] / nm)
    ok = im[np.isfinite(im)]
    lo, hi = np.percentile(ok, s.get("contrast", (1, 99)))
    g = np.clip((im - lo) / (hi - lo), 0, 1)
    if s.get("invert"):
        g = 1 - g
    pic = Image.fromarray((np.nan_to_num(g) * 255).astype("u1"))          # black where nothing was scanned
    field = im.shape[1] * nm
    pic = pic.resize((1000, round(1000 * im.shape[0] / im.shape[1])), Image.LANCZOS)
    bar(pic, field, *s["bar"]).save(out, quality=86)
    print(f"{out.relative_to(ROOT)}: {field:.0f} nm across")


KINDS = dict(tomogram=tomogram, emdb=emdb, tcell_plane=tcell_plane, beta_plane=beta_plane, airway=airway, skin=skin, trace=trace, photo=photo)

if __name__ == "__main__":
    for f in sorted((ROOT / "config/evidence").glob("*.toml")):
        if sys.argv[1:] and f.stem not in sys.argv[1:]:
            continue
        folder = ROOT / "viewer/evidence" / f.stem
        folder.mkdir(parents=True, exist_ok=True)
        for s in tomllib.loads(f.read_text()).get("scan", []):
            finish(*KINDS[s["kind"]](s), s, folder / s["out"])
