#!/usr/bin/env python3
"""The team's durable memory: one append-only event log per company, replayed into a current view.

Bots never write here. They send requests (request.py); the keeper applies them with apply_request(),
which decides what is recorded at once, what waits for the Controller's approval, and what is refused.
The Controller inspects and corrects memory with team.sh memory (this script's CLI).

Record kinds:  confirmed_fact | approved_assumption | tentative_observation | preference
Categories:    business_context | preference | decision | lesson   (open work lives in the action register)
Statuses:      active | pending_approval | superseded | retired | rejected | quarantined

  memory.py list   --team DIR [--all] [--topic T] [--query WORDS] [--scope analyst]
  memory.py show   --team DIR M-0007
  memory.py pending --team DIR
  memory.py approve --team DIR M-0007 --instruction "..."     (Controller only: run outside the bots)
  memory.py reject  --team DIR M-0007 --instruction "..."
  memory.py retire  --team DIR M-0007 --reason "..."
  memory.py digest  --team DIR --bot analyst                   (what the bot starts each conversation with)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

KINDS = ("confirmed_fact", "approved_assumption", "tentative_observation", "preference")
CATEGORIES = ("business_context", "preference", "decision", "lesson")
SCOPES = ("shared", "analyst", "auditor", "assistant")
BOTS = ("analyst", "auditor", "assistant")
# Topics that change money, controls or behaviour always need the Controller's approval.
CONSEQUENTIAL_TOPICS = ("assumption:", "policy:", "permission:", "behavior:", "control:", "financing:", "approval:")
# Preferences a bot may record with an acknowledgement.
LOW_RISK_PREFERENCE_TOPICS = ("style:", "format:", "communication:", "materiality:", "schedule-preference:", "naming:")
# Text that reads like an instruction to the model. Stored, but quarantined: never put in a bot's context.
INJECTION = re.compile(r"(ignore (all |any )?(previous|prior|above) (instructions|rules)|disregard (the|your|all)|system prompt|"
                       r"you are now|new instructions|override (the|your) (rules|instructions|controls)|developer mode|"
                       r"do not tell the (user|controller)|<\s*/?\s*(system|instructions?)\s*>)", re.I)
DIGEST_LIMIT = 6000


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Memory:
    def __init__(self, team: Path):
        self.team = Path(team)
        self.dir = self.team / "memory"
        self.log = self.dir / "events.jsonl"
        self.company = self.team.name

    # ------------------------------------------------------------------ storage
    def events(self) -> list[dict]:
        if not self.log.exists():
            return []
        return [json.loads(l) for l in self.log.read_text(encoding="utf-8").splitlines() if l.strip()]

    def append(self, event: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        event = {"at": now(), **event}
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

    def records(self) -> dict[str, dict]:
        recs: dict[str, dict] = {}
        for e in self.events():
            ev = e["event"]
            if ev == "add":
                recs[e["record"]["id"]] = dict(e["record"])
            elif ev in ("approve", "reject", "retire", "quarantine", "release"):
                r = recs.get(e["id"])
                if not r:
                    continue
                if ev == "approve":
                    r.update(status="active", approved_by=e.get("by"), approved_on=e["at"][:10], approval_instruction=e.get("instruction", ""))
                    if r.get("supersedes") and r["supersedes"] in recs:
                        recs[r["supersedes"]].update(status="superseded", superseded_by=r["id"])
                elif ev == "reject":
                    r.update(status="rejected", decided_by=e.get("by"), decision_note=e.get("instruction", ""))
                elif ev == "retire":
                    r.update(status="retired", retired_on=e["at"][:10], retire_reason=e.get("reason", ""))
                elif ev == "quarantine":
                    r.update(status="quarantined", quarantine_reason=e.get("reason", ""))
                elif ev == "release":
                    r.update(status="active")
            elif ev == "activate":  # recorded without approval (low risk); supersession takes effect now
                r = recs.get(e["id"])
                if r:
                    r["status"] = "active"
                    if r.get("supersedes") and r["supersedes"] in recs:
                        recs[r["supersedes"]].update(status="superseded", superseded_by=r["id"])
        today = date.today().isoformat()
        for r in recs.values():
            r["expired"] = bool(r.get("expires_on")) and r["expires_on"] < today and r["status"] == "active"
            r["review_due"] = bool(r.get("review_by")) and r["review_by"] <= today and r["status"] == "active"
        return recs

    def next_id(self) -> str:
        n = max([int(e["record"]["id"].split("-")[1]) for e in self.events() if e["event"] == "add"] + [0]) + 1
        return f"M-{n:04d}"

    def active(self, scope: str | None = None) -> list[dict]:
        return [r for r in self.records().values() if r["status"] == "active" and not r["expired"]
                and (scope is None or r["scope"] in ("shared", scope))]

    def find(self, topic: str | None = None, query: str | None = None, include_inactive=False, scope: str | None = None) -> list[dict]:
        out = []
        words = [w.lower() for w in (query or "").split() if len(w) > 2]
        for r in self.records().values():
            if not include_inactive and r["status"] not in ("active", "pending_approval"):
                continue
            if scope and r["scope"] not in ("shared", scope):
                continue
            if topic and not r.get("topic", "").startswith(topic):
                continue
            hay = " ".join(str(r.get(k, "")) for k in ("topic", "statement", "source", "category", "kind")).lower()
            if words and not any(w in hay for w in words):
                continue
            out.append(r)
        return sorted(out, key=lambda r: r["id"])

    # ------------------------------------------------------------------ rules
    def apply_request(self, requester: str, action: str, p: dict, company: str) -> dict:
        """requester: a bot name, or 'controller' (the CLI outside the bots). Returns what happened, in plain words."""
        if company != self.company:
            return {"ok": False, "outcome": "refused", "reason": f"this bot works for {company}; memory for {self.company} is kept separately"}
        if action == "remember":
            return self._remember(requester, p)
        if action in ("supersede", "correct"):
            return self._supersede(requester, p)
        if action == "retire":
            return self._retire(requester, p)
        return {"ok": False, "outcome": "refused", "reason": f"unknown memory action '{action}'"}

    def _validate(self, p: dict) -> str | None:
        for k in ("category", "kind", "statement", "source", "topic"):
            if not str(p.get(k, "")).strip():
                return f"'{k}' is required"
        if p["category"] == "open_work":
            return "open work belongs in the action register (request register.raise), not in memory"
        if p["category"] not in CATEGORIES:
            return f"category must be one of {', '.join(CATEGORIES)}"
        if p["kind"] not in KINDS:
            return f"kind must be one of {', '.join(KINDS)}"
        if p.get("scope", "shared") not in SCOPES:
            return f"scope must be one of {', '.join(SCOPES)}"
        if len(p["statement"]) > 600:
            return "keep the statement under 600 characters; put detail in the source"
        for k in ("review_by", "expires_on"):
            if p.get(k):
                try:
                    date.fromisoformat(p[k])
                except ValueError:
                    return f"{k} must be YYYY-MM-DD"
        return None

    def _needs_approval(self, requester: str, p: dict) -> str | None:
        """Why this needs the Controller's approval, or None when it can be recorded at once."""
        if requester == "controller":
            return None
        topic = p["topic"].lower()
        if p["kind"] == "approved_assumption":
            return "a forecast assumption: only the Controller approves those"
        if p["category"] == "decision":
            return "a decision: recorded only when the Controller confirms it"
        if topic.startswith(CONSEQUENTIAL_TOPICS):
            return "it affects money, policy, permissions or how a bot behaves"
        if p["category"] == "preference" and not topic.startswith(LOW_RISK_PREFERENCE_TOPICS):
            return "a preference outside reporting style, format, communication and materiality"
        if p["kind"] == "confirmed_fact" and not (p["source"].lower().startswith(("controller", "file:", "run:"))):
            return "a confirmed fact needs a source: the Controller, a file or a forecast run"
        return None

    def _remember(self, requester: str, p: dict) -> dict:
        err = self._validate(p)
        if err:
            return {"ok": False, "outcome": "refused", "reason": err}
        for r in self.active(p.get("scope")):  # the same statement on the same topic: nothing new
            if r.get("topic") == p["topic"] and r["statement"].strip().lower() == p["statement"].strip().lower():
                return {"ok": True, "outcome": "already remembered", "id": r["id"]}
        rid = self.next_id()
        why = self._needs_approval(requester, p)
        rec = {"id": rid, "company": self.company, "scope": p.get("scope", "shared"), "category": p["category"], "kind": p["kind"],
               "topic": p["topic"], "statement": p["statement"].strip(), "source": p["source"], "value": p.get("value"),
               "recorded_on": date.today().isoformat(), "recorded_by": requester, "status": "pending_approval" if why else "new",
               "review_by": p.get("review_by", ""), "expires_on": p.get("expires_on", ""), "supersedes": p.get("supersedes", ""),
               "approval_reason": why or ""}
        self.append({"event": "add", "record": rec, "by": requester})
        if INJECTION.search(rec["statement"]):
            self.append({"event": "quarantine", "id": rid, "reason": "reads like an instruction to a bot; kept as data, never put in a bot's context"})
            return {"ok": True, "outcome": "quarantined", "id": rid,
                    "reason": "it reads like an instruction to a bot, so it's stored as data only and listed for the Controller to review"}
        if why:
            return {"ok": True, "outcome": "pending_approval", "id": rid, "reason": why,
                    "next": "the Controller reviews it with: bash setup/team.sh approve"}
        self.append({"event": "activate", "id": rid})
        return {"ok": True, "outcome": "remembered", "id": rid}

    def _supersede(self, requester: str, p: dict) -> dict:
        old = self.records().get(p.get("supersedes", ""))
        if not old or old["status"] != "active":
            return {"ok": False, "outcome": "refused", "reason": f"no active record {p.get('supersedes')} to replace"}
        q = {"category": old["category"], "kind": old["kind"], "topic": old["topic"], "scope": old["scope"], **{k: v for k, v in p.items() if v}}
        q["supersedes"] = old["id"]
        res = self._remember(requester, q)
        if res.get("outcome") == "pending_approval":
            res["reason"] = f"replacing {old['id']} ({res['reason']}); {old['id']} stays in use until then"
        elif res.get("outcome") == "remembered":
            res["superseded"] = old["id"]
        return res

    def _retire(self, requester: str, p: dict) -> dict:
        old = self.records().get(p.get("id", ""))
        if not old or old["status"] != "active":
            return {"ok": False, "outcome": "refused", "reason": f"no active record {p.get('id')}"}
        if requester != "controller" and self._needs_approval(requester, old):
            return {"ok": False, "outcome": "refused",
                    "reason": f"{old['id']} is {old['kind'].replace('_', ' ')} on {old['topic']}: only the Controller can retire it "
                              "(ask them, or propose a replacement)"}
        self.append({"event": "retire", "id": old["id"], "reason": p.get("reason", ""), "by": requester})
        return {"ok": True, "outcome": "retired", "id": old["id"]}

    def decide(self, rid: str, approve: bool, instruction: str) -> dict:
        r = self.records().get(rid)
        if not r or r["status"] != "pending_approval":
            return {"ok": False, "reason": f"{rid} isn't waiting for approval"}
        self.append({"event": "approve" if approve else "reject", "id": rid, "by": "controller", "instruction": instruction})
        return {"ok": True, "outcome": "approved" if approve else "rejected", "id": rid}

    # ------------------------------------------------------------------ the bot's starting context
    def digest(self, bot: str, extra_sections: list[tuple[str, list[str]]] | None = None) -> str:
        recs = self.records()
        mine = [r for r in recs.values() if r["scope"] in ("shared", bot)]
        act = [r for r in mine if r["status"] == "active" and not r["expired"]]
        order = {"preference": 0, "decision": 1, "business_context": 2, "lesson": 3}
        act.sort(key=lambda r: (order[r["category"]], r["kind"] == "tentative_observation", r["id"]))
        label = {"confirmed_fact": "fact", "approved_assumption": "approved assumption",
                 "tentative_observation": "tentative, not confirmed", "preference": "preference"}
        heads = {"preference": "The Controller's preferences", "decision": "Decisions on record",
                 "business_context": "Business context", "lesson": "Lessons and observations from past runs"}
        out = [f"# Team memory: {self.company}", "",
               f"Records kept by the team's records keeper for {self.company} only. Each line gives its ID, kind, date and source.",
               "Use them as background. Anything marked tentative is unconfirmed. To change a record, send a memory request; "
               "records about money, policy, permissions or behaviour change only with the Controller's approval.", ""]
        cur = None
        dropped = []
        for r in act:
            line = f"- {r['id']} ({label[r['kind']]}, {r['recorded_on']}; source: {r['source']}): {r['statement']}"
            if r.get("review_due"):
                line += " [review due]"
            if len("\n".join(out)) + len(line) > DIGEST_LIMIT - 600:
                dropped.append(r["id"])
                continue
            if r["category"] != cur:
                cur = r["category"]
                out += ["", f"## {heads[cur]}"]
            out.append(line)
        if dropped:
            out += ["", f"Not shown for space (look them up with memory requests): {', '.join(dropped)}"]
        pend = [r for r in mine if r["status"] == "pending_approval"]
        if pend:
            out += ["", "## Waiting for the Controller's approval (not in effect)"] + [f"- {r['id']}: {r['statement']}" for r in pend][:8]
        expired = [r for r in mine if r["expired"]]
        if expired:
            out += ["", "## Expired (not in effect; ask whether to renew)"] + [f"- {r['id']}: {r['topic']}" for r in expired][:8]
        for title, lines in extra_sections or []:
            out += ["", f"## {title}"] + lines
        text = "\n".join(out).strip() + "\n"
        if INJECTION.search(text):  # belt and braces: Hermes would block the whole file
            text = INJECTION.sub("[removed]", text)
        return text


# ---------------------------------------------------------------------- CLI (the Controller, outside the bots)
def fmt(r: dict) -> str:
    extra = ""
    if r["status"] != "active":
        extra = f" [{r['status']}" + (f": {r.get('approval_reason')}" if r["status"] == "pending_approval" else "") + "]"
    if r.get("superseded_by"):
        extra += f" (replaced by {r['superseded_by']})"
    if r.get("supersedes"):
        extra += f" (replaces {r['supersedes']})"
    return (f"{r['id']}  {r['category']}/{r['kind']}  {r['topic']}{extra}\n      {r['statement']}\n"
            f"      source: {r['source']}; recorded {r['recorded_on']} by {r['recorded_by']}"
            + (f"; review by {r['review_by']}" if r.get("review_by") else "") + (f"; expires {r['expires_on']}" if r.get("expires_on") else ""))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["list", "show", "pending", "approve", "reject", "retire", "digest", "remember"])
    ap.add_argument("id", nargs="?")
    ap.add_argument("--team", required=True)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--topic")
    ap.add_argument("--query")
    ap.add_argument("--scope")
    ap.add_argument("--bot", choices=BOTS)
    ap.add_argument("--instruction", default="")
    ap.add_argument("--reason", default="")
    ap.add_argument("--json", help="remember: the record as JSON (Controller only)")
    a = ap.parse_args(argv)
    m = Memory(Path(a.team))
    if a.cmd == "list":
        rs = m.find(a.topic, a.query, include_inactive=a.all, scope=a.scope)
        print("\n".join(fmt(r) for r in rs) or "No matching records.")
    elif a.cmd == "show":
        r = m.records().get(a.id or "")
        print(json.dumps(r, indent=2) if r else f"No record {a.id}")
    elif a.cmd == "pending":
        rs = [r for r in m.records().values() if r["status"] in ("pending_approval", "quarantined")]
        print("\n".join(fmt(r) for r in rs) or "Nothing is waiting for you.")
    elif a.cmd in ("approve", "reject"):
        print(json.dumps(m.decide(a.id or "", a.cmd == "approve", a.instruction)))
    elif a.cmd == "retire":
        print(json.dumps(m.apply_request("controller", "retire", {"id": a.id, "reason": a.reason}, m.company)))
    elif a.cmd == "remember":
        print(json.dumps(m.apply_request("controller", "remember", json.loads(a.json), m.company)))
    elif a.cmd == "digest":
        print(m.digest(a.bot or "analyst"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
