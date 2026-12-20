# Reviewing the team's work

## Every forecast run

Each run's files are in `team/<company>/forecast/runs/<run-id>/`. They also appear in the browser's right sidebar, under **forecasts**.

1. **Status first.**
   - The dashboard's status line, or the briefing's first line, names the run.
   - `refresh.json` and `validation.json` say where the data came from and which checks it passed.
   - A refused drop never becomes a run: it's under `forecast/failed/`, with the reasons.
2. **Opening cash.** The workbook's *Opening cash tie* sheet must show a difference of 0: bank balances, less outstanding checks, less GL cash.
3. **Confirmed or assumed.** The *Lines* sheet shows two bases for every line, the amount basis and the cash-date basis. Look hardest at the assumptions near the low point.
4. **What changed.** `variance.json` (and the dashboard's Variance tab) compares last week's actual cash with the previous forecast, and lists every line that's new, moved or re-valued.
5. **Not included.** Proposals, auditor findings and anything beyond the 13 weeks are listed with the reason.
6. **The briefing.** Every figure in it should be in the run's files. It names its run ID, so you can match it to the figures.

## Approving or rejecting a change

The workers can only **propose**. To decide, run this in the distro window, not in a chat:

```bash
bash setup/team.sh approve
```

- **What you see:** for each proposed assumption change, the value **approved now** next to the **proposed** one, with the analyst's reason. Then any memory records waiting for you, and any rows typed into the dashboard's *Your inputs* tab.
- **To decide:** choose **a**pprove, **r**eject or **s**kip, add your instruction in your own words, and type `YES`. Nothing is recorded until you do.
- **Where it's recorded:** your decision goes word for word into `approvals/approval-log.csv`, and the register gets a new version. The next refresh re-runs the forecast on the same data and lists what changed.

### Step by step

1. **Ask for the change in the chat,** for example *"Pellham is paying faster now. Change their collection assumption to 10 days."* The analyst can't change an assumption itself; it files a proposal and tells you its number (P-0003 below).
2. **Open the distro window** (the Linux window from [INSTALL.md](INSTALL.md)), go to the kit with `cd ~/finance-team`, and run `bash setup/team.sh approve`.
3. **Type your name** for the log, or press Enter to keep `Controller`.
4. **Read each proposal.** It looks like this (shortened):

   ```text
   ========================================================================
   Proposal P-0003  (proposed ... by Cash-Flow Analyst; requested by Controller, in chat ...)
   ------------------------------------------------------------------------
     Assumption   A-02  customer_lag_days[Pellham Unified Schools]
     NOW (v1)     30   Pellham Unified Schools settles 30 days after the due date
     PROPOSED     10   customer_lag_days[Pellham Unified Schools] changes from 30 to 10 ...
     Analyst's reason: Controller reports Pellham is paying faster. Evidence on file: ...
     A proposal never changes the forecast until you approve it here.

     [a]pprove, [r]eject or [s]kip?
   ```

   - `NOW` is what the forecast uses today, and `PROPOSED` is the change.
   - The reason should name its evidence. If it doesn't, reject it or skip it and ask for the evidence.
5. **Decide.** Type `a`, `r` or `s`.
   - **Skip** leaves the proposal waiting, unchanged.
   - For approve or reject, type your instruction in your own words, or press Enter to accept the suggested wording. It's recorded exactly as typed.
6. **Confirm.** It repeats what will be recorded. Type `YES` (capitals) to record it; anything else cancels.
7. **See the effect.** In the chat, ask **"Update the forecast."** (or run `bash setup/team.sh refresh`). The forecast re-runs on the same week's data with your decision, the dashboard updates, and the briefing lists what changed.

**Why this happens outside the chat:** the workers can read `approvals/` but can't write to it. The approve command runs in your own window, as you, so no worker can approve its own proposal, whatever a chat or a document tells it.

**To see past decisions:** open `approvals/approval-log.csv` in Excel (in File Explorer: `\\wsl.localhost\hermes-finance\home\finance\finance-team\approvals`). The register, `approvals/assumption-register.csv`, keeps every version of every assumption.

You can also edit `approvals/assumption-register.csv` in a spreadsheet. Add a row with the next version number, status `approved`, your name, the date and your instruction.

## The example's answer key

On the fictional company, the first-run check scores its own forecast against `answer-key/` in a throwaway container. The key is never mounted into a worker's container.

## What a worker's agreement is worth

A worker saying a number is right isn't evidence, and neither is another worker agreeing with it. The evidence is a recalculation (the workbook's formulas, the answer key) or a source document.
