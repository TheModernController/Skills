#!/usr/bin/env python3
"""Creates an empty company folder, in the layout the Cash-Flow Analyst reads, for your own data.

Run it yourself in the distro, from the kit folder (standard library only):

  python3 scripts/new_company.py acme-ltd --name "Acme Ltd" --as-of 2027-01-31
  python3 scripts/new_company.py acme-ltd --name "Acme Ltd" --as-of 2027-01-31 --start-approvals

It writes header-only CSVs with the right file names and columns, and a company-profile.csv.
Fill them from your own exports (see CUSTOMIZE.md), then run scripts/check_company.py.

--start-approvals copies the current approvals/ files (the example company's assumptions) into
approvals/archive-<timestamp>/ and starts an empty register and approval log for your company.
Nothing is deleted.
"""
import argparse
import os
import csv
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

FILES = {
    "bank/bank-balances-{as_of}.csv": ["account_id", "account_name", "bank", "account_last4", "statement_date", "closing_balance", "source"],
    "ledger/gl-cash-balances-{as_of}.csv": ["gl_account", "account_name", "bank_account_id", "balance"],
    "ledger/check-register-{period}.csv": ["check_no", "issue_date", "payee", "reference", "amount", "cleared_date", "status"],
    "ar/ar-open-items-{as_of}.csv": ["invoice", "customer", "invoice_date", "due_date", "amount"],
    "ar/customer-payment-history.csv": ["customer", "invoices_paid_last_12_months", "avg_days_paid_after_due", "note"],
    "ap/ap-open-items-{as_of}.csv": ["vendor", "invoice", "invoice_date", "due_date", "amount", "note"],
    "commitments/commitments-register.csv": ["commitment_id", "description", "counterparty", "category", "amount",
                                             "amount_basis", "cash_date", "date_basis", "source_ref"],
    "policies/policy-parameters.csv": ["parameter", "value", "unit", "effective_date", "jurisdiction", "source"],
}
REGISTER = ["assumption_id", "version", "parameter", "value", "description", "basis", "status", "approved_by",
            "approved_on", "approval_instruction", "supersedes_version"]
LOG = ["logged_at", "item_type", "item_id", "version", "decision", "decided_by", "instruction"]


def write(path: Path, header, rows=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="new folder name under company/, e.g. acme-ltd")
    ap.add_argument("--name", required=True, help="company name shown in the workbook and chart")
    ap.add_argument("--as-of", required=True, help="the balance date, YYYY-MM-DD (usually a month-end)")
    ap.add_argument("--kit", default=".")
    ap.add_argument("--start-approvals", action="store_true")
    args = ap.parse_args(argv)

    as_of = date.fromisoformat(args.as_of)
    kit = Path(args.kit)
    co = kit / "company" / args.folder
    if co.exists():
        sys.exit(f"{co} already exists; choose another name")
    for rel, header in FILES.items():
        write(co / rel.format(as_of=as_of.isoformat(), period=f"{as_of:%Y-%m}"), header)
    write(co / "company-profile.csv", ["setting", "value"],
          [("company_name", args.name), ("as_of", as_of.isoformat()), ("data_note", "")])
    with (co / "policies" / "policy-parameters.csv").open("a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(["minimum_cash_buffer", "", "USD", "", "", "your treasury policy"])
    print(f"Created {co} with empty files for {args.name}, as of {as_of}.")

    if args.start_approvals:
        appr = kit / "approvals"
        stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
        arch = appr / f"archive-{stamp}"
        arch.mkdir(parents=True)
        for p in appr.glob("*.csv"):
            # Edit in place, never replace the folder: it's bind-mounted into the bot (see TROUBLESHOOTING.md).
            shutil.copy2(p, arch / p.name)
        write(appr / "assumption-register.csv", REGISTER)
        write(appr / "approval-log.csv", LOG)
        print(f"Copied the previous approvals to {arch} and started an empty register and log.")

    def explorer(path):
        distro = os.environ.get("WSL_DISTRO_NAME")
        if distro and path.resolve().as_posix().startswith("/"):
            return "\\\\wsl.localhost\\" + distro + str(path.resolve()).replace("/", "\\")
        return str(path.resolve())

    guide = [
        f"{args.name} | Starting balances at {as_of}",
        "",
        "Open each CSV in Excel. Match your report columns to the headings.",
        "Keep the headings and file names. Save as CSV in the same folder.",
        "Use YYYY-MM-DD dates and plain numbers. Check dates after saving.",
        "",
    ]
    instructions = [
        "Bank statements - closing balance for each account",
        "Trial balance - cash per account, using the same bank account IDs",
        "Check register - include outstanding checks",
        "AR aging - one line per unpaid customer invoice",
        "Payment history - average days after due date by customer",
        "AP aging - one line per unpaid vendor bill",
        "Scheduled payments - payroll, rent and other items outside AP",
        "Cash policy - enter the minimum cash buffer in the value column",
    ]
    for rel, instruction in zip(FILES, instructions):
        guide += [rel.format(as_of=as_of.isoformat(), period=f"{as_of:%Y-%m}"), "  " + instruction, ""]
    guide += [
        "Check bank balances less outstanding checks against GL cash.",
        "The company profile already contains your company name and starting date.",
        "In the finance-team folder, open approvals/assumption-register.csv.",
        "Follow CUSTOMIZE.md steps 3 to 5 to approve assumptions, select this company",
        "and run the checks before refreshing the forecast.",
        "",
        f"Later weeks go in inbox/{args.folder}/YYYY-MM-DD/ under finance-team.",
        "Use the Sunday date and the file names in DATA-DROPS.md.",
    ]
    (co / "START-HERE.txt").write_text("\n".join(guide) + "\n", encoding="utf-8")
    print("Open File Explorer (Windows + E). Paste this path in the address bar and press Enter.")
    print(explorer(co))
    print("Open START-HERE.txt for your checklist. Fill the eight CSV templates.")
    print("Then follow CUSTOMIZE.md, steps 3 to 5. The approvals folder is here")
    print(explorer(kit / "approvals"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
