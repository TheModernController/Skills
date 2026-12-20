#!/usr/bin/env bash
# Scores a published forecast run (the example company's 30 November data only) against the answer key, in a throwaway container with no
# network. The key is mounted only into this one-off container, never into the bot's.
#   bash setup/check-run.sh            (latest run)     bash setup/check-run.sh <run-id>
set -euo pipefail
kit="$(cd "$(dirname "$0")/.." && pwd)"
company="$(grep -s '^KIT_COMPANY=' "$kit/docker/.env" | cut -d= -f2 || true)"; company="${company:-tallowmere-supply}"
runs="$kit/team/$company/forecast/runs"
run="${1:-$(cat "$runs/latest.txt")}"
image="${KIT_PROJECT_NAME:-hermes-finance}-bot:0.23.5-1"
docker run --rm --network none --entrypoint /opt/fas-venv/bin/python \
  -v "$kit/answer-key:/key:ro" -v "$runs/$run:/run:ro" \
  "$image" /key/check_against_key.py --run /run
