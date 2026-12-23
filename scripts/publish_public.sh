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
