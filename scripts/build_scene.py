"""Milestones 2 and 4: shape library from the manifest, then offline packing to a scene.

Usage: python3 scripts/build_scene.py config/mpneumoniae.toml [--workers 12] [--out viewer/scene]
Needs data/build/<org>/manifest.json from scripts/build_manifest.py.
"""
import argparse
import json
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from holocyte import scene, scene_region, shapes  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--out", default=None, help="scene folder (default data/build/<org>/scene)")
    ap.add_argument("--max-instances", type=int, default=None)
    ap.add_argument("--assets", type=Path, help="authored coordinates (default data/cache/anatomy)")
    a = ap.parse_args()
    cfg = tomllib.loads(Path(a.config).read_text())
    if cfg["organism"].get("kind") == "anatomy":
        from holocyte import anatomy
        slug = cfg["organism"]["slug"]
        if Path(a.config).resolve() != ROOT / "config" / (slug + ".toml"):
            ap.error("Anatomy recipes use the project config for their slug")
        build = ROOT / cfg["paths"]["build"] / slug
        assets = a.assets or anatomy.ASSETS
        if a.max_instances is not None:
            ap.error("Anatomy budgets are set by the recipe")
        m = json.loads((build / "manifest.json").read_text())
        out = Path(a.out) if a.out else build / "scene"
        sc = anatomy.build(m, cfg, out, assets)
        print(slug, sc["counts"], "->", out)
        return
    if a.max_instances is not None:
        cfg["packing"]["max_instances"] = a.max_instances
    build = ROOT / cfg["paths"]["build"] / cfg["organism"]["slug"]
    m = json.loads((build / "manifest.json").read_text())
    log = lambda s: print(s, flush=True)  # noqa: E731
    t0 = time.time()
    out = Path(a.out) if a.out else build / "scene"
    if m.get("kind") == "region":
        sc = scene_region.build_region_scene(m, cfg, ROOT, out, workers=a.workers, log=log)
        log(f"scene: {sc['counts']} in {time.time() - t0:.0f}s -> {out}")
        for k, v in sc["packing"].items():
            log(f"  {k}: placed {v['placed']} of {v['requested']}")
        return
    lib = shapes.build_library(m, cfg, ROOT, workers=a.workers, log=log)
    log(f"shape library: {len(lib)} shapes in {time.time() - t0:.0f}s")
    t1 = time.time()
    sc = scene.build_scene(m, lib, cfg, out, log=log)
    log(f"scene: {sc['counts']} in {time.time() - t1:.0f}s -> {out}")
    for k, v in sc["packing"].items():
        log(f"  {k}: placed {v['placed']} of {v['requested']}")


if __name__ == "__main__":
    main()
