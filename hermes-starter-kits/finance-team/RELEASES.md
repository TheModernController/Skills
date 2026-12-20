# Releases

The kit is released part by part, with each part of the video series, so it always matches what that part shows and what was tested.

## Part 1: the Cash-Flow Analyst and the team's foundation

**Included and documented:**

| Area | Files |
|---|---|
| The Cash-Flow Analyst | `skills/cash-flow-analyst/`, `hermes-config/config.analyst.yaml`, `templates/scenarios.csv` |
| The calculations | `scripts/forecast.py`, `scripts/assumptions.py`, `scripts/approve_assumption.py`, `scripts/review_proposals.py`, `scripts/check_company.py`, `scripts/new_company.py`, `scripts/actions.py` |
| Weekly data | `scripts/refresh.py`, `DATA-DROPS.md`, `examples/weekly-drops/tallowmere-supply/` |
| The records keeper | `scripts/keeper.py`, `scripts/memory.py`, `scripts/register.py`, `scripts/dashboard.py`, `scripts/request.py`, `docker/Dockerfile.keeper`, `docker/requirements-keeper.txt` |
| The dashboard | `GOOGLE-SETUP.md` (Google Sheets; a local stand-in if you skip it) |
| Setup and checks | `setup/team.sh`, `setup/init-bot.sh`, `setup/enter-key.sh`, `setup/first-run-check.sh`, `setup/check-isolation.sh`, `setup/setup-wsl-distro.sh`, `setup/reset-example.sh` |
| The containers | `docker/Dockerfile`, `docker/requirements-bot.txt`, `docker/compose.yaml` |
| The example company | `company/tallowmere-supply/`, `approvals/`, `answer-key/` |
| Schedules (off) | `schedules/weekly-refresh.toml` |
| Guides | `README.md`, `INSTALL.md`, `GOOGLE-SETUP.md`, `DATA-DROPS.md`, `CUSTOMIZE.md`, `REVIEWING.md`, `SCHEDULES.md`, `TROUBLESHOOTING.md`, `VERSIONS.md`, `RELEASES.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md` |

**Fix, 20 December 2026:** connecting a Google Sheet after setup (the order in [INSTALL.md](INSTALL.md)) now gets the dashboard's formatting from `team.sh google check --layout` and the current forecast from the next `team.sh refresh`. Before, the new sheet stayed unformatted, and the refresh said "nothing new" and left it empty until the next week's data arrived. If you installed before this fix, download `scripts/keeper.py` and `scripts/dashboard.py` again, then run `bash setup/team.sh stop` and `bash setup/team.sh start`.

## Held back until Parts 2 and 3

These files are in the development copy but aren't part of the Part 1 release. The auditor's and assistant's services in `docker/compose.yaml` sit behind Compose *profiles* (`auditor`, `assistant`), so `team.sh setup` (analyst by default) never starts them.

| Part | Files |
|---|---|
| **Part 2: the Junior Auditor** | `skills/junior-auditor/`, `hermes-config/config.auditor.yaml`, `review-profiles/`, `close/`, `examples/auditor/`, `scripts/audit_checks.py`, `scripts/findings.py`, `scripts/decide_finding.py`, `scripts/review_forecast.py`, `schedules/friday-folder-review.toml`, and the answer-key files `auditor-expected.json` and `score_auditor.py` |
| **Part 3: the Personal Assistant and the full team** | `skills/personal-assistant/`, `hermes-config/config.assistant.yaml`, `scripts/review_assistant.py`, `scripts/tracker.py`, `scripts/agenda.py`, `scripts/reminders.py`, `schedules/daily-agenda.toml`, `schedules/friday-planning-brief.toml`, and the answer-key files `assistant-expected-agenda-2026-12-03.json` and `score_agenda.py` |

Each part adds its files, guides and tests when it's released. Nothing is published until it has been tested.
