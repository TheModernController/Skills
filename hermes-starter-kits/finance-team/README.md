# Hermes + Claude finance team: starter kit

**Starting with your own reports?** [Use the guided setup](ONBOARD.md) to go from the practice company to your first forecast.

A small AI finance team that runs on your own Windows PC, built for the three-part video series *Hermes + Claude: The Ultimate Accounting Weapon*. Everything works on a fictional company, Tallowmere Supply Co., until you switch it to your own.

> **This release goes with Part 1: the Cash-Flow Analyst**, plus the team's foundation (memory, approvals, task list, dashboard and weekly data). The Junior Auditor arrives with Part 2 and the Personal Assistant with Part 3. See [RELEASES.md](RELEASES.md).

## What's in it

| Piece | What it is, in plain words |
|---|---|
| **Hermes Agent** | Free, open-source software (by Nous Research) that runs AI *workers* on your computer. Each worker has a job description (a "skill"), its own folders, and a chat window in your browser |
| **Claude** | The AI model each worker thinks with. It's reached through your own Anthropic API key, with a monthly spending limit you set |
| **The Cash-Flow Analyst** | Keeps a 13-week cash forecast current from weekly data, explains each week's changes like a colleague, tests options such as early-payment discounts or a credit-line draw as scenarios, and asks you before anything changes |
| **The records keeper** | A small program with **no AI in it**. It runs the forecast calculations, keeps the team's memory and task list, and is the only part that can update your Google Sheet. The workers ask it; it follows fixed rules |
| **The dashboard** | One private Google Sheet, updated in place, so the link never changes. Optional: without Google, the keeper keeps the same content in a local file |

## What stays with you

- **The numbers are code.** `scripts/forecast.py` and the Excel workbook's formulas do the arithmetic. Claude reads the results and explains them, and never types a figure of its own.
- **You approve changes, outside the bots.** A worker can *propose* a new assumption or a change of policy, but only you approve it, with `bash setup/team.sh approve`. The folders holding approvals and your company's records are read-only to the workers.
- **Recommendations stay scenarios.** A discount, longer supplier terms or a credit-line draw is shown as a scenario marked *not agreed*. It never changes the base forecast until you approve it.
- **Memory is reviewable.** The team remembers your preferences, decisions and business context as dated records with a source. You can list, correct and retire them (`bash setup/team.sh memory`). The workers don't retrain or "learn" on their own.
- **No posting, payments or emails.** The workers prepare; you decide.
- **Fictional data.** The company, people, customers, vendors, bank and amounts are invented. Check the setup before you use real records (see [CUSTOMIZE.md](CUSTOMIZE.md)).

## What you need

- **Windows 11 with WSL 2.** WSL is Windows' built-in way to run Linux, where the team lives, separate from your Windows files. This is the verified setup.
- About **10 GB of free disk** and **8 GB of RAM**.
- **An Anthropic API key** from a [Claude Console](https://platform.claude.com/) workspace with a spending limit you set. A Claude.ai subscription login isn't used.
- **Optional:** a Google account, for the dashboard ([GOOGLE-SETUP.md](GOOGLE-SETUP.md)).

## Costs

- **Software:** Hermes, Docker Engine, Ubuntu and the Python packages are free and open source. The Google Sheets API costs nothing for this use.
- **Claude:** pay per use, billed to your API key's workspace. The default model is Claude Sonnet 5.5, at $2 per million input tokens, $0.10 per million cached input tokens, and $10 per million output tokens ([pricing](https://platform.claude.com/docs/en/about-claude/pricing), checked 2026-11-28).
- **Measured on the example** (2026-12-19, Sonnet 5.5, list prices):
  - a weekly update with its briefing: about $0.07–0.13;
  - a question, a preference or a what-if: about $0.03–0.10;
  - the first-run check's model test: under a cent;
  - the keeper's calculations: nothing, because there's no AI in it.

  Your costs depend on your data and how much you ask. Keep the workspace limit low and check the Console's usage page.

## Start here

1. [INSTALL.md](INSTALL.md): set up the team and replay the example's two weeks (about 45 minutes, mostly downloads).
2. [GOOGLE-SETUP.md](GOOGLE-SETUP.md): connect the dashboard (optional, about 20–30 minutes).
3. [DATA-DROPS.md](DATA-DROPS.md): the weekly files the analyst reads, and the checks they pass first.
4. [CUSTOMIZE.md](CUSTOMIZE.md): switch to your own company.
5. [REVIEWING.md](REVIEWING.md): approving changes and checking results.
6. [TROUBLESHOOTING.md](TROUBLESHOOTING.md): when something doesn't look right.

Also: [SCHEDULES.md](SCHEDULES.md) (all off by default), [RELEASES.md](RELEASES.md), [VERSIONS.md](VERSIONS.md).

## Folder map

```
finance-team/
  README.md, INSTALL.md, ...     the guides above
  setup/team.sh                  the one command you use: setup, start, stop, refresh, approve, memory, google ...
  docker/                        how each worker's container is built and what folders it can see (compose.yaml)
  hermes-config/                 Hermes settings per worker; an example .env with placeholders only
  skills/cash-flow-analyst/      the analyst's job description, in plain English
  scripts/                       forecast.py (the calculations), refresh.py (weekly data), keeper.py, memory.py,
                                 register.py, dashboard.py, and the helpers the analyst and you run
  company/tallowmere-supply/     the fictional company's standing records
  examples/weekly-drops/         three fictional weekly data drops to replay (the third is deliberately broken)
  approvals/                     approved assumptions and the approval log (read-only to every worker)
  schedules/                     recurring jobs, all switched off
  templates/                     a blank scenario file
  answer-key/                    expected results for the example (never shown to a worker)
  created on your machine (never commit these):
  state/                         each worker's Hermes settings, sign-in and API key; the keeper's Google key
  work/                          each worker's own outputs and requests
  team/                          the team's records: forecasts, memory, task list, dashboard log
  inbox/                         where weekly data drops land
```

## Limitations

- These are informal working tools, not an audit or an assurance service. Review every output.
- **The team runs only while your PC and its Linux environment are running.** WSL stops an idle environment, and the team stops with it, so keep the window open while you work. Unattended running isn't part of this release.
- **Weekly, not real-time.** The forecast updates when a weekly data drop arrives, or when you ask.
- **The Google dashboard:** tested on a real, private Google Sheet (19 December 2026) and on the kit's local stand-in:
  - the same link updates every week;
  - every figure is read back and checked after each publish;
  - a failed refresh shows a red banner over the last good figures.

  Check your own connection with `bash setup/team.sh google check`.
- Only Windows 11 with WSL 2 on x86-64 (amd64) is verified. The pinned Python packages are hashed for amd64 only.
- Hermes is changing quickly. This kit pins v0.23.5; newer versions may change settings or behaviour.
- Claude can make mistakes in its explanations. The numbers come from the scripts, and the briefing names the run it came from, so you can check any figure.

## License

MIT, like the rest of this repository (see `LICENSE`). Third-party components keep their own licences (see `THIRD_PARTY_NOTICES.md`).
