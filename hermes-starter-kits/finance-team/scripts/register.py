#!/usr/bin/env python3
"""The team's shared action register: one item per issue, with explicit handoffs.

Bots never edit it. They send requests (request.py); the keeper applies them with apply_request(),
which enforces the rules below. The Controller can do anything from the CLI, outside the bots.

  - One item per issue: an item's topic_key (for example ap:CP-20418 or cash:low-point:2027-01) is unique
    among open items. Raising the same topic again updates the existing item.
  - Only the owner or the Controller closes an item. A bot can't close an item owned by a person.
  - A handoff names who it goes to, why, the evidence and a due date. An item can be handed off at most
    3 times and never straight back to the bot that just sent it; after that it goes to the Controller.
  - Bots talk to each other only through items. Another bot's conclusion is context, not independent evidence.
  - A review names the exact forecast run and file checksums it looked at.
  - Nothing in the register changes a forecast, closes a close task or authorizes anything by itself.

  register.py list  --team DIR [--all] [--owner NAME]
  register.py show  --team DIR R-001
  register.py close --team DIR R-001 --note "..."          (the Controller)
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

BOTS = ("analyst", "auditor", "assistant")
TYPES = ("cash_concern", "finding", "review", "task", "follow_up", "opportunity", "question")
OPEN = ("open", "in_progress", "waiting")
MAX_HANDOFFS = 3


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Register:
    def __init__(self, team: Path):
        self.team = Path(team)
        self.dir = self.team / "register"
        self.log = self.dir / "events.jsonl"
        self.company = self.team.name

    def events(self) -> list[dict]:
        if not self.log.exists():
            return []
        return [json.loads(l) for l in self.log.read_text(encoding="utf-8").splitlines() if l.strip()]

    def append(self, e: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": now(), **e}, ensure_ascii=False) + "\n")

    def items(self) -> dict[str, dict]:
        items: dict[str, dict] = {}
        for e in self.events():
            if e["event"] == "raise":
                it = dict(e["item"])
                it.update(history=[{"at": e["at"], "by": e["by"], "what": "raised"}], handoffs=[], picked_up=[], reviews=[])
                items[it["id"]] = it
                continue
            it = items.get(e.get("id", ""))
            if not it:
                continue
            it["updated_at"] = e["at"]
            if e["event"] == "update":
                for k, v in e["changes"].items():
                    if k == "evidence":
                        it["evidence"] = it.get("evidence", []) + [x for x in v if x not in it.get("evidence", [])]
                    else:
                        it[k] = v
                it["history"].append({"at": e["at"], "by": e["by"], "what": e.get("note") or "updated: " + ", ".join(e["changes"])})
            elif e["event"] == "handoff":
                it["handoffs"].append(e["handoff"])
                it["owner"] = e["handoff"]["to"]
                if e["handoff"].get("due"):
                    it["due"] = e["handoff"]["due"]
                it["status"] = "open"
                it["history"].append({"at": e["at"], "by": e["by"], "what": f"handed to {e['handoff']['to']}: {e['handoff']['reason']}"})
            elif e["event"] == "pickup":
                it["picked_up"].append({"by": e["by"], "at": e["at"]})
                it["history"].append({"at": e["at"], "by": e["by"], "what": "picked up"})
            elif e["event"] == "review":
                it["reviews"].append(e["review"])
                it["history"].append({"at": e["at"], "by": e["by"], "what": f"reviewed run {e['review']['run_id']}: {e['review']['result']}"})
            elif e["event"] == "close":
                it["status"] = e["status"]
                it["history"].append({"at": e["at"], "by": e["by"], "what": f"{e['status']}: {e.get('note', '')}"})
        return items

    def next_id(self) -> str:
        n = max([int(e["item"]["id"].split("-")[1]) for e in self.events() if e["event"] == "raise"] + [0]) + 1
        return f"R-{n:03d}"

    def open_by_topic(self, topic: str) -> dict | None:
        return next((i for i in self.items().values() if i["topic_key"] == topic and i["status"] in OPEN), None)

    # ------------------------------------------------------------------ rules
    def apply_request(self, requester: str, action: str, p: dict, company: str) -> dict:
        if company != self.company:
            return {"ok": False, "outcome": "refused", "reason": f"this bot works for {company}; {self.company}'s register is separate"}
        fn = {"raise": self._raise, "update": self._update, "handoff": self._handoff, "pickup": self._pickup,
              "review": self._review, "close": self._close}.get(action)
        if not fn:
            return {"ok": False, "outcome": "refused", "reason": f"unknown register action '{action}'"}
        return fn(requester, p)

    def _raise(self, by: str, p: dict) -> dict:
        for k in ("topic_key", "title", "type", "owner"):
            if not str(p.get(k, "")).strip():
                return {"ok": False, "outcome": "refused", "reason": f"'{k}' is required"}
        if p["type"] not in TYPES:
            return {"ok": False, "outcome": "refused", "reason": f"type must be one of {', '.join(TYPES)}"}
        if p.get("due"):
            try:
                date.fromisoformat(p["due"])
            except ValueError:
                return {"ok": False, "outcome": "refused", "reason": "due must be YYYY-MM-DD"}
        existing = self.open_by_topic(p["topic_key"])
        if existing:  # the same issue: update it instead of a duplicate
            changes = {k: p[k] for k in ("summary", "due") if p.get(k) and p[k] != existing.get(k)}
            if p.get("evidence"):
                changes["evidence"] = p["evidence"]
            if changes:
                self.append({"event": "update", "id": existing["id"], "by": by, "changes": changes,
                             "note": f"raised again by {by}; merged into the existing item"})
            return {"ok": True, "outcome": "updated existing item", "id": existing["id"]}
        rid = self.next_id()
        item = {"id": rid, "company": self.company, "topic_key": p["topic_key"], "title": p["title"], "type": p["type"],
                "summary": p.get("summary", ""), "raised_by": by, "owner": p["owner"], "status": "open", "due": p.get("due", ""),
                "evidence": p.get("evidence", []), "created_at": now(), "updated_at": now()}
        self.append({"event": "raise", "item": item, "by": by})
        return {"ok": True, "outcome": "raised", "id": rid}

    def _get(self, p: dict) -> dict | None:
        return self.items().get(p.get("id", "")) or (self.open_by_topic(p["topic_key"]) if p.get("topic_key") else None)

    def _update(self, by: str, p: dict) -> dict:
        it = self._get(p)
        if not it:
            return {"ok": False, "outcome": "refused", "reason": "no such item"}
        if it["status"] not in OPEN:
            return {"ok": False, "outcome": "refused", "reason": f"{it['id']} is {it['status']}; raise a new item if the issue is back"}
        changes = {k: p[k] for k in ("summary", "due", "evidence") if p.get(k)}
        if p.get("status"):
            if p["status"] not in ("open", "in_progress", "waiting"):
                return {"ok": False, "outcome": "refused", "reason": "use close to finish an item"}
            if by != "controller" and it["owner"] != by:
                return {"ok": False, "outcome": "refused", "reason": f"only the owner ({it['owner']}) changes its status"}
            changes["status"] = p["status"]
        if not changes:
            return {"ok": True, "outcome": "nothing to change", "id": it["id"]}
        self.append({"event": "update", "id": it["id"], "by": by, "changes": changes, "note": p.get("note", "")})
        return {"ok": True, "outcome": "updated", "id": it["id"]}

    def _handoff(self, by: str, p: dict) -> dict:
        it = self._get(p)
        if not it:
            return {"ok": False, "outcome": "refused", "reason": "no such item"}
        to, reason = str(p.get("to", "")).strip(), str(p.get("reason", "")).strip()
        if not to or not reason:
            return {"ok": False, "outcome": "refused", "reason": "a handoff needs 'to' and 'reason'"}
        if it["status"] not in OPEN:
            return {"ok": False, "outcome": "refused", "reason": f"{it['id']} is {it['status']}"}
        if by != "controller" and it["owner"] != by:
            return {"ok": False, "outcome": "refused", "reason": f"only the owner ({it['owner']}) hands it on"}
        if to == by:
            return {"ok": False, "outcome": "refused", "reason": "it's already yours"}
        last = it["handoffs"][-1] if it["handoffs"] else None
        if by != "controller" and last and last["from"] == to:
            return {"ok": False, "outcome": "refused",
                    "reason": f"{to} just handed it to you; it can't go straight back. Hand it to the Controller if you disagree"}
        if by != "controller" and to != "Controller" and len(it["handoffs"]) >= MAX_HANDOFFS:
            return {"ok": False, "outcome": "refused", "reason": f"{it['id']} has been handed on {MAX_HANDOFFS} times; it goes to the Controller now"}
        if by != "controller" and to in BOTS and not p.get("evidence") and not it.get("evidence"):
            return {"ok": False, "outcome": "refused", "reason": "a handoff to another bot needs evidence (a file or run)"}
        h = {"from": by, "to": to, "reason": reason, "due": p.get("due", ""), "evidence": p.get("evidence", []), "at": now()}
        self.append({"event": "handoff", "id": it["id"], "by": by, "handoff": h})
        if p.get("evidence"):
            self.append({"event": "update", "id": it["id"], "by": by, "changes": {"evidence": p["evidence"]}, "note": "evidence for the handoff"})
        return {"ok": True, "outcome": "handed off", "id": it["id"], "to": to}

    def _pickup(self, by: str, p: dict) -> dict:
        it = self._get(p)
        if not it:
            return {"ok": False, "outcome": "refused", "reason": "no such item"}
        if it["owner"] != by:
            return {"ok": False, "outcome": "refused", "reason": f"{it['id']} belongs to {it['owner']}"}
        since = it["handoffs"][-1]["at"] if it["handoffs"] else it["created_at"]
        if any(x["by"] == by and x["at"] >= since for x in it["picked_up"]):
            return {"ok": True, "outcome": "already picked up", "id": it["id"]}
        self.append({"event": "pickup", "id": it["id"], "by": by})
        return {"ok": True, "outcome": "picked up", "id": it["id"], "due": it.get("due", "")}

    def _review(self, by: str, p: dict) -> dict:
        it = self._get(p)
        if not it:
            return {"ok": False, "outcome": "refused", "reason": "no such item"}
        if it["raised_by"] == by and it["type"] == "review":
            return {"ok": False, "outcome": "refused", "reason": "a bot doesn't review its own review"}
        for k in ("run_id", "files", "result"):
            if not p.get(k):
                return {"ok": False, "outcome": "refused", "reason": f"a review needs '{k}' (the exact run and file checksums reviewed)"}
        rv = {"by": by, "run_id": p["run_id"], "files": p["files"], "result": p["result"], "notes": p.get("notes", ""), "at": now()}
        self.append({"event": "review", "id": it["id"], "by": by, "review": rv})
        return {"ok": True, "outcome": "review recorded", "id": it["id"], "run_id": p["run_id"]}

    def _close(self, by: str, p: dict) -> dict:
        it = self._get(p)
        if not it:
            return {"ok": False, "outcome": "refused", "reason": "no such item"}
        status = p.get("status", "done")
        if status not in ("done", "cancelled"):
            return {"ok": False, "outcome": "refused", "reason": "status must be done or cancelled"}
        if by != "controller" and it["owner"] != by:
            return {"ok": False, "outcome": "refused", "reason": f"only the owner ({it['owner']}) or the Controller closes it"}
        self.append({"event": "close", "id": it["id"], "by": by, "status": status, "note": p.get("note", "")})
        return {"ok": True, "outcome": status, "id": it["id"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["list", "show", "close"])
    ap.add_argument("id", nargs="?")
    ap.add_argument("--team", required=True)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--owner")
    ap.add_argument("--note", default="")
    a = ap.parse_args(argv)
    r = Register(Path(a.team))
    if a.cmd == "list":
        for it in sorted(r.items().values(), key=lambda i: i["id"]):
            if (a.all or it["status"] in OPEN) and (not a.owner or it["owner"] == a.owner):
                print(f"{it['id']}  [{it['status']}] {it['title']}  owner: {it['owner']}  due: {it.get('due') or '-'}  ({it['topic_key']})")
    elif a.cmd == "show":
        print(json.dumps(r.items().get(a.id or ""), indent=2))
    elif a.cmd == "close":
        print(json.dumps(r.apply_request("controller", "close", {"id": a.id, "note": a.note}, r.company)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
