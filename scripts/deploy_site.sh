#!/usr/bin/env bash
# Push the public Holocyte site from this PC to the home server and (re)start it.
# Usage: scripts/deploy_site.sh            (builds the bundle from the current viewer first)
# Needs: an SSH key from this PC authorized on the home server (see docs/DEPLOY.md).
set -euo pipefail
HOST="${HOLOCYTE_HOST:?set HOLOCYTE_HOST to the deploy target, e.g. user@host}"
DIR="${HOLOCYTE_DIR:-~/Docker/holocyte}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
"$ROOT/scripts/build_site.sh"
test -f "$ROOT/deploy/site/.env" || { echo "deploy/site/.env missing (see .env.example)"; exit 1; }
ssh "$HOST" "mkdir -p $DIR"
rsync -az --delete "$ROOT/deploy/site/" "$HOST:$DIR/"
ssh "$HOST" "cd $DIR && chmod 600 .env && docker compose up -d --build && sleep 3 && curl -fsS http://127.0.0.1:8790/healthz && echo ' holocyte up'"
