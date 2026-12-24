#!/usr/bin/env bash
# The one entry point for the finance team. Run it from the kit folder, inside the distro.
#
#   bash setup/team.sh setup [analyst|all]   first time: folders, image, API key and web password
#                                           (both typed at hidden prompts), start, first-run check
#   bash setup/team.sh start [bots]          start the bots (default: every bot that's set up)
#   bash setup/team.sh stop  [bots]          stop them
#   bash setup/team.sh status                what's running, and the address of each bot
#   bash setup/team.sh check [--with-model]  the first-run check (free without --with-model)
#   bash setup/team.sh approve               review the analyst's proposed assumption changes
#   bash setup/team.sh key [bot|all]         replace the API key (hidden prompt)
#   bash setup/team.sh password              replace the web sign-in password (hidden prompt)
#   bash setup/team.sh refresh               update the forecast from new data drops now, and publish it
#   bash setup/team.sh reset-example         start the fictional example again from 30 November (archives, never deletes)
#   bash setup/team.sh drop check <folder>   check a data drop before you put it in the inbox
#   bash setup/team.sh memory [list|pending|show ID|approve ID|reject ID|retire ID] [--query words]
#   bash setup/team.sh register [list|show ID|close ID]
#   bash setup/team.sh google key            load the Google service-account key (pipe the JSON in; never shown)
#   bash setup/team.sh google sheet          set the dashboard's Google Sheet (paste its link)
#   bash setup/team.sh google check [--layout]  confirm the keeper can open the sheet; --layout sets up its tabs
#
# Bots: analyst (Cash-Flow Analyst), auditor (Junior Auditor), assistant (Personal Assistant).
# Each serves its own Hermes Webapp on this PC only (127.0.0.1) and asks you to sign in.
# The keeper (no AI) runs beside them: it keeps the team's memory, action register, forecasts and dashboard.
set -euo pipefail
kit="$(cd "$(dirname "$0")/.." && pwd)"
here="$PWD"   # where you ran the command from: folder names you give are relative to it
cd "$kit/docker"
[ -f .env ] || : > .env
envval() { grep -s "^$1=" .env | tail -1 | cut -d= -f2- || true; }
project="$(envval KIT_PROJECT_NAME)"; project="${project:-hermes-finance}"

declare -A PORT=([analyst]="$(envval KIT_ANALYST_PORT)" [auditor]="$(envval KIT_AUDITOR_PORT)" [assistant]="$(envval KIT_ASSISTANT_PORT)")
PORT[analyst]="${PORT[analyst]:-19131}"; PORT[auditor]="${PORT[auditor]:-19132}"; PORT[assistant]="${PORT[assistant]:-19133}"
declare -A PROFILE=([analyst]=cash-flow-analyst [auditor]=junior-auditor [assistant]=personal-assistant)
declare -A TITLE=([analyst]="Cash-Flow Analyst" [auditor]="Junior Auditor" [assistant]="Personal Assistant")
ALL=(analyst auditor assistant)
company="$(envval KIT_COMPANY)"; company="${company:-tallowmere-supply}"
team="$kit/team/$company"

say()  { printf '%s\n' "$*"; }
step() { printf '\n== %s\n' "$*"; }
compose() { docker compose --profile auditor --profile assistant "$@"; }
is_setup() { [ -f "$kit/state/$1/config.yaml" ] && [ -f "$kit/skills/$(skill_of "$1")/SKILL.md" ]; }
skill_of() { case "$1" in analyst) echo cash-flow-analyst ;; auditor) echo junior-auditor ;; assistant) echo personal-assistant ;; esac; }
in_bot() { docker compose exec -T -u hermes "$1" "${@:2}" 2>&1 | grep -v 'install out of sync'; return "${PIPESTATUS[0]}"; }
address() { echo "http://localhost:${PORT[$1]}/?profile=${PROFILE[$1]}"; }

pick() {  # pick <arg>: the bots a command applies to
  case "${1:-}" in
    all) BOTS=("${ALL[@]}") ;;
    analyst|auditor|assistant) BOTS=("$1") ;;
    "") BOTS=(); for b in "${ALL[@]}"; do is_setup "$b" && BOTS+=("$b"); done
        [ ${#BOTS[@]} -gt 0 ] || { say "No bot is set up yet: run  bash setup/team.sh setup"; exit 1; } ;;
    *) say "Unknown bot '$1' (use analyst, auditor, assistant or all)"; exit 1 ;;
  esac
}

wait_ready() {  # wait_ready <bot>: until its Webapp answers on 127.0.0.1
  for _ in $(seq 1 45); do
    code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:${PORT[$1]}/" || true)"
    [ "$code" = 302 ] || [ "$code" = 200 ] && return 0
    sleep 2
  done
  say "  ${TITLE[$1]} didn't answer on port ${PORT[$1]} (see TROUBLESHOOTING.md)"; return 1
}

has_key()  { grep -qs '^ANTHROPIC_API_KEY=sk-ant-' "$kit/state/$1/.env"; }
# The Webapp's sign-in is machine-wide: Hermes reads it from the bot's default profile. Without it,
# the Webapp doesn't start at all (a public bind with no sign-in fails closed).
has_pass() { grep -qs 'password_hash:' "$kit/state/$1/config.yaml"; }

name_bot() {  # give the bot a named Hermes profile, so its browser tab shows the bot's name
  local b="$1" p="${PROFILE[$1]}"
  if [ ! -d "$kit/state/$b/profiles/$p" ]; then
    in_bot "$b" hermes profile create "$p" --clone --no-alias --description "${TITLE[$b]} (finance-team starter kit)" >/dev/null
  fi
  in_bot "$b" hermes profile use "$p" >/dev/null
  in_bot "$b" hermes profile rename default "${TITLE[$b]}" >/dev/null || true
}

running() { [ "$(docker inspect -f '{{.State.Running}}' "$project-$1-1" 2>/dev/null)" = true ]; }

set_password() {  # set_password <bots...>: one hidden prompt, applied to every bot named.
  # Each bot gets the sign-in, a restart, and one test sign-in with the new password.
  # It stops at the first failure, shows Hermes's own message, and restarts nothing after a failure.
  local b user pw pw2 out before after code
  for b in "$@"; do
    running "$b" || { say "${TITLE[$b]} isn't running, so its sign-in can't be set. Run: bash setup/team.sh start"; return 1; }
  done
  read -r -p "Web sign-in user name [controller]: " user; user="${user:-controller}"
  while :; do
    IFS= read -rs -p "Choose a web sign-in password (at least 12 characters; nothing will appear): " pw; printf '\n'
    IFS= read -rs -p "Type it again: " pw2; printf '\n'
    pw="${pw%$'\r'}"; pw2="${pw2%$'\r'}"        # a pasted password can carry a carriage return
    [ "$pw" = "$pw2" ] || { say "They didn't match. Try again."; continue; }
    [ ${#pw} -ge 12 ] || { say "Too short. Use at least 12 characters."; continue; }
    break
  done
  unset pw2
  # Show Hermes's messages, but never a line that contains the password.
  scrub() { local line; while IFS= read -r line; do
      [[ "$line" == *"install out of sync"* ]] && continue
      [[ "$line" == *"$pw"* ]] && line="(a line containing the password was hidden)"
      printf '    %s\n' "$line"; done; }
  back_to_named() { [ -d "$kit/state/$1/profiles/${PROFILE[$1]}" ] && in_bot "$1" hermes profile use "${PROFILE[$1]}" >/dev/null 2>&1 || true; }
  fail() { say "  STOPPED: $1"; say "  Nothing was restarted. Fix the cause above, then run: bash setup/team.sh password"; unset pw; return 1; }

  for b in "$@"; do
    before="$(grep -s 'password_hash:' "$kit/state/$b/config.yaml" | sha256sum)"
    # The Webapp reads its sign-in from the bot's default profile, so set it there.
    if ! out="$(docker compose exec -T -u hermes "$b" hermes profile use default 2>&1)"; then
      printf '%s\n' "$out" | scrub; fail "couldn't switch ${TITLE[$b]} to its default profile"; return 1
    fi
    if ! out="$(printf '%s' "$pw" | docker compose exec -T -u hermes "$b" hermes dashboard password --username "$user" --password-stdin 2>&1)"; then
      printf '%s\n' "$out" | scrub; back_to_named "$b"; fail "Hermes didn't accept the sign-in for ${TITLE[$b]} (its message is above)"; return 1
    fi
    back_to_named "$b"
    after="$(grep -s 'password_hash:' "$kit/state/$b/config.yaml" | sha256sum)"
    [ "$before" != "$after" ] || { fail "Hermes reported success, but ${TITLE[$b]}'s stored sign-in didn't change"; return 1; }
    say "  sign-in saved for ${TITLE[$b]} (stored as a hash only); restarting it"
    compose restart "$b" >/dev/null 2>&1
    wait_ready "$b" || { fail "${TITLE[$b]} didn't come back after the restart"; return 1; }
    # One sign-in with the new password, sent on standard input (never on a command line).
    code="$(printf '%s' "$pw" | python3 -c 'import json,sys; print(json.dumps({"provider":"basic","username":sys.argv[1],"password":sys.stdin.read()}))' "$user" \
      | curl -s -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:${PORT[$b]}/auth/password-login" -H 'content-type: application/json' --data-binary @- || true)"
    [ "$code" = 200 ] || { fail "${TITLE[$b]} restarted but refused the new password (HTTP ${code:-none})"; return 1; }
    say "  ${TITLE[$b]}: the new password signs in"
  done
  unset pw
}

start_bots() {
  mkdir -p "$kit/work/analyst/outbox" "$kit/work/auditor/outbox" "$kit/work/assistant/outbox"
  compose up -d "${BOTS[@]}" keeper >/dev/null
  for b in "${BOTS[@]}"; do
    if has_pass "$b"; then wait_ready "$b" || true
    else
      # Before its sign-in is set, the Webapp doesn't open at all (by design), so wait for Hermes itself.
      wait_started "$b" && say "  ${TITLE[$b]} started. Its web page opens once the sign-in is set."
    fi
  done
}

wait_started() {  # wait_started <bot>: until Hermes answers inside the bot's container
  for _ in $(seq 1 45); do
    in_bot "$1" hermes --version >/dev/null 2>&1 && return 0
    sleep 2
  done
  say "  ${TITLE[$1]} didn't start (see TROUBLESHOOTING.md)"; return 1
}

# Ask the keeper to do something as the Controller, and wait for its answer.
ask_keeper() {  # ask_keeper <type> <payload-json> <seconds>
  local id; id="$(date -u +%Y%m%dT%H%M%S)-ctl$$"
  mkdir -p "$kit/work/controller/requests"
  printf '{"request_id":"%s","type":"%s","company":"%s","payload":%s}' "$id" "$1" "$company" "$2" > "$kit/work/controller/requests/.$id.tmp"
  mv "$kit/work/controller/requests/.$id.tmp" "$kit/work/controller/requests/$id.json"
  for _ in $(seq 1 "$3"); do
    [ -f "$team/results/controller/$id.json" ] && { cat "$team/results/controller/$id.json"; return 0; }
    sleep 1
  done
  say "No answer from the keeper within $3 s. Is it running?  bash setup/team.sh status"; return 1
}

show_status() {
  step "The team"
  if [ "$company" = tallowmere-supply ] && command -v wslpath >/dev/null; then
    say "Initial reports folder for File Explorer:"
    wslpath -w "$kit/Initial Financial Information" || true
  fi
  for b in "${ALL[@]}"; do
    is_setup "$b" || continue
    state="$(docker inspect -f '{{.State.Status}}' "$project-$b-1" 2>/dev/null || echo 'not created')"
    printf '  %-20s %-10s %s\n' "${TITLE[$b]}" "$state" "$(address "$b")"
  done
  kstate="$(docker inspect -f '{{.State.Status}}' "$project-keeper-1" 2>/dev/null || echo 'not created')"
  link="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("url",""))' "$kit/state/keeper/sheet.json" 2>/dev/null || true)"
  printf '  %-20s %-10s %s\n' "Records keeper" "$kstate" "dashboard: ${link:-local stand-in only (no Google sheet set)}"
  say ""
  say "  Open an address in your browser and sign in. Keep this distro window open while you work:"
  say "  WSL stops an idle distro, and the bots stop with it."
}

cmd="${1:-help}"; shift || true
case "$cmd" in
  setup)
    pick "${1:-analyst}"
    step "Folders and settings"
    if [ "$company" = tallowmere-supply ] && ! grep -q '^KIT_EXAMPLE_REPLAY=' .env; then
      echo 'KIT_EXAMPLE_REPLAY=1' >> .env
      say "  example replay on (the fictional example's dates are in the past; see DATA-DROPS.md)"
    fi
    for b in "${BOTS[@]}"; do bash "$kit/setup/init-bot.sh" "$b" | sed 's/^/  /'; done
    step "Bot image (the first build downloads about 1 GB)"
    compose build "${BOTS[0]}" 2>&1 | tail -1
    compose build keeper 2>&1 | tail -1
    step "API key"
    need=(); for b in "${BOTS[@]}"; do has_key "$b" || need+=("$b"); done
    if [ ${#need[@]} -gt 0 ]; then for b in "${need[@]}"; do bash "$kit/setup/enter-key.sh" "$b" < /dev/tty || exit 1; break; done
      for b in "${need[@]:1}"; do cp -p "$kit/state/${need[0]}/.env" "$kit/state/$b/.env"; done
    else say "  already stored"; fi
    step "Starting"
    start_bots
    step "Naming each bot's workspace"
    for b in "${BOTS[@]}"; do name_bot "$b"; say "  ${TITLE[$b]}: profile ${PROFILE[$b]}"; done
    step "Web sign-in"
    need=(); for b in "${BOTS[@]}"; do has_pass "$b" || need+=("$b"); done
    if [ ${#need[@]} -gt 0 ]; then set_password "${need[@]}" < /dev/tty || exit 1; else say "  already set (change it with: bash setup/team.sh password)"; fi
    compose restart "${BOTS[@]}" >/dev/null; for b in "${BOTS[@]}"; do wait_ready "$b" || true; done
    step "First forecast"
    if ask_keeper forecast.refresh '{}' 180 >/dev/null; then say "  made and published (see the dashboard)"; else say "  not made yet: bash setup/team.sh refresh"; fi
    step "First-run check"
    bash "$kit/setup/first-run-check.sh" || true
    show_status ;;
  start)   pick "${1:-}"; start_bots; show_status ;;
  stop)    pick "${1:-}"; extra=(); [ -z "${1:-}" ] && extra=(keeper)
           compose stop "${BOTS[@]}" "${extra[@]}" 2>&1 | tail -1; say "Stopped: ${BOTS[*]} ${extra[*]}" ;;
  status)  show_status ;;
  check)   bash "$kit/setup/first-run-check.sh" "$@" ;;
  onboard) source "$kit/setup/onboard.sh" ;;
  approve) python3 "$kit/scripts/review_proposals.py" --kit "$kit" ;;
  key)     bash "$kit/setup/enter-key.sh" "${1:-all}"; pick ""; compose restart "${BOTS[@]}" >/dev/null; say "Restarted: ${BOTS[*]}" ;;
  password) pick ""; start_bots; set_password "${BOTS[@]}" || exit 1; show_status ;;
  refresh) ask_keeper forecast.refresh '{}' 180 | python3 -m json.tool ;;
  reset-example) bash "$kit/setup/reset-example.sh" ;;
  drop)
    [ "${1:-}" = check ] && [ -n "${2:-}" ] || { say "usage: bash setup/team.sh drop check <folder named YYYY-MM-DD>"; exit 1; }
    folder="$2"; [[ "$folder" = /* ]] || folder="$here/$folder"
    [ -d "$folder" ] || { say "No folder $2 (looked in $folder)."; exit 1; }
    today=()   # example replay: judge "the future" from the drop's own week, as the keeper does
    if [ "$(envval KIT_EXAMPLE_REPLAY)" = 1 ]; then
      d="$(basename "$folder")"; next="$(date -d "$d + 1 day" +%F 2>/dev/null || true)"; [ -n "$next" ] && today=(--today "$next")
    fi
    if [ -f "$kit/company/$company/onboarding.json" ]; then
      docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
        --user "$(id -u):$(id -g)" -v "$kit/scripts:/scripts:ro" -v "$kit/company/$company:/company:ro" \
        -v "$team:/team:ro" -v "$folder:/reports/$(basename "$folder"):ro" \
        --entrypoint /opt/fas-venv/bin/python "$project-keeper:0.23.5-1" /scripts/refresh.py check \
        --company /company --team /team --drop "/reports/$(basename "$folder")" "${today[@]}"
      exit $?
    fi
    python3 "$kit/scripts/refresh.py" check --team "$team" --drop "$folder" "${today[@]}" ;;
  memory)
    sub="${1:-list}"; shift || true
    case "$sub" in
      list|pending|show|digest) python3 "$kit/scripts/memory.py" "$sub" "$@" --team "$team" ;;
      approve|reject|retire)
        id="${1:?give the record ID, for example M-0007}"; shift
        python3 "$kit/scripts/memory.py" show "$id" --team "$team" | head -20
        read -r -p "Note for the record (why): " note
        read -r -p "Type YES to $sub $id: " ok
        [ "$ok" = YES ] || { say "Nothing changed."; exit 0; }
        if [ "$sub" = retire ]; then ask_keeper memory.retire "$(python3 -c 'import json,sys; print(json.dumps({"id":sys.argv[1],"reason":sys.argv[2]}))' "$id" "$note")" 30
        else python3 "$kit/scripts/memory.py" "$sub" "$id" --instruction "$note" --team "$team"; fi ;;
      *) say "usage: bash setup/team.sh memory [list|pending|show ID|approve ID|reject ID|retire ID|digest --bot analyst]" ;;
    esac ;;
  register)
    sub="${1:-list}"; shift || true
    case "$sub" in
      list|show) python3 "$kit/scripts/register.py" "$sub" "$@" --team "$team" ;;
      close) id="${1:?give the item ID}"; read -r -p "Closing note: " note
             ask_keeper register.close "$(python3 -c 'import json,sys; print(json.dumps({"id":sys.argv[1],"note":sys.argv[2]}))' "$id" "$note")" 30 ;;
      *) say "usage: bash setup/team.sh register [list|show ID|close ID]" ;;
    esac ;;
  google)
    sub="${1:-}"; shift || true
    mkdir -p "$kit/state/keeper"; chmod 700 "$kit/state/keeper"
    case "$sub" in
      key)
        if [ -t 0 ]; then
          say "Pipe the key file in from PowerShell instead of pasting it here:"
          say "  Get-Content \"\$env:USERPROFILE\\Downloads\\<key>.json\" -Raw | wsl -d <your distro> -- bash $kit/setup/team.sh google key"
          exit 1
        fi
        # The checker comes from a variable, so standard input stays free for the key itself.
        code="$(cat <<'PY'
import json, os, sys
raw = sys.stdin.read()
try:
    k = json.loads(raw)
except ValueError:
    sys.exit("That isn't a JSON key file. Nothing was saved.")
need = ("type", "client_email", "private_key", "token_uri")
if k.get("type") != "service_account" or not all(k.get(x) for x in need):
    sys.exit("That isn't a service-account key (it needs type, client_email, private_key, token_uri). Nothing was saved.")
path = sys.argv[1]
fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    json.dump(k, f)
os.replace(path + ".tmp", path)
print("Saved (readable only by you; only the keeper container can see it).")
print("Share your Google Sheet with this address as Editor:", k["client_email"])
print("Then delete the downloaded key file from your Downloads folder.")
PY
)"
        python3 -c "$code" "$kit/state/keeper/google-key.json"
        ;;
      sheet)
        read -r -p "Paste the Google Sheet's link: " url
        python3 - "$kit/state/keeper/sheet.json" "$url" <<'PY'
import json, re, sys
m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]{20,})", sys.argv[2])
if not m:
    sys.exit("That doesn't look like a Google Sheets link (…/spreadsheets/d/<id>/…). Nothing was saved.")
json.dump({"spreadsheet_id": m.group(1), "url": f"https://docs.google.com/spreadsheets/d/{m.group(1)}/edit"}, open(sys.argv[1], "w"))
print("Saved. Next: bash setup/team.sh google check --layout")
PY
        chmod 600 "$kit/state/keeper/sheet.json" 2>/dev/null || true ;;
      check) compose run --rm --no-deps keeper google-check "$@" ;;
      *) say "usage: bash setup/team.sh google key|sheet|check [--layout]" ;;
    esac ;;
  *) sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//' ;;
esac
