# Connect the dashboard to Google Sheets

The Cash-Flow Analyst's dashboard is one Google Sheet that the team's records keeper updates in place. Its link never changes. This takes about 20–30 minutes, once.

You can skip this. Without it, the keeper publishes to a local stand-in file (`team/<company>/dashboard/local-sheet.json`), and everything else works.

## What you're setting up, and why it's safe

- **The sign-in:** a *service account*, a Google identity for software, with no password and no access to anything until you share a file with it.
- **What it can reach:** it gets one key file, and it can open only the sheet you share with it. It can't see your Drive, mail or other files.
- **Where the key lives:** only the keeper container can read it (`state/keeper/`, readable by you alone). The bots can't reach Google at all.
- **Who sees the sheet:** it stays private (General access: Restricted). You choose who else may view it.

We recommend a separate free Google account just for this, so the setup can never touch your own Drive.

## 1. A Google Cloud project with the Sheets API

1. Sign in at [console.cloud.google.com](https://console.cloud.google.com) with the account you'll use for the dashboard.
2. **Select a project → New project.** Name it, for example, `finance-team-dashboard`. Leave the organization as **No organization**.
3. Go to **APIs & Services → Library**, search for **Google Sheets API**, and click **Enable**. No billing account is needed.

## 2. A service account and its key

1. Go to **IAM & Admin → Service Accounts → Create service account**. Name it `finance-team-keeper`. Skip the optional steps: it needs **no roles**.
2. Open the account, then go to **Keys → Add key → Create new key → JSON**. A `.json` file downloads.
   - If Google says key creation is disabled, the account belongs to an organization that blocks keys. Organizations created since May 2024 do this by default. Use a personal account with no organization, or ask the organization's admin.
3. Treat that file like a password:
   - don't email it, paste it into a chat, or commit it;
   - you'll load it in step 4, then delete it.

## 3. The sheet

1. Create a blank sheet at [sheets.new](https://sheets.new). The keeper renames it and adds the tabs.
2. Click **Share**:
   - add the service account's address (`finance-team-keeper@<project>.iam.gserviceaccount.com`, shown in step 4) as **Editor**, and untick **Notify people**;
   - under **General access**, keep **Restricted**;
   - add anyone else who should see the dashboard, as **Viewer**.
3. Copy the sheet's link from the address bar.

## 4. Load the key and the link (inside the kit)

Load the key **from PowerShell**, so it never appears on screen:

```powershell
Get-Content "$env:USERPROFILE\Downloads\<key-file>.json" -Raw | wsl -d hermes-finance -- bash /home/finance/finance-team/setup/team.sh google key
```

(If you named the distro or user differently in [INSTALL.md](INSTALL.md), change `hermes-finance` and `/home/finance` to match.) It prints the service account's address. If you haven't shared the sheet with that address yet, do it now. Then **delete the downloaded key file**.

Then, in the distro window:

```bash
bash setup/team.sh google sheet            # paste the sheet's link
bash setup/team.sh google check --layout   # opens the sheet and lays out the tabs, protections and chart
```

`google check` names the sheet and its tabs. The next refresh publishes to it:

```bash
bash setup/team.sh refresh
```

## What's on the sheet

| Tab | Contents |
|---|---|
| **Dashboard** | Status line (run ID, as-of date, last successful refresh); current cash; buffer; low point; chart; the analyst's briefing; missing or stale information |
| **Projection** | 13 weeks, base case and any what-ifs, labelled "not agreed" |
| **Variance** | Last week against the previous forecast, and what changed |
| **Assumptions** | Approved assumptions used, and items not used |
| **Sources** | Input files and checksums, the last refresh attempt |
| **History** | One row per published run |
| **Your inputs** | The one tab for you to type in. A row becomes a *proposal* that you approve with `team.sh approve`. It never changes the forecast by itself. |

The other tabs are protected with a warning. If you edit one anyway, the keeper logs your edit, tells you, and replaces it at the next publish.

## How to read the status line

| It says | Meaning |
|---|---|
| **CURRENT** | Every figure below is from the run named, and was read back and checked after publishing |
| **UPDATING** | A publish is in progress, or was interrupted. Don't rely on the figures until it says CURRENT |
| **REFRESH FAILED** | New data was refused (the reason is shown). The figures are the last good forecast, named on the line |
| **PUBLISH CHECK FAILED** | What's on the sheet didn't match the forecast files. Don't rely on it; the keeper's log has details |
| **STALE** (line 3) | No successful refresh for more than 8 days. Google works this out itself, so it shows even when your PC is off |

## What works when your PC is off

- **Works:** the sheet, with the last published forecast, chart, briefing, history and the STALE warning.
- **Needs the PC (and the distro) running:** the bots, chat, refreshes, publishing, Excel downloads and schedules.

## Removing access

- **Remove access to the sheet:** delete the service account's row in the sheet's **Share** dialog.
- **Make the key useless:** delete the key in **IAM & Admin → Service Accounts → Keys**.
- **Remove it from the kit:** `rm state/keeper/google-key.json state/keeper/sheet.json`.
