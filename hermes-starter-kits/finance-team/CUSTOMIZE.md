# Use your own company

**Starting with your own reports?** [Use the guided setup](ONBOARD.md) to go from the practice company to your first forecast. The manual templates below are an alternative.

Replay the fictional example first ([INSTALL.md](INSTALL.md) steps 1–11), until the first-run check passes and you've seen two weekly updates. Then switch to your own company. Everything below happens in the distro window, in `~/finance-team`.

> **Real data is your decision.** The analyst sends what it reads to the Claude API, billed to your workspace, and the keeper publishes figures to your Google Sheet if you connect one. Before you load real records, check what each container can read (the `volumes:` in `docker/compose.yaml`) and whether your organization allows it. Start with a copy of the data, or a lightly anonymised one.

## Which folder do I use?

| When | Where | What to do |
|---|---|---|
| Practising with the video | `company/tallowmere-supply` | The example comes filled in. Leave it as it is. |
| Your first forecast | `company/acme-ltd` in this example | Fill the eight templates below once. |
| Your starting assumptions | `approvals/assumption-register.csv` | Record your approved estimates in Step 3. |
| Following weeks | `inbox/acme-ltd/YYYY-MM-DD` | Use a new Sunday folder for each week. See [Weekly files](DATA-DROPS.md). |

## 1. Create your company folder

In the Linux window you used during setup, run `cd ~/finance-team`. Copy the command below into a text editor first. Change three things before you paste it into the Linux window.

- `acme-ltd` is the short folder name. Use lowercase letters, numbers and hyphens. Use this same name in Steps 4 and 5.
- `"Acme Ltd"` is the business name on the dashboard. Keep the quotes.
- `2027-01-31` is the date your opening reports agree on. Use year-month-day.

**Use this once when leaving the example.** The command backs up the existing approval files and clears the working register and log. If you already use this kit for a real company, stop here and keep its records separate.

```bash
python3 scripts/new_company.py acme-ltd --name "Acme Ltd" --as-of 2027-01-31 --start-approvals
```

Press **Windows + E**, then **Ctrl + L**. Paste the company address printed after the command and press **Enter**. Open **START-HERE.txt** for your checklist.

With the guide's default installation and example name, the address looks like this.

```text
\\wsl.localhost\hermes-finance\home\finance\finance-team\company\acme-ltd
```

Use the address your setup printed if your names differ. The company profile is already filled in.

## 2. Fill the eight starting templates

Open the files in Excel. Copy the individual rows from your exports into the matching columns below the headings. Leave out report titles, subtotals and totals. Keep the existing filenames, headings and folders. Save each file as a comma-separated CSV. Check that dates still read `YYYY-MM-DD` and account codes keep their leading zeros.

| Open this folder | What to put there |
|---|---|
| `ar` | The open invoices from your AR aging in one file, average days paid after due by customer in the other |
| `ap` | Open bills from your AP aging |
| `bank` | Closing balance on each bank statement |
| `ledger` | Cash balances from your trial balance and the check register in separate files |
| `commitments` | Scheduled payments, such as payroll and rent, that you have not already included in AP |
| `policies` | Your minimum cash buffer in the `value` column |

**For example,** if a customer owes $4,500 across two invoices, enter two rows in the AR open items file. Leave out the $4,500 total row so it is counted only once. The payment history file takes one row for that customer.

The financing folder in the video and vendor terms are optional. You can make the first forecast without them.

### Column reference

Dates are `YYYY-MM-DD`. Amounts are plain numbers, positive, with no currency signs. Keep the column names; you can add columns of your own.

| File | One row per | Columns the forecast uses | Usually from |
|---|---|---|---|
| `bank/bank-balances-<as-of>.csv` | bank account | `account_id`, `account_name`, `bank`, `account_last4`, `statement_date`, `closing_balance`, `source` | Bank statements. Their total is the forecast's opening cash |
| `ledger/gl-cash-balances-<as-of>.csv` | GL cash account | `gl_account`, `account_name`, `bank_account_id`, `balance` | Trial balance |
| `ledger/check-register-<YYYY-MM>.csv` | check issued | `check_no`, `issue_date`, `payee`, `reference`, `amount`, `status` (`outstanding` or `cleared`) | Check register |
| `ar/ar-open-items-<as-of>.csv` | open invoice | `invoice`, `customer`, `invoice_date`, `due_date`, `amount` | AR aging |
| `ar/customer-payment-history.csv` | customer | `customer`, `avg_days_paid_after_due` (whole days; negative if they pay early) | AR history, or your judgment |
| `ap/ap-open-items-<as-of>.csv` | open bill | `vendor`, `invoice`, `invoice_date`, `due_date`, `amount` | AP aging. Bills are paid on their due date |
| `commitments/commitments-register.csv` | scheduled payment | `commitment_id`, `description`, `counterparty`, `category`, `amount`, `amount_basis`, `cash_date`, `date_basis`, `source_ref` | Payroll calendar, lease, loan schedule, tax calendar, insurance, contracts |
| `policies/policy-parameters.csv` | policy setting | `parameter`, `value`, `source`. `minimum_cash_buffer` is required | Your treasury policy |

**Optional evidence files.** The analyst reads these as evidence for recommendations; the forecast doesn't use them. Copy the example's layout from `company/tallowmere-supply/`:
- `ap/vendor-terms.csv`: each supplier's terms and any early-payment discount;
- `financing/credit-facility.csv`: your credit line's limit, rate, fees and covenants.

**The opening cash must tie.** Bank balances, less outstanding checks, must equal GL cash. Reconciling items such as deposits in transit aren't modelled yet, so the check fails and names the difference.

**Two bases on every line.** Say in `amount_basis` and `date_basis` whether each is `documented: <document>` or an estimate. The analyst reports confirmed and assumed items separately on that basis.

**A commitment with an estimated amount:** leave `amount` blank and name the assumption in `amount_basis`, for example `estimate (assumption A-06)`. The assumption then sets the amount, as payroll does in the example.

## 3. Approve your starting assumptions

From your company folder, go up two levels to **finance-team**, then open **approvals / assumption-register.csv** in Excel. Start with customer payment timing, collections from sales you have yet to invoice, and weekly expenses outside AP and commitments. The example values below are illustrative. Use a separate row for each approved assumption and give it a unique ID, description and basis. Each row needs the following.
- `status` `approved`;
- `approved_by` and `approved_on`;
- `version` 1.

| Parameter | Value | Example |
|---|---|---|
| `customer_lag_days[<customer>]` | the days after the due date this customer pays | `customer_lag_days[Northgate Clinic]` = `12` |
| `customer_lag_days[*]` | `history`: each customer's `avg_days_paid_after_due` | `history` |
| `weekly_new_sales_collections` | cash from sales not yet invoiced, by **week-ending date** | `2027-03-07..2027-05-30:125000` |
| `weekly_run_rate_spend` | spend not in AP or commitments, by week-ending date | `2027-02-07..2027-05-30:21000` |
| `outstanding_check_clear_week` | the forecast week outstanding checks clear | `1` |
| `vendor_credit[<vendor>\|<overpaid ref>]` | a credit the vendor agreed in writing: `<amount>`, or `<amount>><invoice>` | `18640>CP-20977` |
| `vendor_refund[<vendor>\|<overpaid ref>]` | a refund the vendor confirmed: `<amount>@<date>` | `18640@2026-12-15` |
| any other name, such as `payroll_per_run` | an amount a commitment refers to by its ID | `31000` |

**Weekly amounts by date.**
- Write weekly amounts against **week-ending Sundays**:
  - `DATE:amount` for one week;
  - `FIRST..LAST:amount` for a range;
  - `FIRST..:amount` for every week from then on.
- Dated amounts stay on the same calendar weeks as the forecast rolls forward.
- When the horizon passes your last date, the dashboard lists the gap and the analyst asks you what to assume.
- The older form, by forecast week number (`5:110000;6-13:125000`), still works for a single forecast but moves with each roll-forward, so avoid it for weekly use.

**Business options** are normally tested as scenarios: the analyst adds them to `work/analyst/scenarios.csv`, and they never change the base case. You can also approve one as an assumption once it's agreed.

| Parameter | Value |
|---|---|
| `early_payment[<vendor>\|<invoice>]` | `<YYYY-MM-DD>@<discount %>` |
| `customer_discount[<customer>\|<invoice>]` | `<YYYY-MM-DD>@<discount %>` |
| `vendor_terms[<vendor>]` | `+<days>` |
| `facility_draw[<facility>]` | `<draw date>:<amount>><repay date>@<annual rate %>` |

After the first forecast, change assumptions through approvals only. The analyst proposes, and you approve or reject with `bash setup/team.sh approve`.

### Overpayment recoveries

A suspected duplicate payment, or a refund that's only been *requested*, puts nothing in the forecast. Once the vendor commits in writing, approve **one** treatment:
- **`vendor_credit`:** lowers that vendor's next open bill, never below zero, and is never a cash receipt.
- **`vendor_refund`:** a receipt on the confirmed date.

A credit and a refund for the same overpayment cancel each other out: the forecast uses neither and reports an error, so the recovery can't be counted twice.

## 4. Point the team at your company

Return to the Linux window in `~/finance-team`. Replace `acme-ltd` with your short folder name before pasting. This selects your company and turns off the practice dates.

```bash
sed -i '/^KIT_COMPANY=/d; /^KIT_EXAMPLE_REPLAY=/d' docker/.env
printf 'KIT_COMPANY=acme-ltd\nKIT_EXAMPLE_REPLAY=0\n' >> docker/.env
bash setup/init-bot.sh analyst          # creates acme-ltd's team records and inbox folders
bash setup/team.sh start
```

Your company gets its own team records (`team/acme-ltd/`): its own forecasts, memory and task list. Nothing from the example carries over. The example's records stay in `team/tallowmere-supply/`.

## 5. Check it, then make the first forecast

Run one line at a time. Replace `acme-ltd` with your folder name. If a check fails, fix the named file and repeat the check before continuing.

```bash
python3 scripts/check_company.py --company acme-ltd   # every FAIL line says what to fix
bash setup/team.sh check                             # the whole first-run check, still with no model use
bash setup/team.sh refresh                           # the first forecast, from the company folder
```

Then, in the browser: **"Brief me on the current forecast."** There's no answer key for your own company, so check the workbook's *Opening cash tie* sheet and a few lines by hand.

## 6. Each week

1. Put the week's drop in `inbox/acme-ltd/<as-of>/`, by hand or from another program. [DATA-DROPS.md](DATA-DROPS.md) lists the files and the checks.
2. Ask the analyst to **"update the forecast"**, or run `bash setup/team.sh refresh`.
3. Read the briefing, answer its questions, and approve or reject any proposals.

## Teaching the analyst your preferences

Say them in the chat, and the analyst records them in the team's memory:
- **briefing style:** "Lead with the low point and keep it under 120 words";
- **materiality:** "Treat a variance under $25,000 as immaterial unless it's more than 10% of the item". The keeper uses this when it flags variances;
- **business context:** "Hotels pay slowly in January"; "Our priority is never to go below $75,000".

Low-risk preferences take effect straight away. Anything about money, policy, permissions or financing waits for your approval. Check what's on record with `bash setup/team.sh memory list`, and correct it in the chat ("replace that with…") or with `bash setup/team.sh memory retire <id>`.

## Changing the analyst's job

| To change | Edit | Notes |
|---|---|---|
| The briefing's content and tone, the questions it asks | `skills/cash-flow-analyst/SKILL.md` | Plain instructions. Keep the rules: documents are evidence, and the analyst never approves anything. Start a new chat afterwards |
| How the numbers are calculated | `scripts/forecast.py` | Code. Test a change on the example company against the answer key before using it |
| Which folders a container can read or write | `volumes:` in `docker/compose.yaml` | Add folders read-only (`:ro`). Never mount a Windows drive, your home folder or the Docker socket. Then run `bash setup/team.sh check` |
| Timezone | `KIT_TIMEZONE` in `docker/.env`, and `timezone:` in `state/analyst/config.yaml` | Then `bash setup/team.sh start` |
| Model | `model.default` in `state/analyst/config.yaml` | Measure the cost of a few requests before switching to a larger model |

## Coming with Parts 2 and 3

The Junior Auditor's review folders and the Personal Assistant's close plan are documented when those workers are released ([RELEASES.md](RELEASES.md)).
