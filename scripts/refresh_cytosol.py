#!/usr/bin/env python3
"""Refresh the locked cytosol panels (config/cytosol/*.json) from the cached proteomics.

    .venv/bin/python scripts/refresh_cytosol.py [neuron plant ecoli]

Review the diff before committing: every scene build reads these files and nothing else.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from holocyte import pack_cytosol as PC  # noqa: E402
from holocyte.http import CachedClient  # noqa: E402

for key in sys.argv[1:] or PC.SOURCE:
    data = PC.profile(key)
    (PC.LOCK / f"{key}.json").write_text(json.dumps(data, indent=1) + "\n")
    # Scene builds run offline, so everything they will read is fetched here.
    client = CachedClient(ROOT / "data/cache")
    for st in [p["structure"] for p in data["proteins"]] + [m["structure"] for m in data["assemblies"]]:
        if "url" in st:
            client.get_bytes(st["url"], timeout=300)
    n = [p["structure"].get("oligomer", 1) for p in data["proteins"]]
    print(f"{key}: {len(n)} proteins, {sum(x > 1 for x in n)} homomers ({sum(x > 2 for x in n)} above two chains), "
          f"{len(data['assemblies'])} assemblies, coverage {data['coverage']}")
