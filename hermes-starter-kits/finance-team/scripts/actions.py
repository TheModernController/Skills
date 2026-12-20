#!/usr/bin/env python3
"""Cash-Flow Analyst: raise and list actions for the Personal Assistant.

The bot raises actions through this script instead of editing the outbox by hand, so each
action gets the next free ID and a real timestamp from the clock (in the container's
timezone, set by KIT_TIMEZONE).

  actions.py list
  actions.py raise --summary "..." --owner "Controller / AR" --due 2026-12-04 --evidence "runs/<run-id>/weekly-values.csv"
  actions.py update C-1 --summary "..." [--evidence "..."] [--due ...]     (same issue, new information)

Before raising, list the open actions. If one already covers the same issue, update it
instead of raising a duplicate.
"""
import argparse
import csv
import sys
from datetime import date, datetime
from pathlib import Path

FIELDS = ["action_id", "raised_by", "raised_at", "summary", "suggested_owner", "due", "evidence", "status", "updated_at"]


def read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})
    tmp.replace(path)


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workspace", default="/workspace/analyst")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    r = sub.add_parser("raise")
    r.add_argument("--summary", required=True)
    r.add_argument("--owner", required=True)
    r.add_argument("--due", required=True, help="YYYY-MM-DD")
    r.add_argument("--evidence", required=True)
    u = sub.add_parser("update")
    u.add_argument("action_id")
    u.add_argument("--summary")
    u.add_argument("--owner")
    u.add_argument("--due")
    u.add_argument("--evidence")
    args = ap.parse_args(argv)

    path = Path(args.workspace) / "outbox" / "actions.csv"
    rows = read(path)

    if args.cmd == "list":
        open_rows = [x for x in rows if x.get("status", "open") == "open"]
        if not open_rows:
            print("No open actions.")
        for x in open_rows:
            print(f"{x['action_id']}  due {x['due']}  owner {x['suggested_owner']}  raised {x['raised_at']}\n    {x['summary']}")
        return 0

    due = getattr(args, "due", None)
    if due:
        try:
            date.fromisoformat(due)
        except ValueError:
            sys.exit(f"--due must be YYYY-MM-DD, not '{due}'")

    if args.cmd == "raise":
        nums = [int(x["action_id"][2:]) for x in rows if x["action_id"].startswith("C-") and x["action_id"][2:].isdigit()]
        aid = f"C-{max(nums, default=0) + 1}"
        rows.append({"action_id": aid, "raised_by": "Cash-Flow Analyst", "raised_at": now(), "summary": args.summary,
                     "suggested_owner": args.owner, "due": args.due, "evidence": args.evidence, "status": "open", "updated_at": ""})
        write(path, rows)
        print(f"Raised {aid} at {rows[-1]['raised_at']}.")
        return 0

    match = [x for x in rows if x["action_id"] == args.action_id]
    if not match:
        sys.exit(f"{args.action_id} not found; list the actions first")
    for field, value in (("summary", args.summary), ("suggested_owner", args.owner), ("due", args.due), ("evidence", args.evidence)):
        if value:
            match[0][field] = value
    match[0]["updated_at"] = now()
    write(path, rows)
    print(f"Updated {args.action_id} at {match[0]['updated_at']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
