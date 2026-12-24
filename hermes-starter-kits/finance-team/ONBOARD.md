# Your first cash forecast

The dashboard starts with Tallowmere, a practice company. Keep it if you're following the video. When you're ready to replace it, use a dedicated Part 1 installation with a private dashboard. Check who can see that sheet. Only use data your company allows you to share with Claude and Google. Leave out personal details, full bank numbers and credentials.

## 1. Put your reports in one folder

Copy the **Initial reports folder** path printed by setup or `bash setup/team.sh status` into the **address bar** of Windows File Explorer. Press Enter. With the standard installation the address is

```text
\\wsl.localhost\hermes-finance\home\finance\finance-team\Initial Financial Information
```

Copy in these four reports as of the same date. Each can be an Excel tab or a CSV file. Use the remaining unpaid balance on each open invoice.

| Report | Example column headings |
|---|---|
| Bank balances | Bank Account, Ending Balance, Statement Date |
| Cash accounts from your general ledger | Bank Account, GL Code, Book Balance |
| Open customer invoices | Client, Invoice #, Invoice Date, Due Date, Balance Due |
| Unpaid supplier bills | Supplier, Bill Number, Bill Date, Due Date, Open Amount |

Use the same account nickname on both cash reports, such as Bank1. Include one balance per bank account in each. If outstanding checks explain a difference, include a check register with Check #, Date, Payee, Amount and Status (Outstanding or Cleared). If available, add customer payment history with Customer Name and Average Days Late. Otherwise the analyst will ask about timing.

**Keep the exports simple.** Use USD, .xlsx or UTF-8 CSV, headings in row 1 and one row per item. Use MM/DD/YYYY or YYYY-MM-DD. Paste values only. Remove totals, extra tabs, title rows and formulas. Save and close Excel. The analyst can match common headings and ask about unfamiliar ones. If a report has no open items, keep the headings. Other reconciling items and complex layouts need manual preparation. See [manual templates](CUSTOMIZE.md).

## 2. Open a new Cash-Flow Analyst chat

> Set up my company from Initial Financial Information. Show me what you found and walk me through it one question at a time.

Check the totals against your reports. Have your cash minimum, payroll dates, other upcoming payments, customer payment habits and credit terms handy. Give **only additional** weekly receipts and spending. If your expected $25,000 includes $10,000 already in open invoices, enter $15,000. Leave out payroll and supplier bills already listed when estimating other spending.

## 3. Check the preview and approve

In the same Linux window as setup, from the finance-team folder, paste

```bash
bash setup/team.sh onboard
```

Check the column matches, cash reconciliation, dates, assumptions and forecast. Press Enter at the name prompt to cancel. Ask the analyst to correct any answers and review again. To switch, enter your name and type **APPROVE**. This replaces the practice figures on the same connected sheet. The practice work and prior approvals are archived. If the update fails after approval, check status and refresh before using the dashboard.

Open a **new chat** and ask “Brief me on the current forecast.” Check the company, date and figures on the dashboard before relying on it.

**Next week** use the [weekly process](DATA-DROPS.md) under `inbox/my-company/YYYY-MM-DD`. Keep the same file names, tabs and headings for saved matches. Refresh the four reports and check register, include bank transactions (Account ID, Date, Description, Amount, with payments negative), omit payment history and add the empty READY file last. Review the new final week each time. The starting weekly estimates and scheduled payments only cover the initial 13 weeks.
