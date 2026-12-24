#!/usr/bin/env bash
# Creates one bot's folders and copies its Hermes settings. Safe to rerun: existing
# settings, state and outputs are left alone.   Usage: setup/init-bot.sh analyst
set -euo pipefail
bot="${1:?usage: setup/init-bot.sh analyst|auditor|assistant}"
kit="$(cd "$(dirname "$0")/.." && pwd)"
case "$bot" in analyst|auditor|assistant) ;; *) echo "unknown bot: $bot" >&2; exit 1 ;; esac
umask 077
if [ "$bot" = analyst ]; then mkdir -p "$kit/Initial Financial Information"; fi
mkdir -p "$kit/state/$bot" "$kit/work/$bot/runs" "$kit/work/$bot/proposals"
# Every bot's outbox exists from the start: other bots mount them read-only, and Docker would
# otherwise create a missing mount folder owned by root.
mkdir -p "$kit/work/analyst/outbox" "$kit/work/auditor/outbox" "$kit/work/assistant/outbox"
# Team records (written only by the keeper), each bot's request folder, the weekly-drop inbox, and the
# keeper's private folder for the Google credential. Each bot's starting-context file must exist
# before its container starts: it's mounted read-only as a single file.
company="$(grep -s '^KIT_COMPANY=' "$kit/docker/.env" | cut -d= -f2 || true)"; company="${company:-tallowmere-supply}"
mkdir -p "$kit/team/$company/context" "$kit/team/$company/forecast/runs" "$kit/work/analyst/forecasts" "$kit/inbox/$company" "$kit/work/analyst/briefings" "$kit/state/keeper" \
         "$kit/work/analyst/outbox/requests" "$kit/work/auditor/outbox/requests" "$kit/work/assistant/outbox/requests" "$kit/work/controller/requests"
chmod 700 "$kit/state/keeper"
for b in analyst auditor assistant; do
  f="$kit/team/$company/context/$b.md"
  [ -f "$f" ] || printf '# Team memory: %s\n\nThe keeper hasn'"'"'t written this bot'"'"'s context yet.\n' "$company" > "$f"
  chmod 644 "$f"
done
chmod 755 "$kit/team" "$kit/team/$company" "$kit/team/$company/context" "$kit/inbox" "$kit/inbox/$company" 2>/dev/null || true
if [ "$bot" = auditor ] && [ -d "$kit/company/tallowmere-supply" ] && [ ! -d "$kit/work/auditor/history" ]; then
  mkdir -p "$kit/work/auditor/history"
  cp "$kit"/examples/auditor/history/*.json "$kit/work/auditor/history/" 2>/dev/null || true   # the example's October review
fi
if [ ! -f "$kit/state/$bot/config.yaml" ]; then
  cp "$kit/hermes-config/config.$bot.yaml" "$kit/state/$bot/config.yaml"
  echo "copied hermes-config/config.$bot.yaml to state/$bot/config.yaml"
fi
if [ "$bot" = analyst ] && [ ! -f "$kit/work/analyst/scenarios.csv" ]; then
  cp "$kit/templates/scenarios.csv" "$kit/work/analyst/scenarios.csv"
fi
chmod 755 "$kit/state" "$kit/work" 2>/dev/null || true
echo "ready: state/$bot (Hermes state) and work/$bot (outputs)"
