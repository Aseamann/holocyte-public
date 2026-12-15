#!/usr/bin/env bash
# Show "Suggest a cell" submissions: from the public site (home server container) and from this PC.
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== public site (holocyte container) =="
ssh "${HOLOCYTE_HOST:?set HOLOCYTE_HOST to the deploy target, e.g. user@host}" 'docker exec holocyte cat /data/requests.jsonl 2>/dev/null || echo "(none yet)"'
echo "== this PC =="
cat data/requests.jsonl 2>/dev/null || echo "(none yet)"
