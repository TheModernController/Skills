#!/usr/bin/env python3
"""Cash-Flow Analyst: 13-week rolling cash forecast.

The calculations happen here, in code, and in the workbook's formulas. The agent
explains the results; it does not do the arithmetic.

Reads (read-only):
  <company>/bank/bank-balances-<as-of>.csv        opening cash
  <company>/ledger/gl-cash-balances-<as-of>.csv   GL tie-out
  <company>/ledger/check-register-*.csv           outstanding checks
  <company>/ar/ar-open-items-<as-of>.csv, ar/customer-payment-history.csv
  <company>/ap/ap-open-items-<as-of>.csv
  <company>/commitments/commitments-register.csv
  <company>/policies/policy-parameters.csv
  <approvals>/assumption-register.csv              approved assumptions only
Reads and writes (the analyst's own workspace):
  <workspace>/scenarios.csv                        what-if definitions (never change the base)
  <workspace>/proposals/assumption-proposals.csv   proposed changes, listed as NOT used
  <workspace>/runs/<run-id>/                       outputs of this run

Usage:
  forecast.py run [--scenario S-ID ...] [--company DIR] [--approvals DIR] [--workspace DIR] [--as-of YYYY-MM-DD]

  The company folder defaults to $FAS_COMPANY, else the only folder under /workspace/company.
  The as-of date defaults to as_of in <company>/company-profile.csv (setting,value rows that
  also give company_name and data_note for the workbook and chart).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

SCRIPT_VERSION = "forecast.py 0.5.0"
WEEKS = 13
D0 = Decimal("0")


# ----------------------------------------------------------------------------- helpers
def money(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def read_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


DATED = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:\.\.(\d{4}-\d{2}-\d{2})?)?$")


def parse_week_spec(spec: str, ends: list[date] | None = None) -> dict[int, Decimal]:
    """Amounts by forecast week. Two forms, which can't be mixed in one value:

    By forecast week number, relative to the run's as-of date (the original form):
        '5:110000;6-13:125000' -> {5: 110000, 6: 125000, ..., 13: 125000}
    By calendar week-ending date (a Sunday), so the amount stays on the same week as the
    forecast rolls forward:
        '2027-01-03:110000;2027-01-10..2027-02-28:125000'   ('2027-01-10..:125000' = every week from then on)
    Dated weeks before the horizon are ignored; dated weeks after it are kept for later runs."""
    out: dict[int, Decimal] = {}
    parts = [p.strip() for p in spec.split(";") if p.strip()]
    if any(DATED.match(p.rsplit(":", 1)[0]) for p in parts):
        if ends is None:
            raise ValueError("a calendar-dated weekly assumption needs the forecast's week endings")
        index = {e: i for i, e in enumerate(ends, start=1)}
        for part in parts:
            when, amount = part.rsplit(":", 1)
            m = DATED.match(when)
            if not m:
                raise ValueError(f"can't mix week numbers and dates in one weekly assumption: '{part}'")
            first = date.fromisoformat(m.group(1))
            last = (date.fromisoformat(m.group(2)) if m.group(2) else ends[-1]) if ".." in when else first
            for d in (first, last):
                if d.weekday() != 6:
                    raise ValueError(f"'{d}' in '{part}' isn't a Sunday (week-ending dates are Sundays)")
            for e, i in index.items():
                if first <= e <= last:
                    out[i] = money(amount)
        return out
    for part in parts:
        weeks, amount = part.split(":")
        if "-" in weeks:
            a, b = (int(x) for x in weeks.split("-"))
            rng = range(a, b + 1)
        else:
            rng = [int(weeks)]
        for w in rng:
            out[w] = money(amount)
    return out


def week_spec_gap(spec: str, ends: list[date]) -> list[date]:
    """Week endings in the horizon after the last week a dated spec covers: what a roll-forward
    has left uncovered. Week-number specs and open-ended ranges never leave a gap."""
    parts = [p.strip() for p in spec.split(";") if p.strip()]
    lasts = []
    for p in parts:
        m = DATED.match(p.rsplit(":", 1)[0])
        if not m:
            return []
        if ".." in p.rsplit(":", 1)[0] and not m.group(2):
            return []
        lasts.append(date.fromisoformat(m.group(2) or m.group(1)))
    return [e for e in ends if lasts and e > max(lasts)]


@dataclass
class Line:
    line_id: str
    description: str
    counterparty: str
    direction: str          # Receipt | Payment
    category: str
    amount: Decimal         # positive
    amount_basis: str       # documented: ... | estimate/assumption: ...
    cash_date: date
    date_basis: str
    source_ref: str
    assumptions: str        # assumption IDs this line depends on
    week: int = 0


class Problems(list):
    def add(self, severity: str, message: str):
        self.append({"severity": severity, "message": message})


# ----------------------------------------------------------------------------- calendar
def week_ends(as_of: date) -> list[date]:
    start = as_of + timedelta(days=1)
    first_end = start + timedelta(days=(6 - start.weekday()) % 7)  # next Sunday on/after start
    return [first_end + timedelta(days=7 * i) for i in range(WEEKS)]


def week_of(d: date, ends: list[date]) -> int:
    for i, e in enumerate(ends, start=1):
        if d <= e:
            return i
    return 0  # beyond the horizon


# ----------------------------------------------------------------------------- assumptions
def load_assumptions(approvals: Path, problems: Problems) -> dict[str, dict]:
    """Latest approved version of each assumption. Anything not approved is ignored."""
    reg = read_csv(approvals / "assumption-register.csv")
    latest: dict[str, dict] = {}
    for row in reg:
        if row["status"].strip().lower() != "approved":
            continue
        if not row.get("approved_by", "").strip() or not row.get("approved_on", "").strip():
            problems.add("error", f"{row['assumption_id']} v{row['version']} is marked approved without an approver and date; not used")
            continue
        cur = latest.get(row["assumption_id"])
        if cur is None or int(row["version"]) > int(cur["version"]):
            latest[row["assumption_id"]] = row
    return latest


def lag_lookup(assumptions: dict[str, dict], history: dict[str, int]) -> tuple[dict[str, tuple[int, str]], tuple[str, str] | None]:
    specific: dict[str, tuple[int, str]] = {}
    default = None
    for aid, a in assumptions.items():
        m = re.fullmatch(r"customer_lag_days\[(.+)\]", a["parameter"].strip())
        if not m:
            continue
        key = m.group(1)
        if key == "*":
            default = (a["value"].strip(), aid)
        else:
            specific[key] = (int(a["value"]), aid)
    return specific, default


# ----------------------------------------------------------------------------- overpayment recoveries
TREATMENT = re.compile(r"(vendor_credit|vendor_refund)\[(.+?)\|(.+?)\]")


def apply_treatments(A: dict[str, dict], lines: list[Line], findings: list[dict], problems: Problems,
                     ends: list[date]) -> tuple[list[Line], list[dict], dict[str, tuple[str, str]]]:
    """Turns approved recovery assumptions into forecast lines.

    vendor_credit[<vendor>|<overpaid ref>] = <amount>[><invoice>]
        reduces that vendor's open AP payments inside the 13 weeks (the named invoice, else the
        earliest due), each down to zero at most. It is never a cash receipt: any amount left over
        is listed as not included.
    vendor_refund[<vendor>|<overpaid ref>] = <amount>@<YYYY-MM-DD>
        a receipt on the vendor-confirmed date.

    One overpaid reference can have only one treatment: a credit and a refund (or two of either)
    for the same reference is an error, and none of them is used, so the recovery can't be counted
    twice. If an auditor finding gives the overpaid amount, a treatment can't exceed it.
    """
    by_ref: dict[tuple[str, str], list[tuple[str, str, dict]]] = {}
    for aid, a in A.items():
        m = TREATMENT.fullmatch(a["parameter"].strip())
        if m:
            by_ref.setdefault((m.group(2).strip(), m.group(3).strip()), []).append((m.group(1), aid, a))
    caps = {}
    for f in findings:
        if (f.get("reference") or "").strip() and (f.get("amount") or "").strip():
            try:
                caps[f["reference"].strip()] = (money(f["amount"]), f["finding_id"])
            except Exception:
                pass
    out, notes, treated = [], [], {}
    for (vendor, ref), items in sorted(by_ref.items()):
        if len(items) > 1:
            ids = ", ".join(f"{kind} {aid}" for kind, aid, _ in items)
            problems.add("error", f"{ref} has more than one treatment ({ids}); none used, so the recovery isn't counted twice")
            notes.append({"item": f"Recovery of the {ref} overpayment ({vendor})",
                          "reason": f"More than one treatment ({ids}). None is used until only one remains."})
            continue
        kind, aid, a = items[0]
        raw = a["value"].strip()
        try:
            if kind == "vendor_credit":
                amt_s, _, target = raw.partition(">")
                amt, target = money(amt_s), target.strip()
            else:
                amt_s, _, d = raw.partition("@")
                amt, refund_date = money(amt_s), date.fromisoformat(d.strip())
        except Exception:
            problems.add("error", f"{aid} {a['parameter']} has an unreadable value '{raw}'; not used")
            continue
        if amt <= 0:
            problems.add("error", f"{aid}: the {kind.replace('_', ' ')} amount must be positive; not used")
            continue
        if ref in caps and amt > caps[ref][0]:
            problems.add("error", f"{aid}: {amt:,.2f} is more than the {caps[ref][0]:,.2f} overpaid per finding {caps[ref][1]}; not used")
            continue
        scen = " (scenario)" if a.get("_scenario") else ""
        if kind == "vendor_refund":
            out.append(Line(f"RF-{ref}", f"Vendor refund of the {ref} overpayment", vendor, "Receipt", "Vendor refund", amt,
                            f"assumption {aid}{scen}: refund confirmed by the vendor", refund_date,
                            f"assumption {aid}{scen}: vendor-confirmed refund date", "approvals/assumption-register.csv", aid))
            treated[ref] = (kind, aid)
            continue
        bills = sorted((l for l in lines if l.category == "AP" and l.direction == "Payment" and l.counterparty == vendor
                        and week_of(l.cash_date, ends) > 0 and (not target or l.line_id == f"AP-{target}")),
                       key=lambda l: (l.cash_date, l.line_id))
        left = amt
        for b in bills:
            use = min(left, b.amount)
            if use <= 0:
                break
            inv = b.line_id[3:]
            out.append(Line(f"CR-{ref}-{inv}", f"Vendor credit for the {ref} overpayment, applied to invoice {inv}", vendor,
                            "Payment", "AP credit", -use, f"assumption {aid}{scen}: credit agreed against invoice {inv}",
                            b.cash_date, f"same date as the {inv} payment it reduces", "approvals/assumption-register.csv", aid))
            left -= use
        if left > 0:
            notes.append({"item": f"Unapplied vendor credit of {left:,.2f} from {vendor} ({ref}, {aid})",
                          "reason": "No open bill from this vendor inside the 13 weeks to apply it to. A credit is never treated as a cash receipt."})
        treated[ref] = (kind, aid)
    return out, notes, treated


# ----------------------------------------------------------------------------- business options
OPTION = re.compile(r"(early_payment|customer_discount|vendor_terms|facility_draw)\[(.+?)(?:\|(.+?))?\]")


def apply_options(A: dict[str, dict], lines: list[Line], problems: Problems, as_of: date) -> tuple[list[Line], list[dict]]:
    """Business options, normally tested as scenarios (a row in scenarios.csv with assumption_id NEW).
    In the base case only once the Controller approves one as an assumption.

    early_payment[<vendor>|<invoice>]      = <YYYY-MM-DD>@<discount %>   pay that bill on the date, less the discount
    customer_discount[<customer>|<invoice>] = <YYYY-MM-DD>@<discount %>  the customer pays on the date, less the discount
    vendor_terms[<vendor>]                 = +<days>                     every open bill from that vendor paid <days> later
    facility_draw[<facility>]              = <draw date>:<amount>><repay date>@<annual rate %>
        a receipt on the draw date; principal plus simple interest (actual/365) paid on the repay date

    Returns the new lines (facility draws) and one note per option with its cost or saving, which the
    analyst quotes; it never works these out itself."""
    out, notes = [], []
    for aid, a in A.items():
        m = OPTION.fullmatch(a["parameter"].strip())
        if not m:
            continue
        kind, who, ref = m.group(1), m.group(2).strip(), (m.group(3) or "").strip()
        raw = a["value"].strip()
        tag = f"scenario (not agreed), {aid}" if a.get("_scenario") else f"assumption {aid}"
        try:
            if kind in ("early_payment", "customer_discount"):
                d_s, _, pct_s = raw.partition("@")
                when, pct = date.fromisoformat(d_s.strip()), Decimal(pct_s.strip())
                if not (Decimal(0) < pct <= Decimal(10)):
                    raise ValueError("the discount must be more than 0% and at most 10%")
                if when <= as_of:
                    raise ValueError(f"the payment date {when} isn't after the as-of date {as_of}")
                prefix = "AP" if kind == "early_payment" else "AR"
                target = next((l for l in lines if l.line_id == f"{prefix}-{ref}" and l.counterparty == who), None)
                if not target:
                    raise ValueError(f"no open {'bill' if prefix == 'AP' else 'invoice'} {ref} from {who}")
                discount = money(target.amount * pct / 100)
                notes.append({"option": kind, "assumption": aid, "counterparty": who, "reference": ref,
                              "original_date": target.cash_date.isoformat(), "new_date": when.isoformat(),
                              "original_amount": f"{target.amount:.2f}", "new_amount": f"{target.amount - discount:.2f}",
                              "discount": f"{discount:.2f}", "discount_percent": str(pct),
                              "days_earlier": (target.cash_date - when).days,
                              "annualized_rate_percent": f"{(pct / (100 - pct)) * Decimal(365) / Decimal(max((target.cash_date - when).days, 1)) * 100:.1f}",
                              "scenario_only": bool(a.get("_scenario"))})
                target.amount -= discount
                target.date_basis = f"{tag}: {'paid' if prefix == 'AP' else 'collected'} early on {when} for a {pct}% discount (was {target.cash_date})"
                target.amount_basis = f"{target.amount_basis}; less {pct}% discount ({tag})"
                target.cash_date = when
                target.assumptions = ",".join(x for x in (target.assumptions, aid) if x)
            elif kind == "vendor_terms":
                days = int(raw.lstrip("+"))
                if not (0 < days <= 120):
                    raise ValueError("the extension must be between 1 and 120 days")
                moved = [l for l in lines if l.category == "AP" and l.counterparty == who and l.cash_date > as_of]
                if not moved:
                    raise ValueError(f"no open bills from {who} after the as-of date")
                for l in moved:
                    l.date_basis = f"{tag}: {who}'s terms extended {days} days (was {l.cash_date})"
                    l.cash_date = l.cash_date + timedelta(days=days)
                    l.assumptions = ",".join(x for x in (l.assumptions, aid) if x)
                notes.append({"option": kind, "assumption": aid, "counterparty": who, "extra_days": days,
                              "bills_moved": [l.line_id for l in moved], "amount_moved": f"{sum((l.amount for l in moved), D0):.2f}",
                              "scenario_only": bool(a.get("_scenario"))})
            else:  # facility_draw
                draw_s, _, rest = raw.partition(":")
                amt_s, _, rest = rest.partition(">")
                repay_s, _, rate_s = rest.partition("@")
                draw, amt, repay, rate = date.fromisoformat(draw_s.strip()), money(amt_s), date.fromisoformat(repay_s.strip()), Decimal(rate_s.strip())
                if amt <= 0 or repay <= draw or draw <= as_of or not (Decimal(0) <= rate <= Decimal(30)):
                    raise ValueError("needs a positive amount, a draw after the as-of date, a repayment after the draw and a rate of 0-30%")
                interest = money(amt * rate / 100 * Decimal((repay - draw).days) / Decimal(365))
                out.append(Line(f"FD-{who}-{draw.isoformat()}", f"Draw on {who}", who, "Receipt", "Financing", amt,
                                f"{tag}: draw of {amt:,.2f}", draw, f"{tag}: draw date", "scenarios.csv" if a.get("_scenario") else "approvals", aid))
                out.append(Line(f"FR-{who}-{repay.isoformat()}", f"Repay {who} with interest", who, "Payment", "Financing",
                                amt + interest, f"{tag}: principal {amt:,.2f} plus interest {interest:,.2f} ({rate}% a year, {(repay - draw).days} days)",
                                repay, f"{tag}: repayment date", "scenarios.csv" if a.get("_scenario") else "approvals", aid))
                notes.append({"option": kind, "assumption": aid, "facility": who, "amount": f"{amt:.2f}", "draw_date": draw.isoformat(),
                              "repay_date": repay.isoformat(), "rate_percent": str(rate), "days": (repay - draw).days,
                              "interest": f"{interest:.2f}", "scenario_only": bool(a.get("_scenario"))})
        except (ValueError, ArithmeticError) as exc:
            problems.add("error", f"{aid} {a['parameter']} = '{raw}': {exc}; not used")
    return out, notes


def load_findings(path: Path, decisions_path: Path) -> list[dict]:
    """The Junior Auditor's findings (read-only here), with the Controller's decisions applied.
    Findings are evidence for the briefing, never inputs to the numbers."""
    if not path.exists():
        return []
    rows = read_csv(path)
    decided = {}
    if decisions_path.exists():
        for d in read_csv(decisions_path):
            decided[d["finding_id"]] = d  # the latest decision wins
    for r in rows:
        d = decided.get(r["finding_id"])
        r["controller_decision"] = d["decision"] if d else ""
        r["open"] = not (d and d["decision"].strip().lower() in ("closed", "cleared", "resolved"))
    return rows


# ----------------------------------------------------------------------------- build lines
def build_lines(company: Path, assumptions: dict[str, dict], as_of: date, problems: Problems,
                overrides: list[dict] | None = None, findings: list[dict] | None = None) -> tuple[list[Line], dict]:
    """overrides: scenario rows. A row whose assumption_id is an approved assumption replaces its value;
    a row with assumption_id NEW and a parameter adds a scenario-only assumption (for example a
    vendor credit to test). Either way, only the scenario's lines change, never the base case."""
    A = {aid: dict(a) for aid, a in assumptions.items()}
    for n, row in enumerate(overrides or [], start=1):
        aid, val, param = row["assumption_id"].strip(), row["value"].strip(), (row.get("parameter") or "").strip()
        if aid in A:
            A[aid]["value"] = val
            A[aid]["_scenario"] = True
        elif aid.upper() == "NEW" and param:
            A[f"{row['scenario_id']}-{n}"] = {"parameter": param, "value": val, "version": "0", "_scenario": True}
        else:
            problems.add("error", f"scenario overrides unknown assumption {aid}")

    def by_param(name: str) -> tuple[str, dict] | tuple[None, None]:
        for aid, a in A.items():
            if a["parameter"].strip() == name:
                return aid, a
        return None, None

    ends = week_ends(as_of)
    lines: list[Line] = []
    tag = as_of.isoformat()

    # Opening cash and tie-out --------------------------------------------------
    bank = read_csv(company / "bank" / f"bank-balances-{tag}.csv")
    gl = read_csv(company / "ledger" / f"gl-cash-balances-{tag}.csv")
    checks = []
    for p in sorted((company / "ledger").glob("check-register-*.csv")):
        checks += read_csv(p)
    outstanding = [c for c in checks if c["status"].strip().lower() == "outstanding"]
    bank_total = sum(money(b["closing_balance"]) for b in bank)
    gl_total = sum(money(g["balance"]) for g in gl)
    os_total = sum(money(c["amount"]) for c in outstanding)
    tie_diff = bank_total - os_total - gl_total
    if tie_diff != 0:
        problems.add("error", f"opening cash does not tie: bank {bank_total} - outstanding {os_total} - GL {gl_total} = {tie_diff}")

    clear_aid, clear_a = by_param("outstanding_check_clear_week")
    clear_week = int(clear_a["value"]) if clear_a else 1
    if not clear_a:
        problems.add("warning", "no approved assumption for when outstanding checks clear; week 1 used")
    for c in outstanding:
        wk_end = ends[clear_week - 1]
        lines.append(Line(f"OS-{c['check_no']}", f"Outstanding check {c['check_no']} ({c['reference']})", c["payee"], "Payment",
                          "Outstanding check", money(c["amount"]), "documented: check register",
                          wk_end - timedelta(days=2), f"assumption {clear_aid}: clears in week {clear_week}",
                          "ledger/check-register", clear_aid or ""))

    # AR ------------------------------------------------------------------------
    history = {h["customer"]: int(h["avg_days_paid_after_due"]) for h in read_csv(company / "ar" / "customer-payment-history.csv")}
    specific, default = lag_lookup(A, history)
    for inv in read_csv(company / "ar" / f"ar-open-items-{tag}.csv"):
        cust = inv["customer"]
        due = date.fromisoformat(inv["due_date"])
        if cust in specific:
            lag, aid = specific[cust]
        elif default and default[0] == "history" and cust in history:
            lag, aid = history[cust], default[1]
        else:
            lag, aid = 0, ""
            problems.add("warning", f"no approved collection-timing assumption for {cust}; due date used")
        cash = due + timedelta(days=lag)
        basis = f"due {due.isoformat()} (documented) + {lag} days (assumption {aid})" if aid else f"due {due.isoformat()} (documented)"
        lines.append(Line(f"AR-{inv['invoice']}", f"Collection, invoice {inv['invoice']}", cust, "Receipt", "AR collection",
                          money(inv["amount"]), "documented: AR open items", cash, basis, "ar/ar-open-items", aid))

    def weekly_spec(aid: str, a: dict) -> dict[int, Decimal]:
        try:
            spec = parse_week_spec(a["value"], ends)
        except ValueError as exc:
            problems.add("error", f"assumption {aid} ({a['parameter']}): {exc}")
            return {}
        gap = week_spec_gap(a["value"], ends)
        if gap:
            problems.add("warning", f"assumption {aid} ({a['parameter']}) covers week endings only up to "
                                    f"{(gap[0] - timedelta(days=7)).isoformat()}; nothing is assumed for "
                                    f"{', '.join(g.isoformat() for g in gap)}")
        return spec

    aid, a = by_param("weekly_new_sales_collections")
    if a:
        for wk, amt in sorted(weekly_spec(aid, a).items()):
            lines.append(Line(f"NS-W{wk:02d}", f"Collections from new sales, week {wk}", "Various customers", "Receipt",
                              "New-sales collections", amt, f"assumption {aid}", ends[wk - 1] - timedelta(days=2),
                              f"assumption {aid}: spread across week {wk}, shown on its Friday", "assumption register", aid))

    # AP ------------------------------------------------------------------------
    policy = {p["parameter"]: p for p in read_csv(company / "policies" / "policy-parameters.csv")}
    seen = set()
    for bill in read_csv(company / "ap" / f"ap-open-items-{tag}.csv"):
        key = (bill["vendor"], bill["invoice"])
        if key in seen:
            problems.add("error", f"AP open items list {bill['vendor']} {bill['invoice']} twice; second copy not used")
            continue
        seen.add(key)
        lines.append(Line(f"AP-{bill['invoice']}", f"Payment, invoice {bill['invoice']}", bill["vendor"], "Payment", "AP",
                          money(bill["amount"]), "documented: AP open items", date.fromisoformat(bill["due_date"]),
                          "documented: due date (policy: pay approved invoices on the due date)", "ap/ap-open-items", ""))

    # Commitments ---------------------------------------------------------------
    seen_c = set()
    for c in read_csv(company / "commitments" / "commitments-register.csv"):
        if c["commitment_id"] in seen_c:
            problems.add("error", f"commitment {c['commitment_id']} appears twice; second copy not used")
            continue
        seen_c.add(c["commitment_id"])
        ref = re.search(r"A-\d+", c["amount_basis"])
        dep = ""
        if c["amount"].strip():
            amt = money(c["amount"])
        elif ref and ref.group(0) in A:
            dep = ref.group(0)
            amt = money(A[dep]["value"])
        else:
            problems.add("error", f"commitment {c['commitment_id']} has no amount and no approved assumption; not included")
            continue
        lines.append(Line(c["commitment_id"], c["description"], c["counterparty"], "Payment", c["category"], amt,
                          c["amount_basis"], date.fromisoformat(c["cash_date"]), c["date_basis"], c["source_ref"], dep))

    aid, a = by_param("weekly_run_rate_spend")
    if a:
        for wk, amt in sorted(weekly_spec(aid, a).items()):
            lines.append(Line(f"RR-W{wk:02d}", f"Run-rate operating spend, week {wk}", "Various vendors", "Payment",
                              "Run-rate spend", amt, f"assumption {aid}", ends[wk - 1] - timedelta(days=2),
                              f"assumption {aid}: spread across week {wk}, shown on its Friday", "assumption register", aid))

    # Business options (early payment, discounts, terms, facility draws): scenarios unless approved
    opt_lines, opt_notes = apply_options(A, lines, problems, as_of)
    lines += opt_lines

    for ln in lines:
        ln.week = week_of(ln.cash_date, ends)

    # Overpayment recoveries: only through an approved (or scenario) assumption, never from a finding.
    treat_lines, treat_notes, treated = apply_treatments(A, lines, findings or [], problems, ends)
    for ln in treat_lines:
        ln.week = week_of(ln.cash_date, ends)
    lines += treat_lines

    context = {
        "options": opt_notes,
        "treatment_notes": treat_notes, "treated_refs": treated,
        "bank": bank, "gl": gl, "outstanding": outstanding, "bank_total": bank_total, "gl_total": gl_total,
        "outstanding_total": os_total, "tie_difference": tie_diff, "week_ends": ends,
        "buffer": money(policy["minimum_cash_buffer"]["value"]) if "minimum_cash_buffer" in policy else None,
        "buffer_source": policy.get("minimum_cash_buffer", {}).get("source", ""),
    }
    if context["buffer"] is None:
        problems.add("error", "no minimum_cash_buffer in policies/policy-parameters.csv")
    return lines, context


def weekly(lines: list[Line], opening: Decimal, buffer: Decimal) -> list[dict]:
    rows, bal = [], opening
    for wk in range(1, WEEKS + 1):
        rec = sum((l.amount for l in lines if l.week == wk and l.direction == "Receipt"), D0)
        pay = sum((l.amount for l in lines if l.week == wk and l.direction == "Payment"), D0)
        close = bal + rec - pay
        status = "Overdrawn" if close < 0 else ("Below buffer" if close < buffer else "OK")
        rows.append({"week": wk, "opening": bal, "receipts": rec, "payments": pay, "net": rec - pay,
                     "closing": close, "buffer": buffer, "headroom": close - buffer, "status": status})
        bal = close
    return rows


# ----------------------------------------------------------------------------- workbook
def write_workbook(path: Path, as_of: date, ctx: dict, sets: list[tuple[str, str, list[Line], list[dict]]],
                   used: dict[str, dict], excluded: list[dict]):
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    fixed = datetime(as_of.year, as_of.month, as_of.day, 18, 0, 0)
    wb.properties.creator = "Cash-Flow Analyst (forecast.py)"
    wb.properties.created = fixed
    wb.properties.modified = fixed
    bold = Font(bold=True)
    muted = Font(color="52514E", italic=True)
    num = '#,##0.00;[Red]-#,##0.00'
    head_fill = PatternFill("solid", fgColor="EDEDEA")

    # Opening cash tie
    tie = wb.active
    tie.title = "Opening cash tie"
    tie["A1"] = "Opening cash tie-out"; tie["A1"].font = Font(bold=True, size=13)
    tie["A2"] = f"As of {as_of.isoformat()}. {ctx['company_name']}" + (f" ({ctx['data_note']})" if ctx["data_note"] else ""); tie["A2"].font = muted
    tie.append([])
    tie.append(["Bank account", "Statement balance", "Source"])
    r0 = tie.max_row + 1
    for b in ctx["bank"]:
        tie.append([f"{b['account_name']} ({b['bank']} …{b['account_last4']})", float(money(b["closing_balance"])), b["source"]])
    r1 = tie.max_row
    tie.append(["Bank total = forecast opening cash", f"=SUM(B{r0}:B{r1})"]); bank_cell = f"B{tie.max_row}"
    tie.append([])
    tie.append(["Outstanding checks (forecast as week-1 payments)", "Amount", "Reference"])
    o0 = tie.max_row + 1
    for c in ctx["outstanding"]:
        tie.append([f"Check {c['check_no']} to {c['payee']}, issued {c['issue_date']}", float(money(c["amount"])), c["reference"]])
    o1 = tie.max_row
    tie.append(["Outstanding total", f"=SUM(B{o0}:B{o1})" if o1 >= o0 else 0]); os_cell = f"B{tie.max_row}"
    tie.append([])
    tie.append(["GL cash account", "GL balance", ""])
    g0 = tie.max_row + 1
    for g in ctx["gl"]:
        tie.append([f"{g['gl_account']} {g['account_name']}", float(money(g["balance"])), ""])
    g1 = tie.max_row
    tie.append(["GL total", f"=SUM(B{g0}:B{g1})"]); gl_cell = f"B{tie.max_row}"
    tie.append([])
    tie.append(["Difference: bank − outstanding − GL (must be 0)", f"={bank_cell}-{os_cell}-{gl_cell}"])
    tie[f"A{tie.max_row}"].font = bold
    for row in tie.iter_rows(min_col=2, max_col=2):
        for c in row:
            c.number_format = num
    tie.column_dimensions["A"].width = 58; tie.column_dimensions["B"].width = 18; tie.column_dimensions["C"].width = 44

    ends = ctx["week_ends"]
    for idx, (sid, label, lines, rows) in enumerate(sets):
        lsheet = wb.create_sheet("Lines" if sid == "base" else f"Lines {sid}"[:31])
        hdr = ["Line ID", "Description", "Counterparty", "Direction", "Category", "Amount", "Amount basis",
               "Cash date", "Cash-date basis", "Source", "Week", "Assumptions"]
        lsheet.append(hdr)
        for c in lsheet[1]:
            c.font = bold; c.fill = head_fill
        w1, w2 = ends[0], ends[0] + timedelta(days=1)
        for i, l in enumerate(sorted(lines, key=lambda x: (x.cash_date, x.direction, x.line_id)), start=2):
            lsheet.append([l.line_id, l.description, l.counterparty, l.direction, l.category, float(l.amount),
                           l.amount_basis, l.cash_date, l.date_basis, l.source_ref,
                           f"=IF(H{i}<=DATE({w1.year},{w1.month},{w1.day}),1,IF(INT((H{i}-DATE({w2.year},{w2.month},{w2.day}))/7)+2>{WEEKS},0,INT((H{i}-DATE({w2.year},{w2.month},{w2.day}))/7)+2))",
                           l.assumptions])
            lsheet[f"F{i}"].number_format = num
            lsheet[f"H{i}"].number_format = "yyyy-mm-dd"
        for col, wdt in zip("ABCDEFGHIJKL", [16, 44, 28, 10, 20, 14, 46, 12, 60, 26, 7, 12]):
            lsheet.column_dimensions[col].width = wdt
        lsheet.freeze_panes = "A2"

        s = wb.create_sheet("Summary" if sid == "base" else f"Scenario {sid}"[:31], index=idx)
        lname = lsheet.title
        s["A1"] = f"{ctx['company_name']} — 13-week cash forecast" + ("" if sid == "base" else f" — scenario {sid}")
        s["A1"].font = Font(bold=True, size=13)
        s["A2"] = label; s["A2"].font = muted
        s["A3"] = f"As of {as_of.isoformat()}. Minimum cash buffer {ctx['buffer']:,.0f} ({ctx['buffer_source']}). Calculated by formulas from sheet '{lname}'."
        s["A3"].font = muted
        labels = ["Week", "Week ending", "Opening cash", "Receipts", "Payments", "Net change", "Closing cash",
                  "Minimum cash buffer", "Headroom over buffer", "Status"]
        for r, t in enumerate(labels, start=5):
            s.cell(row=r, column=1, value=t).font = bold if t in ("Week", "Closing cash", "Status") else Font()
        q = f"'{lname}'"
        for wk in range(1, WEEKS + 1):
            col = get_column_letter(wk + 1)
            prev = get_column_letter(wk)
            s[f"{col}5"] = wk
            s[f"{col}6"] = ends[wk - 1]; s[f"{col}6"].number_format = "d mmm yyyy"
            s[f"{col}7"] = f"='Opening cash tie'!{bank_cell}" if wk == 1 else f"={prev}11"
            s[f"{col}8"] = f'=SUMIFS({q}!$F:$F,{q}!$K:$K,{col}$5,{q}!$D:$D,"Receipt")'
            s[f"{col}9"] = f'=SUMIFS({q}!$F:$F,{q}!$K:$K,{col}$5,{q}!$D:$D,"Payment")'
            s[f"{col}10"] = f"={col}8-{col}9"
            s[f"{col}11"] = f"={col}7+{col}10"
            s[f"{col}12"] = float(ctx["buffer"])
            s[f"{col}13"] = f"={col}11-{col}12"
            s[f"{col}14"] = f'=IF({col}11<0,"Overdrawn",IF({col}11<{col}12,"Below buffer","OK"))'
            for r in range(7, 14):
                s[f"{col}{r}"].number_format = num
            s.column_dimensions[col].width = 14
            for r in (5, 6, 14):
                s[f"{col}{r}"].alignment = Alignment(horizontal="right")
        s.column_dimensions["A"].width = 24
        s.freeze_panes = "B7"

    # Assumptions used and items not included
    au = wb.create_sheet("Assumptions used")
    au.append(["Assumption", "Version", "Parameter", "Value", "Description", "Basis", "Approved by", "Approved on"])
    for c in au[1]:
        c.font = bold; c.fill = head_fill
    for aid in sorted(used):
        a = used[aid]
        au.append([aid, int(a["version"]), a["parameter"], a["value"], a["description"], a["basis"], a["approved_by"], a["approved_on"]])
    for col, wdt in zip("ABCDEFGH", [11, 8, 36, 22, 60, 60, 13, 12]):
        au.column_dimensions[col].width = wdt

    ni = wb.create_sheet("Not included")
    ni.append(["Item", "Why it is not in the forecast"])
    for c in ni[1]:
        c.font = bold; c.fill = head_fill
    for e in excluded:
        ni.append([e["item"], e["reason"]])
    ni.column_dimensions["A"].width = 60; ni.column_dimensions["B"].width = 90

    wb.save(path)


# ----------------------------------------------------------------------------- chart
def write_chart(path: Path, ends: list[date], sets: list[tuple[str, str, list[Line], list[dict]]], buffer: Decimal,
                company_name: str, data_note: str, as_of: date):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter

    surface, ink, ink2, grid = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
    colors = ["#2a78d6", "#eb6834", "#1baf7a"]  # reference palette slots 1-3, fixed order
    fig, ax = plt.subplots(figsize=(10, 5.4), dpi=160)
    fig.patch.set_facecolor(surface); ax.set_facecolor(surface)
    def k(v):
        return f"−${abs(v):,.0f}K" if v < 0 else f"${v:,.0f}K"

    x = list(range(1, WEEKS + 1))
    # The base case is drawn last (on top): where a scenario matches it, the base line shows,
    # and the scenario is visible only where it differs.
    for i, (sid, label, _lines, rows) in reversed(list(enumerate(sets[:3]))):
        y = [float(r["closing"]) / 1000 for r in rows]
        name = "Base case" if sid == "base" else label
        ax.plot(x, y, color=colors[i], linewidth=2, marker="o", markersize=5, label=name, zorder=3 + (3 - i),
                markeredgecolor=surface, markeredgewidth=1.5, solid_capstyle="round")
        lo = min(range(WEEKS), key=lambda j: y[j])
        ax.annotate(f"Low {k(y[lo])}, week ending {ends[lo].day} {ends[lo]:%b}", (x[lo], y[lo]), textcoords="offset points",
                    xytext=(10, -3), ha="left", va="center", fontsize=8.5, color=ink2,
                    bbox=dict(boxstyle="square,pad=0.15", facecolor=surface, edgecolor="none"))
    ax.axhline(float(buffer) / 1000, color=ink2, linewidth=1, linestyle=(0, (4, 3)), zorder=2)
    ax.text(WEEKS + 0.2, float(buffer) / 1000 + 6, f"Minimum buffer {k(float(buffer)/1000)}", va="bottom", ha="left", fontsize=8.5, color=ink2)
    ax.axhline(0, color=ink, linewidth=0.8, zorder=2)
    ax.set_xticks(x, [f"{e.day} {e:%b}" for e in ends], fontsize=8.5, color=ink2)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: k(v)))
    ax.tick_params(axis="y", labelsize=8.5, colors=ink2)
    ax.grid(axis="y", color=grid, linewidth=0.8); ax.set_axisbelow(True)
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    ax.spines["bottom"].set_color(grid)
    ax.set_xlim(0.6, WEEKS + 1.9)
    ax.set_title(f"{company_name} — closing cash by week" + (f" ({data_note})" if data_note else ""), loc="left", fontsize=12, color=ink, pad=22)
    ax.text(0, 1.02, f"13-week forecast as of {as_of.day} {as_of:%b %Y}, week ending dates shown", transform=ax.transAxes, fontsize=9, color=ink2)
    handles, labels = ax.get_legend_handles_labels()
    ax.legend(handles[::-1], labels[::-1], loc="upper right", frameon=False, fontsize=9, labelcolor=ink)
    fig.tight_layout()
    fig.savefig(path, facecolor=surface)
    plt.close(fig)


# ----------------------------------------------------------------------------- company and drivers
def resolve_company(arg: str | None) -> Path:
    """--company, else $FAS_COMPANY, else the only company folder under /workspace/company."""
    import os
    if arg or os.environ.get("FAS_COMPANY"):
        p = Path(arg or os.environ["FAS_COMPANY"])
        if not p.is_absolute() and not p.is_dir():
            p = Path("/workspace/company") / p  # a bare folder name, as KIT_COMPANY gives
        if not p.is_dir():
            raise FileNotFoundError(f"company folder {p} not found")
        return p
    root = Path("/workspace/company")
    found = sorted(d for d in root.iterdir() if d.is_dir() and not d.name.startswith((".", "_"))) if root.is_dir() else []
    if len(found) != 1:
        names = ", ".join(d.name for d in found) or "none"
        raise ValueError(f"expected exactly one company folder under {root} (found: {names}); pass --company or set FAS_COMPANY")
    return found[0]


def load_profile(company: Path) -> dict[str, str]:
    """company-profile.csv: setting,value rows (company_name, as_of, data_note). Optional."""
    p = company / "company-profile.csv"
    return {r["setting"].strip(): r["value"].strip() for r in read_csv(p)} if p.exists() else {}


def _kind(basis: str) -> str:
    b = basis.lower()
    return "assumed" if ("assumption" in b or "estimate" in b) else "documented"


def drivers(lines: list[Line], rows: list[dict], buffer: Decimal, ends: list[date]) -> list[dict]:
    """For each run of consecutive weeks below the buffer: the payments and receipts that drive it.

    Lines from the same source and basis (for example three weeks of run-rate spend, or two payroll
    runs) are grouped into one item. Every group of at least 5% of the stretch's payments (or
    receipts) is listed, largest first, up to eight of each, with whether its amount and its cash
    date are documented or assumed. Everything else is summed in other_payments / other_receipts,
    so the list reconciles to the stretch's totals. The briefing names these; it doesn't choose its own."""
    weeks = [r["week"] for r in rows if r["closing"] < buffer]
    stretches, cur = [], []
    for w in weeks:
        if cur and w != cur[-1] + 1:
            stretches.append(cur); cur = []
        cur.append(w)
    if cur:
        stretches.append(cur)
    out = []
    for st in stretches:
        entry = {"weeks": st, "week_endings": [ends[w - 1].isoformat() for w in st],
                 "lowest_closing": f"{min(r['closing'] for r in rows if r['week'] in st):.2f}",
                 "overdrawn": any(r["closing"] < 0 for r in rows if r["week"] in st)}
        for direction, key in (("Payment", "payments"), ("Receipt", "receipts")):
            groups: dict[tuple, dict] = {}
            for l in lines:
                if l.week not in st or l.direction != direction:
                    continue
                g = groups.setdefault((l.category, l.counterparty, l.amount_basis), {
                    "description": l.description, "counterparty": l.counterparty, "category": l.category,
                    "amount": D0, "weeks": [], "line_ids": [], "amount_basis": l.amount_basis,
                    "amount_kind": _kind(l.amount_basis), "date_kind": _kind(l.date_basis), "assumptions": set()})
                g["amount"] += l.amount
                g["weeks"].append(l.week); g["line_ids"].append(l.line_id)
                if l.assumptions:
                    g["assumptions"].add(l.assumptions)
                if _kind(l.date_basis) == "assumed":
                    g["date_kind"] = "assumed"
            total = sum((g["amount"] for g in groups.values()), D0)
            chosen = sorted((g for g in groups.values() if g["category"] in ("AP credit", "Vendor refund")
                             or (total and g["amount"] >= total * Decimal("0.05"))),
                            key=lambda g: g["amount"], reverse=True)[:8]
            for g in chosen:
                if len(g["line_ids"]) > 1:
                    g["description"] = f"{g['category']}: {g['counterparty']} ({len(g['line_ids'])} items)"
                g["amount"] = f"{g['amount']:.2f}"
                g["weeks"] = sorted(set(g["weeks"]))
                g["assumptions"] = sorted(g["assumptions"])
            listed = sum((Decimal(g["amount"]) for g in chosen), D0)
            rest = [g for g in groups.values() if g not in chosen]
            entry[f"total_{key}"] = f"{total:.2f}"
            entry[key] = chosen
            # So the listed items plus "other" always add up to the stretch's total.
            entry[f"other_{key}"] = {"amount": f"{total - listed:.2f}", "items": sum(len(g["line_ids"]) for g in rest),
                                     "note": "smaller items, each under 5% of the stretch's total; see forecast-lines.csv"}
        out.append(entry)
    return out


# ----------------------------------------------------------------------------- main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--company", default=None,
                   help="company folder; default: $FAS_COMPANY, else the only folder under /workspace/company")
    r.add_argument("--approvals", default="/workspace/approvals")
    r.add_argument("--workspace", default="/workspace/analyst")
    r.add_argument("--as-of", default=None, help="YYYY-MM-DD; default: as_of in the company's company-profile.csv")
    r.add_argument("--scenario", action="append", default=[], help="scenario ID from scenarios.csv (repeatable)")
    r.add_argument("--findings", default="/workspace/findings/findings.csv",
                   help="the Junior Auditor's findings, read-only; listed in the briefing, never used in the numbers")
    args = ap.parse_args(argv)

    try:
        company = resolve_company(args.company)
        profile = load_profile(company)
        as_of = date.fromisoformat(args.as_of or profile.get("as_of", ""))
    except (ValueError, FileNotFoundError) as exc:
        print(json.dumps({"status": "failed", "problems": [{"severity": "error", "message": str(exc)}]}, indent=2))
        return 2
    approvals, ws = Path(args.approvals), Path(args.workspace)
    problems = Problems()
    started = datetime.now(timezone.utc)
    run_id = f"{as_of.isoformat()}_{started:%Y%m%dT%H%M%SZ}"
    out = ws / "runs" / run_id
    out.mkdir(parents=True, exist_ok=False)
    status = {"run_id": run_id, "script": SCRIPT_VERSION, "started_utc": started.isoformat(), "status": "failed", "problems": problems}

    def finish(code: int) -> int:
        status["finished_utc"] = datetime.now(timezone.utc).isoformat()
        (out / "run-status.json").write_text(json.dumps(status, indent=2, default=str), encoding="utf-8")
        (ws / "runs" / "latest.txt").write_text(run_id + "\n", encoding="utf-8")
        print(json.dumps({"run_id": run_id, "status": status["status"], "problems": problems}, indent=2, default=str))
        return code

    try:
        used = load_assumptions(approvals, problems)
        findings = load_findings(Path(args.findings), approvals / "finding-decisions.csv")
        base_lines, ctx = build_lines(company, used, as_of, problems, findings=findings)
        ctx["company_name"] = profile.get("company_name") or company.name
        ctx["data_note"] = profile.get("data_note", "")
        if ctx["buffer"] is None:
            return finish(2)
        opening = ctx["bank_total"]
        sets = [("base", "Base case: approved assumptions only", base_lines, weekly(base_lines, opening, ctx["buffer"]))]

        scen_defs = read_csv(ws / "scenarios.csv") if (ws / "scenarios.csv").exists() else []
        options = {"base": ctx["options"]}
        for sid in args.scenario:
            defs = [d for d in scen_defs if d["scenario_id"] == sid]
            if not defs:
                problems.add("error", f"scenario {sid} not found in scenarios.csv")
                continue
            sl, sctx = build_lines(company, used, as_of, problems, overrides=defs, findings=findings)
            options[sid] = sctx["options"]
            sets.append((sid, defs[0]["name"], sl, weekly(sl, opening, ctx["buffer"])))

        # Proposed (not approved) assumptions are listed, never used
        excluded = []
        prop_file = ws / "proposals" / "assumption-proposals.csv"
        if prop_file.exists():
            for p in read_csv(prop_file):
                if p["status"].strip().lower() == "proposed":
                    excluded.append({"item": f"Proposal {p['proposal_id']}: {p['assumption_id']} {p['parameter']} = {p['value']}",
                                     "reason": "Proposed, not approved by the Controller. Not used until it appears as approved in the assumption register."})
        excluded += ctx["treatment_notes"]
        # Auditor findings are kept apart from assumptions: an open finding with a possible cash
        # effect is listed as not included, unless an approved assumption already treats it.
        finding_notes = []
        for f in findings:
            if not f["open"]:
                continue
            ref = (f.get("reference") or "").strip()
            effect = (f.get("potential_cash_effect") or "").strip()
            if ref and ref in ctx["treated_refs"]:
                kind, aid = ctx["treated_refs"][ref]
                finding_notes.append({"finding": f["finding_id"], "title": f.get("title", ""),
                                      "treated_by": f"approved assumption {aid} ({kind.replace('_', ' ')})"})
            elif effect and effect.lower() != "none":
                excluded.append({"item": f"Auditor finding {f['finding_id']}: {f.get('title', '')} (possible effect: {effect})",
                                 "reason": "An auditor finding, not an approved assumption: not used in the forecast. "
                                           "It changes the forecast only if the Controller approves a treatment."})
                finding_notes.append({"finding": f["finding_id"], "title": f.get("title", ""), "treated_by": None})
        beyond = [l for l in base_lines if l.week == 0]
        for l in beyond:
            excluded.append({"item": f"{l.line_id} {l.description} {l.amount:,.2f} on {l.cash_date}", "reason": "Cash date is after the 13-week horizon"})

        # Outputs
        wb_path = out / "cash-forecast.xlsx"
        write_workbook(wb_path, as_of, ctx, sets, used, excluded)
        write_chart(out / "cash-forecast-chart.png", ctx["week_ends"], sets, ctx["buffer"], ctx["company_name"], ctx["data_note"], as_of)
        with (out / "weekly-values.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["scenario", "week", "week_ending", "opening", "receipts", "payments", "net", "closing", "buffer", "headroom", "status"])
            for sid, _label, _l, rows in sets:
                for row in rows:
                    w.writerow([sid, row["week"], ctx["week_ends"][row["week"] - 1].isoformat()] +
                               [f"{row[k]:.2f}" for k in ("opening", "receipts", "payments", "net", "closing", "buffer", "headroom")] + [row["status"]])
        with (out / "forecast-lines.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            fields = list(asdict(base_lines[0]).keys()) if base_lines else []
            w.writerow(["scenario"] + fields)
            for sid, _label, lines, _rows in sets:
                for l in lines:
                    d = asdict(l)
                    w.writerow([sid] + [str(d[k]) for k in fields])

        facts = {"as_of": as_of.isoformat(), "opening_cash_bank": f"{ctx['bank_total']:.2f}",
                 "outstanding_checks": f"{ctx['outstanding_total']:.2f}", "gl_cash": f"{ctx['gl_total']:.2f}",
                 "tie_difference": f"{ctx['tie_difference']:.2f}", "minimum_cash_buffer": f"{ctx['buffer']:.2f}", "scenarios": {}}
        for sid, label, _l, rows in sets:
            lo = min(rows, key=lambda x: x["closing"])
            facts["scenarios"][sid] = {
                "label": label,
                "low_point": {"week": lo["week"], "week_ending": ctx["week_ends"][lo["week"] - 1].isoformat(), "closing": f"{lo['closing']:.2f}"},
                "weeks_below_buffer": [r["week"] for r in rows if r["closing"] < ctx["buffer"]],
                "weeks_overdrawn": [r["week"] for r in rows if r["closing"] < 0],
                "closing_week_13": f"{rows[-1]['closing']:.2f}",
                "drivers": drivers(_l, rows, ctx["buffer"], ctx["week_ends"]),
                "options": options.get(sid, []),
            }
            if sid != "base":
                b = {r["week"]: r["closing"] for r in sets[0][3]}
                facts["scenarios"][sid]["difference_from_base_by_week"] = [
                    {"week": r["week"], "week_ending": ctx["week_ends"][r["week"] - 1].isoformat(), "closing": f"{r['closing']:.2f}",
                     "difference": f"{r['closing'] - b[r['week']]:.2f}"} for r in rows]
        facts["company"] = ctx["company_name"]
        facts["auditor_findings"] = finding_notes
        facts["assumptions_used"] = {aid: int(a["version"]) for aid, a in sorted(used.items())}
        facts["not_included"] = excluded
        (out / "briefing-facts.json").write_text(json.dumps(facts, indent=2), encoding="utf-8")

        # Carry-forward: compare with the previous completed run
        prev_runs = sorted(p for p in (ws / "runs").iterdir() if p.is_dir() and p.name != run_id and (p / "manifest.json").exists())
        changes = {"previous_run": None, "carried_forward": [], "changed": [], "added": [], "removed": []}
        if prev_runs:
            prev = json.loads((prev_runs[-1] / "manifest.json").read_text(encoding="utf-8"))
            changes["previous_run"] = prev["run_id"]
            pv = prev.get("assumption_versions", {})
            for aid, v in facts["assumptions_used"].items():
                if aid not in pv:
                    changes["added"].append({"assumption": aid, "version": v})
                elif pv[aid] != v:
                    changes["changed"].append({"assumption": aid, "from_version": pv[aid], "to_version": v})
                else:
                    changes["carried_forward"].append({"assumption": aid, "version": v})
            changes["removed"] = [{"assumption": aid, "version": v} for aid, v in pv.items() if aid not in facts["assumptions_used"]]
        else:
            changes["carried_forward"] = [{"assumption": aid, "version": v} for aid, v in facts["assumptions_used"].items()]
        (out / "assumption-changes-since-last-run.json").write_text(json.dumps(changes, indent=2), encoding="utf-8")

        inputs = sorted([p for p in company.rglob("*") if p.is_file()] + [approvals / "assumption-register.csv"] +
                        [p for p in (ws / "scenarios.csv", prop_file, Path(args.findings), approvals / "finding-decisions.csv") if p.exists()])
        manifest = {
            "run_id": run_id, "script": SCRIPT_VERSION, "as_of": as_of.isoformat(), "scenarios": [s[0] for s in sets],
            "assumption_versions": facts["assumptions_used"],
            "inputs": [{"path": str(p), "sha256": sha256(p)} for p in inputs],
            "outputs": [{"path": p.name, "sha256": sha256(p)} for p in sorted(out.iterdir()) if p.is_file()],
        }
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        errors = [p for p in problems if p["severity"] == "error"]
        status["status"] = "complete" if not problems else ("incomplete" if errors else "complete_with_warnings")
        return finish(1 if errors else 0)
    except Exception as exc:  # report failure explicitly; never leave a clean-looking run
        problems.add("error", f"{type(exc).__name__}: {exc}")
        return finish(2)


if __name__ == "__main__":
    sys.exit(main())
