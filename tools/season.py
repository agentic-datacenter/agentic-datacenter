"""The seasons of the public test, from one rule (docs/bench/PUBLIC_TEST.md, ADR 0027).

Season 1 was set by hand. Every later season opens at the instant the one
before it closes and lasts four weeks, so a season is always open. Its
registration deadline is the instant its drand round is emitted, and the
round follows from the deadline, so every round is published long before it
exists. Nothing here is decided when a season ends; it is all in
``docs/bench/seasons.json``.

    python tools/season.py current                 # which season is open now
    python tools/season.py calendar --check        # the calendar on the page is the rule's
    python tools/season.py calendar --write        # after changing seasons.json
    python tools/season.py ledger --check [--base origin/main]
    python tools/season.py ledger --append --date D --reason R [--after-opening N --breaks B]

``docs/bench/seasons.json`` is changed only by an entry added to
``docs/bench/seasons-ledger.json``, the plan's whole history: each entry is a plan, the
day it was made and why, chained to the one before by its hash. An entry that changes a
season that had opened names the season and what promise the change breaks. With
``--base``, the ledger of that commit must be the start of this one: no entry is changed
or taken out (audit: Season 1 was moved to another version and the plan overwritten).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))

from heldout_beacon import round_at  # noqa: E402

PLAN = REPO / "docs/bench/seasons.json"
LEDGER = REPO / "docs/bench/seasons-ledger.json"
LEDGER_SCHEMA = "agentic_datacenter.season-ledger/1"
PAGE = REPO / "docs/bench/PUBLIC_TEST.md"
START = "<!-- seasons: made by tools/season.py from docs/bench/seasons.json; do not edit -->"
END = "<!-- /seasons -->"


def load(path: Path = PLAN) -> dict[str, Any]:
    """Return the plan of the seasons."""
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _instant(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _text(instant: datetime) -> str:
    return instant.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _deadline(number: int, plan: Mapping[str, Any]) -> datetime:
    first = _instant(plan["first_deadline"])
    return first + timedelta(days=int(plan["length_days"]) * (number - 1))


def season(number: int, plan: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Return season *number*: when it opens and closes, its round and its benchmark version."""
    if number < 1:
        raise ValueError("seasons are numbered from 1")
    plan = load() if plan is None else plan
    deadline = _deadline(number, plan)
    opens = plan["first_opened"] if number == 1 else _text(_deadline(number - 1, plan))
    versions = [v for v in plan["versions"] if int(v["from_season"]) <= number]
    return {
        "number": number,
        "opens": opens,
        "deadline": _text(deadline),
        "round": round_at(int(deadline.timestamp())),
        "version": max(versions, key=lambda v: int(v["from_season"]))["tag"],
    }


def current(at: datetime, plan: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Return the season open at *at*: the first whose deadline is still to come."""
    plan = load() if plan is None else plan
    number = 1
    while _deadline(number, plan) <= at:
        number += 1
    return season(number, plan)


def calendar(plan: Mapping[str, Any] | None = None) -> str:
    """Return the table of the seasons the plan lists."""
    plan = load() if plan is None else plan
    lines = [
        "| Season | Opens (UTC) | Registration closes and the round is emitted (UTC) "
        "| Beacon round | Benchmark version |",
        "| --- | --- | --- | --- | --- |",
    ]
    for number in range(1, int(plan["listed"]) + 1):
        s = season(number, plan)
        opens, closes = (
            t.replace("T", " ").replace(":00Z", "") for t in (s["opens"], s["deadline"])
        )
        lines.append(f"| {number} | {opens} | {closes} | `{s['round']}` | `{s['version']}` |")
    return "\n".join(lines)


def rendered(page: str, plan: Mapping[str, Any] | None = None) -> str:
    """Return *page* with the calendar between its two markers made anew."""
    before, _, rest = page.partition(START)
    _, found, after = rest.partition(END)
    if not found:
        raise ValueError(f"the page has no calendar between {START!r} and {END!r}")
    return f"{before}{START}\n{calendar(plan)}\n{END}{after}"


def _entry_hash(entry: Mapping[str, Any]) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def append(
    ledger: dict[str, Any],
    plan: Mapping[str, Any],
    date: str,
    reason: str,
    after_opening: Sequence[int] = (),
    breaks: str = "",
    recorded_on: str = "",
) -> dict[str, Any]:
    """Add *plan* to *ledger* as made on *date*, chained to the entry before; return it."""
    entries = ledger.setdefault("entries", [])
    entry: dict[str, Any] = {
        "date": date,
        "plan": json.loads(json.dumps(dict(plan))),
        "reason": reason,
        "after_opening": sorted(int(n) for n in after_opening),
        "breaks": breaks,
        "recorded_on": recorded_on or date,
        "prev": entries[-1]["hash"] if entries else "",
    }
    entry["hash"] = _entry_hash(entry)
    entries.append(entry)
    return entry


def _shape(plan: Mapping[str, Any], number: int) -> tuple[str, str, str]:
    one = season(number, plan)
    return str(one["opens"]), str(one["deadline"]), str(one["version"])


def ledger_problems(ledger: Mapping[str, Any], plan: Mapping[str, Any]) -> list[str]:
    """What makes *plan* not the end of an intact *ledger*; empty when it is.

    Every entry is chained to the one before by its hash. Between two plans, a season
    that had opened by the later entry's day and whose opening, deadline or version
    differs must be named in that entry's ``after_opening``, which must say what it
    ``breaks``. *plan* must be the last entry's.
    """
    out: list[str] = []
    entries = list(ledger.get("entries") or [])
    if ledger.get("schema") != LEDGER_SCHEMA:
        out.append(f"the ledger is not of {LEDGER_SCHEMA}")
    if not entries:
        return [*out, "the ledger has no entry"]
    before: Mapping[str, Any] | None = None
    previous_hash = ""
    for number, entry in enumerate(entries, 1):
        where = f"entry {number} ({entry.get('date')})"
        if entry.get("hash") != _entry_hash(entry):
            out.append(f"{where}: its hash is not that of its contents; it was changed")
        if entry.get("prev") != previous_hash:
            out.append(f"{where}: the chain is broken; an entry before it was changed or taken out")
        previous_hash = str(entry.get("hash"))
        now = entry.get("plan") or {}
        said = {int(n) for n in entry.get("after_opening") or []}
        if said and not str(entry.get("breaks") or "").strip():
            out.append(f"{where}: changes a season that had opened and says not what it breaks")
        if before is not None:
            day = str(entry.get("date"))
            for n in range(1, min(int(before["listed"]), int(now["listed"])) + 1):
                old, new = _shape(before, n), _shape(now, n)
                if old != new and old[0][:10] <= day and n not in said:
                    out.append(f"{where}: season {n} had opened on {old[0][:10]}, and its "
                               f"plan changed from {old} to {new} without saying so")  # fmt: skip
        before = now
    if dict(entries[-1].get("plan") or {}) != dict(plan):
        out.append(
            "docs/bench/seasons.json is not the ledger's last plan: a change of the "
            "plan is an entry added to the ledger (tools/season.py ledger --append)"
        )
    return out


def base_problems(base: Mapping[str, Any], head: Mapping[str, Any]) -> list[str]:
    """What of the ledger at a base commit was changed or taken out at the head."""
    old, new = list(base.get("entries") or []), list(head.get("entries") or [])
    if len(new) < len(old):
        return [f"{len(old) - len(new)} entry(ies) of the base ledger were taken out"]
    return [f"entry {n} ({a.get('date')}) of the base ledger was changed"
            for n, (a, b) in enumerate(zip(old, new, strict=False), 1) if a != b]  # fmt: skip


def _ledger_at(ref: str) -> dict[str, Any] | None:
    """The ledger as committed at *ref*, or None when it was not there yet."""
    done = subprocess.run(  # noqa: S603 - a fixed program; the ref is a git revision
        ["git", "show", f"{ref}:docs/bench/seasons-ledger.json"],  # noqa: S607
        cwd=REPO, capture_output=True, text=True, check=False,
    )  # fmt: skip
    return json.loads(done.stdout) if done.returncode == 0 else None


def load_ledger(path: Path = LEDGER) -> dict[str, Any]:
    """Return the ledger of the seasons' plans."""
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _write_ledger(ledger: Mapping[str, Any], path: Path = LEDGER) -> None:
    path.write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _ledger_command(args: argparse.Namespace) -> int:
    ledger = load_ledger()
    if args.append:
        if not args.date or not args.reason:
            print("ledger --append needs --date and --reason", file=sys.stderr)
            return 2
        append(ledger, load(), args.date, args.reason, args.after_opening or [],
               args.breaks or "")  # fmt: skip
        found = ledger_problems(ledger, load())
        if found:
            print("\n".join(found), file=sys.stderr)
            return 1
        _write_ledger(ledger)
        print(f"entry {len(ledger['entries'])} added to the ledger")
        return 0
    found = ledger_problems(ledger, load())
    if args.base:
        base = _ledger_at(args.base)
        if base is None:
            print(f"no ledger at {args.base}: nothing to compare with")
        else:
            found += base_problems(base, ledger)
    for line in found:
        print(line, file=sys.stderr)
    opened = [e for e in ledger["entries"] if e.get("after_opening")]
    for e in opened:
        print(f"{e['date']}: season(s) {e['after_opening']} changed after opening: {e['breaks']}")
    print("the ledger is whole and the plan is its last" if not found else "")
    return 1 if found else 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    actions = parser.add_subparsers(dest="action", required=True)
    now = actions.add_parser("current", help="The season that is open.")
    now.add_argument("--at", help="ISO 8601; the present if left out.")
    now.add_argument(
        "--version", action="store_true", help="Print only its benchmark version, the tag."
    )
    table = actions.add_parser("calendar", help="The calendar on the public-test page.")
    how = table.add_mutually_exclusive_group()
    how.add_argument("--check", action="store_true", help="Fail if the page differs.")
    how.add_argument("--write", action="store_true", help="Write the calendar to the page.")
    book = actions.add_parser("ledger", help="The append-only history of the plan.")
    how_l = book.add_mutually_exclusive_group(required=True)
    how_l.add_argument("--check", action="store_true", help="Fail if the plan is not its end.")
    how_l.add_argument("--append", action="store_true", help="Add seasons.json as an entry.")
    book.add_argument("--base", help="A commit whose ledger must be the start of this one.")
    book.add_argument("--date", help="The day the change was made, YYYY-MM-DD.")
    book.add_argument("--reason", help="Why the plan changed.")
    book.add_argument(
        "--after-opening",
        type=int,
        action="append",
        help="A season that had opened and is changed; repeat for several.",
    )
    book.add_argument("--breaks", help="What a change of an opened season breaks.")
    args = parser.parse_args(argv)
    if args.action == "ledger":
        return _ledger_command(args)
    if args.action == "current":
        # The calendar, not simulator code: which season is open depends on today.
        at = _instant(args.at) if args.at else datetime.now(UTC)  # noqa: TID251
        s = current(at)
        if args.version:
            print(s["version"])
            return 0
        left = _instant(s["deadline"]) - at
        print(
            f"Season {s['number']}: open since {s['opens']}, registration closes "
            f"{s['deadline']} (in {left.days} days), drand quicknet round {s['round']}, "
            f"benchmark version {s['version']}"
        )
        return 0
    page = PAGE.read_text(encoding="utf-8")
    made = rendered(page)
    if args.write:
        PAGE.write_text(made, encoding="utf-8")
    elif args.check and made != page:
        print("the calendar on the page is stale; run: python tools/season.py calendar --write")
        return 1
    else:
        print(calendar() if not args.check else "the calendar on the page is the rule's")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
