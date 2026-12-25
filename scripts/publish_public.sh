#!/usr/bin/env bash
# Refresh the public snapshot from tracked files. See docs/REPOS.md.
# Usage: scripts/publish_public.sh /path/to/holocyte-public-clone
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${1:?usage: publish_public.sh /path/to/holocyte-public-clone}"
[ -d "$DEST/.git" ] || { echo "Not a git clone: $DEST" >&2; exit 1; }

# Operational and agent-facing files, which also name infrastructure.
EXCLUDE='^(docs/(STATUS|PUBLIC_LAUNCH|HOSTING|DEPLOY|HANDOFF)\.md|\.claude/|CLAUDE\.md|AGENTS\.md)'
# Anything that would identify the machines or accounts behind the project: one pattern per line in a
# gitignored file, never in this script, because this script is published too.
LIST="$ROOT/.publish-private"
[ -s "$LIST" ] || { echo "Missing $LIST (one private pattern per line). Refusing to publish." >&2; exit 1; }

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
cd "$ROOT"
# Tracked files only: a gitignored secret can never reach the staging copy.
git ls-files -z | grep -zvE "$EXCLUDE" | tar --null -T - -cf - | (cd "$STAGE" && tar xf -)

# A cell marked "local" in viewer/scenes.json is not approved for the public: leave out its settings, scene,
# pictures and page. The code that can build it stays.
python3 - "$STAGE" <<'PY'
import json, re, shutil, sys
from pathlib import Path
stage = Path(sys.argv[1])
f = stage / "viewer/scenes.json"
cat = json.loads(f.read_text())
local = [s for s in cat["scenes"] if s.get("local")]
cat["scenes"] = [s for s in cat["scenes"] if not s.get("local")]
f.write_text(json.dumps(cat, indent=2, ensure_ascii=False) + "\n")
for s in local:
    names = {s["id"], *(Path(x["path"]).name.removeprefix("scene_") for x in [s, *s.get("states", [])])}
    pat = re.compile(r"(human_)?(" + "|".join(map(re.escape, names)) + r")(\.\w+)?$")
    for p in sorted(stage.rglob("*"), reverse=True):
        if p.exists() and p.suffix != ".py" and pat.fullmatch(p.name):
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    index = stage / "viewer/evidence/index.html"
    index.write_text("".join(ln for ln in index.read_text().splitlines(True) if f'href="{s["id"]}.html"' not in ln))
    print("left out, still local:", s["name"])
PY

if grep -rIlE -f "$LIST" "$STAGE"; then
  echo "Refusing to publish: the files above still name private infrastructure." >&2
  exit 1
fi

# Replace the clone's contents, keeping its .git and its own README, which carries the note about
# this being a snapshot. Dropping the staged copy is what preserves it.
rm -f "$STAGE/README.md"
find "$DEST" -mindepth 1 -maxdepth 1 ! -name .git ! -name README.md -exec rm -rf {} +
cp -a "$STAGE"/. "$DEST"/
cd "$DEST"
git add -A
git status --short | head -40
echo
echo "Staged in $DEST. Review, then: git commit && git push"
