#!/usr/bin/env bash
# First-run check for the Cash-Flow Analyst. setup/team.sh setup runs it for you; run it again (bash setup/team.sh check)
# whenever you change your company files. Without --with-model it makes no API calls and costs nothing.
#
#   bash setup/first-run-check.sh              isolation, web sign-in, key stored, company files, a forecast run without the model
#   bash setup/first-run-check.sh --with-model also one tiny request to Claude (well under 1 cent) to prove the key works
#
# It never prints your key. Every FAIL line names the fix or the TROUBLESHOOTING.md entry.
set -uo pipefail
kit="$(cd "$(dirname "$0")/.." && pwd)"
cd "$kit/docker"
project="$(grep -s '^KIT_PROJECT_NAME=' .env | cut -d= -f2)"; project="${project:-hermes-finance}"
c="$project-analyst-1"
port="$(grep -s '^KIT_ANALYST_PORT=' .env | cut -d= -f2)"; port="${port:-19131}"
profile=cash-flow-analyst
pass=0; fail=0; warn=0
ok()   { echo "PASS  $1"; pass=$((pass+1)); }
bad()  { echo "FAIL  $1"; fail=$((fail+1)); }
note() { echo "WARN  $1"; warn=$((warn+1)); }
inbot() { docker compose exec -T -u hermes analyst "$@" 2>&1 | grep -v 'install out of sync'; return "${PIPESTATUS[0]}"; }

echo "== 1. The bot is running"
if [ "$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = true ]; then ok "container $c is running"
else bad "container $c isn't running: bash setup/team.sh start"; echo "== stopped early"; exit 1; fi

echo "== 2. Isolation"
iso="$(bash "$kit/setup/check-isolation.sh" "$c" 2>&1)"; rc=$?
echo "$iso" | grep -E '^(PASS|FAIL)' | sed 's/^/      /'
[ $rc = 0 ] && ok "every isolation check passed" || bad "an isolation check failed (lines above); see TROUBLESHOOTING.md"

echo "== 3. The Webapp, on this PC only"
code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port/" || true)"
[ "$code" = 302 ] && ok "Webapp answers on 127.0.0.1:$port and sends you to sign in" || bad "Webapp not answering on 127.0.0.1:$port (HTTP ${code:-none}): bash setup/team.sh start"
if grep -qs 'password_hash:' "$kit/state/analyst/config.yaml"; then   # the Webapp reads it from the default profile
  ok "a sign-in password is set (stored as a hash)"
else bad "no sign-in password: bash setup/team.sh password"; fi
wrong="$(curl -s -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:$port/auth/password-login" -H 'content-type: application/json' -d '{"provider":"basic","username":"first-run-check","password":"not-the-password"}' || true)"
[ "$wrong" = 401 ] && ok "a wrong password is refused" || bad "a wrong password wasn't refused (HTTP $wrong)"
[ -d "$kit/state/analyst/profiles/$profile" ] && ok "the bot's workspace is named: open http://localhost:$port/?profile=$profile" || note "no named profile yet (bash setup/team.sh setup names it)"

echo "== 4. API key stored (not shown)"
envf="$kit/state/analyst/.env"
if [ -f "$envf" ] && [ "$(stat -c %a "$envf")" = 600 ] && [ "$(grep -c '^ANTHROPIC_API_KEY=sk-ant-' "$envf")" = 1 ]; then
  ok "one key in state/analyst/.env, readable only by you"
else bad "no key stored, or the file's permissions aren't 600: bash setup/team.sh key analyst"; fi
inbot hermes config get model.provider | tail -1 | grep -qx anthropic && ok "Hermes uses the Anthropic API" || bad "model.provider isn't anthropic in state/analyst/config.yaml"
inbot hermes config get approvals.mode | tail -1 | grep -qx manual && ok "risky commands need your approval (approvals: manual)" || note "approvals.mode isn't manual"

echo "== 5. Company files"
out="$(inbot fas-python /workspace/kit/scripts/check_company.py --kit /workspace)"; rc=$?
echo "$out" | grep -E '^(FAIL|WARN)|^Company folder' | sed 's/^/      /'
[ $rc = 0 ] && ok "company files and approved assumptions are usable" || bad "fix the FAIL lines above (CUSTOMIZE.md explains each file), then rerun this check"

echo "== 6. A forecast run without the model"
inbot sh -c 'rm -rf /tmp/first-run && mkdir -p /tmp/first-run && cp /workspace/analyst/scenarios.csv /tmp/first-run/ 2>/dev/null; fas-python /workspace/kit/scripts/forecast.py run --workspace /tmp/first-run >/dev/null'
run="$(inbot cat /tmp/first-run/runs/latest.txt | tr -d '\r\n')"
status="$(inbot fas-python -c "import json;print(json.load(open('/tmp/first-run/runs/$run/run-status.json'))['status'])" | tr -d '\r\n')"
if [ "$status" = complete ]; then
  ok "forecast.py ran: status complete"
  inbot fas-python -c "
import json; f=json.load(open('/tmp/first-run/runs/$run/briefing-facts.json')); b=f['scenarios']['base']
print(f\"      {f['company']}, as of {f['as_of']}: opening cash {float(f['opening_cash_bank']):,.2f}; low point {float(b['low_point']['closing']):,.2f} in the week ending {b['low_point']['week_ending']}\")"
else
  bad "forecast.py status is '$status': read the problems below, then TROUBLESHOOTING.md"
  inbot cat "/tmp/first-run/runs/$run/run-status.json" | sed 's/^/      /'
fi
mkdir -p "$kit/work/first-run-check"
docker compose cp "analyst:/tmp/first-run/runs/$run" "$kit/work/first-run-check/" >/dev/null 2>&1
if [ "$status" = complete ] && grep -q 'Tallowmere' "$kit/work/first-run-check/$run/briefing-facts.json" 2>/dev/null && [ ! -d "$kit/answer-key" ]; then
  note "answer-key/ isn't in this copy of the kit, so the example run wasn't scored"
elif [ "$status" = complete ] && grep -q 'Tallowmere' "$kit/work/first-run-check/$run/briefing-facts.json" 2>/dev/null; then
  docker run --rm --network none --entrypoint /opt/fas-venv/bin/python \
    -v "$kit/answer-key:/key:ro" -v "$kit/work/first-run-check/$run:/run:ro" "$project-bot:0.23.5-1" /key/check_against_key.py --run /run \
    > "$kit/work/first-run-check/$run-score.json" 2>&1
  score="$(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(f\"{d['passed']}/{d['total']}\")" "$kit/work/first-run-check/$run-score.json" 2>/dev/null)"
  if [ -n "$score" ] && [ "${score%/*}" = "${score#*/}" ]; then ok "the example company matches the answer key ($score)"
  else bad "the example company doesn't match the answer key (${score:-no score}): see work/first-run-check/$run-score.json"; fi
else
  echo "      (your own company: there's no answer key, so check the workbook's 'Opening cash tie' sheet and a few lines by hand)"
fi
echo "      outputs: work/first-run-check/$run/ (this check's copy; published runs are in team/<company>/forecast/runs/)"

if [ "${1:-}" = --with-model ]; then
  echo "== 7. One tiny request to Claude"
  reply="$(inbot hermes chat -q 'Reply with exactly one word: READY' -Q -t todo --max-turns 1 | head -5)"
  if echo "$reply" | grep -q READY; then ok "the key works and Claude replied"
  else bad "no reply from Claude. Common causes: a mistyped key, the workspace spend limit reached, or no network (see TROUBLESHOOTING.md)"; echo "$reply" | grep -v -i 'sk-ant' | sed 's/^/      /'; fi
fi

echo "== $pass passed, $fail failed, $warn warning(s)"
[ "$fail" = 0 ] && echo "Next: open http://localhost:$port/?profile=$profile in your browser and sign in."
[ "$fail" = 0 ]
