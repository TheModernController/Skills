#!/usr/bin/env python3
"""Cash-Flow Analyst: list approved assumptions and record PROPOSED changes.

A proposal is never used by the forecast. It becomes effective only after the
Controller approves it with approve_assumption.py, which the bot cannot run:
the approvals folder is mounted read-only into the bot's container.

  assumptions.py list
  assumptions.py propose --assumption A-01 --value 14 --reason "..." --requested-by "Controller, in chat"
  assumptions.py propose --new --parameter "..." --value "..." --description "..." --reason "..."
"""
import argparse
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path

FIELDS = ["proposal_id", "proposed_at", "assumption_id", "parameter", "value", "description", "reason",
          "requested_by", "proposed_by", "status"]


def read(path: Path):
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def latest_approved(register):
    out = {}
    for r in register:
        if r["status"].strip().lower() == "approved":
            if r["assumption_id"] not in out or int(r["version"]) > int(out[r["assumption_id"]]["version"]):
                out[r["assumption_id"]] = r
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--approvals", default="/workspace/approvals")
    ap.add_argument("--workspace", default="/workspace/analyst")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("propose")
    p.add_argument("--assumption", help="existing assumption ID to change")
    p.add_argument("--new", action="store_true", help="propose a new assumption")
    p.add_argument("--parameter")
    p.add_argument("--value", required=True)
    p.add_argument("--description", default="")
    p.add_argument("--reason", required=True)
    p.add_argument("--requested-by", default="")
    args = ap.parse_args(argv)

    approved = latest_approved(read(Path(args.approvals) / "assumption-register.csv"))
    prop_path = Path(args.workspace) / "proposals" / "assumption-proposals.csv"
    proposals = read(prop_path)

    if args.cmd == "list":
        print("APPROVED (used by the forecast):")
        for aid in sorted(approved):
            a = approved[aid]
            print(f"  {aid} v{a['version']}  {a['parameter']} = {a['value']}  (approved by {a['approved_by']} on {a['approved_on']})")
        pending = [x for x in proposals if x["status"] == "proposed"]
        print("PROPOSED (NOT used until approved):" if pending else "PROPOSED: none")
        for x in pending:
            print(f"  {x['proposal_id']}  {x['assumption_id']} {x['parameter']} = {x['value']}  reason: {x['reason']}")
        return 0

    if bool(args.assumption) == bool(args.new):
        sys.exit("give exactly one of --assumption ID or --new")
    if args.assumption:
        if args.assumption not in approved:
            sys.exit(f"{args.assumption} is not an approved assumption")
        base = approved[args.assumption]
        # The approved description describes the OLD value, so it is never reused for a change:
        # an approval copies this description into the register.
        aid, param = args.assumption, base["parameter"]
        desc = args.description or f"{param} changes from {base['value']} to {args.value} (was: {base['description']})"
    else:
        if not args.parameter or not args.description:
            sys.exit("--new needs --parameter and --description")
        aid, param, desc = "NEW", args.parameter, args.description

    pid = f"P-{len(proposals) + 1:04d}"
    row = {"proposal_id": pid, "proposed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "assumption_id": aid, "parameter": param, "value": args.value, "description": desc,
           "reason": args.reason, "requested_by": args.requested_by, "proposed_by": "Cash-Flow Analyst", "status": "proposed"}
    prop_path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not prop_path.exists()
    with prop_path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            w.writeheader()
        w.writerow(row)
    print(f"Recorded {pid} as PROPOSED. The forecast will not use it until the Controller approves it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
