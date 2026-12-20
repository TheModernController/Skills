# Weekly data drops

The Cash-Flow Analyst's forecast is refreshed from a weekly *drop*: a folder of CSV files for one week. You can save the files by hand, or another automation (an accounting export, a bank feed script) can deliver them.

## Where

```
inbox/<company>/<as-of>/        for example  inbox/tallowmere-supply/2026-12-13/
```

- **As-of date:** the folder's name is the **as-of date**, the Sunday that ends the week (YYYY-MM-DD). Each drop must be later than the last accepted one.
- **Ready:**
  - an automation should write an empty file named `READY` last;
  - a drop saved by hand is also picked up once none of its files has changed for 2 minutes.
- **When it runs:** a drop is picked up the next time the forecast refreshes, either when you ask the analyst to "update the forecast", or when you run `bash setup/team.sh refresh`. It also runs at the weekly schedule, once you enable it.

## The files

All files are UTF-8 CSV with a header row. Dates are YYYY-MM-DD; amounts are plain numbers (`1234.50`, no currency symbols).

| File | Required columns | |
|---|---|---|
| `bank-balances.csv` | account_id, account_name, statement_date, closing_balance | Required. One row per bank account; statement_date = the as-of date |
| `bank-transactions.csv` | account_id, date, description, reference, amount | Required. Every transaction since the last drop: receipts positive, payments negative. Optional `type`: `XFER` marks transfers between your own accounts |
| `gl-cash-balances.csv` | gl_account, account_name, bank_account_id, balance | Required. GL cash per bank account |
| `ar-open-items.csv` | invoice, customer, invoice_date, due_date, amount | Required. Open customer invoices at the as-of date |
| `ap-open-items.csv` | vendor, invoice, invoice_date, due_date, amount | Required (`note` optional). Open vendor invoices |
| `check-register.csv` | check_no, issue_date, payee, reference, amount, cleared_date, status | Optional. If it's missing, the last one is reused and the dashboard says so |
| `commitments-register.csv` | commitment_id, description, counterparty, category, amount, amount_basis, cash_date, date_basis, source_ref | Optional. The same rule applies |

Everything else stays in your company folder (`company/<company>/`): the profile, policies, customer payment history and payroll calendar.

## Checks before anything is published

A drop is **refused** if any check fails, and the last good forecast stays on the dashboard, marked REFRESH FAILED with the reasons.

- **Complete:** every required file and column is present; no blank amounts or dates; numbers and dates parse.
- **Dates:**
  - statement dates equal the as-of date;
  - the as-of is a Sunday, later than the last drop, and not in the future;
  - transactions fall after the last drop and on or before the as-of;
  - no open invoice is dated after the as-of.
- **Duplicates:** each AR invoice once; each AP vendor and invoice once; each check once; no identical bank transaction twice.
- **Balances:**
  - for every account, last week's closing balance plus this week's transactions equals this week's closing balance;
  - bank minus outstanding checks equals GL cash;
  - the same accounts as last week.

The following don't stop a refresh. They're shown on the dashboard under *Missing or stale information* or in the comparison:
- a weekly assumption that doesn't reach the end of the 13 weeks;
- a commitments register that runs out early;
- a commitment due last week that isn't in the bank transactions (it stays in the forecast);
- new invoices that may overlap the new-sales assumption.

Check a drop yourself before putting it in the inbox, for example the deliberately broken one:

```bash
bash setup/team.sh drop check examples/weekly-drops/tallowmere-supply/2026-12-20
```

- **What you see:** `"ok": false` with each problem, or `"ok": true` with none.
- **Order matters:** a drop is checked against the last *accepted* week, because its opening balances must roll forward from there. Checking week 3 before weeks 1 and 2 are accepted reports a balance that doesn't roll, even when the files are fine.

## The example

`examples/weekly-drops/tallowmere-supply/` holds three fictional drops that follow the 30 November data:
- `2026-12-06` and `2026-12-13` are good weeks.
- `2026-12-20` is deliberately broken: a missing file, a balance that doesn't roll, and a duplicate bill.

To replay them, copy one folder at a time into `inbox/tallowmere-supply/` and refresh.

## Rolling forward

Each accepted drop moves the forecast forward, so it always covers the next 13 weeks.

Weekly assumptions such as new-sales collections and run-rate spend are written against calendar week-endings, so they stay on the same weeks as the horizon moves:

```
2027-01-03:110000;2027-01-10..2027-02-28:125000
```

When the horizon passes the last dated week, the dashboard lists the gap. The analyst asks you what to assume, and nothing is assumed until you approve it.
