#!/usr/bin/env python3
"""Rewrite only the whole-cell context of a built region scene. The molecular region is unchanged.

    .venv/bin/python scripts/update_context.py config/human_tcell.toml [viewer/scene_tcell]
    .venv/bin/python scripts/update_context.py config/human_colon.toml --state tumor viewer/scene_colon_tumor
"""
import json
import sys
import tomllib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from holocyte import region as RG, scene_region  # noqa: E402

args = sys.argv[1:]
state = args.pop(args.index("--state") + 1) if "--state" in args else None
args = [a for a in args if a != "--state"]
cfg = tomllib.loads(Path(args[0]).read_text())
if state:
    cfg["abundance"]["state"] = state
    cfg["organism"]["slug"] += "_" + state
built = ROOT / cfg["paths"]["build"] / cfg["organism"]["slug"] / "scene/scene.json"
for path in [built] + [ROOT / p / "scene.json" for p in args[1:]]:
    scene = json.loads(path.read_text())
    lo, hi = (np.array(v) for v in scene["region"]["box"])
    built_in = (scene.get("context") or {}).get("macro") or {}      # laid out by the packer, so kept as they are
    scene["context"] = scene_region.context_spec(cfg, RG.Region(cfg), lo, hi)
    if scene["context"].get("macro") is not None:
        scene["context"]["macro"].update({k: built_in[k] for k in ("yarn", "cage") if k in built_in})
        if "type" in (built_in.get("lamina") or {}):
            scene["context"]["macro"].setdefault("lamina", {})["type"] = built_in["lamina"]["type"]
    path.write_text(json.dumps(scene, separators=(",", ":")))
    print(path, scene["context"]["shape"]["kind"])
