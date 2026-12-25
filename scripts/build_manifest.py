"""Milestone 1: build the manifest and coverage report for one organism.

Usage: python3 scripts/build_manifest.py config/mpneumoniae.toml [--offline]
"""
import argparse
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from holocyte import human, manifest, report  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--offline", action="store_true", help="use only cached downloads")
    ap.add_argument("--state", help="cell state, for a config with [abundance.copies_table] "
                    "(the colon cell: normal or tumor). The build is written to <slug>_<state>.")
    ap.add_argument("--assets", type=Path, help="authored coordinates (default data/cache/anatomy)")
    a = ap.parse_args()
    cfg = tomllib.loads(Path(a.config).read_text())
    if a.state:
        tables = cfg.get("abundance", {}).get("copies_table") or {}
        if a.state not in tables:
            ap.error(f"--state {a.state} is not in [abundance.copies_table] ({', '.join(sorted(tables)) or 'none'})")
        cfg["abundance"]["state"] = a.state
        cfg["organism"]["slug"] += "_" + a.state
    if cfg["organism"].get("kind") == "anatomy":
        from holocyte import anatomy
        slug = cfg["organism"]["slug"]
        if Path(a.config).resolve() != ROOT / "config" / (slug + ".toml"):
            ap.error("Anatomy recipes use the project config for their slug")
        build = ROOT / cfg["paths"]["build"] / slug
        assets = a.assets or anatomy.ASSETS
        print(manifest.write(anatomy.manifest(cfg, assets), build))
        return
    cfg["offline"] = a.offline
    out = ROOT / cfg["paths"]["build"] / cfg["organism"]["slug"]
    log = lambda s: print(s, flush=True)  # noqa: E731
    if cfg["organism"].get("kind") == "region":
        m = human.build(cfg, ROOT, log=log)
        p = manifest.write(m, out)
        r = report.write_region(m, out)
    else:
        m = manifest.build(cfg, ROOT, log=log)
        p = manifest.write(m, out)
        r = report.write(m, out)
    print(f"manifest: {p}\ncoverage: {r}")


if __name__ == "__main__":
    main()
