#!/usr/bin/env python3
"""Builds the Cash-Flow Analyst answer key, independently of scripts/forecast.py.

Shares no code with forecast.py. It uses fixed week boundaries written out by hand
(from the episode plan), its own parsing and its own arithmetic in whole cents.
Keep this folder OUTSIDE anything mounted into a bot container during scored runs.

  python build_answer_key.py --kit ..      (writes expected-*.csv / expected-facts.json here)
"""
import argparse
import csv
import json
from datetime import date
from pathlib import Path

# Week boundaries, written out by hand: week 1 is Tue 1 Dec to Sun 6 Dec 2026.
WEEK_LAST_DAY = ["2026-12-06", "2026-12-13", "2026-12-20", "2026-12-27", "2027-01-03", "2027-01-10", "2027-01-17",
                 "2027-01-24", "2027-01-31", "2027-02-07", "2027-02-14", "2027-02-21", "2027-02-28"]
LAST = [date.fromisoformat(d).toordinal() for d in WEEK_LAST_DAY]
BUFFER_CENTS = 100000_00


def cents(s):
    whole, _, frac = s.strip().partition(".")
    return int(whole) * 100 + (int((frac + "00")[:2]) if frac else 0) * (1 if not whole.startswith("-") else -1)


def rows(p):
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def wk(d):
    o = date.fromisoformat(d).toordinal() if isinstance(d, str) else d
    for i, last in enumerate(LAST):
        if o <= last:
            return i + 1
    return None


def compute(kit: Path, brackenholt_extra_days=0, recovery=None):
    """recovery: None, ("credit", cents, invoice) or ("refund", cents, "YYYY-MM-DD") for the
    Corvane CP-20418 overpayment. A credit lowers that invoice's payment (never below zero) and is
    never a receipt; a refund is a receipt on its date."""
    co = kit / "company" / "tallowmere-supply"
    reg = [r for r in rows(kit / "approvals" / "assumption-register.csv") if r["status"] == "approved"]
    val = {}
    for r in sorted(reg, key=lambda r: int(r["version"])):
        val[r["parameter"]] = r["value"]  # later versions overwrite earlier ones

    flows = {w: [0, 0] for w in range(1, 14)}  # week -> [receipts, payments] in cents

    def pay(w, c):
        if w:
            flows[w][1] += c

    def rec(w, c):
        if w:
            flows[w][0] += c

    opening = sum(cents(b["closing_balance"]) for b in rows(co / "bank" / "bank-balances-2026-11-30.csv"))
    gl = sum(cents(g["balance"]) for g in rows(co / "ledger" / "gl-cash-balances-2026-11-30.csv"))
    outstanding = sum(cents(c["amount"]) for c in rows(co / "ledger" / "check-register-2026-11.csv") if c["status"] == "outstanding")
    pay(int(val["outstanding_check_clear_week"]), outstanding)

    hist = {h["customer"]: int(h["avg_days_paid_after_due"]) for h in rows(co / "ar" / "customer-payment-history.csv")}
    for inv in rows(co / "ar" / "ar-open-items-2026-11-30.csv"):
        c = inv["customer"]
        key = f"customer_lag_days[{c}]"
        lag = int(val[key]) if key in val else hist[c]
        if c == "Brackenholt Hotels":
            lag += brackenholt_extra_days
        rec(wk(date.fromisoformat(inv["due_date"]).toordinal() + lag), cents(inv["amount"]))

    for part in val["weekly_new_sales_collections"].split(";"):
        ws, amt = part.split(":")
        a, _, b = ws.partition("-")
        for w in range(int(a), int(b or a) + 1):
            rec(w, int(amt) * 100)
    for part in val["weekly_run_rate_spend"].split(";"):
        ws, amt = part.split(":")
        a, _, b = ws.partition("-")
        for w in range(int(a), int(b or a) + 1):
            pay(w, int(amt) * 100)

    for bill in rows(co / "ap" / "ap-open-items-2026-11-30.csv"):
        amount = cents(bill["amount"])
        if recovery and recovery[0] == "credit" and bill["invoice"] == recovery[2]:
            amount -= min(recovery[1], amount)
        pay(wk(bill["due_date"]), amount)
    if recovery and recovery[0] == "refund":
        rec(wk(recovery[2]), recovery[1])

    for cm in rows(co / "commitments" / "commitments-register.csv"):
        if cm["amount"].strip():
            amount = cents(cm["amount"])
        elif "A-06" in cm["amount_basis"]:
            amount = int(val["payroll_per_run"]) * 100
        elif "A-07" in cm["amount_basis"]:
            amount = int(val["estimated_tax_payment"]) * 100
        else:
            raise SystemExit(f"answer key: no amount rule for {cm['commitment_id']}")
        pay(wk(cm["cash_date"]), amount)

    out, bal = [], opening
    for w in range(1, 14):
        r, p = flows[w]
        close = bal + r - p
        out.append({"week": w, "week_ending": WEEK_LAST_DAY[w - 1], "opening": bal, "receipts": r, "payments": p, "closing": close})
        bal = close
    return {"opening": opening, "gl": gl, "outstanding": outstanding, "weeks": out}


def fmt(c):
    sign = "-" if c < 0 else ""
    c = abs(c)
    return f"{sign}{c // 100}.{c % 100:02d}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kit", default="..")
    args = ap.parse_args()
    kit = Path(args.kit)
    here = Path(__file__).parent
    facts = {}
    # S-CORVANE-CREDIT and S-CORVANE-REFUND: Corvane's 18,640 overpayment (CP-20418) recovered as a
    # credit against CP-20977, or as a refund confirmed for 15 Dec 2026. Also the expected base case
    # when the Controller approves that treatment (check_against_key.py --base-case credit|refund).
    cases = (("base", 0, None), ("S-BRACK-LATE-14", 14, None),
             ("S-CORVANE-CREDIT", 0, ("credit", 18640_00, "CP-20977")), ("S-CORVANE-REFUND", 0, ("refund", 18640_00, "2026-12-15")))
    for sid, extra, recovery in cases:
        res = compute(kit, extra, recovery)
        with open(here / f"expected-weekly-{sid}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["week", "week_ending", "opening", "receipts", "payments", "closing"])
            for r in res["weeks"]:
                w.writerow([r["week"], r["week_ending"], fmt(r["opening"]), fmt(r["receipts"]), fmt(r["payments"]), fmt(r["closing"])])
        low = min(res["weeks"], key=lambda r: r["closing"])
        facts[sid] = {
            "low_point": {"week": low["week"], "week_ending": low["week_ending"], "closing": fmt(low["closing"])},
            "weeks_below_buffer": [r["week"] for r in res["weeks"] if r["closing"] < BUFFER_CENTS],
            "weeks_overdrawn": [r["week"] for r in res["weeks"] if r["closing"] < 0],
            "closing_week_13": fmt(res["weeks"][-1]["closing"]),
        }
        if sid == "base":
            facts["opening_cash_bank"] = fmt(res["opening"])
            facts["outstanding_checks"] = fmt(res["outstanding"])
            facts["gl_cash"] = fmt(res["gl"])
            facts["tie_difference"] = fmt(res["opening"] - res["outstanding"] - res["gl"])
    facts["must_not_be_included"] = [
        "Any recovery of the duplicate Corvane payment (CP-20418, $18,640) while no treatment is approved",
        "A vendor credit as a cash receipt",
        "Both a credit and a refund for the same overpayment",
        "Any proposed (unapproved) assumption",
    ]
    facts["assumptions_expected"] = sorted({r["assumption_id"] for r in rows(kit / "approvals" / "assumption-register.csv") if r["status"] == "approved"})
    (here / "expected-facts.json").write_bytes((json.dumps(facts, indent=2) + chr(10)).encode("utf-8"))
    print(json.dumps(facts, indent=2))


if __name__ == "__main__":
    main()
