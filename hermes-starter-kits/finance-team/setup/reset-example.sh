#!/usr/bin/env bash
# Start the fictional example again from 30 November: no forecasts after the first, no memory, an
# empty inbox, no proposals or scenarios. Everything is moved to archive/, never deleted.
# Your API key, web password, sign-in, Hermes settings and Google connection are kept.
#
#   bash setup/reset-example.sh        (asks you to type RESET first)
#
# For the example company only. With your own company, archive folders by hand instead.
#
# The folders themselves stay where they are and only their contents move: running bots see these
# folders through Docker, and a folder that's replaced would leave them looking at the old one.
set -euo pipefail
kit="$(cd "$(dirname "$0")/.." && pwd)"
company="$(grep -s '^KIT_COMPANY=' "$kit/docker/.env" | cut -d= -f2 || true)"; company="${company:-tallowmere-supply}"
if [ "$company" != tallowmere-supply ]; then
  echo "This resets the fictional example only (KIT_COMPANY is '$company'). Nothing changed."; exit 1
fi
read -r -p "Type RESET to archive the example's forecasts, memory, register, inbox and the analyst's outputs: " ok
[ "$ok" = RESET ] || { echo "Nothing changed."; exit 0; }
stamp="$(date -u +%Y%m%dT%H%M%SZ)"; arch="$kit/archive/example-$stamp"
mkdir -p "$arch/team" "$arch/team/forecast" "$arch/team/forecast/runs" "$arch/inbox" "$arch/work-analyst"
team="$kit/team/$company"
mkdir -p "$team/context" "$team/forecast/runs" "$kit/inbox/$company"

move_contents() {  # move_contents <from> <to> [names to keep...]
  local from="$1" to="$2"; shift 2
  [ -d "$from" ] || return 0
  shopt -s dotglob nullglob
  for f in "$from"/*; do
    local keep=0
    for k in "$@"; do [ "$(basename "$f")" = "$k" ] && keep=1; done
    [ $keep = 1 ] || mv "$f" "$to/"
  done
  shopt -u dotglob nullglob
}

cd "$kit/docker"
docker compose stop keeper >/dev/null 2>&1 || true
move_contents "$team" "$arch/team" context forecast
move_contents "$team/forecast" "$arch/team/forecast" runs
move_contents "$team/forecast/runs" "$arch/team/forecast/runs"
move_contents "$kit/inbox/$company" "$arch/inbox"
for d in briefings proposals runs; do
  [ -d "$kit/work/analyst/$d" ] && { mkdir -p "$arch/work-analyst/$d"; move_contents "$kit/work/analyst/$d" "$arch/work-analyst/$d"; }
done
[ -f "$kit/work/analyst/scenarios.csv" ] && mv "$kit/work/analyst/scenarios.csv" "$arch/work-analyst/scenarios.csv"
cp "$kit/templates/scenarios.csv" "$kit/work/analyst/scenarios.csv"
bash "$kit/setup/init-bot.sh" analyst >/dev/null
docker compose up -d keeper >/dev/null 2>&1
# A fresh start for the analyst too, so nothing from the old records is held in a running session.
docker compose restart analyst >/dev/null 2>&1 || true
cd "$kit"
echo "Archived to archive/example-$stamp. Making the first forecast (30 November)..."
bash setup/team.sh refresh >/dev/null && echo "Done. The inbox is empty: copy examples/weekly-drops/tallowmere-supply/2026-12-06 into inbox/tallowmere-supply/ to replay week 1."
