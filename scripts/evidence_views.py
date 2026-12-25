#!/usr/bin/env python3
"""Photograph the model for the evidence pages, at the same width as the scan beside it.

    python3 scripts/evidence_views.py [cell ...] [--cdp http://127.0.0.1:9222] [--url http://localhost:8765]

Reads [[view]] entries in config/evidence/<cell>.toml and writes viewer/evidence/<cell>/. `field` is how many nm
the picture is across at the point looked at, so the same field as the scan gives the same scale.
Run it again after a cell changes. --cdp uses a browser that is already open, with a real graphics card.
"""
import argparse
import io
import sys
import tomllib
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evidence_scans import bar  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SIDE = 1000
HIDE = "body>*{visibility:hidden!important} #gl{visibility:visible!important}"
AIM = """(v) => { const c = cellviewer, L = document.getElementById('labelMode');
  const stop = v.stop && c.sceneObj.json.guide.find((g) => g.id === v.stop);     // a tour stop knows where its molecule landed
  if (stop) Object.assign(v, { target: stop.target, cut: ['z', stop.target[2]] });
  L.value = 'off'; L.dispatchEvent(new Event('change'));
  if (v.landmark) [...document.querySelectorAll('#landmarks button')].find(b => b.textContent.includes(v.landmark)).click();
  if (v.js) (0, eval)(v.js);
  c.cam.anim && (c.cam.anim.dur = .01);
  c.S.turntable = c.S.rock = false;
  if (v.field) { c.cam.anim = null;
    Object.assign(c.cam, { target: v.target, dist: v.field / 2 / Math.tan(c.cam.fov / 2), yaw: v.turn?.[0] ?? 0, pitch: v.turn?.[1] ?? 0 });
    Object.assign(c.S, { clip: !!v.cut, slab: !!v.slab, clipAxis: v.cut?.[0] ?? 'z', clipPos: v.cut?.[1] ?? 0, slabTh: v.slab ?? 30 }); } }"""


def disc(im, v):
    """Draw the average red cell of Evans and Fung (1972) over the cut model, from their equation."""
    import math
    d, k = ImageDraw.Draw(im), SIDE / v["field"]
    edge = []
    for i in range(401):
        x = i / 200 - 1
        half = 500 * math.sqrt(max(0, 1 - x * x)) * (.81 + 7.83 * x * x - 4.39 * x ** 4)
        edge.append((SIDE / 2 + 3910 * x * k, half * k))
    for sign in (1, -1):
        line = [(x, SIDE / 2 + sign * h) for x, h in edge]
        for i in range(0, len(line) - 6, 12):                    # dashes, so the model shows through
            d.line(line[i:i + 7], fill="white", width=3)
    return im


def main():
    from playwright.sync_api import sync_playwright
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cells", nargs="*")
    ap.add_argument("--cdp")
    ap.add_argument("--only", help="just this picture")
    ap.add_argument("--url", default="http://localhost:8765")
    a = ap.parse_args()
    with sync_playwright() as pw:
        b = pw.chromium.connect_over_cdp(a.cdp) if a.cdp else pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        page = b.new_context(viewport=dict(width=SIDE, height=SIDE)).new_page()
        for f in sorted((ROOT / "config/evidence").glob("*.toml")):
            if a.cells and f.stem not in a.cells:
                continue
            views = [v for v in tomllib.loads(f.read_text()).get("view", []) if a.only in (None, v["out"])]
            for i, v in enumerate(views):
                if not i or v.get("reload") or "state" in v:
                    page.goto("about:blank")
                    page.goto(f"{a.url}/?notour=1&noui=1&q=high#{v.get('state', f.stem)}")
                    page.wait_for_function("(document.getElementById('gl')?.dataset.frames|0)>5 && !!window.cellviewer?.sceneObj", timeout=240000)
                    page.wait_for_timeout(1500)
                    page.add_style_tag(content=HIDE)
                page.evaluate(AIM, v)
                page.wait_for_timeout(1000 * v.get("wait", 12))
                im = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
                if v.get("overlay") == "evans_fung":
                    im = disc(im, v)
                if v.get("trim"):             # top and bottom, as shares of the height
                    im = im.crop((0, int(v["trim"][0] * SIDE), SIDE, int(v["trim"][1] * SIDE)))
                if v.get("field") and v.get("bar"):
                    im = bar(im, v["field"], *v["bar"])
                out = ROOT / "viewer/evidence" / f.stem / v["out"]
                out.parent.mkdir(parents=True, exist_ok=True)
                im.save(out, quality=86)
                print(out.relative_to(ROOT), flush=True)
        page.context.close()


if __name__ == "__main__":
    main()
