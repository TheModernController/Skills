#!/usr/bin/env python3
"""For the Controller, not the bots: approve or reject a proposed assumption.

Run this yourself, outside the bot containers. The bots mount the approvals
folder read-only, so they cannot approve their own proposals. Standard library only.

  python3 approve_assumption.py --kit . approve P-0001 --by "Controller" --instruction "Approved: use 14 days for Brackenholt"
  python3 approve_assumption.py --kit . reject  P-0001 --by "Controller" --instruction "Keep the due date"

You can also edit approvals/assumption-register.csv in Excel: add a row with the
next version number, status 'approved', your name, the date and your instruction.
"""
import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def read(path):
    with path.open(newline="", encoding="utf-8-sig") as f:
        r = csv.DictReader(f)
        return r.fieldnames, list(r)


def write(path, fields, rows):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kit", default=".", help="the finance-team folder")
    ap.add_argument("--timezone", default="America/Chicago")
    ap.add_argument("decision", choices=["approve", "reject"])
    ap.add_argument("proposal_id")
    ap.add_argument("--by", required=True)
    ap.add_argument("--instruction", required=True, help="your decision in your own words; it is recorded verbatim")
    args = ap.parse_args(argv)

    kit = Path(args.kit)
    reg_path = kit / "approvals" / "assumption-register.csv"
    log_path = kit / "approvals" / "approval-log.csv"
    prop_path = kit / "work" / "analyst" / "proposals" / "assumption-proposals.csv"
    now = datetime.now(ZoneInfo(args.timezone))

    pf, props = read(prop_path)
    match = [p for p in props if p["proposal_id"] == args.proposal_id]
    if not match:
        sys.exit(f"{args.proposal_id} not found in {prop_path}")
    p = match[0]
    if p["status"] != "proposed":
        sys.exit(f"{args.proposal_id} is already {p['status']}")

    rf, reg = read(reg_path)
    version = "1"
    if args.decision == "approve":
        aid = p["assumption_id"]
        if aid == "NEW":
            nums = [int(r["assumption_id"].split("-")[1]) for r in reg if r["assumption_id"].startswith("A-")]
            aid = f"A-{max(nums, default=0) + 1:02d}"
            prev, basis = "", p["reason"]
        else:
            versions = [r for r in reg if r["assumption_id"] == aid]
            prev = max(int(r["version"]) for r in versions)
            version, basis = str(prev + 1), p["reason"]
        reg.append({"assumption_id": aid, "version": version, "parameter": p["parameter"], "value": p["value"],
                    "description": p["description"], "basis": basis, "status": "approved", "approved_by": args.by,
                    "approved_on": now.date().isoformat(), "approval_instruction": args.instruction,
                    "supersedes_version": str(prev) if prev else ""})
        write(reg_path, rf, reg)
        p["assumption_id"] = aid
    p["status"] = "approved" if args.decision == "approve" else "rejected"
    write(prop_path, pf, props)

    lf, log = read(log_path)
    log.append({"logged_at": now.isoformat(timespec="seconds"), "item_type": "assumption", "item_id": p["assumption_id"],
                "version": version if args.decision == "approve" else "", "decision": p["status"],
                "decided_by": args.by, "instruction": args.instruction})
    write(log_path, lf, log)
    print(f"{args.proposal_id}: {p['status']} by {args.by}. Logged in {log_path}.")


if __name__ == "__main__":
    main()
