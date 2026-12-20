# Troubleshooting

Start with the first-run check. It tests the setup in order and names the fix for each failure:

```bash
cd ~/finance-team && bash setup/team.sh check      # add --with-model to test the API key too (under a cent)
```

Then `bash setup/team.sh status` shows what's running and where.

## Setup

| Symptom | Likely cause and fix |
|---|---|
| `wsl --install ... --name` isn't recognized | WSL is too old. Run `wsl --update`, then try again |
| `docker: permission denied` | Your user was just added to the `docker` group. Close the window, then reopen it with `wsl -d hermes-finance` |
| The isolation check says a Windows drive is mounted | The distro wasn't restarted after setup. Run `wsl --terminate hermes-finance` in PowerShell, then open it again |
| Docker networking errors at start-up | All WSL 2 distros share one network. Docker running in another distro, or Docker Desktop, can conflict. Stop the other one first |
| `team.sh password` says "STOPPED" | The line above it is Hermes's own message. Nothing was restarted, and your old sign-in still works. Run `bash setup/team.sh status`, then `bash setup/team.sh password` again |
| The browser page won't load | The analyst isn't running, or it's still starting (it takes up to a minute). Run `bash setup/team.sh start` and use the address it prints |
| The browser rejects your password | Set a new one with `bash setup/team.sh password`. It ends by signing in once to prove the new password works |
| A warning: "install out of sync (pnpm ...)" | Hermes v0.23.5 prints this when commands run inside its container. Every check in this kit passed with it present |

## Running

| Symptom | Likely cause and fix |
|---|---|
| **The team stops by itself.** The chat page stops answering; `docker ps -a` shows containers "Exited (255)" | WSL shut the distro down because nothing was using it, and Docker and every container stopped with it. Keep a `wsl -d hermes-finance` window open while you work. Restart with `bash setup/team.sh start`. Running unattended isn't part of this release |
| "No answer from the keeper within … s. Is it running?" | The keeper isn't running (often for the reason above). Run `bash setup/team.sh start`, then repeat the command. Nothing you asked for was lost: requests wait in `work/controller/requests/` and `work/<worker>/outbox/requests/`, and the keeper handles them when it starts |
| The analyst says "the keeper hasn't answered" | The same: start the team. The analyst's request is queued |
| The analyst says the refresh found "nothing new" | No new drop is in `inbox/<company>/`, and nothing it depends on changed. See [DATA-DROPS.md](DATA-DROPS.md) for where drops go and how they're named |

## The dashboard

The **status line** (row 2 of the Dashboard tab) always says how far to trust the figures below it.

| It says | What happened, and what to do |
|---|---|
| **REFRESH FAILED** … | New data was refused. The reasons follow on the same line, and in full under `team/<company>/forecast/failed/`. The figures are still the last good forecast, named on the line. Fix the drop (or ask whoever produces it), then refresh. `bash setup/team.sh drop check <folder>` tests a drop without using it |
| **UPDATING** for more than a few minutes | A publish was interrupted, for example because the PC or distro stopped halfway. Start the team and run `bash setup/team.sh refresh`. Until it says CURRENT, don't rely on the figures |
| **PUBLISH CHECK FAILED** | What's on the sheet didn't match the forecast files when read back. Someone may have been editing at the same moment, or Google changed a value. Run `bash setup/team.sh refresh` again. If it repeats, the details are in `team/<company>/keeper-log.jsonl` |
| **STALE** (row 3) | No successful refresh for more than 8 days. Google works this out itself, so it shows even when your PC is off. Add the missing drops and refresh |
| Your edit to a figure disappeared | The system tabs are outputs. The keeper logged your edit (`team/<company>/dashboard/edits.jsonl`) and replaced it. To change an assumption, use the **Your inputs** tab, or ask the analyst for a proposal |

## Google

| Symptom | Likely cause and fix |
|---|---|
| `google check`: "the keeper can't open the sheet" … 403 or "permission" | The sheet isn't shared with the service account. Share it as **Editor** with the address `team.sh google key` printed |
| `google check`: 404 or "not found" | The link points at another sheet, or the sheet was deleted. Run `bash setup/team.sh google sheet` and paste the link again |
| Google says service-account key creation is disabled | The Google account belongs to an organization that blocks keys; organizations created since May 2024 do this by default. Use a personal Google account with no organization, or ask the organization's admin. See [GOOGLE-SETUP.md](GOOGLE-SETUP.md) |
| `team.sh google key` says "Pipe the key file in from PowerShell" | It reads the key from a pipe, so the key is never shown or typed. Use the PowerShell command in GOOGLE-SETUP.md |
| "That isn't a service-account key" | You picked another JSON file. The right one is the key you downloaded for the service account |

## Weekly data drops

| Symptom | Likely cause and fix |
|---|---|
| The drop isn't picked up ("waiting") | It's less than 2 minutes since a file in it changed, and there's no `READY` file. Wait, or create an empty `READY` file in the drop folder |
| "unchanged since it failed" | The keeper doesn't retry a drop that failed until its files change. Fix the files in the drop folder and refresh |
| "isn't later than the last accepted drop" | Each drop must be newer than the last one accepted. Check the folder name (the as-of date) |
| "balance does not roll" | Last week's closing balance plus this week's transactions doesn't equal this week's closing balance. A transaction is missing, or the balance is wrong |
| "as-of … is in the future" | The folder is dated after today. For the fictional example, setup turns on example replay; if you removed it, add `KIT_EXAMPLE_REPLAY=1` to `docker/.env` and run `bash setup/team.sh start` |
| The example's deadlines look already passed | The example's records are dated December 2026. Turn on example replay as above. For your own company, keep it off |

## Memory, approvals and the task list

| Message | Meaning |
|---|---|
| "remembered" | Recorded and in use from the next conversation |
| "pending_approval" | Recorded but **not in effect** until you approve it with `bash setup/team.sh approve`. Assumptions, policies, permissions, financing and decisions always wait for you |
| "quarantined" | The text read like an instruction to a worker (for example from inside a document), so it's stored as data only and never shown to a worker. Review it with `bash setup/team.sh approve`; retire it with `bash setup/team.sh memory retire <id>` |
| "already remembered" / "already picked up" | Nothing new to do; the earlier record or pickup stands |
| "updated existing item" | That issue is already on the task list, so the worker added to it instead of raising a duplicate |
| "refused" | The rules didn't allow it, and the reason is given. For example, only an item's owner or you can close it, and an item can't be handed straight back to the worker that sent it |
| A worker says it changed or approved an assumption | It can't: the approvals folder is read-only to workers. Check `approvals/assumption-register.csv`; only rows you approved count |

## The API key and costs

| Symptom | Likely cause and fix |
|---|---|
| "That doesn't look like an Anthropic API key" | The key should start with `sk-ant-`. Copy it again from the Claude Console |
| The first-run check's `--with-model` step fails | Run `bash setup/team.sh key` and paste the key again. Check it isn't revoked in the Console |
| Requests fail with a spend-limit or billing error | Your workspace hit its limit, or has no credit. Check the Console's usage before raising the limit |
| You want to know what a request cost | The Console's usage page is the bill |

## Your company's files

| Symptom | Likely cause and fix |
|---|---|
| `check_company.py`: "missing bank/bank-balances-2027-01-31.csv" | File names carry the as-of date, and it must match `as_of` in `company-profile.csv` |
| "opening cash tie: … must be 0" | Bank balances, less outstanding checks, don't equal GL cash. Find the difference in your reconciliation first. The forecast doesn't model deposits in transit |
| "a commitment refers to A-09, which has no approved row" | A commitment's `amount_basis` names an assumption that isn't approved. Approve it, or give the commitment an amount |
| "approved without an approver and date" | Fill `approved_by` and `approved_on` on that register row. Rows without them aren't used |
| "covers week endings only up to …" | A weekly assumption stops before the end of the 13 weeks. Approve a new version that reaches further, written with week-ending dates (see [CUSTOMIZE.md](CUSTOMIZE.md)). The analyst asks you about this |
| The forecast ignores your new assumption | It's still *proposed*. Approve it with `bash setup/team.sh approve` |
| A number in the briefing differs from the workbook | The workbook and `forecast.py` are the source. Tell the analyst, and check the run's `briefing-facts.json` |

## Finding the outputs

- **In the browser:** the right sidebar → **forecasts** → a run folder. Download `cash-forecast.xlsx` from there.
- **From Windows:** `\\wsl.localhost\hermes-finance\home\finance\finance-team\team\<company>\forecast\runs`. Copy a run folder to your Documents before opening it, so your edits stay out of the team's records.
- **The newest run** is named in `team/<company>/forecast/state.json` (`last_good`).
