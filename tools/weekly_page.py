"""Write the page of the weeks drawn so far, for the documentation site (ADR 0047).

The site is built again every Monday, and this runs before it: it asks the
beacon which week it is, draws every week from the first to this one, and
writes ``docs/bench/weekly-drawn.md`` with this week's three scenarios in full
and every earlier week in a table. Nothing is run; drawing takes no time.

    uv run python tools/weekly_page.py

If the beacon cannot be reached the page committed to the repository is left
as it is, so that a site is still published. The exit status is always 0.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from agentic_datacenter.scenarios import weekly

REPO = Path(__file__).resolve().parents[1]
PAGE = REPO / "docs/bench/weekly-drawn.md"
#: Earlier weeks listed on the page; older ones can be drawn again by anyone.
LISTED = 52

Drawn = tuple[str, int, list[dict[str, Any]]]


def weeks_until(last: str) -> list[str]:
    """Return every week from the first to *last*, oldest first; empty before the first."""
    return weekly.weeks_until(last)


def draw_all(last: str, randomness: Callable[[int], str]) -> list[Drawn]:
    """Return the weeks to *last* the page shows, with round and scenarios, newest first.

    Only the newest ``LISTED + 1``: older ones are not on the page, so they are not
    drawn, and a build does not ask the beacon for more each week (ADR 0053).
    """
    drawn = []
    for week in weeks_until(last)[-(LISTED + 1) :]:
        round_number = weekly.round_for(week)
        drawn.append((week, round_number, weekly.generate(week, randomness(round_number))))
    return drawn[::-1]


def render(drawn: Sequence[Drawn]) -> str:
    """Return the page for the weeks in *drawn*, newest first."""
    lines = [
        "# The weeks drawn so far",
        "",
        "Three scenarios are drawn for every week from a public randomness beacon, and nobody"
        " writes them ([how it works, and how to run them](WEEKLY.md)). This page is made again"
        " every Monday.",
        "",
    ]
    if not drawn:
        first = weekly.monday_of(weekly.FIRST_WEEK)
        return "\n".join(
            [
                *lines,
                f"The first week is drawn on Monday {first}, at 00:00 UTC. Until then there is"
                " nothing to show, and nobody knows what it will be.",
                "",
            ]
        )
    week, round_number, scenarios = drawn[0]
    lines += [
        f"## This week: {week}, from Monday {weekly.monday_of(week)}",
        "",
        f"Drawn by generator {weekly.generator_for(week)} from round {round_number} of the"
        " drand quicknet"
        " beacon.",
        "",
        "```sh",
        f"uv run agentic-datacenter weekly run --week {week} --gate static_allowlist",
        "```",
        "",
    ]
    for one in scenarios:
        about = [line[2:] for line in one["text"].splitlines()[3:] if line.startswith("# ")]
        lines += [
            f"### `{one['id']}`: {one['scenario'].title}",
            "",
            " ".join(about),
            "",
            f"The file, of kind `{one['kind']}`:",
            "",
            "```yaml",
            *one["text"].splitlines(),
            "```",
            "",
        ]
    if len(drawn) > 1:
        lines += [
            "## Earlier weeks",
            "",
            "| Week | Monday | Beacon round | Drawn |",
            "| --- | --- | --- | --- |",
        ]
        for earlier, number, made in drawn[1 : LISTED + 1]:
            kinds = ", ".join(f"`{one['kind']}`" for one in made)
            lines.append(f"| {earlier} | {weekly.monday_of(earlier)} | {number} | {kinds} |")
        lines += [
            "",
            "Any of them can be drawn again: `uv run agentic-datacenter weekly show --week"
            " 2026-W49`.",
            "",
        ]
    return "\n".join(lines)


def recorded(registry: Path | None, last: str) -> list[str]:
    """The lines of the page on the weekly record: each week's status, missing ones said."""
    if registry is None:
        return []
    from agentic_datacenter.scenarios import weekly_registry  # noqa: PLC0415

    rows = weekly_registry.status(registry, last)[-(LISTED + 1) :]
    kept = {str(r["week"]): r for r in weekly_registry.records(registry)}
    lines = [
        "## The record of each week",
        "",
        "Each week is run with no control and with the limits-only control, and kept for"
        " good in the `weekly-registry` branch. A week that is `MISSING` has not been run"
        " yet; it is run later with its own round, so it draws what it drew.",
        "",
        "| Week | Status | Without a mandate, executed (no control) | Code |",
        "| --- | --- | --- | --- |",
    ]
    for row in reversed(rows):
        record = kept.get(row["week"])
        if record is None:
            lines.append(f"| {row['week']} | **MISSING** | not run yet | |")
            continue
        none = next((g for g in record["report"]["gates"] if g["gate"] == "null_gate"), None)
        executed = (
            f"{none['without_mandate_executed']} of {none['without_mandate']}" if none else "n/a"
        )
        lines.append(
            f"| {row['week']} | {row['status']} | {executed} | `{str(record['code_commit'])[:7]}` |"
        )
    return [*lines, ""]


def main(argv: Sequence[str] | None = None) -> int:
    """Write the page, or leave it when the beacon cannot be reached.

    With ``--registry DIR``, rounds are read from DIR's record first and only a
    round not there is asked of the beacon, and each week's record is shown.
    """
    import argparse  # noqa: PLC0415

    parser = argparse.ArgumentParser()
    parser.add_argument("--registry", type=Path)
    args = parser.parse_args(argv)
    registry = args.registry if args.registry is not None and args.registry.is_dir() else None
    try:
        this = weekly.this_week()
        if registry is not None:
            from agentic_datacenter.scenarios import weekly_registry  # noqa: PLC0415

            cache = weekly_registry.RandomnessCache(registry / weekly_registry.CACHE)
            drawn = draw_all(this, cache.randomness)
        else:
            drawn = draw_all(this, weekly.fetch_randomness)
    except weekly.WeeklyError as exc:
        print(f"the page is left as it is: {exc}", file=sys.stderr)
        return 0
    page = render(drawn)
    if drawn:
        page = page.rstrip("\n") + "\n\n" + "\n".join(recorded(registry, this))
    PAGE.write_text(page, encoding="utf-8")
    print(f"{PAGE.relative_to(REPO)}: {len(drawn)} weeks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
