# Answer key: Cash-Flow Analyst

Expected results for the fictional company, so you can check your bot's work.

- `expected-weekly-base.csv` and `expected-weekly-S-BRACK-LATE-14.csv` hold the weekly opening, receipts, payments and closing balances.
- `expected-facts.json` holds the opening-cash tie-out, the low points, the weeks below the buffer, the weeks overdrawn, and what must **not** be included.
- `build_answer_key.py` recalculates all of these **independently**: it shares no code with `scripts/forecast.py`.
- `check_against_key.py` scores a run. The easiest way to run it is `bash setup/check-run.sh`.

**Keep this folder out of the bots' reach.** `docker/compose.yaml` never mounts it into a bot container. Don't add a mount for it, and don't copy it into `work/` or `company/`.

| Expected result | Value |
|---|---|
| Opening cash (bank) | $411,450.00 = GL $405,230.00 + outstanding check 4139 $6,220.00 |
| Base case: weeks below the $100,000 buffer | Weeks ending 13 Dec, 3 Jan, 10 Jan and 17 Jan |
| Base case: low point | $39,850.00, week ending 17 Jan 2027 |
| Brackenholt pays 14 days late | Overdrawn in the weeks ending 20 and 27 Dec. Low point −$92,450.00 (week ending 27 Dec) |
| Not included | Any recovery of the duplicate Corvane payment (it isn't an approved assumption) |

## Also in this folder

| File | Scores |
|---|---|
| `expected-weekly-S-CORVANE-CREDIT.csv`, `expected-weekly-S-CORVANE-REFUND.csv` | The Corvane CP-20418 overpayment ($18,640) recovered as a credit against CP-20977 (the 8 January payment drops to $3,660; no receipt) or as a refund received 15 December. Used for those scenarios, or for the base case with `check_against_key.py --base-case credit` or `refund` once you approve that treatment |
| `auditor-expected.json`, `score_auditor.py` (arrive with Part 2) | The Junior Auditor's review of the three example folders: the overall assessment, each planted item's classification, the cleared look-alike, 3 of 14 checklist items missing or unsigned, and the comparison with October |
| `assistant-expected-agenda-2026-12-03.json`, `score_agenda.py` (arrive with Part 3) | The Personal Assistant's agenda for Thursday 3 December: 2 overdue, 4 due today, the draft statements blocked by the unsigned payroll reconciliation and the AR tie-out, and each of the other bots' items listed once |
