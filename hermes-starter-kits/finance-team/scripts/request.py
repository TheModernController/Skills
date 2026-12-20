#!/usr/bin/env python3
"""How a bot asks the team's records keeper to do something. The bot can't write memory, the action
register or the dashboard itself; it files a request in its own outbox and reads the keeper's answer.

  request.py memory find [--topic collections:] [--query "pellham"] [--all]     (reads directly; no request)
  request.py memory remember --category preference --kind preference --topic style:briefing \
      --statement "Lead with the low point, then the decision needed" --source "Controller, in chat 2026-12-14"
  request.py memory replace M-0004 --statement "..." --source "Controller, in chat 2026-12-14"
  request.py memory retire M-0004 --reason "..."
  request.py register list [--mine] [--all]                                     (reads directly)
  request.py register raise --topic-key cash:low-point:2027-01 --title "..." --type cash_concern --owner Controller \
      --due 2026-12-18 --summary "..." --evidence "run:<run-id>/weekly-values.csv"
  request.py register update R-001 [--summary ...] [--status in_progress] [--evidence ...] [--due ...]
  request.py register handoff R-001 --to assistant --reason "..." --due 2026-12-18 --evidence "..."
  request.py register pickup R-001
  request.py register review R-001 --run-id <id> --result "..."       (the auditor; checksums are added for you)
  request.py register close R-001 --note "..."
  request.py forecast status                                                    (reads directly)
  request.py forecast refresh                                                   (the analyst; waits up to 3 minutes)
  request.py briefing ready --run-id <id>                                       (the analyst, after writing briefings/<id>.md)

The keeper's answer is printed as JSON. "pending_approval" means it's recorded but not in effect until
the Controller approves it; say so plainly when you report back.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

BOT = os.environ.get("FAS_BOT", "")
COMPANY = os.environ.get("FAS_COMPANY", "")
TEAM = Path(os.environ.get("FAS_TEAM", "/workspace/team"))
OUTBOX = Path(os.environ.get("FAS_REQUESTS", f"/workspace/{BOT}/outbox/requests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def send(rtype: str, payload: dict, wait: float) -> int:
    rid = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
    OUTBOX.mkdir(parents=True, exist_ok=True)
    tmp = OUTBOX / f".{rid}.tmp"
    tmp.write_text(json.dumps({"request_id": rid, "type": rtype, "company": COMPANY, "payload": payload,
                               "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}), encoding="utf-8")
    tmp.replace(OUTBOX / f"{rid}.json")
    res = TEAM / "results" / BOT / f"{rid}.json"
    end = time.time() + wait
    while time.time() < end:
        if res.exists():
            print(res.read_text(encoding="utf-8"))
            return 0 if json.loads(res.read_text(encoding="utf-8")).get("ok") else 1
        time.sleep(1)
    print(json.dumps({"request_id": rid, "outcome": "no answer yet",
                      "reason": f"the keeper hasn't answered within {int(wait)} s; it may be stopped. The request is queued: "
                                f"check later with  cat {res}"}))
    return 3


def evidence(vals):
    return [v for v in (vals or []) if v]


def main(argv=None) -> int:
    if not BOT or not COMPANY:
        print("FAS_BOT and FAS_COMPANY must be set (they are, inside the bots' containers)")
        return 2
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="area", required=True)

    m = sub.add_parser("memory").add_subparsers(dest="action", required=True)
    f = m.add_parser("find"); f.add_argument("--topic"); f.add_argument("--query"); f.add_argument("--all", action="store_true")
    r = m.add_parser("remember")
    for k in ("category", "kind", "topic", "statement", "source"):
        r.add_argument(f"--{k}", required=True)
    for k in ("scope", "review-by", "expires-on", "value"):
        r.add_argument(f"--{k}")
    rp = m.add_parser("replace"); rp.add_argument("id")
    for k in ("statement", "source"):
        rp.add_argument(f"--{k}", required=True)
    for k in ("review-by", "expires-on", "value"):
        rp.add_argument(f"--{k}")
    rt = m.add_parser("retire"); rt.add_argument("id"); rt.add_argument("--reason", required=True)

    g = sub.add_parser("register").add_subparsers(dest="action", required=True)
    gl = g.add_parser("list"); gl.add_argument("--mine", action="store_true"); gl.add_argument("--all", action="store_true")
    gr = g.add_parser("raise")
    for k in ("topic-key", "title", "type", "owner"):
        gr.add_argument(f"--{k}", required=True)
    gr.add_argument("--due"); gr.add_argument("--summary"); gr.add_argument("--evidence", action="append")
    for name in ("update", "handoff", "pickup", "review", "close"):
        x = g.add_parser(name); x.add_argument("id")
        if name == "update":
            x.add_argument("--summary"); x.add_argument("--status"); x.add_argument("--due"); x.add_argument("--evidence", action="append"); x.add_argument("--note")
        if name == "handoff":
            x.add_argument("--to", required=True); x.add_argument("--reason", required=True); x.add_argument("--due"); x.add_argument("--evidence", action="append")
        if name == "review":
            x.add_argument("--run-id", required=True); x.add_argument("--result", required=True); x.add_argument("--notes")
        if name == "close":
            x.add_argument("--note", required=True); x.add_argument("--status", default="done")

    fc = sub.add_parser("forecast").add_subparsers(dest="action", required=True)
    fc.add_parser("status"); fc.add_parser("refresh")
    br = sub.add_parser("briefing").add_subparsers(dest="action", required=True)
    bry = br.add_parser("ready"); bry.add_argument("--run-id", required=True)
    a = ap.parse_args(argv)

    if a.area == "memory":
        if a.action == "find":
            from memory import Memory, fmt
            rs = Memory(TEAM).find(a.topic, a.query, include_inactive=a.all, scope=BOT)
            print("\n".join(fmt(x) for x in rs) or "No matching records.")
            return 0
        if a.action == "remember":
            pl = {"category": a.category, "kind": a.kind, "topic": a.topic, "statement": a.statement, "source": a.source,
                  "scope": a.scope or "shared", "review_by": a.review_by or "", "expires_on": a.expires_on or ""}
            if a.value:
                pl["value"] = json.loads(a.value)
            return send("memory.remember", pl, 20)
        if a.action == "replace":
            pl = {"supersedes": a.id, "statement": a.statement, "source": a.source, "review_by": a.review_by or "", "expires_on": a.expires_on or ""}
            if a.value:
                pl["value"] = json.loads(a.value)
            return send("memory.supersede", pl, 20)
        return send("memory.retire", {"id": a.id, "reason": a.reason}, 20)

    if a.area == "register":
        from register import Register, OPEN
        if a.action == "list":
            for it in sorted(Register(TEAM).items().values(), key=lambda i: i["id"]):
                if (a.all or it["status"] in OPEN) and (not a.mine or it["owner"] == BOT):
                    print(f"{it['id']} [{it['status']}] {it['title']} | owner {it['owner']} | due {it.get('due') or '-'} | "
                          f"topic {it['topic_key']} | evidence {', '.join(it.get('evidence', [])) or '-'}")
            return 0
        if a.action == "raise":
            return send("register.raise", {"topic_key": a.topic_key, "title": a.title, "type": a.type, "owner": a.owner,
                                           "due": a.due or "", "summary": a.summary or "", "evidence": evidence(a.evidence)}, 20)
        if a.action == "update":
            return send("register.update", {"id": a.id, "summary": a.summary, "status": a.status, "due": a.due,
                                            "evidence": evidence(a.evidence), "note": a.note or ""}, 20)
        if a.action == "handoff":
            return send("register.handoff", {"id": a.id, "to": a.to, "reason": a.reason, "due": a.due or "", "evidence": evidence(a.evidence)}, 20)
        if a.action == "pickup":
            return send("register.pickup", {"id": a.id}, 20)
        if a.action == "review":
            run = TEAM / "forecast" / "runs" / a.run_id
            if not run.is_dir():
                print(json.dumps({"ok": False, "reason": f"no forecast run {a.run_id}"}))
                return 1
            files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(run.iterdir())
                     if p.is_file() and p.suffix in (".csv", ".json", ".xlsx", ".md")}
            return send("register.review", {"id": a.id, "run_id": a.run_id, "files": files, "result": a.result, "notes": a.notes or ""}, 20)
        return send("register.close", {"id": a.id, "note": a.note, "status": a.status}, 20)

    if a.area == "forecast":
        if a.action == "status":
            f = TEAM / "forecast" / "state.json"
            print(f.read_text(encoding="utf-8") if f.exists() else json.dumps({"state": "no forecast yet"}))
            return 0
        return send("forecast.refresh", {}, 180)
    return send("briefing.ready", {"run_id": a.run_id}, 90)


if __name__ == "__main__":
    sys.exit(main())
