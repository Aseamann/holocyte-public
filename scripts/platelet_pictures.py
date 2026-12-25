#!/usr/bin/env python3
"""Real pictures on the platelet's page, from figure 1 of Guay et al. 2021 (doi 10.1038/s41598-021-81590-0, CC BY 4.0).

    python3 -I scripts/platelet_pictures.py paper.pdf viewer/evidence/platelet

The PDF is in the open-access bucket of PubMed Central (pmc-oa-opendata, PMC7844272.1). It holds the figure at
1500 x 1871 pixels. The raw scans are finer, but their download page states no license, so they are not used here.
"""
import re
import sys
from io import BytesIO

import numpy as np
from PIL import Image, ImageDraw, ImageFont

NM = 1000 / 70          # width of a pixel: the 1 um bars are 70 pixels long
# the paper's label colors, and the color of the same part in the model
PARTS = [((0, 0, 0), None), ((16, 92, 24), (71, 85, 135)), ((80, 118, 236), (199, 68, 124)), ((255, 255, 0), (240, 222, 150)),
         ((232, 78, 224), (222, 98, 70)), ((255, 70, 10), (200, 184, 236)), ((110, 0, 10), (240, 150, 60))]


def figure(pdf):
    data = open(pdf, "rb").read()
    for m in re.finditer(rb"<<[^<>]*?/DCTDecode[^<>]*>>\s*stream\r?\n", data):
        im = Image.open(BytesIO(data[m.end():data.index(b"endstream", m.end())]))
        if im.size == (1500, 1871):
            return im.convert("RGB")
    raise SystemExit("figure 1 is not in this PDF")


def bar(im, nm, field):
    d, w = ImageDraw.Draw(im), im.width * nm / field
    y, x = im.height - 34, 34
    text = f"{nm / 1000:g} µm" if nm >= 1000 else f"{nm} nm"
    d.rectangle([x - 14, y - 44, x + max(w, 100) + 14, y + 20], fill=(8, 12, 22))
    d.rectangle([x, y, x + w, y + 6], fill="white")
    d.text((x, y - 38), text, fill="white", font=ImageFont.truetype("DejaVuSans.ttf", 26))
    return im


def main(pdf, out):
    fig = figure(pdf)
    raw, lab = fig.crop((191, 54, 749, 613)), fig.crop((751, 54, 1309, 613))      # the same slice, 560 pixels apart
    # the letters a and b and the paper's own bar sit on the left
    g = np.asarray(raw.convert("L"), float) / 255
    L = np.asarray(lab, float)
    kind = np.argmin([((L - c) ** 2).sum(-1) for c, _ in PARTS], 0)
    img = np.repeat(g[..., None], 3, 2) * 150
    for k, (_, c) in enumerate(PARTS):
        if c:
            img[kind == k] = (np.array(c) * (.45 + .75 * g[..., None]))[kind == k]
    a = Image.fromarray(np.uint8(np.clip(img, 0, 255))).crop((79, 14, 557, 492))
    bar(a.resize((1200, 1200), 3), 1000, 478 * NM).save(f"{out}/labels.jpg", quality=90)

    gray = fig.convert("L")
    pair = Image.new("RGB", (1000, 1000), (16, 24, 38))
    for i, (x, y) in enumerate(GRANULES):
        c = gray.crop((x - 64, y - 32, x + 64, y + 32)).resize((1000, 497), 3)
        pair.paste(c.convert("RGB"), (0, 503 * i))
    bar(pair, 500, 128 * NM).save(f"{out}/granules.jpg", quality=90)

    c = gray.crop(CANALS).convert("RGB").resize((1000, 1000), 3)
    bar(c, 500, (CANALS[2] - CANALS[0]) * NM).save(f"{out}/canals.jpg", quality=90)


# where to look in the figure, in its pixels
GRANULES = [(607, 715), (155, 1650)]
CANALS = (385, 140, 560, 315)

if __name__ == "__main__":
    main(*sys.argv[1:3])
