# Sourced from team.sh. Only the controller has access to these mounts.
[ "$company" = tallowmere-supply ] || { say "This guide is for switching from the demo only."; exit 1; }
for f in company/my-company team/my-company inbox/my-company; do
  if [[ -e "$kit/$f" || -L "$kit/$f" ]]; then say "Already exists: $f. No changes."; exit 1; fi
done
draft="$kit/work/analyst/onboarding.json"
[[ -f "$draft" && ! -L "$draft" ]] || { say "Finish the interview in Hermes first."; exit 1; }
mkdir -p "$kit/archive"
stage="$(mktemp -d "$kit/archive/onboarding.XXXXXXXX")"
say "If you have connected Google Sheets, check the sharing list before approving. The same sheet will update."
docker run --rm -i --network none --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" -e PYTHONUNBUFFERED=1 -e HOME=/tmp -e MPLCONFIGDIR=/tmp --memory=1g \
  -v "$kit/scripts:/scripts:ro" -v "$kit/Initial Financial Information:/reports:ro" \
  -v "$draft:/draft/onboarding.json:ro" -v "$stage:/stage" \
  --entrypoint /opt/fas-venv/bin/python "$project-keeper:0.23.5-1" /scripts/review_onboarding.py
test -s "$stage/company/my-company/onboarding.json"
cp -p .env "$stage/old.env"
cp -a "$kit/approvals" "$stage/previous-approvals"
say "Backup and preview: $stage"
compose stop analyst keeper
# Leave previous work products out of the new company's scenarios and proposals.
mv "$kit/work/analyst" "$stage/practice-work"
mv "$stage/company/my-company" "$kit/company/my-company"
cp "$stage/approvals/"*.csv "$kit/approvals/"
sed -i '/^KIT_COMPANY=/d; /^KIT_EXAMPLE_REPLAY=/d' .env
printf '\nKIT_COMPANY=my-company\nKIT_EXAMPLE_REPLAY=0\n' >> .env
bash "$kit/setup/init-bot.sh" analyst
BOTS=(analyst)
start_bots
bash "$kit/setup/team.sh" refresh | tee "$stage/refresh.json"
python3 - "$stage/refresh.json" <<'PY'
import json,sys
r=json.load(open(sys.argv[1]))
r=r.get('result',r)
if not r.get('publish',{}).get('verified'):
    sys.exit('Company switched. Dashboard update unverified. Check status and retry refresh before relying on it.')
PY
say "Open the analyst in a new chat and ask for your first briefing."
