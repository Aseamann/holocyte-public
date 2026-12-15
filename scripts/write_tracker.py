#!/usr/bin/env python3
"""Write docs/TRACKER.md from a dump of the tracker sheet.

The tracker lives as a Claude Sheet artifact (see docs/STATUS.md for the slug). Nothing on this PC can
read it: there are no credentials for the artifact here. So the flow is:

    Claude reads the live sheet with its docs tools, pipes the rows in here, and commits the result.

    echo '{"revision": 38, "rows": {"1": [...], "2": [...]}}' | python3 scripts/write_tracker.py

Rows are the sheet's own row numbers, so "row 77" means the same thing in the file, in the sheet and in
conversation. The sheet stays authoritative; this is a snapshot for git history and for reading offline.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "TRACKER.md"
# The sheet is private, but this snapshot goes to GitHub. Any secret kept in the sheet (the site
# password, for one) is listed one per line in .tracker-redact, which is gitignored, and replaced here.
REDACT = ROOT / ".tracker-redact"
ORDER = ["In progress", "Next", "Question", "Later", "Idea", "Done"]


def redact(text: str) -> str:
    if not REDACT.exists():
        return text
    for line in REDACT.read_text().splitlines():
        secret = line.strip()
        if secret:
            text = text.replace(secret, "[redacted, see the sheet]")
    return text


def cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, dict):  # a formatted number or a rich-text cell
        return str(v.get("shown") or v.get("markdown") or v.get("value") or "")
    return str(v)


def main():
    d = json.load(sys.stdin)
    rows = {int(k): [cell(x) for x in v] for k, v in d["rows"].items()}
    head = rows.pop(1, ["Item", "Status", "Effort", "First added", "Last updated", "Area", "Priority", "Notes"])
    items = [(n, r + [""] * (8 - len(r))) for n, r in sorted(rows.items()) if any(x.strip() for x in r)]

    counts = {}
    for _, r in items:
        counts[r[1] or "(none)"] = counts.get(r[1] or "(none)", 0) + 1
    tally = ", ".join(f"{s} {counts[s]}" for s in ORDER if s in counts)

    L = [
        "# Holocyte tracker (snapshot)",
        "",
        f"Generated {time.strftime('%Y-%m-%d %H:%M')} from sheet revision {d['revision']} by "
        "`scripts/write_tracker.py`.",
        "",
        "**The sheet is authoritative, not this file.** It is edited by both Austin and Claude; this is a "
        "copy so the roadmap and its reasoning live in git too, and can be read without opening the artifact. "
        "Refresh it whenever the sheet changes.",
        "",
        f"{len(items)} items: {tally}.",
        "",
    ]
    for status in ORDER:
        group = [(n, r) for n, r in items if r[1] == status]
        if not group:
            continue
        L += [f"## {status} ({len(group)})", ""]
        for n, r in group:
            item, _, effort, first, last, area, prio, notes = r[:8]
            bits = [b for b in (area, prio and f"{prio} priority", effort,
                                f"{first} to {last}" if first and last and first != last else first or last) if b]
            L.append(f"### {n}. {item}")
            if bits:
                L.append(f"*{' · '.join(bits)}*")
            if notes:
                L += ["", notes]
            L.append("")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(redact("\n".join(L).rstrip()) + "\n")
    print(f"{OUT}: {len(items)} items from revision {d['revision']}")


if __name__ == "__main__":
    main()
