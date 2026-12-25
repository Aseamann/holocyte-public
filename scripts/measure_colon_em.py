#!/usr/bin/env python3
"""Measure colon cancer cells in 3D electron microscopy of patient organoids.

    python3 scripts/measure_colon_em.py [--cache data/cache/colon_em]

Writes config/shapes/colon_tumor.json: nucleus and mitochondrion sizes, how much of the tissue each
fills, and microvillus and junction sizes where the labels allow. config/human_colon.toml reads it.

Data: EMPIAR-11380, three FIB-SEM volumes of patient-derived colorectal cancer organoids with expert
labels for nuclei, mitochondria, microvillar actin bundles and cell junctions (D'Imprima et al.
2023, Dev Cell, doi 10.1016/j.devcel.2023.03.001). Voxels are 15 x 15 x 20 nm, binned by 2 in the
archive, so 30 x 30 x 40 nm here.

The volumes are large, so each slice is read over HTTP by range request and binned on the way in; only
the binned copy is kept. Labels are stored as 127 against a background of -128 in signed bytes.

What is not in this data: the cell boundary itself is not labeled, so cell volume and shape are not
measured here. The organoids also grow in gel rather than in a person.
"""
import argparse
import json
import struct
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy import ndimage as nd

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://ftp.ebi.ac.uk/empiar/world_availability/11380/data/"
VOXEL = np.array([40.0, 30.0, 30.0])     # z, y, x in nm, as the archive stores them
LABEL = 127                              # signed byte; background is -128
# Each volume, and how much to bin it. Nuclei and mitochondria are large, so they are read coarsely.
# name -> (bin in x and y, slices read per bin). Nuclei and mitochondria are large, so one slice in
# every bin is enough and reads a quarter of the file; thin structures need every slice.
VOLUMES = {"F107_A1_bin2_nuclei": (4, 1), "F107_A1_bin2_mitos": (4, 1), "F107_A1_bin2_junctions": (2, 2),
           "F107_A1_bin2_actin": (2, 2), "F107_A3_bin2_nuclei": (4, 1), "F107_A3_bin2_mitos": (4, 1)}


def fetch(name: str, lo: int, hi: int) -> bytes:
    for k in range(8):
        try:
            req = urllib.request.Request(BASE + name + ".mrc", headers={
                "Range": f"bytes={lo}-{hi - 1}", "User-Agent": "holocyte-build"})
            return urllib.request.urlopen(req, timeout=180).read()
        except Exception as err:          # the archive drops a connection now and then
            last = err
            time.sleep(4 * k + 2)
    raise last


def volume(name: str, bins: tuple[int, int], cache: Path) -> tuple[np.ndarray, np.ndarray]:
    """The label volume, binned. Returns the share of each binned voxel that is labeled, and its size."""
    bin_xy, per = bins
    f = cache / f"{name}_bin{bin_xy}.npy"
    size = VOXEL * [bin_xy, bin_xy, bin_xy]
    if f.is_file():
        return np.load(f), size
    head = fetch(name, 0, 1024)
    nx, ny, nz, mode = struct.unpack("<4i", head[:16])
    ext = struct.unpack("<i", head[92:96])[0]
    assert mode == 0, (name, mode)
    zs = range(0, nz - bin_xy + 1, bin_xy)
    Y, X = ny // bin_xy * bin_xy, nx // bin_xy * bin_xy
    out = np.zeros((len(zs), Y // bin_xy, X // bin_xy), np.uint8)

    def one(k: int) -> None:
        a = 1024 + ext + zs[k] * nx * ny
        plane = np.zeros((Y // bin_xy, X // bin_xy), np.float32)
        for dz in range(per):          # every slice for thin structures, one for large ones
            raw = fetch(name, a + dz * nx * ny, a + (dz + 1) * nx * ny)
            d = np.frombuffer(raw, np.int8).reshape(ny, nx)[:Y, :X] == LABEL
            plane += d.reshape(Y // bin_xy, bin_xy, X // bin_xy, bin_xy).mean((1, 3))
        out[k] = np.round(plane / per * 255).astype(np.uint8)

    t0 = time.time()
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(one, range(len(zs))))
    cache.mkdir(parents=True, exist_ok=True)
    np.save(f, out)
    print(f"  {name}: {out.shape} at {size.astype(int)} nm in {time.time() - t0:.0f}s", flush=True)
    return out, size


def shapes(mask: np.ndarray, size: np.ndarray, whole_only: bool = True):
    """Each labeled piece as volume, center, axis lengths and the direction of the long axis.

    Pieces touching a face of the volume are dropped: they are cut off, so their size is not theirs.
    """
    lab, n = nd.label(mask, np.ones((3, 3, 3)))
    v = size.prod()
    out = []
    for i, sl in enumerate(nd.find_objects(lab)):
        if sl is None:
            continue
        if whole_only and any(a.start == 0 or a.stop == m for a, m in zip(sl, mask.shape)):
            continue
        m = lab[sl] == i + 1
        pts = np.argwhere(m) * size + [sl[0].start * size[0], sl[1].start * size[1], sl[2].start * size[2]]
        if len(pts) < 8:
            continue
        mid = pts.mean(0)
        ev, vec = np.linalg.eigh((pts - mid).T @ (pts - mid) / len(pts))
        # Axis lengths of the ellipsoid with this spread: a solid ellipsoid of semi-axis a has
        # variance a^2/5 along it, so the full axis is 2 * sqrt(5 * variance).
        axes = 2 * np.sqrt(5 * np.maximum(ev, 0))[::-1]
        cut = any(a.start == 0 or a.stop == n for a, n in zip(sl, mask.shape))
        out.append({"volume_nm3": float(m.sum() * v), "center_nm": [float(x) for x in mid],
                    "axes_nm": [float(x) for x in axes], "long_axis": [float(x) for x in vec[:, -1]],
                    "whole": not cut})
    return out


def pieces(mask: np.ndarray, size: np.ndarray, whole_only: bool = True):
    """The same, as (volume, axis lengths) pairs."""
    return [(p["volume_nm3"], np.array(p["axes_nm"])) for p in shapes(mask, size, whole_only)]


def imaged(name: str, cache: Path, bin_xy: int = 4, every: int = 14) -> float:
    """Share of the block that was really imaged. The stage moved while the stack was taken, so each
    slice has black corners (-128) with no tissue in them. Counting those as tissue understates every
    share. Only black that reaches the edge of a slice is padding; the open lumens inside are not."""
    f = cache / f"{name}_imaged.json"
    if f.is_file():
        return json.loads(f.read_text())["share"]
    nx, ny, nz, _ = struct.unpack("<4i", fetch(name, 0, 1024)[:16])
    ext = struct.unpack("<i", fetch(name, 0, 1024)[92:96])[0]

    def one(z: int) -> float:
        a = 1024 + ext + z * nx * ny
        d = np.frombuffer(fetch(name, a, a + nx * ny), np.int8).reshape(ny, nx)[:ny // bin_xy * bin_xy, :nx // bin_xy * bin_xy]
        pad = (d == -128).reshape(ny // bin_xy, bin_xy, nx // bin_xy, bin_xy).mean((1, 3)) > .5
        lab, _ = nd.label(pad)
        edge = set(np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])) - {0}
        return 1 - float(np.isin(lab, list(edge)).mean())

    with ThreadPoolExecutor(4) as ex:
        share = float(np.mean(list(ex.map(one, range(5 * bin_xy, nz, every * bin_xy)))))
    f.write_text(json.dumps({"share": share}) + "\n")
    return share


def spread(name, values, unit="nm", scale=1.0):
    v = np.asarray(values, float) * scale
    p = np.percentile(v, [5, 50, 95])
    print(f"  {name}: n {len(v)}, median {p[1]:,.1f} {unit}, 5 to 95% {p[0]:,.1f} to {p[2]:,.1f}", flush=True)
    return {"n": int(len(v)), "median": float(p[1]), "p5": float(p[0]), "p95": float(p[2])}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", type=Path, default=ROOT / "data/cache/colon_em")
    ap.add_argument("--only", nargs="*", help="measure only these volumes")
    a = ap.parse_args()
    names = a.only or list(VOLUMES)
    vols = {}
    for name in names:
        vols[name] = volume(name, VOLUMES[name], a.cache)
    out = {"source": {"archive": "EMPIAR-11380", "paper": "doi 10.1016/j.devcel.2023.03.001",
                      "sample": "patient-derived colorectal cancer organoids, FIB-SEM"},
           "method": "binned label volumes; sizes are the lengths of each piece's principal axes",
           "volumes": {}}
    for name, (vol, size) in vols.items():
        mask = vol > 127
        real = imaged(name.rsplit("_", 1)[0], a.cache)
        share = float(mask.sum() / mask.size / real)
        kind = name.split("_")[-1]
        rec = {"voxel_nm": size.tolist(), "shape": list(vol.shape),
               "share_of_imaged_volume": round(share, 4), "imaged_share_of_block": round(real, 4)}
        print(f"{name}: fills {share:.1%} of the imaged volume", flush=True)
        ps = pieces(mask, size)
        if kind == "nuclei" and ps:
            # Where each nucleus sat, how big it was and which way it pointed. A scene can put one
            # cell around each of these and have the arrangement of a real tumor rather than a guess.
            # Every nucleus in the block, not only the ones that fit inside it. A nucleus the
            # imaging cut off still sat where it sat; its size is taken from the median of the whole
            # ones instead, because what the scan saw of it is only part of it.
            found = shapes(mask, size, whole_only=False)
            whole = [n for n in found if n["whole"]]
            mid = np.median([n["axes_nm"] for n in whole], axis=0).tolist() if whole else None
            for n in found:
                if not n["whole"] and mid:
                    n["axes_nm"] = mid
            rec["nuclei"] = [{k: ([round(x, 1) for x in v] if isinstance(v, list) else
                                  v if isinstance(v, bool) else round(v, 1))
                              for k, v in n.items()} for n in found]
            rec["nuclei_whole"] = len(whole)
            # The largest slice through an ellipsoid holds its two longest axes.
            rec["widest_section_um2"] = spread("widest slice through a nucleus", [
                np.pi / 4 * n["axes_nm"][0] * n["axes_nm"][1] for n in whole], "um2", 1e-6)
            rec["imaged_nm"] = [round(float(a * b), 1) for a, b in zip(vol.shape[::-1], size[::-1])]
        if ps:
            rec["volume_um3"] = spread(f"{kind} volume", [p[0] for p in ps], "um3", 1e-9)
            rec["long_axis_nm"] = spread(f"{kind} long axis", [p[1][0] for p in ps])
            rec["short_axis_nm"] = spread(f"{kind} short axis", [p[1][2] for p in ps])
            rec["whole_pieces"] = len(ps)
        out["volumes"][name] = rec
    # Nucleus and mitochondria together say how much of a cell each takes, with no cell boundary needed:
    # both are measured over the same imaged volume, which is almost entirely cells.
    for tag in ("F107_A1", "F107_A3"):
        n, m = out["volumes"].get(tag + "_bin2_nuclei"), out["volumes"].get(tag + "_bin2_mitos")
        if n and m:
            out.setdefault("per_cell", {})[tag] = {
                "nucleus_share": n["share_of_imaged_volume"],
                "mitochondria_share": m["share_of_imaged_volume"],
                "mitochondria_per_nucleus_volume": round(m["share_of_imaged_volume"] / n["share_of_imaged_volume"], 3)}
    f = ROOT / "config/shapes/colon_tumor.json"
    f.write_text(json.dumps(out, indent=1) + "\n")
    print("wrote", f)


if __name__ == "__main__":
    main()
