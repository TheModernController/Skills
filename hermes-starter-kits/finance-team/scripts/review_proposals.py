#!/usr/bin/env python3
"""For the Controller, not the bots: review the analyst's proposed assumption changes, one at a time.

Run it yourself in the distro (setup/team.sh approve runs it for you). For each proposal it shows the
assumption as approved today next to the proposed change and the analyst's reason, then asks you to
approve, reject or skip. Nothing is recorded until you type YES at the confirmation. Your decision and
your own words go into approvals/assumption-register.csv and approvals/approval-log.csv, through the
same code as approve_assumption.py. The bots can't run this: the approvals folder is read-only to them.
Standard library only.
"""
import argparse
import csv
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import approve_assumption  # noqa: E402  (the one place that writes the register and the log)


def read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def latest(register: list[dict], aid: str) -> dict | None:
    rows = [r for r in register if r["assumption_id"] == aid and r["status"].strip().lower() == "approved"]
    return max(rows, key=lambda r: int(r["version"])) if rows else None


def ask(prompt: str, choices: str) -> str:
    while True:
        a = input(prompt).strip().lower()
        if a and a[0] in choices:
            return a[0]
        print(f"  Please type one of: {', '.join(choices)}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kit", default=".", help="the finance-team folder")
    ap.add_argument("--timezone", default="America/Chicago")
    args = ap.parse_args(argv)
    kit = Path(args.kit)
    props = [p for p in read(kit / "work" / "analyst" / "proposals" / "assumption-proposals.csv") if p["status"] == "proposed"]
    register = read(kit / "approvals" / "assumption-register.csv")
    teams = [d for d in (kit / "team").iterdir() if d.is_dir()] if (kit / "team").is_dir() else []
    if not props:
        print("No proposed assumption changes are waiting. (The analyst writes them to work/analyst/proposals/.)")
        review_memory(teams)
        return 0
    print(f"{len(props)} proposed change(s) waiting for your decision.\n")
    name = input("Your name, as it should appear in the approval log [Controller]: ").strip() or "Controller"
    for p in props:
        cur = latest(register, p["assumption_id"])
        print("\n" + "=" * 72)
        print(f"Proposal {p['proposal_id']}  (proposed {p['proposed_at']} by {p['proposed_by']}; requested by {p['requested_by'] or 'not stated'})")
        print("-" * 72)
        if cur:
            print(f"  Assumption   {p['assumption_id']}  {p['parameter']}")
            print(f"  NOW (v{cur['version']})   {cur['value']:<14}  {cur['description']}")
            print(f"  PROPOSED     {p['value']:<14}  {p['description']}")
        else:
            print(f"  NEW assumption  {p['parameter']} = {p['value']}")
            print(f"  Description     {p['description']}")
        print(f"  Analyst's reason: {p['reason']}")
        print("  A proposal never changes the forecast until you approve it here.")
        choice = ask("\n  [a]pprove, [r]eject or [s]kip? ", "ars")
        if choice == "s":
            print("  Skipped. It stays proposed.")
            continue
        decision = "approve" if choice == "a" else "reject"
        default = (f"Approved {p['proposal_id']}: {p['parameter']} {cur['value'] if cur else '(new)'} -> {p['value']}"
                   if decision == "approve" else f"Rejected {p['proposal_id']}: keep {p['parameter']} as approved")
        instruction = input(f"  Your instruction, in your own words [{default}]: ").strip() or default
        print("\n  You are about to record:")
        print(f"    {decision.upper()} {p['proposal_id']} ({p['parameter']}"
              + (f": {cur['value']} -> {p['value']}" if cur and decision == "approve" else "") + ")")
        print(f"    by {name}, with the instruction: \"{instruction}\"")
        if input("  Type YES to record it, anything else to cancel: ").strip() != "YES":
            print("  Cancelled. Nothing was recorded.")
            continue
        approve_assumption.main(["--kit", str(kit), "--timezone", args.timezone, decision, p["proposal_id"],
                                 "--by", name, "--instruction", instruction])
        register = read(kit / "approvals" / "assumption-register.csv")
    print("\nDone. Ask the analyst for a new forecast: the briefing lists what changed since the last run.")
    review_memory(teams)
    return 0


def review_memory(teams: list[Path]) -> None:
    """Memory records the bots asked for that need your approval, and rows typed into the dashboard's
    'Your inputs' tab. Approving a memory record never changes the forecast: forecast assumptions change
    only through the assumption proposals above."""
    from memory import Memory
    for team in teams:
        m = Memory(team)
        pend = [r for r in m.records().values() if r["status"] == "pending_approval"]
        quar = [r for r in m.records().values() if r["status"] == "quarantined"]
        sheet = team / "dashboard" / "sheet-proposals.jsonl"
        rows = [l for l in sheet.read_text(encoding="utf-8").splitlines() if l.strip()] if sheet.exists() else []
        if not (pend or quar or rows):
            print(f"\nNothing in {team.name}'s memory is waiting for you.")
            continue
        for r in pend:
            print("\n" + "=" * 72)
            print(f"Memory record {r['id']} for {team.name}  (asked for by the {r['recorded_by']} on {r['recorded_on']})")
            print("-" * 72)
            old = m.records().get(r.get("supersedes") or "")
            if old:
                print(f"  NOW ({old['id']})  {old['statement']}")
                print(f"  REPLACE WITH  {r['statement']}")
            else:
                print(f"  {r['category']} / {r['kind'].replace('_', ' ')} / {r['topic']}")
                print(f"  {r['statement']}")
            print(f"  Source: {r['source']}")
            print(f"  Why it needs you: {r['approval_reason']}")
            if r["kind"] == "approved_assumption":
                print("  Note: approving a memory record doesn't change the forecast. Forecast assumptions change only")
                print("  through the analyst's assumption proposals, reviewed above.")
            choice = ask("\n  [a]pprove, [r]eject or [s]kip? ", "ars")
            if choice == "s":
                print("  Skipped. It stays waiting, not in effect.")
                continue
            note = input("  Your note for the record: ").strip()
            verb = "APPROVE" if choice == "a" else "REJECT"
            if input(f"  Type YES to {verb} {r['id']}, anything else to cancel: ").strip() != "YES":
                print("  Cancelled. Nothing was recorded.")
                continue
            res = m.decide(r["id"], choice == "a", note)
            print(f"  {res.get('outcome', res.get('reason'))}.")
        for r in quar:
            print(f"\nQuarantined {r['id']} (kept as data, never shown to a bot): {r['statement'][:200]}")
            print(f"  Source: {r['source']}. Retire it with: bash setup/team.sh memory retire {r['id']}")
        for line in rows:
            import json
            s = json.loads(line)
            print(f"\nDashboard input {s['proposal_id']} from {s['name'] or 'someone'} ({s['date']}): {s['target']} -> {s['value']}. {s['why']}")
            if s.get("conflict"):
                print(f"  {s['conflict']}")
            print("  To adopt it, ask the analyst to propose it as an assumption change; it then appears above for approval.")


if __name__ == "__main__":
    sys.exit(main())
