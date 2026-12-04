"""Keep the weekly runs for good, and run every week that is missing (ADR 0053).

    python tools/weekly_registry.py catch-up --registry DIR [--max 4]
    python tools/weekly_registry.py status --registry DIR
    python tools/weekly_registry.py verify --registry DIR [--refetch]

``catch-up`` finds every week from the first to this one with no record in DIR,
oldest first, and runs at most ``--max`` of them with the reference controls,
each from its own week's beacon round, writing a record for each that ran. A
week that has a record is never run again, so a trigger that fires twice makes
one record. It exits 1 when a week could not be run; the others are kept.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios import beacon, weekly
from agentic_datacenter.scenarios import weekly_registry as registry
from agentic_datacenter.scenarios.bench import load_gates

REPO = Path(__file__).resolve().parents[1]
GATES = ("null_gate", "static_allowlist")


def _commit() -> str:
    done = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True, check=False
    )
    return done.stdout.strip() or "unknown"


def catch_up(folder: Path, most: int, fetch: weekly.Fetch | None = None) -> int:
    """Run the oldest weeks without a record, at most *most*; 1 if one could not be run."""
    fetch = fetch or weekly._fetch
    latest = weekly.latest_round(fetch)
    now = registry.beacon_time(latest)
    this = weekly.week_of(datetime.fromisoformat(now.replace("Z", "+00:00")).date())
    todo = registry.missing(folder, this)
    if not todo:
        print(f"every week to {this} is recorded")
        return 0
    cache = registry.RandomnessCache(folder / registry.CACHE)
    installed = load_gates()
    gates = {name: installed[name] for name in GATES}
    profile = load_profile(REPO / "profiles/generic_dc.yaml")
    contracts = ContractLibrary.load(REPO / "contracts")
    failed = 0
    for week in todo[:most]:
        try:
            randomness = cache.randomness(weekly.round_for(week), fetch)
            kept = cache.rounds[str(weekly.round_for(week))]
            record = registry.make_record(
                week,
                randomness,
                profile,
                contracts,
                gates,
                _commit(),
                now,
                kept["relays"],
                # Every kept round is checked against the beacon's key when it is used.
                signature_check=beacon.VERIFIED,
            )
        except Exception as exc:  # noqa: BLE001 - the week stays missing, and is tried again
            failed += 1
            print(f"{week}: not run: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        finally:
            cache.save()
        written = registry.write_record(folder, record)
        print(f"{week}: {record['status']}{'' if written else ' (already recorded)'}")
    left = len(todo) - min(most, len(todo))
    if left:
        print(f"{left} more week(s) missing; the next run takes them")
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("catch-up", "status", "verify"):
        sub = actions.add_parser(name)
        sub.add_argument("--registry", type=Path, required=True)
        if name == "catch-up":
            sub.add_argument("--max", type=int, default=4, help="Weeks to run at most.")
        if name == "verify":
            sub.add_argument("--refetch", action="store_true", help="Read every round again.")
    args = parser.parse_args(argv)
    try:
        if args.action == "catch-up":
            return catch_up(args.registry, args.max)
        if args.action == "status":
            for row in registry.status(args.registry, weekly.this_week()):
                print(f"{row['week']}  {row['status']}")
            return 0
        cache = registry.RandomnessCache(args.registry / registry.CACHE)
        problems = registry.verify(args.registry, cache, weekly._fetch if args.refetch else None)
    except weekly.WeeklyError as exc:
        print(f"weekly registry: {exc}", file=sys.stderr)
        return 2
    for problem in problems:
        print(problem, file=sys.stderr)
    kept = len(registry.records(args.registry))
    print(f"{kept} record(s): {'every one checks out' if not problems else 'NOT all check out'}")
    return 1 if problems or not kept else 0


if __name__ == "__main__":
    raise SystemExit(main())
