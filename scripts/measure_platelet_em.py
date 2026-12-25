#!/usr/bin/env python3
"""Measure canals and dense granule cores in hand-labeled scans of real platelets.

    pip install scipy scikit-image pillow
    python scripts/measure_platelet_em.py path/to/platelet_data

The data is the "platelet_data" archive linked from https://leapmanlab.github.io/dense-cell/ (serial
block-face SEM, Guay et al. 2021, doi 10.1038/s41598-021-81590-0). It is not part of this repo. Voxels are
50 x 10 x 10 nm as published. holocyte/platelet.py is fitted to what this prints.

Two things to know. The files number alpha granules 3 and canals 4, the reverse of the paper's text: label 4
lies on the clear holes and is brighter than cytoplasm, label 3 on the dark round granules. And granules here
are about 1.5 times larger than the same lab's 30-platelet average (Pokrovskaya et al. 2020), so canal width
is carried over as a share of alpha granule diameter.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as nd
from skimage.measure import label, regionprops

VOXEL = np.array([50.0, 10.0, 10.0])
ALPHA, CANAL, RIM, CORE = 3, 4, 5, 6


def stack(path: Path) -> np.ndarray:
    im = Image.open(path)
    out = []
    for i in range(im.n_frames):
        im.seek(i)
        out.append(np.array(im))
    return np.stack(out)


def spread(name: str, values, unit: str = "nm") -> None:
    p = np.percentile(values, [5, 25, 50, 75, 95])
    print(f"  {name}: n {len(values)}, median {p[2]:.2f} {unit}, middle half {p[1]:.2f} to {p[3]:.2f}, 5 to 95% {p[0]:.2f} to {p[4]:.2f}")


def whole(mask: np.ndarray, near: int = 1):
    """Connected pieces that do not touch the edge of the volume."""
    lab, _ = nd.label(mask, np.ones((3, 3, 3)) if near == 3 else None)
    for i, sl in enumerate(nd.find_objects(lab)):
        if not any(a.start == 0 or a.stop == n for a, n in zip(sl, mask.shape)):
            yield sl, lab[sl] == i + 1


def main(folder: Path) -> None:
    cores = []
    for part in ("train", "eval", "test"):
        L, I = stack(folder / f"{part}-labels.tif"), stack(folder / f"{part}-images.tif").astype(float)
        print(part, L.shape, "brightness against cytoplasm: canal %+.0f, alpha granule %+.0f" % (
            I[L == CANAL].mean() - I[L == 1].mean(), I[L == ALPHA].mean() - I[L == 1].mean()))
        v = VOXEL.prod()
        d = np.array([2 * (m.sum() * v * 3 / 4 / np.pi) ** (1 / 3) for _, m in whole(L == ALPHA)])
        spread("alpha granule diameter", d[d > 120])
        short, shape = [], []
        for s in L:
            for r in regionprops(label(s == CANAL)):
                y0, x0, y1, x1 = r.bbox
                if r.area >= 8 and y0 and x0 and y1 < s.shape[0] and x1 < s.shape[1]:
                    short.append(r.axis_minor_length * VOXEL[1])
                    shape.append(r.axis_major_length / max(1, r.axis_minor_length))
        spread("canal section, short axis", short)
        spread("canal section, length over width", shape, "")
        for sl, m in whole(np.isin(L, (RIM, CORE)), 3):
            if m.sum() * v < 5e5:
                continue
            c = m & (L[sl] == CORE)
            r = (m.sum() * v * 3 / 4 / np.pi) ** (1 / 3)
            off = np.linalg.norm((np.argwhere(m).mean(0) - np.argwhere(c).mean(0)) * VOXEL) / r if c.any() else np.nan
            cores.append((2 * r, c.sum() / m.sum(), off))
    a = np.array(cores)
    print("dense granules, all three volumes")
    spread("diameter", a[:, 0])
    spread("core share of the volume", a[:, 1], "")
    spread("core offset over granule radius", a[:, 2], "")
    print("  mean core share %.3f" % a[:, 1].mean())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
