#!/usr/bin/env python3
"""The picture shown when a cell's page is shared or found: viewer/cards/<cell>.jpg, 1200 x 630.

    python3 scripts/build_cards.py [cell ...] [--cdp http://127.0.0.1:9222] [--url http://localhost:8765]

Without a [card] table in config/pages/<cell>.toml this is the opening view. The table takes the keys of a [[view]]
in config/evidence (target, field, turn, cut, landmark, js, wait), `scene` for the folder of another state, and
`closer`, how much nearer than the opening view to stand. Run it again after a cell changes, and look at the result.
"""
import argparse
import io
import os
import sys
import tomllib
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evidence_views import AIM, HIDE  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
W, H = 1200, 630


def main():
    from playwright.sync_api import sync_playwright
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cells", nargs="*")
    ap.add_argument("--cdp", default=os.environ.get("HOLOCYTE_CDP"))
    ap.add_argument("--url", default="http://localhost:8765")
    a = ap.parse_args()
    out = ROOT / "viewer/cards"
    out.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        b = pw.chromium.connect_over_cdp(a.cdp) if a.cdp else pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        page = b.new_context(viewport=dict(width=W, height=H), device_scale_factor=2).new_page()
        for f in sorted((ROOT / "config/pages").glob("*.toml")):
            if a.cells and f.stem not in a.cells:
                continue
            v = tomllib.loads(f.read_text()).get("card", {})
            page.goto("about:blank")
            page.goto(f"{a.url}/?notour=1&noui=1&q=high{'&scene=' + v['scene'] if 'scene' in v else ''}#{f.stem}")
            page.wait_for_function("(document.getElementById('gl')?.dataset.frames|0)>5 && !!window.cellviewer?.sceneObj", timeout=240000)
            page.wait_for_timeout(4000)
            page.add_style_tag(content=HIDE)
            page.evaluate(AIM, v)
            if "closer" in v:
                page.evaluate("(k)=>{const c=cellviewer.cam;c.anim=null;c.dist/=k}", v["closer"])
            page.wait_for_timeout(1000 * v.get("wait", 10))
            im = Image.open(io.BytesIO(page.screenshot())).convert("RGB").resize((W, H), Image.LANCZOS)
            for q in (88, 82, 76, 70, 62):
                im.save(out / f"{f.stem}.jpg", quality=q, optimize=True, progressive=True)
                if (out / f"{f.stem}.jpg").stat().st_size < 380_000:
                    break
            print(f.stem, q, (out / f"{f.stem}.jpg").stat().st_size, flush=True)
        page.context.close()


if __name__ == "__main__":
    main()
