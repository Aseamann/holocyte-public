#!/usr/bin/env python3
"""Map Reactome pathways onto a built scene: which of the scene's molecule types take part in each pathway.
Writes pathways.json next to scene.json (and into the viewer copy when --viewer is given).

    python scripts/build_pathways.py config/human_tcell.toml --viewer viewer/scene_tcell
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from holocyte.http import CachedClient  # noqa: E402
from holocyte.sources import reactome  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--viewer", default=None, help="viewer scene folder to copy pathways.json into")
    ap.add_argument("--min-types", type=int, default=3)
    ap.add_argument("--state", help="cell state, for a config with [abundance.copies_table]")
    a = ap.parse_args()
    cfg = tomllib.loads(Path(a.config).read_text())
    org = cfg["organism"]["slug"] + ("_" + a.state if a.state else "")
    scene_dir = ROOT / cfg["paths"]["build"] / org / "scene"
    scene = json.loads((scene_dir / "scene.json").read_text())
    manifest = json.loads((ROOT / cfg["paths"]["build"] / org / "manifest.json").read_text())
    client = CachedClient(ROOT / cfg["paths"]["cache"])
    by_acc, names = reactome.uniprot_pathways(client)
    parent = reactome.hierarchy(client)

    def top(pid):
        seen = set()
        while pid in parent and pid not in seen:
            seen.add(pid)
            pid = parent[pid]
        return pid

    # UniProt accessions per scene type: proteins directly, complexes through their members
    members = {c["id"]: c.get("members", []) for c in manifest.get("complexes", [])}
    accs_of = {}
    for t in scene["types"]:
        acc = (t.get("uniprot") or "").split("-")[0]
        accs = [acc] if acc else []
        if t.get("kind") == "complex":
            cid = next((c["id"] for c in manifest.get("complexes", []) if c["name"] == t["name"]), None)
            accs += [m.split("-")[0] for m in members.get(cid, [])]
        if accs:
            accs_of[t["id"]] = set(accs)
    pw_types: dict[str, set] = {}
    for tid, accs in accs_of.items():
        for acc in accs:
            for pid in by_acc.get(acc, ()):
                pw_types.setdefault(pid, set()).add(tid)
    size = {}
    for acc, pids in by_acc.items():
        for pid in pids:
            size[pid] = size.get(pid, 0) + 1
    out = []
    for pid, tids in pw_types.items():
        if len(tids) < a.min_types:
            continue
        tp = top(pid)
        out.append({"id": pid, "name": names.get(pid, pid), "top": names.get(tp, tp), "top_id": tp,
                    "types": sorted(tids), "proteins_in_pathway": size.get(pid, 0),
                    "url": f"https://reactome.org/content/detail/{pid}"})
    out.sort(key=lambda p: (p["top"], -len(p["types"])))
    # Walkable order: the reactions of each pathway as Reactome lists them, with the scene types that
    # take part. Broad headings hold pathways rather than reactions, so they get no steps.
    rx_accs, rx_names = reactome.reactions(client)
    used = {}
    for p in out:
        if len(p["types"]) > 60:
            continue
        try:
            events = reactome.ordered_events(client, p["id"])
        except Exception as e:  # noqa: BLE001  (one missing page should not lose the rest)
            print("  no event order for", p["id"], e)
            continue
        steps = []
        for rid in events:
            tids = sorted(t for t in p["types"] if accs_of[t] & rx_accs.get(rid, set()))
            if tids:
                steps.append([rid, *tids])
        if len(steps) >= 3:
            p["steps"] = steps
            used.update({s[0]: rx_names[s[0]] for s in steps})
    doc = {"source": "Reactome (CC BY 4.0), UniProt2Reactome_All_Levels + ReactomePathwaysRelation",
           "retrieved": time.strftime("%Y-%m-%d"), "species": "Homo sapiens",
           "method": "scene types mapped by UniProt accession; complexes through their member proteins",
           "order": "steps follow the order in which Reactome lists the reactions of a pathway",
           "reactions": used, "pathways": out}
    for d in [scene_dir] + ([ROOT / a.viewer] if a.viewer else []):
        (d / "pathways.json").write_text(json.dumps(doc, separators=(",", ":")))
    print(f"{org}: {len(out)} pathways with >= {a.min_types} scene types "
          f"({len({p['top'] for p in out})} top-level groups), {sum('steps' in p for p in out)} with ordered steps")


if __name__ == "__main__":
    main()
