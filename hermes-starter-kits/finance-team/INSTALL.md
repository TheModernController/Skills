# Install: the finance team on Windows 11

**Following the video?** Your first dashboard uses the included example. You do not need your own reports yet. After practice, follow [guided setup](ONBOARD.md).

These steps set up the Cash-Flow Analyst and the records keeper in a dedicated Linux environment on your PC, then replay two weeks of the fictional example.

- **Time:** about 45 minutes, most of it downloads, plus 20–30 minutes if you connect Google.
- **What you'll type:** a few commands, copied from here. You never need to edit a program file.
- **Verified on:** Windows 11, WSL 3.0.5, Ubuntu 24.04, Docker Engine 29.10, Hermes Agent v0.23.5 ([VERSIONS.md](VERSIONS.md)).

Two words you'll see:
- **The distro** is the Linux environment, named `hermes-finance`. It can't see your Windows files or start Windows programs.
- **A container** is a sealed box inside it. Each worker, and the keeper, runs in its own container and sees only the folders it's given.

## Before you start

- [ ] **WSL.** In PowerShell, run `wsl --version`. You need WSL 2 or later. If the command fails, run `wsl --install`, restart the PC, and check again.
- [ ] **An API key with a spending limit.** In the [Claude Console](https://platform.claude.com/):
  1. Create a workspace just for this kit.
  2. Set a low **monthly spend limit** on it (for example $10).
  3. Create an API key in that workspace.
  4. Keep the key somewhere private. You'll type it once, into a hidden prompt.
  - Never paste the key into a chat, an email, a screenshot or any file in the kit.
- [ ] **About 10 GB** of free disk.
- [ ] **Optional:** a Google account for the dashboard. You can add it later.

## 1. Create the distro (PowerShell)

```powershell
wsl --install Ubuntu-24.04 --name hermes-finance --no-launch
```

- **When it works:** it ends without an error. Any distros you already have aren't changed.
- **If not:** "`--name` isn't recognized" means WSL is too old. Run `wsl --update` and try again.

## 2. Get the kit and prepare the distro (PowerShell)

```powershell
wsl -d hermes-finance -u root -- bash -c "git clone --depth 1 https://github.com/TheModernController/Skills.git /opt/Skills && bash /opt/Skills/hermes-starter-kits/finance-team/setup/setup-wsl-distro.sh finance"
```

This does four things:
- creates a user named `finance`;
- installs Docker Engine, the program that runs the containers, from Docker's official repository;
- copies the kit to `/home/finance/finance-team`;
- switches off Windows access for this distro: no Windows drives, and no starting Windows programs.

**When it works:** the last lines say `Done: Docker version …` and `Kit copied to /home/finance/finance-team`.

## 3. Restart the distro and open it (PowerShell)

```powershell
wsl --terminate hermes-finance
wsl -d hermes-finance
```

You're now in a Linux window as `finance`. Run every command from here on in this window.

> **Keep this window open while you use the team.** WSL shuts down a distro once nothing is using it, and the team stops with it. If a worker stops answering, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md#running).

## 4. Go to the kit

```bash
cd ~/finance-team
```

Setup turns on *example replay* for the fictional company by itself.
- **Why:** the example's records are dated December 2026, so replay treats "today" as the day after the newest data. Deadlines such as a 10-day discount window then behave as they did at the time.
- **Your own company:** it stays off ([CUSTOMIZE.md](CUSTOMIZE.md)).

## 5. Set up the team

```bash
bash setup/team.sh setup
```

It walks you through everything, in order:

1. **Folders and settings,** including example replay for the fictional company.
2. **Building the containers.** The first build downloads about 1 GB: from a couple of minutes on a fast connection to 15 minutes or more on a slow one. Nothing moves on screen until it finishes.
3. **Your API key.** Paste it at the prompt and press Enter. Nothing appears as you paste; that's intended. It's saved where only your user can read it, and never printed.
4. **Starting** the Cash-Flow Analyst and the keeper, in a few seconds. The analyst's web page stays closed until the next step gives it a sign-in.
5. **A web sign-in** for the analyst's chat page. Press Enter to keep the user name `controller`, then choose a password of at least 12 characters and type it twice (hidden). Only a scrambled form (a hash) is stored. The script restarts the analyst and signs in once to prove the password works; this takes about a minute.
6. **The first forecast,** made from the company folder (as of 30 November) and published to the dashboard.
7. **The first-run check,** which ends with `== 12 passed, 0 failed, 0 warning(s)`. Its last pass compares the example's forecast with the kit's answer key.
   - If you removed `answer-key/`, it ends `== 11 passed, 0 failed, 1 warning(s)` instead; that warning is expected.
   - Every FAIL line names the fix.
8. **The team's status and the analyst's address.**

**When it works:**

```
  Cash-Flow Analyst    running    http://localhost:19131/?profile=cash-flow-analyst
  Records keeper       running    dashboard: local stand-in only (no Google sheet set)
```

**Optional:** prove the key works, for well under a cent:

```bash
bash setup/team.sh check --with-model
```

## 6. Check the first forecast

Setup has already made it. To make it again at any time:

```bash
bash setup/team.sh refresh
```

- **When it works:** the answer starts with `"outcome": "refreshed"`. Under `results`, `"nothing new"` means there's no new data drop and nothing has changed; `"succeeded"` means a new forecast was made and published.
- **If not:** "No answer from the keeper" means the keeper isn't running. Run `bash setup/team.sh start`, then try again.

## 7. Open the analyst in your browser (Windows)

1. Open **http://localhost:19131/?profile=cash-flow-analyst** in Edge or Chrome.
   - The address works only on this PC; nothing is published to your network.
2. Sign in as `controller` with your password.
3. If a "Share usage stats?" bar appears, choose either option; it doesn't affect the team.
4. Type: **"Brief me on the current forecast."**

The browser tab shows the worker's name (*… cash-flow-analyst · Hermes*), so you can tell the workers apart later.

## 8. Replay week 1

Put the first weekly data drop in the inbox, as you or another program would each week:

```bash
cp -r examples/weekly-drops/tallowmere-supply/2026-12-06 inbox/tallowmere-supply/
```

In the chat, type **"Update the forecast and brief me."**

- **What you'll see:**
  - the analyst asks the keeper to refresh;
  - it explains what changed against last week's forecast, why it matters, and what it needs you to decide;
  - it ends with the run ID and the dashboard link.
- **Try a follow-up:** *"What would it cost to draw $50,000 on the line for four weeks in January?"*

## 9. Replay week 2, and give a preference

1. In the chat: **"From now on, lead with the low point and keep briefings under 150 words."** The analyst confirms it's noted.
2. Copy the second drop and ask again:

   ```bash
   cp -r examples/weekly-drops/tallowmere-supply/2026-12-13 inbox/tallowmere-supply/
   ```

   Start a **new chat** in the left sidebar and type **"Update the forecast."**

   - **What you'll see:** the briefing follows your preference without being told again. It's in the team's memory, which you can check with `bash setup/team.sh memory list`.
3. Optional: **"Marrowfield gives us 2% if we pay within 10 days. Should we pay MLW-88530 early?"** The answer is a scenario marked *not agreed*, with the saving, the effect on cash and the risk.

## 10. Find the outputs

- **In the browser:** click the panel icon at the top right ("Show right sidebar"), open **forecasts**, then the newest run.
  - Click **briefing.md** to read the briefing.
  - Right-click **cash-forecast.xlsx → Download**, and open it in Excel. Its closing-cash cells are formulas, not typed numbers.
- **From Windows File Explorer:** `\\wsl.localhost\hermes-finance\home\finance\finance-team\team\tallowmere-supply\forecast\runs`
- **The dashboard:**
  - **With Google connected** ([GOOGLE-SETUP.md](GOOGLE-SETUP.md)): the sheet updates in place after every refresh.
  - **Without Google:** its content goes to `team/tallowmere-supply/dashboard/local-sheet.json`, which is a test file. The workbook is the readable output.

| In each run folder | What it is |
|---|---|
| `cash-forecast.xlsx` | The workbook. Its formulas calculate every week |
| `briefing.md` | The analyst's briefing for this run |
| `variance.json` | Last week against the previous forecast, and what changed |
| `briefing-facts.json`, `weekly-values.csv`, `forecast-lines.csv` | The figures behind the briefing, and every line with its basis |
| `refresh.json`, `validation.json`, `manifest.json` | Where the data came from, the checks it passed, and the files used |

## 11. Approve or reject a change

Ask the analyst: **"Pellham is paying faster now. Change their collection assumption to 10 days."** It can't change it itself; it files a *proposal*. Then, in the distro window:

```bash
bash setup/team.sh approve
```

- It shows the assumption **as approved now** next to the **proposed** change, with the analyst's reason.
- Choose **a**pprove, **r**eject or **s**kip. Nothing is recorded until you type `YES`.
- Items the workers asked to remember that need your approval are shown here too.

## 12. Optional: try a bad week

```bash
cp -r examples/weekly-drops/tallowmere-supply/2026-12-20 inbox/tallowmere-supply/
```

Ask **"Update the forecast."**
- The drop is refused, and the analyst explains each problem: a missing file, a balance that doesn't roll forward, and a duplicate bill.
- The dashboard says REFRESH FAILED and keeps the last good forecast.

## Start the example again

```bash
bash setup/team.sh reset-example
```

Type `RESET`. The example's forecasts, memory, task list and inbox are moved to `archive/`, never deleted, and a fresh 30 November forecast is made. Your key, password and settings stay.

## Everyday commands

| To | Run (in `~/finance-team`) |
|---|---|
| Start the team, and see its address | `bash setup/team.sh start` |
| See what's running | `bash setup/team.sh status` |
| Stop the team | `bash setup/team.sh stop` |
| Refresh now, without asking the analyst | `bash setup/team.sh refresh` |
| Check a data drop before using it | `bash setup/team.sh drop check <folder>` |
| Review proposals and memory waiting for you | `bash setup/team.sh approve` |
| See or correct what the team remembers | `bash setup/team.sh memory list` (also `pending`, `show M-0001`, `retire M-0001`) |
| See the shared task list | `bash setup/team.sh register list` |
| Replace the API key or the web password | `bash setup/team.sh key` / `bash setup/team.sh password` |
| Run the first-run check again | `bash setup/team.sh check` |

## Removing it

| To | Run |
|---|---|
| Delete the API key | Delete it in the Claude Console. The kit's copy is in `~/finance-team/state/analyst/.env` |
| Remove the containers and images | `cd ~/finance-team/docker && docker compose --profile auditor --profile assistant down --rmi all` |
| Remove the whole environment | `wsl --unregister hermes-finance` (PowerShell). **This deletes everything inside `hermes-finance`, and only that distro.** Double-check the name first |

## Next

- Connect the dashboard: [GOOGLE-SETUP.md](GOOGLE-SETUP.md).
- Use your own company: [CUSTOMIZE.md](CUSTOMIZE.md).
