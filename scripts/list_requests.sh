#!/usr/bin/env bash
# Suggestions and backing for new cells, on the public site and on this PC.
#   scripts/list_requests.sh                                   show both lists and what is waiting
#   scripts/list_requests.sh approve "what they typed" --name "Name to show" --why "One sentence"
#   scripts/list_requests.sh hide <id or text>
#   scripts/list_requests.sh status <id> building
# Decisions apply to the public site (HOLOCYTE_HOST). Nothing is rebuilt: the list updates at once.
set -euo pipefail
cd "$(dirname "$0")/.."
[ $# -gt 0 ] || set -- list
echo "== public site =="
ssh "${HOLOCYTE_HOST:?set HOLOCYTE_HOST to the deploy target, e.g. user@host}" "docker exec holocyte python3 /app/board.py $(printf '%q ' "$@")"
if [ "$1" = list ]; then
  echo "== this PC =="
  python3 deploy/site/board.py --data data --scenes viewer/scenes.json list
fi
