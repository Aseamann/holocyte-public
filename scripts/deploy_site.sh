#!/usr/bin/env bash
# Push the public Holocyte site from this PC to the web server and rebuild its container.
# Usage: scripts/deploy_site.sh            (builds the bundle from the current viewer first)
# HOLOCYTE_HOST   the server, e.g. user@host (required)
# HOLOCYTE_DIR    the site folder there
# HOLOCYTE_STACK  the folder whose compose file defines the `holocyte` service, when several sites
#                 share one compose file (default: HOLOCYTE_DIR)
# The server keeps its own .env. It is never copied from here, because the two differ: the server's
# decides whether the site is open or behind the password.
set -euo pipefail
HOST="${HOLOCYTE_HOST:?set HOLOCYTE_HOST to the deploy target, e.g. user@host}"
DIR="${HOLOCYTE_DIR:-~/Docker/holocyte}"
STACK="${HOLOCYTE_STACK:-$DIR}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
"$ROOT/scripts/build_site.sh"
ssh "$HOST" "test -f $DIR/.env" || { echo "$DIR/.env missing on the server (see .env.example)"; exit 1; }
# Keep the running image so a bad build can be rolled back.
ssh "$HOST" 'docker tag "$(docker inspect holocyte --format "{{.Image}}")" holocyte:previous' || echo "no running image to keep"
rsync -az --delete --exclude .env --exclude __pycache__ "$ROOT/deploy/site/" "$HOST:$DIR/"
ssh "$HOST" "cd $STACK && docker compose up -d --build --no-deps holocyte && sleep 3 && curl -fsS http://127.0.0.1:8790/healthz && echo ' holocyte up'"
