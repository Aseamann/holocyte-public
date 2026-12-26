#!/usr/bin/env bash
# Package the current viewer + scene as the public site (deploy/site/public).
# The public edition hides host-only features (render on PC / HPC) via window.HOLOCYTE_EDITION.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/deploy/site/public"
python3 "$ROOT/scripts/check_quality.py" || { echo "docs/QUALITY.md is not met, so nothing was packaged" >&2; exit 1; }
rm -rf "$OUT" && mkdir -p "$OUT"
cp "$ROOT/viewer/index.html" "$ROOT/viewer/viewer.js" "$ROOT/viewer/style.css" "$ROOT/viewer/favicon.svg" "$ROOT/viewer/og.png" "$OUT/"
cp "$ROOT/viewer/scenes.json" "$ROOT/viewer/functions.json" "$ROOT/viewer/plain.json" "$ROOT/viewer/routes.json" "$ROOT/viewer/triolein.json" "$OUT/"
cp -r "$ROOT/viewer/thumbs" "$OUT/"
# every scene in scenes.json; public edition: residue detail only (atom detail is for host renders)
python3 - "$ROOT/viewer" "$OUT" <<'PY'
import json, shutil, sys
from pathlib import Path
src, out = Path(sys.argv[1]), Path(sys.argv[2])
catalog = json.load(open(src / "scenes.json"))
# A scene marked "local" stays on the PC until it is approved for the public site.
for sc in catalog["scenes"]:
    if sc.get("local"):
        (out / "thumbs" / f"{sc['id']}.webp").unlink(missing_ok=True)
catalog["scenes"] = scenes = [sc for sc in catalog["scenes"] if not sc.get("local")]
json.dump(catalog, open(out / "scenes.json", "w"), indent=2)
# Receptor components are loaded inside the T cell, outside the scene selector.
if any(sc["id"] == "tcell" for sc in scenes):
    scenes = scenes + [{"path": name} for name in ("tcr", "tcr6", "contact")]
# A cell measured in more than one state (the colon cell) keeps one folder per state.
scenes = scenes + [{"path": st["path"]} for sc in scenes for st in sc.get("states", []) if st["path"] != sc["path"]]
for sc in scenes:
    a, b = src / sc["path"], out / sc["path"]
    b.mkdir(parents=True, exist_ok=True)
    d = json.load(open(a / "scene.json"))
    d["lods"] = [l for l in d.get("lods", []) if l["name"] != "atom"]
    for t in d["types"]:
        t.get("lod", {}).pop("atom", None)
    json.dump(d, open(b / "scene.json", "w"), separators=(",", ":"))
    for f in [d["files"]["shapes"], d["files"]["instances"]] + [l["file"] for l in d["lods"]] + [t["file"] for t in (d.get("templates") or {}).values() if t.get("file")]:
        shutil.copy(a / f, b / f)
    for name in ("backbone.json", "backbone.bin"):  # ribbons and tubes (scripts/build_backbones.py)
        if (a / name).exists():
            shutil.copy(a / name, b / name)
    if (a / "pathways.json").exists():  # Reactome pathway map (optional)
        shutil.copy(a / "pathways.json", b / "pathways.json")
PY
# the page of real data behind each cell, public cells only
python3 "$ROOT/scripts/build_evidence.py" --public "$OUT"
# the page, share picture and sitemap entry of each cell (docs/PAGES.md)
python3 "$ROOT/scripts/build_pages.py" --public "$OUT"
# mark the public edition before viewer.js loads
python3 - "$OUT/index.html" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
s = s.replace('<script src="viewer.js"', '<script>window.HOLOCYTE_EDITION = "public";</script>\n<script src="viewer.js"', 1)
open(p, "w").write(s)
PY
grep -q 'HOLOCYTE_EDITION' "$OUT/index.html" || { echo "could not mark public edition"; exit 1; }
VER=$(grep -oE "VIEWER_VERSION = '[0-9.]+'" "$ROOT/viewer/viewer.js" | grep -oE "[0-9.]+")
echo "{\"viewer\": \"$VER\", \"built\": \"$(date -u +%FT%TZ)\", \"git\": \"$(git -C "$ROOT" rev-parse --short HEAD)\"}" > "$OUT/version.json"
python3 "$ROOT/scripts/check_site.py" || { echo "the packaged site is not ready for search engines, see above" >&2; exit 1; }
du -sh "$OUT"; cat "$OUT/version.json"
