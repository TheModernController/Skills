# Tallowmere Supply Co. (fictional)

Everything in this folder is invented for practice: the company, people, customers, vendors, bank, account numbers, invoices and amounts. Any resemblance to real businesses is unintended.

- **As of:** Monday 30 November 2026, the month-end. Bank statements, AR and AP agings and the GL are all at the close of business that day.
- **Forecast horizon:** 13 weeks ending on Sundays, from week 1 (Tuesday 1 to Sunday 6 December 2026) to the week ending 28 February 2027.
- **Minimum cash buffer:** $100,000 (`policies/policy-parameters.csv`, an internal policy effective 2026-07-01).

| Folder | Holds |
|---|---|
| `bank/` | Statement balances and November statement lines for the operating and payroll accounts |
| `ledger/` | GL cash balances and the check register (one check is outstanding) |
| `ar/` | Open invoices and each customer's payment history |
| `ap/` | Open vendor invoices |
| `commitments/` | Payroll calendar, bonus schedule, rent, loan, tax, insurance and contract payments |
| `policies/` | Policy parameters used by the bots |

This folder is mounted read-only into the bots. Keep answers and hints out of it, so the bots' findings rest on the records alone.
