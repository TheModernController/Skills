#!/usr/bin/env python3
"""Weekly forecast refresh: validate a data drop, roll the 13-week forecast forward, compare it with
the previous forecast, and keep the last good forecast whenever anything fails.

The arithmetic stays in forecast.py; this script feeds it a dated dataset and checks around it.
The keeper (no AI) runs it. Bots read the results; they can't change them.

Layout (one company):
  inbox/<company>/<as-of>/          a weekly drop (as-of = the Sunday ending the week), read-only here
  <team>/forecast/state.json        last accepted drop, last good run, last attempt
  <team>/forecast/runs/<run-id>/    every good run: forecast.py outputs + validation.json + variance.json
  <team>/forecast/datasets/<as-of>/ the company folder as the engine saw it for that as-of
  <team>/forecast/failed/<attempt>/ refused drops and failed runs, with the reasons
  <team>/forecast/refresh-log.csv   one line per attempt

Commands:
  refresh.py init   --company DIR --approvals DIR --team DIR            first forecast from the company folder's own as-of
  refresh.py check  --company DIR --team DIR --drop DIR                  validate a drop only (changes nothing)
  refresh.py run    --company DIR --approvals DIR --team DIR --inbox DIR [--trigger request|schedule|catch-up]
                    [--scenarios FILE] [--proposals FILE] [--findings FILE] [--material-abs 10000] [--material-pct 0.10]
  refresh.py status --team DIR
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

VERSION = "refresh.py 0.1.0"
HERE = Path(__file__).resolve().parent

DROP_FILES = {
    "bank-balances.csv": ["account_id", "account_name", "statement_date", "closing_balance"],
    "bank-transactions.csv": ["account_id", "date", "description", "reference", "amount"],
    "gl-cash-balances.csv": ["gl_account", "account_name", "bank_account_id", "balance"],
    "ar-open-items.csv": ["invoice", "customer", "invoice_date", "due_date", "amount"],
    "ap-open-items.csv": ["vendor", "invoice", "invoice_date", "due_date", "amount"],
}
OPTIONAL_FILES = {
    "check-register.csv": ["check_no", "issue_date", "payee", "reference", "amount", "cleared_date", "status"],
    "commitments-register.csv": ["commitment_id", "description", "counterparty", "category", "amount",
                                 "amount_basis", "cash_date", "date_basis", "source_ref"],
}
LOG_FIELDS = ["attempt_at", "trigger", "as_of", "drop", "outcome", "run_id", "errors", "warnings", "summary"]


# ----------------------------------------------------------------------------- small helpers
def read_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def dec(x) -> Decimal:
    return Decimal(str(x).strip().replace(",", ""))


def d2(x: Decimal) -> str:
    return f"{(x + 0):.2f}" if x != 0 else "0.00"   # never "-0.00"


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def load_state(team: Path) -> dict:
    p = team / "forecast" / "state.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def drop_digest(drop: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(drop.iterdir()):
        if p.is_file():
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()


class Problems(list):
    def add(self, severity: str, code: str, message: str):
        self.append({"severity": severity, "code": code, "message": message})

    def errors(self):
        return [p for p in self if p["severity"] == "error"]

    def warnings(self):
        return [p for p in self if p["severity"] == "warning"]


# ----------------------------------------------------------------------------- reading a drop
def drop_ready(drop: Path, settle_seconds: int) -> tuple[bool, str]:
    """Ready when READY exists (an automation writes it last), or when nothing changed for settle_seconds."""
    if (drop / "READY").exists():
        return True, "READY marker"
    files = [p for p in drop.iterdir() if p.is_file()]
    if not files:
        return False, "empty folder"
    age = time.time() - max(p.stat().st_mtime for p in files)
    return (age >= settle_seconds, f"last change {int(age)} s ago" + ("" if age >= settle_seconds else f" (waiting for {settle_seconds} s)"))


def read_drop(drop: Path, problems: Problems) -> dict[str, list[dict]]:
    data = {}
    for name, cols in {**DROP_FILES, **OPTIONAL_FILES}.items():
        p = drop / name
        if not p.exists():
            if name in DROP_FILES:
                problems.add("error", "missing_file", f"{name} is missing (required)")
            continue
        try:
            rows = read_csv(p)
            with p.open(newline="", encoding="utf-8-sig") as f:
                header = next(csv.reader(f), [])
        except (UnicodeDecodeError, csv.Error) as exc:
            problems.add("error", "unreadable", f"{name} can't be read as UTF-8 CSV: {exc}")
            continue
        missing = [c for c in cols if c not in header]
        if missing:
            problems.add("error", "missing_columns", f"{name} is missing column(s): {', '.join(missing)}")
            continue
        data[name] = rows
    others = sorted(p.name for p in drop.iterdir() if p.is_file() and p.name not in DROP_FILES and p.name not in OPTIONAL_FILES
                    and p.name != "READY")
    if others:
        problems.add("warning", "unknown_files", f"not used (unknown file names): {', '.join(others)}")
    return data


def parse_fields(name: str, rows: list[dict], dates: list[str], amounts: list[str], problems: Problems,
                 required: list[str]) -> None:
    for i, r in enumerate(rows, start=2):  # row 1 is the header
        for c in required:
            if not (r.get(c) or "").strip():
                problems.add("error", "blank_value", f"{name} line {i}: {c} is blank")
        for c in dates:
            v = (r.get(c) or "").strip()
            if v:
                try:
                    date.fromisoformat(v)
                except ValueError:
                    problems.add("error", "bad_date", f"{name} line {i}: {c} '{v}' isn't a YYYY-MM-DD date")
        for c in amounts:
            v = (r.get(c) or "").strip()
            if v:
                try:
                    dec(v)
                except InvalidOperation:
                    problems.add("error", "bad_amount", f"{name} line {i}: {c} '{v}' isn't a number")


# ----------------------------------------------------------------------------- validation
def validate(drop: Path, state: dict, today: date, problems: Problems, company=None) -> dict:
    """Checks completeness, dates, duplicates and balances. Returns the parsed drop."""
    try:
        as_of = date.fromisoformat(drop.name)
    except ValueError:
        problems.add("error", "bad_folder_name", f"drop folder '{drop.name}' must be named YYYY-MM-DD (the as-of date)")
        return {}
    if company and (company / "onboarding.json").is_file() and not all((drop/n).exists() for n in DROP_FILES):
        try:
            from import_reports import read
            prior = json.loads((company / "onboarding.json").read_text(encoding="utf8"))["mapping"]
            tables, mapping, _ = read(drop, prior, weekly=True)
            names = dict(bank="bank-balances.csv", ledger="gl-cash-balances.csv", checks="check-register.csv",
                         ar="ar-open-items.csv", ap="ap-open-items.csv", transactions="bank-transactions.csv")
            data = {}
            for kind, rows in tables.items():
                name = names[kind]
                for row in rows:
                    if kind in ("bank","ledger"):
                        row.setdefault("account_name",row.get("account_id",row.get("bank_account_id")))
                    for col in (DROP_FILES | OPTIONAL_FILES)[name]:
                        row.setdefault(col,"")
                data[name] = rows
            data.setdefault("check-register.csv", [])
        except Exception as exc:
            problems.add("error", "unreadable", "Could not match the weekly reports. " + str(exc))
            return {"as_of":as_of}
    else:
        data = read_drop(drop, problems)
    if any(p["code"] in ("unreadable", "missing_columns") for p in problems.errors()):
        return {"as_of": as_of, **data}

    if as_of.weekday() != 6:
        problems.add("error", "as_of_not_sunday", f"as-of {as_of} isn't a Sunday; drops are dated on the Sunday that ends the week")
    if as_of > today:
        problems.add("error", "as_of_in_future", f"as-of {as_of} is in the future (today is {today})")
    prev = state.get("last_accepted")
    prev_as_of = date.fromisoformat(prev["as_of"]) if prev else None
    if prev_as_of and as_of <= prev_as_of:
        problems.add("error", "not_newer", f"as-of {as_of} isn't later than the last accepted drop ({prev_as_of})")

    # A missing required file is already an error; the other files are still checked, so every problem shows at once.
    bb, tx, gl = (data.get(n, []) for n in ("bank-balances.csv", "bank-transactions.csv", "gl-cash-balances.csv"))
    ar, ap = data.get("ar-open-items.csv", []), data.get("ap-open-items.csv", [])
    parse_fields("bank-balances.csv", bb, ["statement_date"], ["closing_balance"], problems, ["account_id", "statement_date", "closing_balance"])
    parse_fields("bank-transactions.csv", tx, ["date"], ["amount"], problems, ["account_id", "date", "amount"])
    parse_fields("gl-cash-balances.csv", gl, [], ["balance"], problems, ["gl_account", "bank_account_id", "balance"])
    parse_fields("ar-open-items.csv", ar, ["invoice_date", "due_date"], ["amount"], problems, ["invoice", "customer", "invoice_date", "due_date", "amount"])
    parse_fields("ap-open-items.csv", ap, ["invoice_date", "due_date"], ["amount"], problems, ["vendor", "invoice", "invoice_date", "due_date", "amount"])
    if "check-register.csv" in data:
        parse_fields("check-register.csv", data["check-register.csv"], ["issue_date", "cleared_date"], ["amount"], problems,
                     ["check_no", "amount", "status"])
    if "commitments-register.csv" in data:
        parse_fields("commitments-register.csv", data["commitments-register.csv"], ["cash_date"], ["amount"], problems,
                     ["commitment_id", "cash_date"])
    if any(p["code"] in ("blank_value", "bad_date", "bad_amount") for p in problems.errors()):
        return {"as_of": as_of, **data}

    # Dates ---------------------------------------------------------------------
    for r in bb:
        if date.fromisoformat(r["statement_date"]) != as_of:
            problems.add("error", "statement_date", f"bank-balances.csv: {r['account_id']} statement date {r['statement_date']} isn't the as-of {as_of}")
    for r in tx:
        d = date.fromisoformat(r["date"])
        if d > as_of or (prev_as_of and d <= prev_as_of):
            problems.add("error", "transaction_date", f"bank-transactions.csv: {r['account_id']} {r['date']} {r['reference']} is outside "
                                                      f"{(prev_as_of + timedelta(days=1)) if prev_as_of else '?'} to {as_of}")
    for name, rows in (("ar-open-items.csv", ar), ("ap-open-items.csv", ap)):
        for r in rows:
            if date.fromisoformat(r["invoice_date"]) > as_of:
                problems.add("error", "invoice_after_as_of", f"{name}: {r['invoice']} is dated {r['invoice_date']}, after the as-of")
            if dec(r["amount"]) <= 0:
                problems.add("error", "non_positive", f"{name}: {r['invoice']} has amount {r['amount']}; open items must be positive")
    for r in data.get("check-register.csv", []):
        if (r.get("cleared_date") or "").strip() and date.fromisoformat(r["cleared_date"]) > as_of:
            problems.add("error", "cleared_after_as_of", f"check-register.csv: check {r['check_no']} cleared {r['cleared_date']}, after the as-of")
        if r["status"].strip().lower() not in ("outstanding", "cleared", "void"):
            problems.add("error", "check_status", f"check-register.csv: check {r['check_no']} has status '{r['status']}'")

    # Duplicates ----------------------------------------------------------------
    def dupes(rows, key):
        seen, out = set(), set()
        for r in rows:
            k = key(r)
            (out if k in seen else seen).add(k)
        return out
    for k in dupes(ar, lambda r: r["invoice"].strip()):
        problems.add("error", "duplicate_ar", f"ar-open-items.csv lists invoice {k} more than once")
    for k in dupes(ap, lambda r: (r["vendor"].strip(), r["invoice"].strip())):
        problems.add("error", "duplicate_ap", f"ap-open-items.csv lists {k[0]} {k[1]} more than once")
    for k in dupes(data.get("check-register.csv", []), lambda r: r["check_no"].strip()):
        problems.add("error", "duplicate_check", f"check-register.csv lists check {k} more than once")
    for k in dupes(tx, lambda r: (r["account_id"], r["date"], r["reference"].strip(), d2(dec(r["amount"])))):
        problems.add("error", "duplicate_transaction", f"bank-transactions.csv has the same transaction twice: {' '.join(k)}")
    for k in dupes(bb, lambda r: r["account_id"]):
        problems.add("error", "duplicate_account", f"bank-balances.csv lists account {k} more than once")

    # Balances ------------------------------------------------------------------
    accounts = {r["account_id"] for r in bb}
    if prev and bb:
        prev_bal = {a: dec(v) for a, v in prev["closing_balances"].items()}
        if set(prev_bal) != accounts:
            problems.add("error", "accounts_changed", f"bank accounts changed: last accepted {sorted(prev_bal)}, this drop {sorted(accounts)}")
        moves = defaultdict(Decimal)
        for r in tx:
            if r["account_id"] not in accounts:
                problems.add("error", "unknown_account", f"bank-transactions.csv: account {r['account_id']} isn't in bank-balances.csv")
            moves[r["account_id"]] += dec(r["amount"])
        for r in bb:
            a = r["account_id"]
            if a in prev_bal:
                expected = prev_bal[a] + moves[a]
                if expected != dec(r["closing_balance"]):
                    problems.add("error", "balance_does_not_roll",
                                 f"{a}: last accepted closing {d2(prev_bal[a])} + this week's transactions {d2(moves[a])} = {d2(expected)}, "
                                 f"but bank-balances.csv says {d2(dec(r['closing_balance']))} (difference {d2(dec(r['closing_balance']) - expected)})")
    xfer = sum((dec(r["amount"]) for r in tx if (r.get("type") or "").strip().upper() == "XFER"), Decimal(0))
    if xfer != 0:
        problems.add("warning", "transfers_do_not_net", f"transfers between our own accounts (type XFER) net to {d2(xfer)}, not zero")
    for r in gl:
        if r["bank_account_id"] not in accounts:
            problems.add("error", "gl_unknown_account", f"gl-cash-balances.csv: {r['gl_account']} points at unknown account {r['bank_account_id']}")
    return {"as_of": as_of, **data}


# ----------------------------------------------------------------------------- staging the dataset
def stage(company: Path, team: Path, state: dict, parsed: dict, drop: Path, out: Path, problems: Problems) -> dict:
    """Builds the company folder forecast.py reads for this as-of: the company's standing files, the
    previous dataset's carried-forward registers, and this drop's files under the engine's names."""
    as_of: date = parsed["as_of"]
    tag = as_of.isoformat()
    prev = state["last_accepted"]
    prev_ds = team / "forecast" / "datasets" / prev["as_of"]
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(company, out, ignore=shutil.ignore_patterns("*-open-items-*.csv", "bank-balances-*.csv", "gl-cash-balances-*.csv",
                                                                 "check-register-*.csv", "statements"))
    notes = {"carried_forward": [], "removed_commitments": [], "past_commitments_kept": []}
    # Engine-named copies of the drop's files
    src = f"inbox/{drop.parent.name}/{drop.name}"
    write_csv(out / "bank" / f"bank-balances-{tag}.csv",
              ["account_id", "account_name", "bank", "account_last4", "statement_date", "closing_balance", "source"],
              [{**r, "source": f"{src}/bank-balances.csv"} for r in parsed["bank-balances.csv"]])
    write_csv(out / "bank" / "statements" / f"transactions-{tag}.csv",
              ["account_id", "date", "description", "type", "reference", "amount"], parsed["bank-transactions.csv"])
    write_csv(out / "ledger" / f"gl-cash-balances-{tag}.csv", ["gl_account", "account_name", "bank_account_id", "balance"],
              parsed["gl-cash-balances.csv"])
    write_csv(out / "ar" / f"ar-open-items-{tag}.csv", DROP_FILES["ar-open-items.csv"], parsed["ar-open-items.csv"])
    write_csv(out / "ap" / f"ap-open-items-{tag}.csv", DROP_FILES["ap-open-items.csv"] + ["note"], parsed["ap-open-items.csv"])

    # Check register: this drop's, else the previous dataset's (stale)
    if "check-register.csv" in parsed:
        checks = parsed["check-register.csv"]
    else:
        checks = []
        for p in sorted((prev_ds / "ledger").glob("check-register-*.csv")):
            checks += read_csv(p)
        notes["carried_forward"].append({"file": "check-register.csv", "from_as_of": prev["as_of"]})
        problems.add("warning", "stale_check_register", f"no check-register.csv in this drop; the one as of {prev['as_of']} is reused")
    write_csv(out / "ledger" / f"check-register-{tag}.csv", OPTIONAL_FILES["check-register.csv"], checks)

    # Commitments: this drop's, else the previous dataset's. Past items seen in the bank are removed.
    if "commitments-register.csv" in parsed:
        commits = parsed["commitments-register.csv"]
    else:
        commits = read_csv(prev_ds / "commitments" / "commitments-register.csv")
        notes["carried_forward"].append({"file": "commitments-register.csv", "from_as_of": prev["as_of"]})
    tx = parsed["bank-transactions.csv"]
    prev_as_of = date.fromisoformat(prev["as_of"])
    prev_open = {c["commitment_id"] for c in read_csv(prev_ds / "commitments" / "commitments-register.csv")}
    keep = []
    for c in commits:
        cd = date.fromisoformat(c["cash_date"])
        if cd > as_of:
            keep.append(c)
            continue
        if cd <= prev_as_of and c["commitment_id"] not in prev_open:
            continue  # settled before the last accepted drop (a full register lists past items too)
        hit = [t for t in tx if c["commitment_id"] in (t["reference"].strip(), ) or c["commitment_id"] in t["description"]]
        if hit:
            notes["removed_commitments"].append({"commitment": c["commitment_id"], "paid": [{"date": t["date"], "amount": t["amount"],
                                                                                              "account": t["account_id"]} for t in hit]})
        else:
            keep.append(c)
            notes["past_commitments_kept"].append(c["commitment_id"])
            problems.add("warning", "commitment_not_seen", f"{c['commitment_id']} ({c['description']}) was due {c['cash_date']} but isn't in the "
                                                           f"bank transactions; it stays in the forecast, in week 1")
    write_csv(out / "commitments" / "commitments-register.csv", OPTIONAL_FILES["commitments-register.csv"], keep)

    # Profile: the new as-of
    prof = read_csv(company / "company-profile.csv") if (company / "company-profile.csv").exists() else []
    prof = [r for r in prof if r["setting"] != "as_of"] + [{"setting": "as_of", "value": tag}]
    write_csv(out / "company-profile.csv", ["setting", "value"], prof)
    return notes


# ----------------------------------------------------------------------------- the engine
def run_engine(dataset: Path, approvals: Path, ws: Path, as_of: date, scenario_ids: list[str], findings: Path | None) -> dict:
    cmd = [sys.executable, str(HERE / "forecast.py"), "run", "--company", str(dataset), "--approvals", str(approvals),
           "--workspace", str(ws), "--as-of", as_of.isoformat(), "--findings", str(findings or "/nonexistent/findings.csv")]
    for s in scenario_ids:
        cmd += ["--scenario", s]
    r = subprocess.run(cmd, capture_output=True, text=True)
    try:
        out = json.loads(r.stdout)
    except json.JSONDecodeError:
        out = {"run_id": None, "status": "failed", "problems": [{"severity": "error", "message": (r.stderr or r.stdout)[-800:]}]}
    out["exit_code"] = r.returncode
    return out


def prepare_workspace(ws: Path, scenarios: Path | None, proposals: Path | None) -> list[str]:
    """Snapshot the analyst's what-if scenarios and proposals into the forecast workspace."""
    (ws / "proposals").mkdir(parents=True, exist_ok=True)
    ids = []
    if scenarios and scenarios.exists():
        shutil.copyfile(scenarios, ws / "scenarios.csv")
        ids = sorted({r["scenario_id"] for r in read_csv(scenarios) if r.get("scenario_id")})
    elif (ws / "scenarios.csv").exists():
        (ws / "scenarios.csv").unlink()
    if proposals and proposals.exists():
        shutil.copyfile(proposals, ws / "proposals" / "assumption-proposals.csv")
    elif (ws / "proposals" / "assumption-proposals.csv").exists():
        (ws / "proposals" / "assumption-proposals.csv").unlink()
    return ids


# ----------------------------------------------------------------------------- comparison with the previous forecast
def weekly_rows(run: Path, scenario="base") -> list[dict]:
    return [r for r in read_csv(run / "weekly-values.csv") if r["scenario"] == scenario]


def lines_of(run: Path, scenario="base") -> list[dict]:
    return [r for r in read_csv(run / "forecast-lines.csv") if r["scenario"] == scenario]


def variance(prev_run: Path, new_run: Path, prev_as_of: date, as_of: date, parsed: dict, notes: dict,
             material_abs: Decimal, material_pct: Decimal) -> dict:
    prev_weeks = weekly_rows(prev_run)
    prev_lines = lines_of(prev_run)
    new_weeks = weekly_rows(new_run)
    new_lines = lines_of(new_run)
    elapsed = [w for w in prev_weeks if date.fromisoformat(w["week_ending"]) <= as_of]
    elapsed_nums = {w["week"] for w in elapsed}
    aligned = bool(elapsed) and date.fromisoformat(elapsed[-1]["week_ending"]) == as_of
    tx = [t for t in parsed["bank-transactions.csv"] if (t.get("type") or "").strip().upper() != "XFER"]
    open_ar = {r["invoice"].strip() for r in parsed["ar-open-items.csv"]}
    open_ap = {r["invoice"].strip() for r in parsed["ap-open-items.csv"]}
    cleared = {r["check_no"].strip() for r in parsed.get("check-register.csv", []) if r["status"].strip().lower() == "cleared"}
    used_tx: set[int] = set()

    def material(diff: Decimal, expected: Decimal) -> bool:
        return abs(diff) >= max(material_abs, material_pct * abs(expected))

    def find_tx(ref: str, sign: int) -> list[int]:
        return [i for i, t in enumerate(tx) if i not in used_tx and (t["reference"].strip() == ref or ref in t["description"])
                and (dec(t["amount"]) > 0) == (sign > 0)]

    items = []
    for ln in prev_lines:
        kind = ln["line_id"].split("-", 1)[0]
        ref = ln["line_id"].split("-", 1)[1] if "-" in ln["line_id"] else ln["line_id"]
        in_elapsed = ln["week"] in {str(n) for n in elapsed_nums}
        amt = dec(ln["amount"])
        sign = 1 if ln["direction"] == "Receipt" else -1
        entry = {"line_id": ln["line_id"], "description": ln["description"], "counterparty": ln["counterparty"],
                 "direction": ln["direction"], "forecast_amount": d2(amt), "forecast_date": ln["cash_date"],
                 "basis": ln["date_basis"]}
        if kind in ("NS", "RR"):
            continue  # assumption-based run-rate lines are compared in total below
        if kind == "AR":
            still_open = ref in open_ar
        elif kind == "AP":
            still_open = ref in open_ap
        elif kind == "OS":
            still_open = ref not in cleared
        else:
            still_open = ln["line_id"] in notes["past_commitments_kept"] or date.fromisoformat(ln["cash_date"]) > as_of
        hits = find_tx(ln["line_id"] if kind not in ("AR", "AP", "OS") else ref, sign)
        actual = sum((dec(tx[i]["amount"]) for i in hits), Decimal(0)) * sign
        if in_elapsed:
            if still_open and not hits:
                entry.update(outcome="slipped", actual_amount="0.00", effect=d2(-amt * sign),
                             explanation=f"expected by {ln['cash_date']}, still open at {as_of}")
            elif hits:
                used_tx.update(hits)
                diff = actual - amt
                entry.update(outcome="as expected" if diff == 0 else "different amount", actual_amount=d2(actual),
                             actual_dates=[tx[i]["date"] for i in hits], effect=d2(diff * sign))
            else:
                entry.update(outcome="cleared, not matched to the bank", actual_amount="", effect="0.00",
                             explanation="no longer open, but no bank transaction carries its reference")
        else:
            if hits and not still_open:
                used_tx.update(hits)
                entry.update(outcome="early", actual_amount=d2(actual), actual_dates=[tx[i]["date"] for i in hits],
                             effect=d2(actual * sign), explanation=f"forecast for {ln['cash_date']}, settled early")
            else:
                continue
        entry["material"] = material(dec(entry["effect"]) if entry.get("effect") else Decimal(0), amt)
        items.append(entry)

    # Run-rate lines (assumption-based) against whatever the bank shows that nothing above explains
    unexplained = [dict(tx[i], index=i) for i in range(len(tx)) if i not in used_tx]
    rr = {"forecast_receipts": d2(sum((dec(l["amount"]) for l in prev_lines if l["line_id"].startswith("NS-") and l["week"] in {str(n) for n in elapsed_nums}), Decimal(0))),
          "forecast_payments": d2(sum((dec(l["amount"]) for l in prev_lines if l["line_id"].startswith("RR-") and l["week"] in {str(n) for n in elapsed_nums}), Decimal(0))),
          "unexplained_receipts": d2(sum((dec(t["amount"]) for t in unexplained if dec(t["amount"]) > 0), Decimal(0))),
          "unexplained_payments": d2(-sum((dec(t["amount"]) for t in unexplained if dec(t["amount"]) < 0), Decimal(0))),
          "unexplained_transactions": [{k: t[k] for k in ("account_id", "date", "description", "reference", "amount")} for t in unexplained]}

    f_rec = sum((dec(w["receipts"]) for w in elapsed), Decimal(0))
    f_pay = sum((dec(w["payments"]) for w in elapsed), Decimal(0))
    a_rec = sum((dec(t["amount"]) for t in tx if dec(t["amount"]) > 0), Decimal(0))
    a_pay = -sum((dec(t["amount"]) for t in tx if dec(t["amount"]) < 0), Decimal(0))
    f_close = dec(elapsed[-1]["closing"]) if elapsed else Decimal(0)
    a_close = sum((dec(r["closing_balance"]) for r in parsed["bank-balances.csv"]), Decimal(0))
    totals = {"forecast": {"receipts": d2(f_rec), "payments": d2(f_pay), "closing_cash": d2(f_close)},
              "actual": {"receipts": d2(a_rec), "payments": d2(a_pay), "closing_cash": d2(a_close)},
              "difference": {"receipts": d2(a_rec - f_rec), "payments": d2(a_pay - f_pay), "closing_cash": d2(a_close - f_close)},
              "closing_material": material(a_close - f_close, f_close)}

    cmp = compare_runs(prev_run, new_run, as_of, material_abs)

    return {"period": {"from": (prev_as_of + timedelta(days=1)).isoformat(), "to": as_of.isoformat(),
                       "matches_previous_forecast_weeks": aligned, "previous_forecast_weeks": sorted(int(n) for n in elapsed_nums)},
            "materiality": {"absolute": d2(material_abs), "percent": str(material_pct)},
            "totals": totals, "items": items, "run_rate": rr, **cmp,
            "commitments_paid": notes["removed_commitments"]}


def compare_runs(prev_run: Path, new_run: Path, as_of: date, material_abs: Decimal) -> dict:
    """How the forecast moved between two runs: the weeks both cover, the low point, and each line
    that's new, moved to another week or re-valued. Used for a weekly drop and for a re-run."""
    prev_weeks, prev_lines = weekly_rows(prev_run), lines_of(prev_run)
    new_weeks, new_lines = weekly_rows(new_run), lines_of(new_run)
    # How the forecast itself moved, for the weeks both forecasts cover
    pw = {w["week_ending"]: w for w in prev_weeks}
    by_week = [{"week_ending": w["week_ending"], "previous_closing": pw[w["week_ending"]]["closing"], "new_closing": w["closing"],
                "change": d2(dec(w["closing"]) - dec(pw[w["week_ending"]]["closing"]))}
               for w in new_weeks if w["week_ending"] in pw]

    def low(weeks):
        lo = min(weeks, key=lambda w: dec(w["closing"]))
        return {"week_ending": lo["week_ending"], "closing": lo["closing"]}
    buffer = dec(new_weeks[0]["buffer"])
    future_prev = [w for w in prev_weeks if date.fromisoformat(w["week_ending"]) > as_of]
    forecast_changes = {
        "previous_low_point": low(prev_weeks), "new_low_point": low(new_weeks),
        "previous_low_point_still_ahead": low(future_prev) if future_prev else None,
        "previous_horizon_end": prev_weeks[-1]["week_ending"], "new_horizon_end": new_weeks[-1]["week_ending"],
        "previous_weeks_below_buffer": [w["week_ending"] for w in prev_weeks if dec(w["closing"]) < buffer],
        "new_weeks_below_buffer": [w["week_ending"] for w in new_weeks if dec(w["closing"]) < buffer],
        "closing_by_week": by_week,
    }

    # What changed in the lines: new items, moved (to a different week), re-valued
    pwe = {w["week"]: w["week_ending"] for w in prev_weeks}
    nwe = {w["week"]: w["week_ending"] for w in new_weeks}
    pl = {l["line_id"]: l for l in prev_lines if not l["line_id"].startswith(("NS-", "RR-"))}
    nl = {l["line_id"]: l for l in new_lines if not l["line_id"].startswith(("NS-", "RR-"))}
    changes = []
    for lid, l in nl.items():
        we = nwe.get(l["week"], "after the horizon")
        if lid not in pl:
            changes.append({"change": "new", "line_id": lid, "description": l["description"], "counterparty": l["counterparty"],
                            "direction": l["direction"], "amount": l["amount"], "cash_date": l["cash_date"], "week_ending": we,
                            "basis": l["date_basis"]})
            continue
        pwk = pwe.get(pl[lid]["week"], "after the horizon")
        if pwk != we or pl[lid]["amount"] != l["amount"]:
            changes.append({"change": "moved" if pl[lid]["amount"] == l["amount"] else "amount changed", "line_id": lid,
                            "description": l["description"], "counterparty": l["counterparty"], "direction": l["direction"],
                            "amount": l["amount"], "previous_amount": pl[lid]["amount"], "previous_week_ending": pwk,
                            "week_ending": we, "cash_date": l["cash_date"], "basis": l["date_basis"]})
    # Open items whose expected date has already passed: the engine puts them in week 1, which is a judgement call
    past_due = [{"line_id": l["line_id"], "counterparty": l["counterparty"], "direction": l["direction"], "amount": l["amount"],
                 "expected_date": l["cash_date"], "now_assumed_week_ending": nwe.get(l["week"])}
                for l in new_lines if l["line_id"].startswith(("AR-", "AP-")) and date.fromisoformat(l["cash_date"]) <= as_of]
    changes.sort(key=lambda c: -abs(dec(c["amount"])))
    for c in changes:
        c["material"] = abs(dec(c["amount"])) >= material_abs

    # A new invoice landing in a week that the new-sales assumption already covers may be counted twice
    overlap = []
    ns_weeks = {l["week"] for l in new_lines if l["line_id"].startswith("NS-")}
    for c in changes:
        if c["change"] == "new" and c["line_id"].startswith("AR-"):
            wk = next((l["week"] for l in new_lines if l["line_id"] == c["line_id"]), None)
            if wk in ns_weeks:
                overlap.append({"line_id": c["line_id"], "customer": c["counterparty"], "amount": c["amount"], "cash_date": c["cash_date"]})
    overlap_note = None
    if overlap:
        total = sum((dec(o["amount"]) for o in overlap), Decimal(0))
        overlap_note = {"items": overlap, "total": d2(total),
                        "note": "These invoices were raised after the previous as-of and collect in weeks where the approved new-sales "
                                "assumption (sales not yet invoiced) also has collections. Both are in the forecast as approved; reducing "
                                "the assumption for those weeks would need the Controller's approval."}

    return {"forecast_changes": forecast_changes, "line_changes": changes, "past_due_assumed_next_week": past_due,
            "possible_double_count": overlap_note}


# ----------------------------------------------------------------------------- staleness
def staleness(dataset: Path, as_of: date, run: Path, notes: dict) -> list[dict]:
    out = [{"item": n["file"], "detail": f"not in this drop; the copy as of {n['from_as_of']} was reused"} for n in notes["carried_forward"]]
    weeks = weekly_rows(run)
    end = date.fromisoformat(weeks[-1]["week_ending"]) if weeks else as_of
    commits = read_csv(dataset / "commitments" / "commitments-register.csv")
    last = max((date.fromisoformat(c["cash_date"]) for c in commits), default=None)
    if last and last < end - timedelta(days=6):
        out.append({"item": "commitments-register.csv", "detail": f"its last commitment is {last}, but the forecast runs to {end}: "
                                                                  "rent, payroll, loan and other scheduled payments after that are missing"})
    status = json.loads((run / "run-status.json").read_text(encoding="utf-8"))
    seen = set()
    for p in status.get("problems", []):  # the engine repeats a warning for each scenario; list it once
        if p["severity"] == "warning" and "covers week endings only up to" in p["message"] and p["message"] not in seen:
            seen.add(p["message"])
            out.append({"item": "assumption register", "detail": p["message"]})
    return out


# ----------------------------------------------------------------------------- commands
def log_attempt(team: Path, row: dict) -> None:
    p = team / "forecast" / "refresh-log.csv"
    rows = read_csv(p) if p.exists() else []
    rows.append(row)
    write_csv(p, LOG_FIELDS, rows)


def cmd_init(a) -> int:
    team, company, approvals = Path(a.team), Path(a.company), Path(a.approvals)
    fdir = team / "forecast"
    if load_state(team).get("last_good"):
        print(json.dumps({"outcome": "already initialised", "state": load_state(team)}, indent=2))
        return 0
    prof = {r["setting"]: r["value"] for r in read_csv(company / "company-profile.csv")}
    as_of = date.fromisoformat(prof["as_of"])
    ds = fdir / "datasets" / as_of.isoformat()
    if ds.exists():
        shutil.rmtree(ds)
    shutil.copytree(company, ds)
    ids = prepare_workspace(fdir, Path(a.scenarios) if a.scenarios else None, Path(a.proposals) if a.proposals else None)
    res = run_engine(ds, approvals, fdir, as_of, ids, Path(a.findings) if a.findings else None)
    if res.get("status") not in ("complete", "complete_with_warnings"):
        print(json.dumps({"outcome": "failed", "engine": res}, indent=2))
        return 1
    bal = {r["account_id"]: r["closing_balance"] for r in read_csv(ds / "bank" / f"bank-balances-{as_of.isoformat()}.csv")}
    run = fdir / "runs" / res["run_id"]
    write_json(run / "validation.json", {"as_of": as_of.isoformat(), "source": "company folder (initial forecast)", "problems": []})
    write_json(run / "refresh.json", {"run_id": res["run_id"], "as_of": as_of.isoformat(), "trigger": "init", "script": VERSION,
                                      "engine": res, "stale": staleness(ds, as_of, run, {"carried_forward": []}),
                                      "finished_utc": now_utc().isoformat()})
    state = {"company": company.name, "last_accepted": {"as_of": as_of.isoformat(), "closing_balances": bal, "drop": "company folder"},
             "last_good": {"run_id": res["run_id"], "as_of": as_of.isoformat(), "finished_utc": now_utc().isoformat(),
                           "inputs_fingerprint": inputs_fingerprint(a)},
             "last_attempt": {"outcome": "succeeded", "run_id": res["run_id"], "as_of": as_of.isoformat(), "at": now_utc().isoformat(),
                              "trigger": "initial forecast"},
             "failed_drops": {}}
    write_json(fdir / "state.json", state)
    log_attempt(team, {"attempt_at": now_utc().isoformat(), "trigger": "init", "as_of": as_of.isoformat(), "drop": "company folder",
                       "outcome": "succeeded", "run_id": res["run_id"], "errors": 0, "warnings": len(res.get("problems", [])),
                       "summary": "initial forecast from the company folder"})
    print(json.dumps({"outcome": "succeeded", "run_id": res["run_id"], "as_of": as_of.isoformat()}, indent=2))
    return 0


def cmd_check(a) -> int:
    problems = Problems()
    parsed = validate(Path(a.drop), load_state(Path(a.team)), date.fromisoformat(a.today) if a.today else date.today(), problems, Path(a.company) if a.company else None)
    print(json.dumps({"drop": a.drop, "as_of": str(parsed.get("as_of", "")), "ok": not problems.errors(), "problems": problems}, indent=2))
    return 0 if not problems.errors() else 1


def inputs_fingerprint(a) -> str:
    """Everything besides the data that shapes a run: approvals, the analyst's scenarios and proposals,
    the auditor's findings and the Controller's decisions on them. A change here means a re-run."""
    h = hashlib.sha256()
    approvals = Path(a.approvals)
    for p in [approvals / "assumption-register.csv", approvals / "finding-decisions.csv",
              Path(a.scenarios) if a.scenarios else None, Path(a.proposals) if a.proposals else None,
              Path(a.findings) if a.findings else None]:
        if p and p.exists():
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def rerun_last(a, team: Path, state: dict, reason: str) -> dict:
    """Run the forecast again on the last accepted data, after approvals, scenarios, proposals or
    findings changed. Same data and as-of; a new run ID; the comparison is with the run it replaces."""
    fdir = team / "forecast"
    started = now_utc()
    as_of = date.fromisoformat(state["last_accepted"]["as_of"])
    ds = fdir / "datasets" / as_of.isoformat()
    prev_id = state["last_good"]["run_id"]
    prev_run = fdir / "runs" / prev_id
    ids = prepare_workspace(fdir, Path(a.scenarios) if a.scenarios else None, Path(a.proposals) if a.proposals else None)
    res = run_engine(ds, Path(a.approvals), fdir, as_of, ids, Path(a.findings) if a.findings else None)
    if res.get("status") not in ("complete", "complete_with_warnings") or not res.get("run_id"):
        attempt = f"rerun-{as_of.isoformat()}_{started:%Y%m%dT%H%M%SZ}"
        if res.get("run_id") and (fdir / "runs" / res["run_id"]).exists():
            shutil.move(str(fdir / "runs" / res["run_id"]), str(fdir / "failed" / attempt / "engine-run"))
        write_json(fdir / "failed" / attempt / "validation.json", {"stage": "rerun", "reason": reason, "engine": res})
        state["last_attempt"] = {"outcome": "failed", "attempt": attempt, "as_of": as_of.isoformat(), "stage": "rerun",
                                 "at": started.isoformat(), "trigger": "rerun",
                                 "errors": [p["message"] for p in res.get("problems", []) if p["severity"] == "error"][:8]}
        write_json(fdir / "state.json", state)
        (fdir / "runs" / "latest.txt").write_text(prev_id + "\n", encoding="utf-8")
        log_attempt(team, {"attempt_at": started.isoformat(), "trigger": "rerun", "as_of": as_of.isoformat(), "drop": "(same data)",
                           "outcome": "failed", "run_id": res.get("run_id", ""), "errors": len(state["last_attempt"]["errors"]),
                           "warnings": 0, "summary": "; ".join(state["last_attempt"]["errors"][:3])})
        return {"outcome": "failed", "stage": "rerun", "errors": [{"message": m} for m in state["last_attempt"]["errors"]],
                "last_good_run": prev_id}
    run = fdir / "runs" / res["run_id"]
    prev_var = json.loads((prev_run / "variance.json").read_text(encoding="utf-8")) if (prev_run / "variance.json").exists() else {}
    cmp = compare_runs(prev_run, run, as_of, Decimal(str(a.material_abs)))
    # The drop's possible double count, re-checked against this run: an approved change may have moved
    # an invoice out of (or into) a week the new-sales assumption covers.
    dc = prev_var.get("possible_double_count")
    if dc:
        new_lines = {l["line_id"]: l for l in lines_of(run)}
        ns_weeks = {l["week"] for l in new_lines.values() if l["line_id"].startswith("NS-")}
        items = []
        for it in dc["items"]:
            l = new_lines.get(it["line_id"])
            if l and l["week"] in ns_weeks:
                items.append({**it, "cash_date": l["cash_date"]})
        dc = {**dc, "items": items, "total": d2(sum((dec(i["amount"]) for i in items), Decimal(0)))} if items else None
    var = {**prev_var, "forecast_changes": cmp["forecast_changes"], "line_changes": cmp["line_changes"],
           "past_due_assumed_next_week": cmp["past_due_assumed_next_week"], "possible_double_count": dc,
           "rerun": {"replaces_run": prev_id, "reason": reason, "same_data_as_of": as_of.isoformat()}}
    write_json(run / "variance.json", var)
    prev_ref = json.loads((prev_run / "refresh.json").read_text(encoding="utf-8")) if (prev_run / "refresh.json").exists() else {}
    notes = prev_ref.get("dataset_notes", {"carried_forward": []})
    write_json(run / "validation.json", {"rerun_of": prev_id, "problems": res.get("problems", [])})
    write_json(run / "refresh.json", {"run_id": res["run_id"], "as_of": as_of.isoformat(), "trigger": "rerun", "script": VERSION,
                                      "previous_run": prev_id, "drop": prev_ref.get("drop", "company folder"), "reason": reason,
                                      "engine": res, "stale": staleness(ds, as_of, run, notes), "dataset_notes": notes,
                                      "inputs_fingerprint": inputs_fingerprint(a), "finished_utc": now_utc().isoformat()})
    state["last_good"] = {"run_id": res["run_id"], "as_of": as_of.isoformat(), "finished_utc": now_utc().isoformat(),
                          "inputs_fingerprint": inputs_fingerprint(a)}
    state["last_attempt"] = {"outcome": "succeeded", "run_id": res["run_id"], "as_of": as_of.isoformat(), "at": started.isoformat(),
                             "trigger": "rerun"}
    write_json(fdir / "state.json", state)
    log_attempt(team, {"attempt_at": started.isoformat(), "trigger": "rerun", "as_of": as_of.isoformat(), "drop": "(same data)",
                       "outcome": "succeeded", "run_id": res["run_id"], "errors": 0, "warnings": len(res.get("problems", [])),
                       "summary": reason})
    return {"outcome": "succeeded", "rerun": True, "run_id": res["run_id"], "replaces_run": prev_id, "reason": reason}


def pending_drops(inbox: Path, state: dict) -> list[Path]:
    last = state["last_accepted"]["as_of"]
    out = []
    for p in sorted(inbox.iterdir()) if inbox.is_dir() else []:
        if p.is_dir() and len(p.name) == 10 and p.name > last:
            out.append(p)
    return out


def cmd_run(a) -> int:
    team, company, approvals, inbox = Path(a.team), Path(a.company), Path(a.approvals), Path(a.inbox)
    fdir = team / "forecast"
    state = load_state(team)
    if not state.get("last_good"):
        print(json.dumps({"outcome": "failed", "reason": "not initialised: run refresh.py init first"}))
        return 2
    today = date.fromisoformat(a.today) if a.today else date.today()
    results = []
    for drop in pending_drops(inbox, state):
        ready, why = drop_ready(drop, a.settle_seconds)
        if not ready:
            results.append({"drop": drop.name, "outcome": "waiting", "reason": why})
            break
        digest = drop_digest(drop)
        if state.get("failed_drops", {}).get(drop.name) == digest and not a.retry:
            results.append({"drop": drop.name, "outcome": "unchanged since it failed", "reason": "fix the drop (or pass --retry)"})
            break
        res = refresh_one(a, team, company, approvals, drop, state, today, digest)
        results.append(res)
        state = load_state(team)
        if res["outcome"] != "succeeded":
            break  # later drops depend on this one's balances
    if not results and a.rerun_if_changed:
        if inputs_fingerprint(a) != state["last_good"].get("inputs_fingerprint"):
            results.append(rerun_last(a, team, state, "approvals, scenarios, proposals or findings changed since the last run; same data"))
    if not results:
        results.append({"outcome": "nothing new", "last_accepted": state["last_accepted"]["as_of"], "last_good_run": state["last_good"]["run_id"]})
    print(json.dumps({"results": results, "last_good_run": load_state(team)["last_good"]["run_id"]}, indent=2))
    return 0 if all(r["outcome"] in ("succeeded", "nothing new", "waiting") for r in results) else 1


def refresh_one(a, team: Path, company: Path, approvals: Path, drop: Path, state: dict, today: date, digest: str) -> dict:
    fdir = team / "forecast"
    started = now_utc()
    attempt = f"{drop.name}_{started:%Y%m%dT%H%M%SZ}"
    problems = Problems()
    parsed = validate(drop, state, today, problems, company)

    def fail(stage: str, extra: dict | None = None) -> dict:
        fd = fdir / "failed" / attempt
        write_json(fd / "validation.json", {"drop": drop.name, "stage": stage, "problems": problems, **(extra or {})})
        state.setdefault("failed_drops", {})[drop.name] = digest
        state["last_attempt"] = {"outcome": "failed", "attempt": attempt, "as_of": drop.name, "stage": stage, "at": started.isoformat(),
                                 "trigger": a.trigger, "errors": [p["message"] for p in problems.errors()][:8]}
        write_json(fdir / "state.json", state)
        (fdir / "runs" / "latest.txt").write_text(state["last_good"]["run_id"] + "\n", encoding="utf-8")
        log_attempt(team, {"attempt_at": started.isoformat(), "trigger": a.trigger, "as_of": drop.name, "drop": str(drop), "outcome": "failed",
                           "run_id": (extra or {}).get("run_id", ""), "errors": len(problems.errors()), "warnings": len(problems.warnings()),
                           "summary": "; ".join(p["message"] for p in problems.errors()[:3])})
        return {"drop": drop.name, "outcome": "failed", "stage": stage, "attempt": attempt, "errors": problems.errors(),
                "last_good_run": state["last_good"]["run_id"]}

    if problems.errors():
        return fail("validation")
    as_of = parsed["as_of"]
    ds = fdir / "datasets" / as_of.isoformat()
    notes = stage(company, team, state, parsed, drop, ds, problems)
    ids = prepare_workspace(fdir, Path(a.scenarios) if a.scenarios else None, Path(a.proposals) if a.proposals else None)
    res = run_engine(ds, approvals, fdir, as_of, ids, Path(a.findings) if a.findings else None)
    for p in res.get("problems", []):
        problems.add(p["severity"], "engine", p["message"])
    if res.get("status") not in ("complete", "complete_with_warnings") or not res.get("run_id"):
        if res.get("run_id") and (fdir / "runs" / res["run_id"]).exists():
            shutil.move(str(fdir / "runs" / res["run_id"]), str(fdir / "failed" / attempt / "engine-run"))
        shutil.rmtree(ds, ignore_errors=True)
        return fail("forecast", {"run_id": res.get("run_id", ""), "engine": res})

    run = fdir / "runs" / res["run_id"]
    prev_run = fdir / "runs" / state["last_good"]["run_id"]
    var = variance(prev_run, run, date.fromisoformat(state["last_accepted"]["as_of"]), as_of, parsed, notes,
                   Decimal(str(a.material_abs)), Decimal(str(a.material_pct)))
    write_json(run / "variance.json", var)
    write_json(run / "validation.json", {"drop": drop.name, "drop_sha256": digest, "problems": problems})
    write_json(run / "refresh.json", {"run_id": res["run_id"], "as_of": as_of.isoformat(), "trigger": a.trigger, "script": VERSION,
                                      "previous_run": state["last_good"]["run_id"], "drop": f"inbox/{drop.parent.name}/{drop.name}",
                                      "drop_sha256": digest, "engine": res, "stale": staleness(ds, as_of, run, notes),
                                      "dataset_notes": notes, "finished_utc": now_utc().isoformat()})
    state["last_accepted"] = {"as_of": as_of.isoformat(), "drop": drop.name, "drop_sha256": digest,
                              "closing_balances": {r["account_id"]: r["closing_balance"] for r in parsed["bank-balances.csv"]}}
    state["last_good"] = {"run_id": res["run_id"], "as_of": as_of.isoformat(), "finished_utc": now_utc().isoformat(),
                          "inputs_fingerprint": inputs_fingerprint(a)}
    state["last_attempt"] = {"outcome": "succeeded", "run_id": res["run_id"], "as_of": as_of.isoformat(), "at": started.isoformat(),
                             "trigger": a.trigger}
    state.get("failed_drops", {}).pop(drop.name, None)
    write_json(fdir / "state.json", state)
    log_attempt(team, {"attempt_at": started.isoformat(), "trigger": a.trigger, "as_of": as_of.isoformat(), "drop": str(drop),
                       "outcome": "succeeded", "run_id": res["run_id"], "errors": 0, "warnings": len(problems.warnings()),
                       "summary": f"closing cash {var['totals']['actual']['closing_cash']} vs forecast {var['totals']['forecast']['closing_cash']}"})
    return {"drop": drop.name, "outcome": "succeeded", "run_id": res["run_id"], "warnings": problems.warnings()}


def cmd_status(a) -> int:
    print(json.dumps(load_state(Path(a.team)), indent=2))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("init", "check", "run", "status"):
        p = sub.add_parser(name)
        p.add_argument("--team", required=True)
        if name in ("init", "check", "run"):
            p.add_argument("--company", required=name != "check")
        if name in ("init", "run"):
            p.add_argument("--approvals", required=True)
            p.add_argument("--scenarios")
            p.add_argument("--proposals")
            p.add_argument("--findings")
        if name == "check":
            p.add_argument("--drop", required=True)
        if name in ("check", "run"):
            p.add_argument("--today", help="YYYY-MM-DD (tests only)")
        if name == "run":
            p.add_argument("--inbox", required=True)
            p.add_argument("--trigger", default="request", choices=["request", "schedule", "catch-up", "test"])
            p.add_argument("--settle-seconds", type=int, default=120)
            p.add_argument("--retry", action="store_true")
            p.add_argument("--rerun-if-changed", action="store_true",
                           help="with no new drop, re-run on the last data if approvals, scenarios, proposals or findings changed")
            p.add_argument("--material-abs", default="10000")
            p.add_argument("--material-pct", default="0.10")
    a = ap.parse_args(argv)
    return {"init": cmd_init, "check": cmd_check, "run": cmd_run, "status": cmd_status}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
