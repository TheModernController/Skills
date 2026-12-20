#!/usr/bin/env python3
"""Checks a company folder (and the approved assumptions) before the Cash-Flow Analyst uses it.

Standard library only. Run it in the distro from the kit folder, or inside the analyst's container:

  python3 scripts/check_company.py                      (the only folder under company/)
  python3 scripts/check_company.py --company acme-ltd
  fas-python /workspace/kit/scripts/check_company.py --kit /workspace     (inside the container)

It checks that every file forecast.py reads is present, has the right columns, and holds valid
dates and amounts; that IDs aren't duplicated; that opening cash ties (bank - outstanding checks
- GL = 0); and that each approved assumption is one forecast.py understands. Exit code 0 means no
failures (warnings are allowed); 1 means fix the failures first.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

# file (relative to the company folder; {as_of} is filled in) -> required columns
REQUIRED = {
    "company-profile.csv": ["setting", "value"],
    "bank/bank-balances-{as_of}.csv": ["account_id", "account_name", "bank", "account_last4", "statement_date", "closing_balance", "source"],
    "ledger/gl-cash-balances-{as_of}.csv": ["gl_account", "account_name", "bank_account_id", "balance"],
    "ar/ar-open-items-{as_of}.csv": ["invoice", "customer", "invoice_date", "due_date", "amount"],
    "ar/customer-payment-history.csv": ["customer", "avg_days_paid_after_due"],
    "ap/ap-open-items-{as_of}.csv": ["vendor", "invoice", "invoice_date", "due_date", "amount"],
    "commitments/commitments-register.csv": ["commitment_id", "description", "counterparty", "category", "amount",
                                             "amount_basis", "cash_date", "date_basis", "source_ref"],
    "policies/policy-parameters.csv": ["parameter", "value", "source"],
}
CHECK_REGISTER_COLUMNS = ["check_no", "issue_date", "payee", "reference", "amount", "status"]
REGISTER_COLUMNS = ["assumption_id", "version", "parameter", "value", "description", "basis", "status",
                    "approved_by", "approved_on"]


class Report:
    def __init__(self):
        self.rows: list[tuple[str, str]] = []

    def ok(self, msg): self.rows.append(("PASS", msg))
    def warn(self, msg): self.rows.append(("WARN", msg))
    def fail(self, msg): self.rows.append(("FAIL", msg))

    def print(self) -> int:
        for level, msg in self.rows:
            print(f"{level}  {msg}")
        fails = sum(1 for l, _ in self.rows if l == "FAIL")
        warns = sum(1 for l, _ in self.rows if l == "WARN")
        print(f"\n{fails} failure(s), {warns} warning(s).")
        return 1 if fails else 0


def read(path: Path) -> tuple[list[str], list[dict]]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        r = csv.DictReader(f)
        return [c.strip() for c in (r.fieldnames or [])], list(r)


def is_date(s: str) -> bool:
    try:
        date.fromisoformat((s or "").strip())
        return True
    except ValueError:
        return False


def amount(s: str) -> Decimal | None:
    try:
        return Decimal((s or "").strip().replace(",", ""))
    except InvalidOperation:
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kit", default=".", help="folder holding company/ and approvals/ (inside the container: /workspace)")
    ap.add_argument("--company", help="company folder name under company/ (default: KIT_COMPANY in docker/.env, else the only one)")
    ap.add_argument("--as-of", help="YYYY-MM-DD (default: as_of in company-profile.csv)")
    args = ap.parse_args(argv)
    rep = Report()
    kit = Path(args.kit)

    root = kit / "company"
    import os
    if not args.company and os.environ.get("FAS_COMPANY"):  # inside the container: set from KIT_COMPANY
        args.company = os.environ["FAS_COMPANY"]
    env = kit / "docker" / ".env"
    if not args.company and env.exists():  # on the host: the same KIT_COMPANY setting the container uses
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("KIT_COMPANY=") and line.split("=", 1)[1].strip():
                args.company = line.split("=", 1)[1].strip()
    if args.company:
        co = root / args.company
    else:
        found = sorted(d for d in root.iterdir() if d.is_dir() and not d.name.startswith((".", "_"))) if root.is_dir() else []
        if len(found) != 1:
            print(f"FAIL  expected exactly one folder under {root}, found: {', '.join(d.name for d in found) or 'none'}. Use --company.")
            return 1
        co = found[0]
    if not co.is_dir():
        print(f"FAIL  {co} not found")
        return 1
    print(f"Company folder: {co}\n")

    profile = {}
    if (co / "company-profile.csv").exists():
        _, rows = read(co / "company-profile.csv")
        profile = {r["setting"].strip(): r["value"].strip() for r in rows}
    as_of_s = args.as_of or profile.get("as_of", "")
    if not is_date(as_of_s):
        print("FAIL  no valid as-of date: set as_of in company-profile.csv (YYYY-MM-DD) or pass --as-of")
        return 1
    as_of = date.fromisoformat(as_of_s)
    rep.ok(f"as-of date {as_of} ({profile.get('company_name') or 'company_name not set in company-profile.csv'})")
    horizon_end = as_of + timedelta(days=1 + (6 - (as_of + timedelta(days=1)).weekday()) % 7 + 7 * 12)

    data: dict[str, list[dict]] = {}
    for rel, cols in REQUIRED.items():
        p = co / rel.format(as_of=as_of.isoformat())
        if not p.exists():
            rep.fail(f"missing {p.relative_to(co)} (file names carry the as-of date)")
            continue
        header, rows = read(p)
        missing = [c for c in cols if c not in header]
        if missing:
            rep.fail(f"{p.relative_to(co)}: missing column(s) {', '.join(missing)}")
            continue
        data[rel] = rows
        if not rows and rel.split("/")[0] in ("bank", "ledger", "policies"):
            rep.fail(f"{p.relative_to(co)}: no rows (opening cash and the buffer need these)")
        elif not rows and rel != "company-profile.csv":
            rep.warn(f"{p.relative_to(co)}: no rows")
        else:
            rep.ok(f"{p.relative_to(co)}: {len(rows)} row(s)")

    checks = []
    for p in sorted((co / "ledger").glob("check-register-*.csv")):
        header, rows = read(p)
        missing = [c for c in CHECK_REGISTER_COLUMNS if c not in header]
        if missing:
            rep.fail(f"{p.relative_to(co)}: missing column(s) {', '.join(missing)}")
        else:
            checks += rows
    if not list((co / "ledger").glob("check-register-*.csv")):
        rep.warn("no ledger/check-register-*.csv: no outstanding checks will be forecast")

    def check_rows(rel, id_cols, date_cols, amount_cols, label):
        rows = data.get(rel)
        if rows is None:
            return
        seen, bad = set(), []
        for i, r in enumerate(rows, start=2):
            key = tuple((r.get(c) or "").strip() for c in id_cols)
            if key in seen:
                bad.append(f"line {i}: duplicate {'/'.join(key)}")
            seen.add(key)
            for c in date_cols:
                if not is_date(r.get(c, "")):
                    bad.append(f"line {i}: {c} '{r.get(c)}' isn't YYYY-MM-DD")
            for c in amount_cols:
                a = amount(r.get(c, ""))
                if a is None or a < 0:
                    bad.append(f"line {i}: {c} '{r.get(c)}' isn't a positive number")
        if bad:
            rep.fail(f"{label}: " + "; ".join(bad[:5]) + (" ..." if len(bad) > 5 else ""))
        else:
            rep.ok(f"{label}: IDs unique, dates and amounts valid")

    check_rows("ar/ar-open-items-{as_of}.csv", ["invoice"], ["due_date"], ["amount"], "AR open items")
    check_rows("ap/ap-open-items-{as_of}.csv", ["vendor", "invoice"], ["due_date"], ["amount"], "AP open items")

    hist = data.get("ar/customer-payment-history.csv")
    if hist is not None and data.get("ar/ar-open-items-{as_of}.csv") is not None:
        known = {h["customer"].strip() for h in hist}
        nohist = sorted({r["customer"].strip() for r in data["ar/ar-open-items-{as_of}.csv"]} - known)
        if nohist:
            rep.warn(f"no payment history for {', '.join(nohist)}: each needs its own customer_lag_days assumption, or its due date is used")
        bad = [h["customer"] for h in hist if not (h.get("avg_days_paid_after_due") or "").strip().lstrip("-").isdigit()]
        (rep.fail if bad else rep.ok)(f"payment history: avg_days_paid_after_due in whole days" + (f" (check {', '.join(bad)})" if bad else ""))

    com = data.get("commitments/commitments-register.csv")
    if com is not None:
        problems, beyond = [], []
        seen = set()
        for i, c in enumerate(com, start=2):
            cid = c["commitment_id"].strip()
            if cid in seen:
                problems.append(f"line {i}: duplicate {cid}")
            seen.add(cid)
            if not is_date(c["cash_date"]):
                problems.append(f"line {i}: cash_date '{c['cash_date']}' isn't YYYY-MM-DD")
            elif date.fromisoformat(c["cash_date"]) > horizon_end:
                beyond.append(cid)
            if c["amount"].strip():
                if amount(c["amount"]) is None:
                    problems.append(f"line {i}: amount '{c['amount']}' isn't a number")
            elif not re.search(r"A-\d+", c["amount_basis"]):
                problems.append(f"line {i}: {cid} has no amount and its amount_basis names no assumption (e.g. 'assumption A-06')")
        (rep.fail if problems else rep.ok)("commitments: " + ("; ".join(problems[:5]) if problems else "IDs unique, dates valid, every amount given or tied to an assumption"))
        if beyond:
            rep.warn(f"commitments after the 13-week horizon ({horizon_end}), listed as not included: {', '.join(beyond)}")

    pol = data.get("policies/policy-parameters.csv")
    if pol is not None:
        buf = [p for p in pol if p["parameter"].strip() == "minimum_cash_buffer"]
        (rep.ok if buf and amount(buf[0]["value"]) is not None else rep.fail)("policy: minimum_cash_buffer " + (f"= {buf[0]['value']}" if buf else "missing"))

    bank = data.get("bank/bank-balances-{as_of}.csv")
    gl = data.get("ledger/gl-cash-balances-{as_of}.csv")
    if bank is not None and gl is not None:
        try:
            b = sum(amount(r["closing_balance"]) for r in bank)
            g = sum(amount(r["balance"]) for r in gl)
            o = sum(amount(c["amount"]) for c in checks if c.get("status", "").strip().lower() == "outstanding")
            diff = b - o - g
            msg = f"opening cash tie: bank {b:,.2f} - outstanding checks {o:,.2f} - GL {g:,.2f} = {diff:,.2f}"
            (rep.ok if diff == 0 else rep.fail)(msg + ("" if diff == 0 else " (must be 0: add deposits in transit or other reconciling items to the records first)"))
        except TypeError:
            rep.fail("opening cash tie: a balance or check amount isn't a number")

    reg_path = kit / "approvals" / "assumption-register.csv"
    if not reg_path.exists():
        rep.fail(f"missing {reg_path}")
    else:
        header, reg = read(reg_path)
        missing = [c for c in REGISTER_COLUMNS if c not in header]
        if missing:
            rep.fail(f"assumption register: missing column(s) {', '.join(missing)}")
        else:
            approved = [r for r in reg if r["status"].strip().lower() == "approved"]
            unsigned = [f"{r['assumption_id']} v{r['version']}" for r in approved if not (r["approved_by"].strip() and r["approved_on"].strip())]
            if unsigned:
                rep.fail(f"assumption register: approved without an approver and date (not used): {', '.join(unsigned)}")
            rep.ok(f"assumption register: {len(approved)} approved row(s)")
            refs = {m for c in (com or []) for m in re.findall(r"A-\d+", c["amount_basis"])}
            treat_refs: dict[str, list[str]] = {}
            for r in approved:
                param = r["parameter"].strip()
                if param in ("weekly_new_sales_collections", "weekly_run_rate_spend"):
                    v = r["value"].strip()
                    parts = [x.strip() for x in v.split(";") if x.strip()]
                    dated = [x for x in parts if re.fullmatch(r"\d{4}-\d{2}-\d{2}(\.\.(\d{4}-\d{2}-\d{2})?)?:\d+(\.\d{1,2})?", x)]
                    numbered = [x for x in parts if re.fullmatch(r"\d+(-\d+)?:\d+(\.\d{1,2})?", x)]
                    if not parts or (len(dated) != len(parts) and len(numbered) != len(parts)):
                        rep.fail(f"{r['assumption_id']} {param}: value '{v}' should be week-ending dates (2027-01-10..2027-02-28:125000) "
                                 "or forecast week numbers (6-13:125000), not a mix")
                    elif numbered:
                        rep.warn(f"{r['assumption_id']} {param} uses forecast week numbers: they shift when the forecast rolls forward. "
                                 "For weekly refreshes, write week-ending dates instead (DATA-DROPS.md, 'Rolling forward')")
                    else:
                        bad = [d for x in dated for d in re.findall(r"\d{4}-\d{2}-\d{2}", x) if date.fromisoformat(d).weekday() != 6]
                        if bad:
                            rep.fail(f"{r['assumption_id']} {param}: {', '.join(bad)} isn't a Sunday (weeks end on Sundays)")
                    continue
                if param.startswith("customer_lag_days[") or param == "outstanding_check_clear_week":
                    continue
                if re.fullmatch(r"(early_payment|customer_discount|vendor_terms|facility_draw)\[.+\]", param):
                    continue  # business options (approved ones change the base case); forecast.py checks their values
                m = re.fullmatch(r"(vendor_credit|vendor_refund)\[(.+?)\|(.+?)\]", param)
                if m:
                    treat_refs.setdefault(m.group(3).strip(), []).append(r["assumption_id"])
                    v = r["value"].strip()
                    ok = (re.fullmatch(r"\d+(\.\d{1,2})?(>\S+)?", v) if m.group(1) == "vendor_credit"
                          else re.fullmatch(r"\d+(\.\d{1,2})?@\d{4}-\d{2}-\d{2}", v))
                    if not ok:
                        rep.fail(f"{r['assumption_id']} {param}: value '{v}' should be " +
                                 ("an amount, optionally >INVOICE (e.g. 18640>CP-20977)" if m.group(1) == "vendor_credit" else "AMOUNT@YYYY-MM-DD (e.g. 18640@2026-12-15)"))
                    continue
                if r["assumption_id"] not in refs:
                    rep.warn(f"{r['assumption_id']} ({param}) isn't a parameter forecast.py reads and no commitment refers to it: it has no effect")
            for ref, aids in sorted(treat_refs.items()):
                if len(set(aids)) > 1:
                    rep.fail(f"overpayment {ref} has more than one approved treatment ({', '.join(sorted(set(aids)))}): keep one, or the forecast uses none")
            ids = {r["assumption_id"] for r in approved}
            for ref in sorted(refs - ids):
                rep.fail(f"a commitment refers to {ref}, which has no approved row")

    return rep.print()


if __name__ == "__main__":
    sys.exit(main())
