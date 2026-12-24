#!/usr/bin/env python3
"""The Cash-Flow Analyst's dashboard: one Google Sheet, updated in place, never a new link.

Only the keeper runs this, and only it holds the Google credential. Every figure comes from a
forecast run's own files (weekly-values.csv, briefing-facts.json, variance.json, refresh.json);
the briefing text is published only next to the run it was written for.

How a publish works:
  1. Lay out the tabs, protections and chart if they're missing (idempotent).
  2. Read the system tabs back and compare them with what was last written: edits people made there
     are logged and reported, then replaced (those cells are outputs).
  3. Read "Your inputs": new rows become proposals; the approved register is never changed from the sheet.
  4. Set the banner to UPDATING.
  5. Write every tab, the run ID and the CURRENT banner in ONE batchUpdate (Google applies a batch all
     or nothing when a request is invalid).
  6. Read everything back and compare with the run's files; check the chart still points at the
     projection. Any difference sets the banner to PUBLISH CHECK FAILED.
A refresh that fails never touches the figures: only the banner and the Sources tab say so.

Backends: GoogleSheets (the Sheets API, service account) and LocalSheets (a JSON stand-in with the
same request format and all-or-nothing behaviour, for tests and for trying the kit without Google).
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

SYSTEM_TABS = ["Dashboard", "Projection", "Variance", "Assumptions", "Sources", "History"]
INPUT_TAB = "Your inputs"
INPUT_HEADER = ["Date", "Your name", "What to change (assumption ID or topic)", "Proposed value", "Why", "Status (filled in by the keeper)"]
ROWS, COLS = 120, 14          # every system tab is written over this whole block, so old content can't linger
CHART_TITLE = "Closing cash by week against the minimum buffer"
MAX_SCENARIOS = 3
LAYOUT_VERSION = 4
WIDE = 8                      # the Dashboard's text spans columns A-H
NAVY, INK, MUTED, RULE = (0.12, 0.23, 0.37), (0.13, 0.13, 0.13), (0.42, 0.45, 0.50), (0.85, 0.87, 0.90)
GOOD_BG, GOOD_FG = (0.89, 0.96, 0.91), (0.09, 0.40, 0.20)
WARN_BG, WARN_FG = (1.00, 0.95, 0.82), (0.55, 0.36, 0.00)
BAD_BG, BAD_FG = (0.99, 0.91, 0.90), (0.66, 0.13, 0.11)
SERIES = {"base": (0.12, 0.23, 0.37), "buffer": (0.75, 0.22, 0.17),
          "scen": [(0.90, 0.49, 0.13), (0.09, 0.63, 0.52), (0.56, 0.27, 0.68)]}


def rgb(c):
    return {"red": c[0], "green": c[1], "blue": c[2]}


def money0(x) -> str:
    x = float(x)
    return f"-${abs(x):,.0f}" if x < 0 else f"${x:,.0f}"


def short_date(s: str) -> str:
    d = date.fromisoformat(s[:10])
    return f"{d.day} {d:%b}"


def pretty_value(parameter: str, value: str) -> str:
    """An approved assumption's value in plain words: '2027-01-10..2027-02-28:125000' becomes
    'weeks ending 10 Jan-28 Feb: $125,000 a week'."""
    import re as _re
    v = (value or "").strip()
    if parameter.startswith("customer_lag_days"):
        return "their payment history" if v == "history" else (f"{v} days after the due date" if v != "0" else "on the due date")
    if parameter.startswith("weekly_") and ":" in v:
        out = []
        for part in [x.strip() for x in v.split(";") if x.strip()]:
            when, amt = part.rsplit(":", 1)
            m = _re.fullmatch(r"(\d{4}-\d{2}-\d{2})(\.\.(\d{4}-\d{2}-\d{2})?)?", when)
            if m and m.group(2):
                span = f"{short_date(m.group(1))}-{short_date(m.group(3))}" if m.group(3) else f"{short_date(m.group(1))} onwards"
                out.append(f"weeks ending {span}: {money0(amt)} a week")
            elif m:
                out.append(f"week ending {short_date(m.group(1))}: {money0(amt)}")
            else:
                out.append(f"weeks {when}: {money0(amt)} a week")
        return "; ".join(out)
    if parameter == "outstanding_check_clear_week":
        return f"week {v}"
    try:
        return money0(v)
    except ValueError:
        return v


def plain_stale(item: dict) -> str:
    """'assumption A-04 (weekly_new_sales_collections) covers week endings only up to 2027-02-28; nothing is
    assumed for 2027-03-07, 2027-03-14' becomes 'A-04 (new-sales collections) runs only to 28 Feb: nothing
    is assumed for the weeks ending 7 Mar, 14 Mar.' Other items keep their wording, with dates made readable."""
    import re as _re
    names = {"weekly_new_sales_collections": "new-sales collections", "weekly_run_rate_spend": "run-rate spending"}
    d = item.get("detail", "")
    m = _re.match(r"assumption (A-\d+) \((\w+)\) covers week endings only up to (\S+?); nothing is assumed for (.+)$", d)
    if m:
        weeks = ", ".join(short_date(x.strip()) for x in m.group(4).split(","))
        return (f"{m.group(1)} ({names.get(m.group(2), m.group(2).replace('_', ' '))}) runs only to {short_date(m.group(3))}: "
                f"nothing is assumed for the weeks ending {weeks}. Ask the analyst to propose an extension.")
    d = _re.sub(r"\b(\d{4}-\d{2}-\d{2})\b", lambda x: long_date(x.group(1)), d)
    return (item["item"] + ": " if item.get("item") else "") + d


def long_date(s: str) -> str:
    d = date.fromisoformat(s[:10])
    return f"{d.day} {d:%b %Y}"


def col(n: int) -> str:
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def a1(r: int, c: int) -> str:
    return f"{col(c)}{r + 1}"


def read_csv(p: Path) -> list[dict]:
    with p.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def money(x) -> float:
    return round(float(x), 2)


def nice_date(s: str) -> str:
    d = date.fromisoformat(s[:10])
    return f"{d.day} {d:%b %Y}"


def clean_text(s: str) -> str:
    """Sheet text from files the model wrote: plain text, no control characters, bounded."""
    s = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", str(s))
    return s[:1500]


# ----------------------------------------------------------------------------- backends
class SheetsError(Exception):
    pass


class LocalSheets:
    """A stand-in for one spreadsheet, stored as JSON. Same request shapes as the Sheets API for the
    requests used here, validated in full before anything is applied (all or nothing)."""

    def __init__(self, path: Path, fail_after_requests: int | None = None):
        self.path = Path(path)
        self.fail_after = fail_after_requests   # tests: raise mid-publish, as a dropped connection would
        self.target = f"local:{self.path.name}"   # where a publish went, so connecting another sheet publishes to it
        self.calls = 0
        if not self.path.exists():
            self._save({"title": "Untitled spreadsheet", "sheets": {}, "next_id": 1, "charts": [], "protected": []})

    def _load(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self, s):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def _tick(self):
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise SheetsError("connection dropped (injected for a test)")

    def meta(self) -> dict:
        self._tick()
        s = self._load()
        return {"title": s["title"],
                "sheets": [{"title": t, "sheetId": v["id"]} for t, v in s["sheets"].items()],
                "charts": s["charts"], "protected": s["protected"],
                "conditional": {t: len(v) for t, v in s.get("conditional", {}).items()}}

    def batch_update(self, requests: list[dict]) -> None:
        self._tick()
        s = self._load()
        ids = {v["id"]: t for t, v in s["sheets"].items()}
        pending_titles, pending_ids = [], set()
        for rq in requests:  # validate everything first
            (kind, body), = rq.items()
            if kind == "addSheet":
                t = body["properties"]["title"]
                if t in s["sheets"] or t in pending_titles:
                    raise SheetsError(f"Invalid requests: a sheet named '{t}' already exists")
                pending_titles.append(t)
                pending_ids.add(body["properties"].get("sheetId"))
            elif kind in ("updateCells", "addProtectedRange", "addChart", "repeatCell", "updateDimensionProperties",
                          "mergeCells", "unmergeCells", "addConditionalFormatRule", "updateBorders"):
                gr = (body.get("range") or body.get("protectedRange", {}).get("range") or body.get("start")
                      or (body.get("rule", {}).get("ranges") or [None])[0])
                if gr is None and kind == "addChart":
                    gr = body["chart"]["position"]["overlayPosition"]["anchorCell"]
                if gr["sheetId"] not in ids and gr["sheetId"] not in pending_ids:
                    raise SheetsError(f"Invalid requests: no grid with id {gr['sheetId']}")
            elif kind in ("updateSpreadsheetProperties", "updateSheetProperties", "deleteConditionalFormatRule"):
                pass
            elif kind == "deleteEmbeddedObject":
                if not any(c.get("chartId") == body["objectId"] for c in s["charts"]):
                    raise SheetsError(f"Invalid requests: no chart {body['objectId']}")
            elif kind == "deleteSheet":
                if body["sheetId"] not in ids:
                    raise SheetsError(f"Invalid requests: no sheet {body['sheetId']}")
            else:
                raise SheetsError(f"Invalid requests: '{kind}' isn't supported by the local stand-in")
        for rq in requests:  # then apply all of it
            (kind, body), = rq.items()
            if kind == "addSheet":
                s["sheets"][body["properties"]["title"]] = {"id": body["properties"].get("sheetId", s["next_id"]), "cells": {}}
                s["next_id"] = max(s["next_id"], s["sheets"][body["properties"]["title"]]["id"]) + 1
                ids = {v["id"]: t for t, v in s["sheets"].items()}
            elif kind == "updateCells":
                gr = body["range"]
                cells = s["sheets"][ids[gr["sheetId"]]]["cells"]
                for r in range(gr["startRowIndex"], gr["endRowIndex"]):
                    for c in range(gr["startColumnIndex"], gr["endColumnIndex"]):
                        cells.pop(f"{r},{c}", None)
                for i, row in enumerate(body["rows"]):
                    for j, cell in enumerate(row.get("values", [])):
                        v = cell.get("userEnteredValue")
                        if v:
                            cells[f"{gr['startRowIndex'] + i},{gr['startColumnIndex'] + j}"] = v
            elif kind == "addProtectedRange":
                s["protected"].append(body["protectedRange"])
            elif kind == "addChart":
                s["next_chart"] = s.get("next_chart", 1000) + 1
                s["charts"].append({**body["chart"], "chartId": s["next_chart"]})
            elif kind == "deleteEmbeddedObject":
                s["charts"] = [c for c in s["charts"] if c.get("chartId") != body["objectId"]]
            elif kind == "deleteSheet":
                s["sheets"].pop(ids[body["sheetId"]], None)
                ids = {v["id"]: t for t, v in s["sheets"].items()}
            elif kind == "addConditionalFormatRule":
                t = ids[body["rule"]["ranges"][0]["sheetId"]]
                s.setdefault("conditional", {}).setdefault(t, []).append(body["rule"])
            elif kind == "deleteConditionalFormatRule":
                t = ids.get(body["sheetId"])
                if t and s.get("conditional", {}).get(t):
                    s["conditional"][t].pop(body["index"])
            elif kind in ("mergeCells", "unmergeCells", "updateSheetProperties", "updateBorders"):
                s.setdefault("formatting", []).append(rq)
            elif kind == "updateSpreadsheetProperties":
                s["title"] = body["properties"]["title"]
            elif kind in ("repeatCell", "updateDimensionProperties"):
                s.setdefault("formatting", []).append(rq)
        self._save(s)

    def values(self, tab: str, rows: int = ROWS, cols: int = COLS) -> list[list]:
        self._tick()
        s = self._load()
        cells = s["sheets"].get(tab, {}).get("cells", {})
        out = [[""] * cols for _ in range(rows)]
        for k, v in cells.items():
            r, c = (int(x) for x in k.split(","))
            if r < rows and c < cols:
                out[r][c] = v.get("numberValue", v.get("stringValue", v.get("boolValue", "=" + v.get("formulaValue", "")[1:] if "formulaValue" in v else "")))
        return out

    # tests: what a person typing into the sheet would do
    def person_edits(self, tab: str, r: int, c: int, value) -> None:
        s = self._load()
        key = "numberValue" if isinstance(value, (int, float)) else "stringValue"
        s["sheets"][tab]["cells"][f"{r},{c}"] = {key: value}
        self._save(s)


class GoogleSheets:
    """The Sheets API through a service account. The credential file is readable only by the keeper."""
    API = "https://sheets.googleapis.com/v4/spreadsheets/"

    def __init__(self, key_file: Path, spreadsheet_id: str):
        from google.oauth2 import service_account
        from google.auth.transport.requests import AuthorizedSession
        creds = service_account.Credentials.from_service_account_file(
            str(key_file), scopes=["https://www.googleapis.com/auth/spreadsheets"])
        self.http = AuthorizedSession(creds)
        self.id = spreadsheet_id
        self.target = f"google:{spreadsheet_id}"
        self.client_email = creds.service_account_email

    def _check(self, r):
        if r.status_code >= 300:
            try:
                msg = r.json().get("error", {}).get("message", r.text[:300])
            except ValueError:
                msg = r.text[:300]
            raise SheetsError(f"Google Sheets API {r.status_code}: {msg}")
        return r.json() if r.content else {}

    def meta(self) -> dict:
        r = self._check(self.http.get(self.API + self.id, params={
            "fields": "properties.title,sheets(properties(sheetId,title),charts(chartId,spec(title,basicChart(domains,series))),"
                      "protectedRanges,conditionalFormats(ranges))"},
            timeout=30))
        charts, protected, cond = [], [], {}
        for sh in r.get("sheets", []):
            charts += sh.get("charts", [])
            protected += sh.get("protectedRanges", [])
            cond[sh["properties"]["title"]] = len(sh.get("conditionalFormats", []))
        return {"title": r["properties"]["title"], "sheets": [s["properties"] for s in r.get("sheets", [])],
                "charts": charts, "protected": protected, "conditional": cond}

    def export_pdf(self, gid: int, out: Path) -> None:
        """A PDF of one tab, as Google renders it: for checking the look without opening a browser."""
        r = self.http.get(f"https://docs.google.com/spreadsheets/d/{self.id}/export", params={
            "format": "pdf", "gid": gid, "portrait": "false", "fitw": "true", "gridlines": "false", "printtitle": "false",
            "sheetnames": "false", "pagenum": "UNDEFINED", "size": "letter", "top_margin": "0.3", "bottom_margin": "0.3",
            "left_margin": "0.3", "right_margin": "0.3"}, timeout=60)
        if r.status_code >= 300 or not r.content.startswith(b"%PDF"):
            raise SheetsError(f"PDF export {r.status_code}: {r.text[:200]}")
        Path(out).write_bytes(r.content)

    def batch_update(self, requests: list[dict]) -> None:
        self._check(self.http.post(self.API + self.id + ":batchUpdate", json={"requests": requests}, timeout=60))

    def values(self, tab: str, rows: int = ROWS, cols: int = COLS) -> list[list]:
        rng = f"'{tab}'!A1:{col(cols - 1)}{rows}"
        r = self._check(self.http.get(self.API + self.id + "/values/" + rng, params={
            "valueRenderOption": "UNFORMATTED_VALUE", "majorDimension": "ROWS"}, timeout=30))
        out = [[""] * cols for _ in range(rows)]
        for i, row in enumerate(r.get("values", [])):
            for j, v in enumerate(row):
                out[i][j] = v
        return out


# ----------------------------------------------------------------------------- the model: what goes in each tab
def cell(v) -> dict:
    if v is None or v == "":
        return {}
    if isinstance(v, bool):
        return {"userEnteredValue": {"boolValue": v}}
    if isinstance(v, (int, float)):
        return {"userEnteredValue": {"numberValue": v}}
    if isinstance(v, str) and v.startswith("=") and getattr(v, "formula", False):
        return {"userEnteredValue": {"formulaValue": v}}
    return {"userEnteredValue": {"stringValue": clean_text(v)}}   # text is always text: a leading '=' is never a formula


class Formula(str):
    formula = True


def build_model(team: Path, run_id: str, briefing: str | None, company_name: str, approvals: Path | None = None) -> dict:
    """Returns {tab: rows} for every system tab, from the run's files only."""
    fdir = Path(team) / "forecast"
    run = fdir / "runs" / run_id
    facts = json.loads((run / "briefing-facts.json").read_text(encoding="utf-8"))
    refresh = json.loads((run / "refresh.json").read_text(encoding="utf-8"))
    variance = json.loads((run / "variance.json").read_text(encoding="utf-8")) if (run / "variance.json").exists() else None
    weekly = read_csv(run / "weekly-values.csv")
    state = json.loads((fdir / "state.json").read_text(encoding="utf-8"))
    base = [w for w in weekly if w["scenario"] == "base"]
    scen_ids = [s for s in facts["scenarios"] if s != "base"][:MAX_SCENARIOS]
    b = facts["scenarios"]["base"]
    finished = refresh.get("finished_utc", "")[:16].replace("T", " ")

    # Projection --------------------------------------------------------------
    proj = [["Week", "Week ending", "Opening", "Receipts", "Payments", "Closing (base case)", "Minimum buffer", "Status"]
            + [f"What-if: {facts['scenarios'][s]['label']} (not agreed)" for s in scen_ids]]
    for w in base:
        row = [int(w["week"]), short_date(w["week_ending"]), money(w["opening"]), money(w["receipts"]), money(w["payments"]),
               money(w["closing"]), money(w["buffer"]), w["status"]]
        for s in scen_ids:
            sw = next(x for x in weekly if x["scenario"] == s and x["week"] == w["week"])
            row.append(money(sw["closing"]))
        proj.append(row)

    # Dashboard ---------------------------------------------------------------
    lo = b["low_point"]
    buffer = float(facts["minimum_cash_buffer"])
    below = [base[w - 1]["week_ending"] for w in b["weeks_below_buffer"]]
    over = [base[w - 1]["week_ending"] for w in b["weeks_overdrawn"]]
    headroom = money(lo["closing"]) - buffer
    prev_lo = (variance or {}).get("forecast_changes", {}).get("previous_low_point_still_ahead")
    if over:
        warning = (f"\u26a0  Cash is projected to be OVERDRAWN in {len(over)} week{'s' if len(over) != 1 else ''} ({', '.join(long_date(w) for w in over)}) and below "
                   f"the {money0(buffer)} minimum buffer in {len(below)} week{'s' if len(below) != 1 else ''}. Lowest: {money0(lo['closing'])}, week ending {long_date(lo['week_ending'])}.")
    elif below:
        warning = (f"\u26a0  Cash is projected below the {money0(buffer)} minimum buffer in {len(below)} week{'s' if len(below) != 1 else ''}: weeks ending "
                   f"{', '.join(long_date(w) for w in below)}. Lowest: {money0(lo['closing'])}, week ending {long_date(lo['week_ending'])}.")
    else:
        warning = (f"\u2713  Cash stays above the {money0(buffer)} minimum buffer in all 13 weeks. "
                   f"Lowest: {money0(lo['closing'])}, week ending {long_date(lo['week_ending'])}.")
    dash = [[f"{company_name}  \u00b7  13-week cash forecast"],
            [f"CURRENT  \u00b7  run {run_id}  \u00b7  data as of {nice_date(facts['as_of'])}  \u00b7  refreshed {finished} UTC"],
            [Formula('=IF(N2="","",IF(TODAY()-N2>8,"STALE: no successful refresh for "&TEXT(TODAY()-N2,"0")&" days. '
                     'The figures below may be out of date.",""))')],
            [],
            ["CURRENT CASH", "", "LOW POINT", "", "HEADROOM AT LOW POINT", "", "CLOSING CASH, WEEK 13"],
            [money(facts["opening_cash_bank"]), "", money(lo["closing"]), "", round(headroom, 2), "", money(b["closing_week_13"])],
            [f"bank, as of {long_date(facts['as_of'])}", "", f"week ending {long_date(lo['week_ending'])}", "",
             f"against the {money0(buffer)} minimum buffer", "", f"week ending {long_date(base[-1]['week_ending'])}"],
            [],
            [warning],
            []] + [[] for _ in range(18)]          # rows 11-28: the chart
    text_rows = {8}
    heads = []

    def section(title, lines):
        heads.append(len(dash))
        dash.append([title])
        for ln in lines:
            text_rows.add(len(dash))
            dash.append([clean_text(ln)])
        dash.append([])

    brief = [p.strip() for p in (briefing or "").strip().splitlines() if p.strip()]
    section("ANALYST'S BRIEFING" + ("" if briefing else "  (pending: the analyst hasn't written it yet for this run)"),
            brief or ["The figures above are current. The analyst's briefing for this run will appear here."])
    changes = []
    if variance and variance.get("rerun"):
        changes.append(f"Re-run on the same data ({variance['rerun']['reason']}).")
    if variance and "totals" in variance:
        t = variance["totals"]
        changes.append(f"Last week: closing cash {money0(t['actual']['closing_cash'])} against {money0(t['forecast']['closing_cash'])} "
                       f"forecast ({'+' if float(t['difference']['closing_cash']) >= 0 else ''}{money0(t['difference']['closing_cash'])}).")
        for i in [i for i in variance["items"] if i.get("material")][:4]:
            changes.append(f"{i['counterparty']} ({i['line_id'].split('-', 1)[-1]}): {i['outcome']}, effect {money0(i.get('effect') or 0)}.")
        for c in [c for c in variance.get("line_changes", []) if c.get("material") and c["change"] == "new"][:3]:
            changes.append(f"New: {c['counterparty']} {c['line_id'].split('-', 1)[-1]}, {money0(c['amount'])}, week ending "
                           f"{long_date(c['week_ending']) if c.get('week_ending', '').startswith('20') else c.get('week_ending', '')}.")
        if prev_lo:
            changes.append(f"Low point: {money0(lo['closing'])} now, against {money0(prev_lo['closing'])} in the previous forecast.")
        if variance.get("possible_double_count"):
            changes.append(f"Possible double count: {money0(variance['possible_double_count']['total'])} of new invoices fall in weeks the "
                           "new-sales assumption also covers. Needs your decision.")
    section("WHAT CHANGED SINCE THE LAST UPDATE", changes or ["First forecast: nothing to compare with yet."])
    scen_lines = []
    for sid in scen_ids:
        sc = facts["scenarios"][sid]
        line = f"{sc['label']} (not agreed): low point {money0(sc['low_point']['closing'])}, week ending {long_date(sc['low_point']['week_ending'])}."
        for o in sc.get("options", []):
            if o.get("discount"):
                line += f" Saves {money0(o['discount'])} ({o['annualized_rate_percent']}% a year)."
            if o.get("interest"):
                line += f" Interest {money0(o['interest'])}."
        scen_lines.append(line)
    if scen_lines:
        section("WHAT-IF SCENARIOS (NOT AGREED; THE BASE CASE DOESN'T USE THEM)", scen_lines)
    asm_lines = []
    regf = Path(approvals) / "assumption-register.csv" if approvals else None
    reg = {(r["assumption_id"], r["version"]): r for r in read_csv(regf)} if regf and regf.exists() else {}
    for aid, v in facts["assumptions_used"].items():
        r = reg.get((aid, str(v)), {})
        desc, pv = r.get("description", "").rstrip("."), pretty_value(r.get("parameter", ""), r.get("value", ""))
        asm_lines.append(f"{aid}  \u00b7  {desc}." if pv.lower() in desc.lower() else f"{aid}  \u00b7  {desc}: {pv}.")
    section("KEY ASSUMPTIONS (APPROVED BY THE CONTROLLER)", asm_lines)
    section("MISSING OR STALE INFORMATION", [plain_stale(s_) for s_ in refresh.get("stale", [])] or ["Nothing missing or stale."])
    text_rows.add(len(dash))
    dash.append(["Figures are calculated by forecast.py from the company's records and published by the team's records keeper; "
                 "the briefing is written by the Cash-Flow Analyst, an AI assistant." + (" Fictional data." if team.name == "tallowmere-supply" else "")])

    # Variance ----------------------------------------------------------------
    var = [["Last week against the previous forecast"]]
    if variance:
        t = variance["totals"]
        var += [[f"Period {variance['period']['from']} to {variance['period']['to']}",
                 "Forecast", "Actual", "Difference"],
                ["Receipts", money(t["forecast"]["receipts"]), money(t["actual"]["receipts"]), money(t["difference"]["receipts"])],
                ["Payments", money(t["forecast"]["payments"]), money(t["actual"]["payments"]), money(t["difference"]["payments"])],
                ["Closing cash", money(t["forecast"]["closing_cash"]), money(t["actual"]["closing_cash"]), money(t["difference"]["closing_cash"])],
                [],
                ["Item", "Counterparty", "Outcome", "Forecast", "Actual", "Effect on cash", "Material", "Note"]]
        for i in sorted(variance["items"], key=lambda i: -abs(float(i.get("effect") or 0))):
            var.append([i["line_id"], i["counterparty"], i["outcome"], money(i["forecast_amount"]),
                        money(i["actual_amount"]) if i.get("actual_amount") else "", money(i.get("effect") or 0),
                        "yes" if i["material"] else "", i.get("explanation", "")])
        var += [[], ["Changes to the forecast since the previous run (largest first)"],
                ["Change", "Item", "Counterparty", "Amount", "Week ending now", "Week ending before"]]
        for c in variance["line_changes"][:25]:
            var.append([c["change"], c["line_id"], c["counterparty"], money(c["amount"]), c.get("week_ending", ""), c.get("previous_week_ending", "")])
        if variance.get("possible_double_count"):
            var += [[], ["Possible double count: " + variance["possible_double_count"]["note"]]]
            for o in variance["possible_double_count"]["items"]:
                var.append([o["line_id"], o["customer"], "", money(o["amount"]), o["cash_date"]])
    else:
        var.append(["No previous forecast to compare with (first run)."])

    # Assumptions -------------------------------------------------------------
    asm = [["Approved assumptions used in this run"], ["ID", "Version", "Parameter", "Value", "Basis", "Approved on"]]
    for aid, v in facts["assumptions_used"].items():
        r = reg.get((aid, str(v)), {})
        asm.append([aid, v, r.get("parameter", ""), r.get("value", ""), r.get("basis", ""), r.get("approved_on", "")])
    asm += [[], ["Not used in the base case"], ["Item", "Why"]]
    for n in facts.get("not_included", []):
        asm.append([n.get("item", ""), n.get("reason", "")])

    # Sources -----------------------------------------------------------------
    la = state.get("last_attempt", {})
    src = [["Data sources and refresh status"],
           ["Last successful refresh (UTC)", finished],
           ["Run ID", run_id],
           ["Data as of", facts["as_of"]],
           ["Drop", refresh.get("drop", "company folder")],
           ["Last refresh attempt", f"{la.get('outcome', '')} {la.get('at', '')[:16].replace('T', ' ')} ({la.get('trigger', '')})"],
           [],
           ["File", "SHA-256 (first 12)"]]
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    for i in manifest["inputs"]:
        p = i["path"]
        short = p.split("/datasets/")[-1] if "/datasets/" in p else p.split("/")[-1]
        src.append([short, i["sha256"][:12]])

    # History -----------------------------------------------------------------
    hist = [["Run ID", "As of", "Finished (UTC)", "Opening cash", "Low point", "Low point week ending", "Closing week 13", "Trigger"]]
    for rd in sorted((fdir / "runs").iterdir()) if (fdir / "runs").exists() else []:
        if not (rd / "refresh.json").exists():
            continue
        rf = json.loads((rd / "refresh.json").read_text(encoding="utf-8"))
        ff = json.loads((rd / "briefing-facts.json").read_text(encoding="utf-8"))
        bb = ff["scenarios"]["base"]
        hist.append([rd.name, ff["as_of"], rf.get("finished_utc", "")[:16].replace("T", " "), money(ff["opening_cash_bank"]),
                     money(bb["low_point"]["closing"]), bb["low_point"]["week_ending"], money(bb["closing_week_13"]), rf.get("trigger", "")])

    if len(dash) > ROWS:
        dash = dash[:ROWS - 1] + [["(more on the other tabs)"]]
    model = {"Dashboard": dash, "Projection": proj, "Variance": var, "Assumptions": asm, "Sources": src, "History": hist}
    # The staleness formula reads N2: the last successful refresh as a date value
    model["Dashboard"][1] = model["Dashboard"][1] + [""] * (13 - len(model["Dashboard"][1])) + [Formula(f'=DATEVALUE("{finished[:10]}")')]
    return {"tabs": model, "run_id": run_id, "scenario_count": len(scen_ids), "as_of": facts["as_of"],
            "scenario_ids": scen_ids, "text_rows": sorted(r for r in text_rows if r < ROWS), "heads": [h for h in heads if h < ROWS]}


def model_digest(model: dict) -> str:
    return hashlib.sha256(json.dumps(model["tabs"], sort_keys=True, default=str).encode()).hexdigest()


# ----------------------------------------------------------------------------- requests
def grid(sheet_id: int, r0: int, r1: int, c0: int, c1: int) -> dict:
    return {"sheetId": sheet_id, "startRowIndex": r0, "endRowIndex": r1, "startColumnIndex": c0, "endColumnIndex": c1}


def write_tab(sheet_id: int, rows: list[list]) -> dict:
    if len(rows) > ROWS or any(len(r) > COLS for r in rows):
        raise ValueError("a tab's content is larger than the managed block")
    body = [{"values": [cell(v) for v in r] + [{}] * (COLS - len(r))} for r in rows] + [{"values": [{}] * COLS}] * (ROWS - len(rows))
    return {"updateCells": {"range": grid(sheet_id, 0, ROWS, 0, COLS), "rows": body, "fields": "userEnteredValue"}}


def banner_request(sheet_id: int, text: str) -> dict:
    return {"updateCells": {"range": grid(sheet_id, 1, 2, 0, 1), "rows": [{"values": [cell(text)]}], "fields": "userEnteredValue"}}


def _width(sid, c0, c1, px, hidden=None):
    props, fields = {"pixelSize": px}, "pixelSize"
    if hidden is not None:
        props["hiddenByUser"], fields = hidden, "pixelSize,hiddenByUser"
    return {"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": c0, "endIndex": c1},
                                          "properties": props, "fields": fields}}


def _height(sid, r0, r1, px):
    return {"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "ROWS", "startIndex": r0, "endIndex": r1},
                                          "properties": {"pixelSize": px}, "fields": "pixelSize"}}


def _fmt(sid, r0, r1, c0, c1, **f):
    """repeatCell with only the format fields given (number, bg, fg, bold, size, halign, valign, wrap, italic)."""
    uf, fields = {}, []
    if "number" in f:
        uf["numberFormat"] = {"type": "NUMBER", "pattern": f["number"]}; fields.append("numberFormat")
    if "bg" in f:
        uf["backgroundColor"] = rgb(f["bg"]); fields.append("backgroundColor")
    tf = {}
    if "fg" in f:
        tf["foregroundColor"] = rgb(f["fg"])
    if "bold" in f:
        tf["bold"] = f["bold"]
    if "size" in f:
        tf["fontSize"] = f["size"]
    if "italic" in f:
        tf["italic"] = f["italic"]
    if tf:
        uf["textFormat"] = tf; fields.append("textFormat")
    if "halign" in f:
        uf["horizontalAlignment"] = f["halign"]; fields.append("horizontalAlignment")
    if "valign" in f:
        uf["verticalAlignment"] = f["valign"]; fields.append("verticalAlignment")
    if "wrap" in f:
        uf["wrapStrategy"] = f["wrap"]; fields.append("wrapStrategy")
    return {"repeatCell": {"range": grid(sid, r0, r1, c0, c1), "cell": {"userEnteredFormat": uf},
                           "fields": "userEnteredFormat(" + ",".join(fields) + ")"}}


def _merge(sid, r0, r1, c0, c1):
    return {"mergeCells": {"range": grid(sid, r0, r1, c0, c1), "mergeType": "MERGE_ALL"}}


def _rule_text(sid, r0, r1, c0, c1, kind, value, bg, fg, bold=True):
    return {"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [grid(sid, r0, r1, c0, c1)], "booleanRule": {
        "condition": {"type": kind, "values": [{"userEnteredValue": value}]},
        "format": {"backgroundColor": rgb(bg), "textFormat": {"foregroundColor": rgb(fg), "bold": bold}}}}}}


def _bottom_rule(sid, r0, r1, c0, c1, color=RULE, style="SOLID"):
    return {"updateBorders": {"range": grid(sid, r0, r1, c0, c1), "bottom": {"style": style, "color": rgb(color)}}}


def layout_formatting(ids: dict) -> list[dict]:
    """The look of every tab: done when the layout version changes. Dashboard text rows below the chart
    are laid out at each publish instead (their number depends on the briefing)."""
    d, p, v, a, so, h, i = (ids[t] for t in ("Dashboard", "Projection", "Variance", "Assumptions", "Sources", "History", INPUT_TAB))
    money_fmt = "$#,##0;-$#,##0"
    r = [{"updateSheetProperties": {"properties": {"sheetId": d, "gridProperties": {"hideGridlines": True}},
                                    "fields": "gridProperties.hideGridlines"}},
         _width(d, 0, WIDE, 150), _width(d, WIDE, 13, 24), _width(d, 13, 14, 24, hidden=True),
         _fmt(d, 0, ROWS, 0, WIDE, fg=INK, size=10, valign="MIDDLE", wrap="WRAP"),
         # title band and status line
         _merge(d, 0, 1, 0, WIDE), _fmt(d, 0, 1, 0, WIDE, bg=NAVY, fg=(1, 1, 1), bold=True, size=18, valign="MIDDLE"), _height(d, 0, 1, 48),
         _merge(d, 1, 2, 0, WIDE), _fmt(d, 1, 2, 0, WIDE, bold=True, size=10), _height(d, 1, 2, 40),
         _rule_text(d, 1, 2, 0, WIDE, "TEXT_STARTS_WITH", "CURRENT", GOOD_BG, GOOD_FG),
         _rule_text(d, 1, 2, 0, WIDE, "TEXT_STARTS_WITH", "UPDATING", WARN_BG, WARN_FG),
         _rule_text(d, 1, 2, 0, WIDE, "TEXT_STARTS_WITH", "REFRESH FAILED", BAD_BG, BAD_FG),
         _rule_text(d, 1, 2, 0, WIDE, "TEXT_STARTS_WITH", "PUBLISH CHECK FAILED", BAD_BG, BAD_FG),
         _merge(d, 2, 3, 0, WIDE), _fmt(d, 2, 3, 0, WIDE, fg=BAD_FG, bold=True),
         _height(d, 3, 4, 12),
         # KPI tiles: label, value, note
         _fmt(d, 4, 7, 0, WIDE, bg=(0.96, 0.97, 0.98), halign="CENTER"),
         _fmt(d, 4, 5, 0, WIDE, fg=MUTED, bold=True, size=9), _height(d, 4, 5, 26),
         _fmt(d, 5, 6, 0, WIDE, fg=NAVY, bold=True, size=20, number=money_fmt), _height(d, 5, 6, 40),
         _fmt(d, 6, 7, 0, WIDE, fg=MUTED, size=9), _height(d, 6, 7, 24),
         {"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [grid(d, 5, 6, 4, 6)], "booleanRule": {
             "condition": {"type": "NUMBER_LESS", "values": [{"userEnteredValue": "0"}]},
             "format": {"textFormat": {"foregroundColor": rgb(BAD_FG)}}}}}},
         _height(d, 7, 8, 12),
         # the buffer warning
         _merge(d, 8, 9, 0, WIDE), _fmt(d, 8, 9, 0, WIDE, bold=True, size=11), _height(d, 8, 9, 40),
         _rule_text(d, 8, 9, 0, WIDE, "TEXT_STARTS_WITH", "\u26a0", BAD_BG, BAD_FG),
         _rule_text(d, 8, 9, 0, WIDE, "TEXT_STARTS_WITH", "\u2713", GOOD_BG, GOOD_FG),
         _height(d, 9, 28, 20)]
    for r0 in (4, 5, 6):
        for c0 in (0, 2, 4, 6):
            r.append(_merge(d, r0, r0 + 1, c0, c0 + 2))
    # Projection: a clean table; weeks below the buffer shaded
    r += [_fmt(p, 0, 1, 0, 14, bg=(1, 1, 1), fg=INK),
          _fmt(p, 0, 1, 0, 8 + MAX_SCENARIOS, bg=NAVY, fg=(1, 1, 1), bold=True, size=10, wrap="WRAP", valign="MIDDLE"), _height(p, 0, 1, 44),
          {"updateSheetProperties": {"properties": {"sheetId": p, "gridProperties": {"frozenRowCount": 1}}, "fields": "gridProperties.frozenRowCount"}},
          _width(p, 0, 1, 60), _width(p, 1, 2, 110), _width(p, 2, 7, 120), _width(p, 7, 8, 110), _width(p, 8, 8 + MAX_SCENARIOS, 170),
          _fmt(p, 1, 14, 2, 7, number=money_fmt), _fmt(p, 1, 14, 8, 8 + MAX_SCENARIOS, number=money_fmt, italic=True, fg=MUTED),
          {"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [grid(p, 1, 14, 0, 8)], "booleanRule": {
              "condition": {"type": "CUSTOM_FORMULA", "values": [{"userEnteredValue": '=AND($F2<>"",$F2<$G2)'}]},
              "format": {"backgroundColor": rgb(BAD_BG), "textFormat": {"foregroundColor": rgb(BAD_FG)}}}}}},
          {"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [grid(p, 1, 14, 0, 8)], "booleanRule": {
              "condition": {"type": "CUSTOM_FORMULA", "values": [{"userEnteredValue": '=$H2="Overdrawn"'}]},
              "format": {"backgroundColor": rgb((0.96, 0.80, 0.78)), "textFormat": {"foregroundColor": rgb(BAD_FG), "bold": True}}}}}}]
    # The other tabs: a bold title row and readable widths
    for sid, widths in ((v, [220, 200, 150, 120, 120, 130, 80, 320]), (a, [190, 70, 260, 230, 320, 110]),
                        (so, [460, 170]), (h, [250, 100, 150, 130, 120, 140, 130, 90])):
        r.append(_fmt(sid, 0, 1, 0, 14, bold=True, size=12, fg=NAVY))
        for c, px in enumerate(widths):
            r.append(_width(sid, c, c + 1, px))
    r += [_fmt(h, 0, 1, 0, 8, bold=True, size=10, bg=NAVY, fg=(1, 1, 1)), _fmt(h, 1, ROWS, 3, 7, number=money_fmt),
          _fmt(v, 1, ROWS, 1, 6, number=money_fmt), _fmt(v, 2, ROWS, 3, 6, number=money_fmt),
          {"updateSheetProperties": {"properties": {"sheetId": h, "gridProperties": {"frozenRowCount": 1}}, "fields": "gridProperties.frozenRowCount"}},
          _fmt(i, 0, 1, 0, len(INPUT_HEADER), bold=True, bg=(1.0, 0.95, 0.80), wrap="WRAP"), _height(i, 0, 1, 40),
          {"updateSheetProperties": {"properties": {"sheetId": i, "gridProperties": {"frozenRowCount": 1}}, "fields": "gridProperties.frozenRowCount"}},
          _width(i, 0, 2, 120), _width(i, 2, 3, 260), _width(i, 3, 4, 140), _width(i, 4, 5, 320), _width(i, 5, 6, 380)]
    return r


def dashboard_rows(d: int, model: dict) -> list[dict]:
    """The Dashboard's text sections below the chart: merged across A-H, wrapped, each row sized to its
    text. Sent in the same batch as the figures, so the layout always matches what's written."""
    first = 28
    r = [{"unmergeCells": {"range": grid(d, first, ROWS, 0, WIDE)}},
         _fmt(d, first, ROWS, 0, WIDE, fg=INK, size=10, bold=False, valign="TOP", wrap="WRAP", bg=(1, 1, 1)),
         {"updateBorders": {"range": grid(d, first, ROWS, 0, WIDE), "bottom": {"style": "NONE"}, "innerHorizontal": {"style": "NONE"}}},
         _height(d, first, ROWS, 10)]
    rows = model["tabs"]["Dashboard"]
    for i in range(first, min(len(rows), ROWS)):
        text = str(rows[i][0]) if rows[i] else ""
        if i in model["heads"]:
            r += [_merge(d, i, i + 1, 0, WIDE), _fmt(d, i, i + 1, 0, WIDE, fg=NAVY, bold=True, size=11, valign="BOTTOM"),
                  _bottom_rule(d, i, i + 1, 0, WIDE, NAVY), _height(d, i, i + 1, 34)]
        elif i in model["text_rows"] and text:
            lines = max(1, -(-len(text) // 175))
            r += [_merge(d, i, i + 1, 0, WIDE), _height(d, i, i + 1, 8 + 17 * lines)]
    if len(rows) > first:
        last = len(rows) - 1
        r.append(_fmt(d, last, last + 1, 0, WIDE, fg=MUTED, italic=True, size=9))
    return r


def chart_request(dash_id: int, proj_id: int, n_scen: int) -> dict:
    def line(col, color, width, dashed=False):
        return {"series": {"sourceRange": {"sources": [grid(proj_id, 0, 14, col, col + 1)]}}, "targetAxis": "LEFT_AXIS",
                "colorStyle": {"rgbColor": rgb(color)},
                "lineStyle": {"width": width, "type": "MEDIUM_DASHED" if dashed else "SOLID"}}
    series = [line(5, SERIES["base"], 3), line(6, SERIES["buffer"], 2, dashed=True)]
    series += [line(8 + k, SERIES["scen"][k], 2, dashed=True) for k in range(min(n_scen, MAX_SCENARIOS))]
    return {"addChart": {"chart": {"spec": {"title": CHART_TITLE, "titleTextFormat": {"bold": True, "fontSize": 12,
                                                                                         "foregroundColorStyle": {"rgbColor": rgb(NAVY)}},
        "fontName": "Arial", "basicChart": {
            "chartType": "LINE", "legendPosition": "BOTTOM_LEGEND", "headerCount": 1, "lineSmoothing": False,
            "axis": [{"position": "BOTTOM_AXIS", "title": "Week ending"}, {"position": "LEFT_AXIS", "title": "Closing cash (USD)"}],
            "domains": [{"domain": {"sourceRange": {"sources": [grid(proj_id, 0, 14, 1, 2)]}}}],
            "series": series}},
        "position": {"overlayPosition": {"anchorCell": {"sheetId": dash_id, "rowIndex": 10, "columnIndex": 0},
                                         "offsetXPixels": 4, "widthPixels": 1190, "heightPixels": 352}}}}}


# ----------------------------------------------------------------------------- publish
class Publisher:
    def __init__(self, backend, team: Path, company_name: str, title: str):
        self.b, self.team, self.company_name, self.title = backend, Path(team), company_name, title
        self.dir = self.team / "dashboard"
        self.dir.mkdir(parents=True, exist_ok=True)

    def _ids(self) -> dict[str, int]:
        return {s["title"]: s["sheetId"] for s in self.b.meta()["sheets"]}

    def ensure_layout(self) -> list[str]:
        """Adds what's missing: tabs, the input tab's header, protections and the chart. Safe to repeat."""
        meta = self.b.meta()
        have = {s["title"]: s["sheetId"] for s in meta["sheets"]}
        done, reqs = [], []
        nxt = max(list(have.values()) + [0]) + 100
        for t in SYSTEM_TABS + [INPUT_TAB]:
            if t not in have:
                have[t] = nxt
                nxt += 1
                reqs.append({"addSheet": {"properties": {"sheetId": have[t], "title": t}}})
                done.append(f"added tab {t}")
        if meta["title"] != self.title:
            reqs.append({"updateSpreadsheetProperties": {"properties": {"title": self.title}, "fields": "title"}})
            done.append("named the spreadsheet")
        prot = {p.get("description") for p in meta["protected"]}
        for t in SYSTEM_TABS:
            d = f"keeper-managed: {t}"
            if d not in prot:
                reqs.append({"addProtectedRange": {"protectedRange": {"range": {"sheetId": have[t]}, "description": d, "warningOnly": True}}})
                done.append(f"protected {t} (warning only)")
        if reqs:
            self.b.batch_update(reqs)
        lay = self.dir / "layout.json"
        info = json.loads(lay.read_text(encoding="utf-8")) if lay.exists() else {}
        # The look belongs to one sheet: a sheet connected later (Google after the local stand-in) gets it too.
        version = info.get("version", 0) if info.get("target") == self.b_target() else 0
        if version < LAYOUT_VERSION:
            meta = self.b.meta()
            restyle = []
            if "Sheet1" in have and len(meta["sheets"]) > 1 and not any(any(str(x).strip() for x in row) for row in self.b.values("Sheet1", 30, 10)):
                restyle.append({"deleteSheet": {"sheetId": have["Sheet1"]}})
                done.append("removed the blank Sheet1")
            for t in SYSTEM_TABS + [INPUT_TAB]:
                restyle += [{"deleteConditionalFormatRule": {"sheetId": have[t], "index": 0}}] * meta.get("conditional", {}).get(t, 0)
            restyle.append({"unmergeCells": {"range": grid(have["Dashboard"], 0, ROWS, 0, COLS)}})
            restyle += layout_formatting(have)
            self.b.batch_update(restyle)
            lay.write_text(json.dumps({"version": LAYOUT_VERSION, "target": self.b_target(),
                                       "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}), encoding="utf-8")
            done.append(f"applied the dashboard's look (layout version {LAYOUT_VERSION})")
        hdr = self.b.values(INPUT_TAB, 1, len(INPUT_HEADER))[0]
        if [str(x) for x in hdr] != INPUT_HEADER:
            self.b.batch_update([{"updateCells": {"range": grid(have[INPUT_TAB], 0, 1, 0, len(INPUT_HEADER)),
                                                  "rows": [{"values": [cell(h) for h in INPUT_HEADER]}], "fields": "userEnteredValue"}}])
            done.append("wrote the input tab's header")
        return done

    # -- people's edits ---------------------------------------------------------
    def b_target(self) -> str:
        return getattr(self.b, "target", "")

    def detect_edits(self) -> list[dict]:
        last = self.dir / "last-written.json"
        if not last.exists():
            return []
        written = json.loads(last.read_text(encoding="utf-8"))
        if written.get("target", self.b_target()) != self.b_target():
            return []   # last written to another sheet (the local stand-in before Google was connected): nothing to compare
        edits = []
        for t, rows in written["tabs"].items():
            now = self.b.values(t)
            for r in range(ROWS):
                for c in range(COLS):
                    w = rows[r][c] if r < len(rows) and c < len(rows[r]) else ""
                    if isinstance(w, str) and w.startswith("="):
                        continue
                    if not same(w, now[r][c]):
                        edits.append({"tab": t, "cell": a1(r, c), "was": w, "now": now[r][c]})
        if edits:
            with (self.dir / "edits.jsonl").open("a", encoding="utf-8") as f:
                for e in edits:
                    f.write(json.dumps({"seen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **e}, default=str) + "\n")
        return edits

    def read_inputs(self, approvals: Path | None = None) -> list[dict]:
        """New rows in 'Your inputs' become proposals for team.sh approve. Returns the rows handled."""
        ids = self._ids()
        rows = self.b.values(INPUT_TAB, 60, len(INPUT_HEADER))
        reg = []
        if approvals and (approvals / "assumption-register.csv").exists():
            reg = read_csv(approvals / "assumption-register.csv")
        out_file = self.dir / "sheet-proposals.jsonl"
        seen = [json.loads(l) for l in out_file.read_text(encoding="utf-8").splitlines()] if out_file.exists() else []
        handled, status_writes = [], []
        for i, row in enumerate(rows[1:], start=1):
            what, val = str(row[2]).strip(), str(row[3]).strip()
            if not what or str(row[5]).strip():
                continue
            pid = f"SP-{len(seen) + len(handled) + 1:03d}"
            entered = sheet_date(row[0])
            conflict = ""
            latest = max((r for r in reg if r["assumption_id"] == what and r["status"] == "approved"),
                         key=lambda r: int(r["version"]), default=None)
            if latest and entered and latest["approved_on"] > entered[:10]:
                conflict = f" Conflict: {what} v{latest['version']} was approved on {latest['approved_on']}, after this row's date; review it."
            rec = {"proposal_id": pid, "row": i + 1, "date": entered, "name": str(row[1]), "target": what, "value": val,
                   "why": str(row[4]), "conflict": conflict.strip(), "received_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            handled.append(rec)
            status_writes.append({"updateCells": {"range": grid(ids[INPUT_TAB], i, i + 1, 5, 6), "rows": [{"values": [cell(
                f"Received as proposal {pid}: not in effect until approved with team.sh approve.{conflict}")]}], "fields": "userEnteredValue"}})
        if handled:
            with out_file.open("a", encoding="utf-8") as f:
                for h in handled:
                    f.write(json.dumps(h) + "\n")
            self.b.batch_update(status_writes)
        return handled

    # -- publishing -------------------------------------------------------------
    def publish(self, model: dict) -> dict:
        ids = self._ids()
        receipt = {"run_id": model["run_id"], "started": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model_sha256": model_digest(model)}
        edits = self.detect_edits()
        receipt["edits_replaced"] = edits
        self.b.batch_update([banner_request(ids["Dashboard"], f"UPDATING: run {model['run_id']}. Until this line says CURRENT, "
                                                               "the figures below may be from the previous run.")])
        old_charts = [c["chartId"] for c in self.b.meta()["charts"] if c.get("spec", {}).get("title") == CHART_TITLE and "chartId" in c]
        batch = [write_tab(ids[t], rows) for t, rows in model["tabs"].items()]
        batch += dashboard_rows(ids["Dashboard"], model)
        batch += [{"deleteEmbeddedObject": {"objectId": cid}} for cid in old_charts]
        batch.append(chart_request(ids["Dashboard"], ids["Projection"], model.get("scenario_count", 0)))
        self.b.batch_update(batch)
        problems = self.verify(model, ids)
        receipt["verified"] = not problems
        receipt["problems"] = problems
        if problems:
            self.b.batch_update([banner_request(ids["Dashboard"], f"PUBLISH CHECK FAILED for run {model['run_id']}: don't rely on these "
                                                                   f"figures. {len(problems)} difference(s); see the keeper's log.")])
        else:
            (self.dir / "last-written.json").write_text(json.dumps({"run_id": model["run_id"], "tabs": model["tabs"], "target": self.b_target()}, default=str), encoding="utf-8")
            (self.dir / "published.json").write_text(json.dumps({"run_id": model["run_id"], "at": receipt["started"],
                                                                 "model_sha256": receipt["model_sha256"], "target": self.b_target()}),
                                                      encoding="utf-8")
        receipt["finished"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        (self.dir / "publishes").mkdir(exist_ok=True)
        (self.dir / "publishes" / f"{model['run_id']}_{receipt['started'][:19].replace(':', '')}.json").write_text(
            json.dumps(receipt, indent=2, default=str), encoding="utf-8")
        return receipt

    def verify(self, model: dict, ids: dict) -> list[str]:
        problems = []
        for t, rows in model["tabs"].items():
            got = self.b.values(t)
            for r in range(ROWS):
                for c in range(COLS):
                    w = rows[r][c] if r < len(rows) and c < len(rows[r]) else ""
                    if isinstance(w, str) and w.startswith("=") and getattr(w, "formula", False):
                        continue
                    if not same(clean_text(w) if isinstance(w, str) else w, got[r][c]):
                        problems.append(f"{t}!{a1(r, c)}: wrote {w!r}, read back {got[r][c]!r}")
        chart = next((c for c in self.b.meta()["charts"] if c.get("spec", {}).get("title") == CHART_TITLE), None)
        if not chart:
            problems.append("the chart is missing")
        else:
            bc = chart["spec"]["basicChart"]
            dom = bc["domains"][0]["domain"]["sourceRange"]["sources"][0]
            if dom.get("sheetId") != ids["Projection"] or dom.get("startColumnIndex") != 1 or dom.get("endRowIndex") != 14:
                problems.append("the chart's weeks don't point at Projection!B1:B14")
            cols = sorted(s["series"]["sourceRange"]["sources"][0].get("startColumnIndex") for s in bc["series"])
            if 5 not in cols or 6 not in cols or any(s["series"]["sourceRange"]["sources"][0].get("sheetId") != ids["Projection"] for s in bc["series"]):
                problems.append("the chart's series don't point at the projection's closing cash and buffer")
        return problems

    def mark_failed_refresh(self, state: dict) -> None:
        """A failed refresh: say so on the banner; leave every figure as the last good run."""
        ids = self._ids()
        la = state["last_attempt"]
        good = state["last_good"]
        reasons = "; ".join(la.get("errors", [])[:2])
        n = len(la.get("errors", []))
        first = (la.get("errors") or ["see the keeper's log"])[0]
        text = (f"REFRESH FAILED for data as of {long_date(la.get('as_of', '')) if la.get('as_of') else '?'}: {first}"
                f"{f' (+{n - 1} more)' if n > 1 else ''}. Showing the last good forecast, data as of {long_date(good['as_of'])}.")
        self.b.batch_update([banner_request(ids["Dashboard"], text),
                             {"updateCells": {"range": grid(ids["Sources"], 5, 6, 0, 2), "rows": [{"values": [
                                 cell("Last refresh attempt"), cell(f"FAILED {la.get('at', '')[:16].replace('T', ' ')}: {reasons}")]}],
                                 "fields": "userEnteredValue"}}])
        lw = self.dir / "last-written.json"   # keep edit detection in step with what's now on the sheet
        if lw.exists():
            w = json.loads(lw.read_text(encoding="utf-8"))
            w["tabs"]["Dashboard"][1] = [text] + w["tabs"]["Dashboard"][1][1:]
            w["tabs"]["Sources"][5] = ["Last refresh attempt", f"FAILED {la.get('at', '')[:16].replace('T', ' ')}: {reasons}"]
            lw.write_text(json.dumps(w, default=str), encoding="utf-8")


def sheet_date(v) -> str:
    """A date typed into the sheet: Google returns a serial number (days since 1899-12-30) or text."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        from datetime import timedelta
        return (date(1899, 12, 30) + timedelta(days=int(v))).isoformat()
    return str(v).strip()[:10]


def same(a, b) -> bool:
    if (a is None or a == "") and (b is None or b == ""):
        return True
    if isinstance(a, (int, float)) and not isinstance(a, bool) or isinstance(b, (int, float)) and not isinstance(b, bool):
        try:
            return abs(float(a) - float(b)) < 0.005
        except (TypeError, ValueError):
            return False
    return str(a) == str(b)
