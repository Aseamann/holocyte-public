#!/usr/bin/env python3
"""Rewrite only the whole-cell context of a built region scene. The molecular region is unchanged.

    .venv/bin/python scripts/update_context.py config/human_tcell.toml [viewer/scene_tcell]
"""
import json
import sys
import tomllib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from holocyte import region as RG, scene_region  # noqa: E402

cfg = tomllib.loads(Path(sys.argv[1]).read_text())
built = ROOT / cfg["paths"]["build"] / cfg["organism"]["slug"] / "scene/scene.json"
for path in [built] + [ROOT / p / "scene.json" for p in sys.argv[2:]]:
    scene = json.loads(path.read_text())
    lo, hi = (np.array(v) for v in scene["region"]["box"])
    scene["context"] = scene_region.context_spec(cfg, RG.Region(cfg), lo, hi)
    path.write_text(json.dumps(scene, separators=(",", ":")))
    print(path, scene["context"]["shape"]["kind"])
