#!/usr/bin/env python3
"""The team's records keeper. No AI and no Anthropic key: plain rules applied to plain files.

What it does, every few seconds:
  - takes each bot's requests from that bot's outbox (the bot is identified by the folder, never by
    what the request claims) and applies them: memory (memory.py rules), the action register
    (register.py rules), forecast refreshes and briefings;
  - runs the weekly refresh when its schedule is enabled (off by default), once per missed slot;
  - after a refresh: publishes the run to the dashboard, or marks the dashboard's banner FAILED and
    leaves the last good figures in place;
  - rewrites each bot's starting context (AGENTS.md) from memory, the register and the forecast state.

  keeper.py loop          run until stopped (the keeper container's command)
  keeper.py once          one pass (tests, and team.sh)
  keeper.py publish       publish the last good run again
  keeper.py google-check  confirm the keeper can open the configured sheet; lay out the tabs if asked (--layout)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from memory import Memory  # noqa: E402
from register import Register, OPEN  # noqa: E402
import dashboard  # noqa: E402

BOTS = ("analyst", "auditor", "assistant")
MAX_REQUEST_BYTES = 20_000
MAX_REQUESTS_PER_MINUTE = 20


@dataclass
class Paths:
    company: Path          # the company's standing files (read-only)
    approvals: Path        # the Controller's approvals (read-only)
    inbox: Path            # weekly drops for this company (read-only)
    team: Path             # team records for this company (the keeper writes here)
    outboxes: dict         # bot -> folder of that bot's requests
    workspaces: dict       # bot -> that bot's work folder (read-only to the keeper, except requests)
    contexts: dict         # bot -> the AGENTS.md file mounted read-only into the bot
    schedules: Path
    secrets: Path          # google-key.json and sheet.json (the keeper only)
    timezone: str = "America/Chicago"

    @classmethod
    def from_env(cls) -> "Paths":
        co = os.environ["FAS_COMPANY"]
        w = Path(os.environ.get("FAS_ROOT", "/workspace"))
        return cls(company=w / "company" / co, approvals=w / "approvals", inbox=w / "inbox" / co, team=w / "team" / co,
                   outboxes={b: w / "outbox" / b for b in BOTS + ("controller",)}, workspaces={b: w / "review" / b for b in BOTS},
                   contexts={b: w / "team" / co / "context" / f"{b}.md" for b in BOTS}, schedules=w / "kit" / "schedules",
                   secrets=Path(os.environ.get("FAS_SECRETS", "/run/fas-secrets")), timezone=os.environ.get("TZ", "America/Chicago"))


def now() -> datetime:
    return datetime.now(timezone.utc)


def log(p: Paths, entry: dict) -> None:
    p.team.mkdir(parents=True, exist_ok=True)
    with (p.team / "keeper-log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now().isoformat(timespec="seconds"), **entry}, default=str) + "\n")


def write_result(p: Paths, bot: str, rid: str, result: dict) -> None:
    d = p.team / "results" / bot
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f".{rid}.tmp"
    tmp.write_text(json.dumps({"request_id": rid, "at": now().isoformat(timespec="seconds"), **result}, indent=2, default=str), encoding="utf-8")
    tmp.replace(d / f"{rid}.json")


def replay_today(p: Paths) -> str | None:
    """Example replay (KIT_EXAMPLE_REPLAY=1, for the fictional example only): 'today' is the day after
    the newest data, so dated examples behave as they did when they were current. Off for real companies."""
    if os.environ.get("FAS_REPLAY", "0").lower() not in ("1", "true", "yes"):
        return None
    import re
    dates = [d.name for d in p.inbox.iterdir() if d.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.name)] if p.inbox.is_dir() else []
    st = p.team / "forecast" / "state.json"
    if st.exists():
        dates.append(json.loads(st.read_text(encoding="utf-8"))["last_accepted"]["as_of"])
    if not dates:
        return None
    return (date.fromisoformat(max(dates)) + timedelta(days=1)).isoformat()


def dashboard_link(p: Paths) -> str:
    f = p.secrets / "sheet.json"
    return json.loads(f.read_text(encoding="utf-8")).get("url", "") if f.exists() else "(no Google sheet connected yet; local stand-in only)"


def company_name(p: Paths) -> str:
    f = p.company / "company-profile.csv"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.startswith("company_name,"):
                return line.split(",", 1)[1].strip()
    return p.company.name


# ----------------------------------------------------------------------------- dashboard backend
def backend(p: Paths):
    """The real sheet when the Controller has configured one, else the local stand-in."""
    cfg = p.secrets / "sheet.json"
    key = p.secrets / "google-key.json"
    if cfg.exists() and key.exists():
        sheet = json.loads(cfg.read_text(encoding="utf-8"))
        return dashboard.GoogleSheets(key, sheet["spreadsheet_id"]), sheet.get("url", "")
    local = p.team / "dashboard" / "local-sheet.json"
    local.parent.mkdir(parents=True, exist_ok=True)
    return dashboard.LocalSheets(local), f"(local stand-in: {local.name}; no Google sheet configured)"


def publisher(p: Paths, b=None):
    if b is None:
        b, _ = backend(p)
    return dashboard.Publisher(b, p.team, company_name(p), f"{company_name(p)}: cash dashboard" + (" (fictional data)" if p.company.name == "tallowmere-supply" else ""))


def briefing_for(p: Paths, run_id: str) -> str | None:
    f = p.team / "forecast" / "runs" / run_id / "briefing.md"
    return f.read_text(encoding="utf-8") if f.exists() else None


def publish_run(p: Paths, run_id: str, b=None) -> dict:
    pub = publisher(p, b)
    pub.ensure_layout()
    handled = pub.read_inputs(p.approvals)
    model = dashboard.build_model(p.team, run_id, briefing_for(p, run_id), company_name(p), p.approvals)
    receipt = pub.publish(model)
    receipt["sheet_inputs_received"] = handled
    log(p, {"what": "publish", "run_id": run_id, "verified": receipt["verified"], "edits_replaced": len(receipt["edits_replaced"]),
            "problems": receipt["problems"][:5]})
    return receipt


# ----------------------------------------------------------------------------- refresh
def materiality(p: Paths) -> tuple[str, str]:
    m = Memory(p.team)
    prefs = [r for r in m.active() if r.get("topic", "").startswith("materiality:") and isinstance(r.get("value"), dict)]
    if prefs:
        v = sorted(prefs, key=lambda r: r["id"])[-1]["value"]
        return str(v.get("absolute", 10000)), str(v.get("percent", 0.10))
    return "10000", "0.10"


def run_refresh(p: Paths, trigger: str, today: str | None = None, b=None) -> dict:
    """Validate and run any new drop, then publish (or mark the dashboard FAILED)."""
    team_state = p.team / "forecast" / "state.json"
    common = ["--company", str(p.company), "--approvals", str(p.approvals), "--team", str(p.team)]
    ws = p.workspaces["analyst"]
    extra = []
    if (ws / "scenarios.csv").exists():
        extra += ["--scenarios", str(ws / "scenarios.csv")]
    if (ws / "proposals" / "assumption-proposals.csv").exists():
        extra += ["--proposals", str(ws / "proposals" / "assumption-proposals.csv")]
    findings = p.workspaces["auditor"] / "outbox" / "findings.csv"
    if findings.exists():
        extra += ["--findings", str(findings)]
    if not team_state.exists():
        r = subprocess.run([sys.executable, str(HERE / "refresh.py"), "init", *common, *extra], capture_output=True, text=True)
        log(p, {"what": "refresh init", "rc": r.returncode, "out": r.stdout[-500:]})
    mabs, mpct = materiality(p)
    args = [sys.executable, str(HERE / "refresh.py"), "run", *common, "--inbox", str(p.inbox), "--trigger", trigger,
            "--material-abs", mabs, "--material-pct", mpct, "--rerun-if-changed", *extra] + (["--today", today] if today else [])
    r = subprocess.run(args, capture_output=True, text=True)
    try:
        out = json.loads(r.stdout)
    except json.JSONDecodeError:
        out = {"results": [{"outcome": "failed", "stage": "refresh", "errors": [{"message": (r.stderr or r.stdout)[-600:]}]}]}
    state = json.loads(team_state.read_text(encoding="utf-8")) if team_state.exists() else {}
    published = json.loads((p.team / "dashboard" / "published.json").read_text(encoding="utf-8")) if (p.team / "dashboard" / "published.json").exists() else {}
    failed = [x for x in out.get("results", []) if x.get("outcome") == "failed"]
    summary = {"trigger": trigger, "results": out.get("results", []), "last_good_run": state.get("last_good", {}).get("run_id")}
    try:
        if b is None:
            b, _ = backend(p)
        # Publish when there's a newer run, or when the sheet has changed since the last publish (a Google
        # sheet connected after setup published to the local stand-in, or a different sheet): it gets the current run.
        moved = published.get("target") != getattr(b, "target", None)
        if state.get("last_good") and (state["last_good"]["run_id"] != published.get("run_id") or moved):
            summary["publish"] = publish_run(p, state["last_good"]["run_id"], b)
        if failed:
            publisher(p, b).mark_failed_refresh(state)
            summary["dashboard"] = "banner set to REFRESH FAILED; figures left at the last good run"
    except dashboard.SheetsError as exc:
        summary["publish_error"] = str(exc)
        log(p, {"what": "publish failed", "error": str(exc)})
    log(p, {"what": "refresh", **{k: v for k, v in summary.items() if k != "publish"}})
    return summary


# ----------------------------------------------------------------------------- requests from bots
def handle(p: Paths, bot: str, req: dict, today: str | None, b=None) -> dict:
    t, pl = req.get("type", ""), req.get("payload", {}) or {}
    co = req.get("company", "")
    if t.startswith("memory."):
        return Memory(p.team).apply_request(bot, t.split(".", 1)[1], pl, co)
    if t.startswith("register."):
        if t == "register.review" and bot != "auditor":
            return {"ok": False, "outcome": "refused", "reason": "only the Junior Auditor records reviews"}
        return Register(p.team).apply_request(bot, t.split(".", 1)[1], pl, co)
    if co != p.team.name:
        return {"ok": False, "outcome": "refused", "reason": f"this keeper serves {p.team.name}"}
    if t == "forecast.refresh":
        if bot not in ("analyst", "controller"):
            return {"ok": False, "outcome": "refused", "reason": "only the Cash-Flow Analyst asks for a refresh"}
        s = run_refresh(p, "request", today or replay_today(p), b)
        return {"ok": True, "outcome": "refreshed", "dashboard_link": dashboard_link(p), **s}
    if t == "briefing.ready":
        if bot != "analyst":
            return {"ok": False, "outcome": "refused", "reason": "only the Cash-Flow Analyst writes briefings"}
        run_id = pl.get("run_id", "")
        state = json.loads((p.team / "forecast" / "state.json").read_text(encoding="utf-8"))
        if run_id != state["last_good"]["run_id"]:
            return {"ok": False, "outcome": "refused", "reason": f"the current forecast is {state['last_good']['run_id']}; "
                                                                 f"a briefing for {run_id} would sit next to the wrong figures"}
        src = p.workspaces["analyst"] / "briefings" / f"{run_id}.md"
        if not src.exists():
            return {"ok": False, "outcome": "refused", "reason": f"no file briefings/{run_id}.md in your workspace"}
        text = src.read_text(encoding="utf-8")[:6000]
        if run_id not in text:
            return {"ok": False, "outcome": "refused", "reason": "the briefing must name its run ID, so readers can match it to the figures"}
        (p.team / "forecast" / "runs" / run_id / "briefing.md").write_text(text, encoding="utf-8")
        receipt = publish_run(p, run_id, b)
        return {"ok": receipt["verified"], "outcome": "published with the briefing" if receipt["verified"] else "publish check failed",
                "run_id": run_id, "dashboard_link": dashboard_link(p), "problems": receipt["problems"][:5]}
    return {"ok": False, "outcome": "refused", "reason": f"unknown request type '{t}'"}


def process_requests(p: Paths, today: str | None = None, b=None) -> int:
    n = 0
    for bot, box in p.outboxes.items():
        if not box.is_dir():
            continue
        recent = [json.loads(l) for l in (p.team / "requests-log.jsonl").read_text(encoding="utf-8").splitlines()] \
            if (p.team / "requests-log.jsonl").exists() else []
        cutoff = (now() - timedelta(minutes=1)).isoformat()
        count = sum(1 for r in recent if r["bot"] == bot and r["at"] >= cutoff)
        for f in sorted(box.glob("*.json")):
            rid = f.stem
            try:
                raw = f.read_bytes()
                req = json.loads(raw) if len(raw) <= MAX_REQUEST_BYTES else None
            except (OSError, json.JSONDecodeError):
                req = None
            if req is None:
                res = {"ok": False, "outcome": "refused", "reason": "not valid JSON, or larger than 20 KB"}
            elif count >= MAX_REQUESTS_PER_MINUTE:
                res = {"ok": False, "outcome": "refused", "reason": f"more than {MAX_REQUESTS_PER_MINUTE} requests in a minute; slow down"}
            else:
                try:
                    res = handle(p, bot, req, today, b)
                except Exception as exc:  # one bad request never stops the keeper
                    res = {"ok": False, "outcome": "error", "reason": f"{type(exc).__name__}: {exc}"}
            count += 1
            write_result(p, bot, rid, res)
            with (p.team / "requests-log.jsonl").open("a", encoding="utf-8") as lf:
                lf.write(json.dumps({"at": now().isoformat(timespec="seconds"), "bot": bot, "request_id": rid,
                                     "type": (req or {}).get("type"), "outcome": res.get("outcome")}) + "\n")
            f.unlink(missing_ok=True)
            n += 1
    return n


# ----------------------------------------------------------------------------- schedule
def schedule_due(p: Paths, at: datetime | None = None) -> str | None:
    """Returns 'schedule' or 'catch-up' when the enabled weekly refresh slot hasn't run yet."""
    f = p.schedules / "weekly-refresh.toml"
    if not f.exists():
        return None
    cfg = tomllib.loads(f.read_text(encoding="utf-8"))
    if not cfg.get("enabled", False):
        return None
    tz = ZoneInfo(cfg.get("timezone", p.timezone))
    at = (at or now()).astimezone(tz)
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    hh, mm = (int(x) for x in cfg.get("time", "07:00").split(":"))
    slot = at.replace(hour=hh, minute=mm, second=0, microsecond=0) - timedelta(days=(at.weekday() - days.index(cfg.get("day", "monday"))) % 7)
    if slot > at:
        slot -= timedelta(days=7)
    mark = p.team / "forecast" / "schedule.json"
    done = json.loads(mark.read_text(encoding="utf-8")).get("last_slot") if mark.exists() else None
    if done and done >= slot.isoformat():
        return None
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(json.dumps({"last_slot": slot.isoformat(), "handled_at": at.isoformat()}), encoding="utf-8")
    return "schedule" if at - slot < timedelta(hours=1) else "catch-up"


# ----------------------------------------------------------------------------- each bot's starting context
def write_contexts(p: Paths) -> None:
    m, reg = Memory(p.team), Register(p.team)
    st_file = p.team / "forecast" / "state.json"
    st = json.loads(st_file.read_text(encoding="utf-8")) if st_file.exists() else {}
    pubf = p.team / "dashboard" / "published.json"
    pub = json.loads(pubf.read_text(encoding="utf-8")) if pubf.exists() else {}
    sheet = (p.secrets / "sheet.json")
    link = json.loads(sheet.read_text(encoding="utf-8")).get("url", "") if sheet.exists() else "not configured yet (local stand-in only)"
    items = reg.items().values()
    for bot in BOTS:
        sections = []
        if st:
            lg, la = st.get("last_good", {}), st.get("last_attempt", {})
            fc = [f"- Current forecast: run {lg.get('run_id')} (data as of {lg.get('as_of')}). Files: /workspace/team/forecast/runs/{lg.get('run_id')}/",
                  f"- Dashboard: {link}. Published run: {pub.get('run_id', 'none yet')}.",
                  f"- Last refresh attempt: {la.get('outcome')} ({la.get('trigger', '')}, data as of {la.get('as_of')})."]
            if la.get("outcome") == "failed":
                fc.append(f"- The failed refresh's reasons: {'; '.join(la.get('errors', [])[:3])}")
            if lg.get("run_id") and not (p.team / "forecast" / "runs" / lg["run_id"] / "briefing.md").exists():
                fc.append("- The current run has no briefing yet.")
            rt = replay_today(p)
            if rt:
                d = date.fromisoformat(rt)
                fc.insert(0, f"- Example replay: the company's records are fictional and dated in the past. Treat today as "
                             f"{d:%A} {d.day} {d:%B %Y}, the day after the newest data, for deadlines and 'this week'.")
            sections.append(("Forecast status", fc))
        mine = [i for i in items if i["status"] in OPEN and i["owner"] == bot]
        waiting = [i for i in items if i["status"] in OPEN and i["owner"] == "Controller"]
        lines = [f"- {i['id']} [{i['status']}] {i['title']} (due {i.get('due') or '-'}; topic {i['topic_key']})" for i in mine[:12]]
        lines += [f"- Waiting on the Controller: {i['id']} {i['title']}" for i in waiting[:6]]
        sections.append(("Open items in the action register for you", lines or ["- none"]))
        text = m.digest(bot, sections)
        f = p.contexts[bot]
        f.parent.mkdir(parents=True, exist_ok=True)
        old = f.read_text(encoding="utf-8") if f.exists() else None
        if old != text:
            # Rewrite in place (same file, not a replacement), so a single-file read-only mount in the bot sees it.
            with f.open("r+" if f.exists() else "w", encoding="utf-8") as fh:
                fh.seek(0)
                fh.write(text)
                fh.truncate()


# ----------------------------------------------------------------------------- commands
def once(p: Paths, today: str | None = None, b=None, scheduled_at: datetime | None = None) -> dict:
    done = {"requests": process_requests(p, today, b)}
    due = schedule_due(p, scheduled_at)
    if due:
        done["refresh"] = run_refresh(p, due, today or replay_today(p), b)
    write_contexts(p)
    return done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["loop", "once", "publish", "google-check", "preview"])
    ap.add_argument("--layout", action="store_true", help="google-check: also lay out the tabs, protections and chart")
    ap.add_argument("--interval", type=float, default=5.0)
    a = ap.parse_args(argv)
    p = Paths.from_env()
    if a.cmd == "once":
        print(json.dumps(once(p), indent=2, default=str))
    elif a.cmd == "publish":
        st = json.loads((p.team / "forecast" / "state.json").read_text(encoding="utf-8"))
        r = publish_run(p, st["last_good"]["run_id"])
        print(json.dumps({"run_id": r["run_id"], "verified": r["verified"], "problems": r["problems"][:10]}, indent=2))
    elif a.cmd == "preview":
        b, _ = backend(p)
        if isinstance(b, dashboard.LocalSheets):
            print("No Google sheet configured; nothing to preview")
            return 1
        ids = {x["title"]: x["sheetId"] for x in b.meta()["sheets"]}
        for tab in ("Dashboard", "Projection"):
            out = p.team / "dashboard" / f"preview-{tab}.pdf"
            b.export_pdf(ids[tab], out)
            print(f"wrote {out.name}")
    elif a.cmd == "google-check":
        b, url = backend(p)
        if isinstance(b, dashboard.LocalSheets):
            print("No Google sheet configured: run  bash setup/team.sh google key  and  bash setup/team.sh google sheet")
            return 1
        try:
            meta = b.meta()
        except dashboard.SheetsError as exc:
            print(f"FAIL  the keeper can't open the sheet: {exc}\n      Is it shared with {b.client_email} as Editor?")
            return 1
        print(f"PASS  opened '{meta['title']}' as {b.client_email}")
        print(f"      tabs: {', '.join(s['title'] for s in meta['sheets'])}")
        if a.layout:
            for line in publisher(p, b).ensure_layout() or ["layout already complete"]:
                print(f"      {line}")
        print(f"      link: {url}")
    else:
        write_contexts(p)
        while True:
            try:
                once(p)
            except Exception as exc:  # keep going; the log says what happened
                log(p, {"what": "loop error", "error": f"{type(exc).__name__}: {exc}"})
            time.sleep(a.interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
