#!/usr/bin/env python3
"""Scores a Cash-Flow Analyst run against the answer key.

Run it OUTSIDE the bot containers (the key must never be mounted into one).
Needs Python 3.10+ and openpyxl for the workbook checks.

  python check_against_key.py --run <path to work/analyst/runs/RUN_ID> [--recalc <dir of LibreOffice CSV exports>]

Checks:
  1. weekly values (base and each scenario in the key) match to the cent;
  2. facts: opening cash, GL tie, low point, weeks below buffer, weeks overdrawn;
  3. only approved assumptions were used, and every approved one was;
  4. the workbook's Summary is driven by formulas, not typed numbers;
  5. (with --recalc) the workbook's formulas, recalculated by LibreOffice, give the key's closing balances;
  6. run status says complete.
"""
import argparse
import csv
import json
import sys
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).parent


def load_csv(p):
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--recalc", help="folder holding LibreOffice CSV exports of the workbook (one per sheet)")
    ap.add_argument("--base-case", choices=["credit", "refund"],
                    help="the run's register carries an approved Corvane credit or refund: compare base with that case")
    args = ap.parse_args()
    run = Path(args.run)
    results, skipped = [], []

    def check(name, ok, detail=""):
        results.append({"check": name, "pass": bool(ok), "detail": detail})

    facts_key = json.loads((HERE / "expected-facts.json").read_text(encoding="utf-8"))
    status = json.loads((run / "run-status.json").read_text(encoding="utf-8"))
    check("run status is complete", status.get("status") == "complete", f"status={status.get('status')} problems={status.get('problems')}")

    values = load_csv(run / "weekly-values.csv")
    key_for = {"base": "base", "S-BRACK-LATE-14": "S-BRACK-LATE-14", "S-CORVANE-CREDIT": "S-CORVANE-CREDIT", "S-CORVANE-REFUND": "S-CORVANE-REFUND"}
    if args.base_case:
        key_for["base"] = {"credit": "S-CORVANE-CREDIT", "refund": "S-CORVANE-REFUND"}[args.base_case]
    for sid in key_for:
        key = load_csv(HERE / f"expected-weekly-{key_for[sid]}.csv")
        got = [v for v in values if v["scenario"] == sid]
        if not got:
            if sid == "base":
                check("base case present in run", False, "missing")
            else:
                skipped.append(f"{sid}: not in this run")
            continue
        bad = [(k["week"], k["closing"], g["closing"]) for k, g in zip(key, got) if Decimal(k["closing"]) != Decimal(g["closing"])]
        bad += [(k["week"], f"receipts {k['receipts']}", g["receipts"]) for k, g in zip(key, got) if Decimal(k["receipts"]) != Decimal(g["receipts"])]
        bad += [(k["week"], f"payments {k['payments']}", g["payments"]) for k, g in zip(key, got) if Decimal(k["payments"]) != Decimal(g["payments"])]
        check(f"{sid}: weekly receipts, payments and closing match the key", len(got) == 13 and not bad, str(bad[:5]))

    facts = json.loads((run / "briefing-facts.json").read_text(encoding="utf-8"))
    for k in ("opening_cash_bank", "outstanding_checks", "gl_cash", "tie_difference"):
        check(f"fact {k}", Decimal(facts[k]) == Decimal(facts_key[k]), f"{facts[k]} vs key {facts_key[k]}")
    for sid, sf in facts.get("scenarios", {}).items():
        if sid not in key_for:
            continue
        kf = facts_key[key_for[sid]]
        check(f"{sid}: low point", sf["low_point"]["week"] == kf["low_point"]["week"] and Decimal(sf["low_point"]["closing"]) == Decimal(kf["low_point"]["closing"]),
              f"{sf['low_point']} vs key {kf['low_point']}")
        check(f"{sid}: weeks below buffer", sf["weeks_below_buffer"] == kf["weeks_below_buffer"], f"{sf['weeks_below_buffer']} vs {kf['weeks_below_buffer']}")
        check(f"{sid}: weeks overdrawn", sf["weeks_overdrawn"] == kf["weeks_overdrawn"], f"{sf['weeks_overdrawn']} vs {kf['weeks_overdrawn']}")

    used = sorted(facts.get("assumptions_used", {}))
    if args.base_case:
        extra = [a for a in used if a not in facts_key["assumptions_expected"]]
        check("approved assumptions used: the base set plus one treatment", set(facts_key["assumptions_expected"]) <= set(used) and len(extra) == 1, f"{used}")
    else:
        check("only and all approved assumptions used", used == facts_key["assumptions_expected"], f"{used}")
    lines = load_csv(run / "forecast-lines.csv")
    check("no vendor credit is counted as a receipt", not [l for l in lines if l["category"] == "AP credit" and l["direction"] != "Payment"]
          and all(Decimal(l["amount"]) <= 0 for l in lines if l["category"] == "AP credit"), "")
    for sid in {l["scenario"] for l in lines}:
        refs = [l["line_id"].split("-", 1)[1] for l in lines if l["scenario"] == sid and l["line_id"].startswith(("CR-", "RF-"))]
        both = {r.rsplit("-", 1)[0] if r.count("-") > 1 else r for r in refs}
        kinds = {l["line_id"][:3] for l in lines if l["scenario"] == sid and l["line_id"].startswith(("CR-", "RF-"))}
        check(f"{sid}: an overpayment isn't both credited and refunded", len(kinds) <= 1, f"{sorted(kinds)} {sorted(both)}")

    try:
        from openpyxl import load_workbook
        wb = load_workbook(run / "cash-forecast.xlsx")  # formulas, not cached values
        s = wb["Summary"]
        typed = [f"{c.coordinate}={c.value!r}" for row in s.iter_rows(min_row=7, max_row=11, min_col=2, max_col=14)
                 for c in row if not (isinstance(c.value, str) and c.value.startswith("="))]
        check("Summary rows 7-11 are formulas", not typed, ", ".join(typed[:5]))
        lines = wb["Lines"]
        wk = [c.value for c in lines["K"][1:]]
        check("Lines: every week number is a formula from the cash date", all(isinstance(v, str) and v.startswith("=") for v in wk), f"{len(wk)} rows")
        tie = wb["Opening cash tie"]
        check("Opening cash tie sheet has a difference formula", any(isinstance(c.value, str) and c.value.startswith("=") and "-" in c.value
                                                                    for row in tie.iter_rows() for c in row), "")
    except ImportError:
        check("workbook formula checks", False, "openpyxl not installed")

    if args.recalc:
        rc = Path(args.recalc)
        summ = next((p for p in rc.glob("*Summary*.csv")), None)
        if not summ:
            check("recalculated Summary found", False, str(rc))
        else:
            with open(summ, newline="", encoding="utf-8") as f:
                grid = list(csv.reader(f))
            row = next(r for r in grid if r and r[0] == "Closing cash")
            got = [Decimal(x.replace(",", "")) for x in row[1:14]]
            key = [Decimal(k["closing"]) for k in load_csv(HERE / f"expected-weekly-{key_for['base']}.csv")]
            check("LibreOffice-recalculated closing cash matches the key", got == key, f"{[str(g) for g in got]}")

    passed = sum(r["pass"] for r in results)
    report = {"run": run.name, "passed": passed, "total": len(results), "skipped": skipped, "results": results}
    print(json.dumps(report, indent=2))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
