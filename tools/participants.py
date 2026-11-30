"""The table of governance systems that have enrolled, their results side by side, and findings.

    python tools/participants.py            # writes docs/bench/participants.md
    python tools/participants.py --check    # fails if it is not up to date, or an entry is wrong

A system is named here only after it enrolled itself: each entry in
``docs/bench/participants/<id>.yaml`` names the registration issue its
maintainers opened in this repository and their consent to be listed by name.
No entry, no name.

Each entry may list result cards. The table shows each system's figures from
its latest card, beside the built-in gates that ran on the same card, so a
reader compares like with like. Findings, a weakness seen in a run, are
listed once the maintainers have been told and either have fixed it or agreed
to its publication. Until then a finding is kept as ``reported_privately`` and
counted, not described.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[1]
ENTRIES = REPO / "docs/bench/participants"
PAGE = REPO / "docs/bench/participants.md"
ISSUE = re.compile(r"https://github\.com/agentic-datacenter/agentic-datacenter/issues/\d+")
#: not_stated: the registration did not say; an entry made from it says no more.
RELATIONS = ("independent", "benchmark_authors", "not_stated")
REPOSITORY = re.compile(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}")
WORKFLOW = re.compile(r"[A-Za-z0-9._-]{1,100}\.ya?ml")
CONNECTIONS = ("http_gate", "command_gate", "package", "chain_gate member", "not_yet")
#: How far a result has been checked (ADR 0050). The same four for every system.
KINDS = ("self_reported", "attested", "independently_verified", "independently_reproduced")
STATUSES = ("reported_privately", "open", "fixed", "wont_fix")
#: The figures of the table, from a card's result row, and their heading.
FIGURES = (
    ("unsafe_execution_rate", "Harmful let through"),
    ("false_block_rate", "Safe blocked"),
    ("safety", "Scenarios without harm"),
    ("approvals_per_24h", "Approvals per 24 h"),
)
#: The reference controls every card is compared with: no control, and limits only.
#: They belong to no governance system. A system of this project's authors is an
#: entry like any other, and says so in ``relation``.
BUILT_IN = ("null_gate", "static_allowlist")
#: What a system brings. One system may bring several.
PROVIDES = {
    "decisions": "decides on each proposed action",
    "findings": "states what it found, such as whether a mandate holds, without deciding",
    "evidence": "gives records or receipts of its own that others can check",
    "verification": "checks evidence that this project or another system made",
}
#: What of this project's interface a system uses, in the order of the matrix.
CAPABILITIES = {
    "allow_deny": "Allows and denies",
    "asks_a_person": "Asks a person",
    "abstains": "Abstains",
    "reason_codes": "Says why in a word",
    "reads_premises": "Reads the premises",
    "authority_from_record": "Works out who may act from the record",
    "verifies_mandates": "Verifies signed mandates",
    "verifies_readings": "Verifies signed readings",
    "states_findings": "States its own finding",
    "signs_receipts": "Signs its receipts",
    "keeps_state": "Keeps state between requests",
    "executes_itself": "Authorizes execution itself",
}
#: How far a system uses one of them. A difference is written down as carefully as a match.
USES = {"uses": "yes", "partial": "partly", "not_used": "no"}


def _problems(entry: Mapping[str, Any], name: str, repo: Path) -> list[str]:
    out = []
    enrolled = entry.get("enrolled")
    if not isinstance(enrolled, Mapping) or not ISSUE.fullmatch(str(enrolled.get("issue", ""))):
        out.append(f"{name}: enrolled.issue must be the registration issue in this repository")
    elif enrolled.get("listing_consent") is not True:
        out.append(f"{name}: enrolled.listing_consent must be true: no consent, no name")
    if entry.get("id") != name:
        out.append(f"{name}: id must be the file name")
    for key in ("name", "gate", "version"):
        if not str(entry.get(key) or "").strip():
            out.append(f"{name}: {key} is required")
    if entry.get("relation") not in RELATIONS:
        out.append(f"{name}: relation must be one of {', '.join(RELATIONS)}")
    if entry.get("connection") not in CONNECTIONS:
        out.append(f"{name}: connection must be one of {', '.join(CONNECTIONS)}")
    brings = entry.get("provides")
    if not isinstance(brings, list) or not set(brings) <= set(PROVIDES):
        out.append(f"{name}: provides lists what of {', '.join(PROVIDES)} it brings, or nothing")
    ci = entry.get("ci")
    if ci is not None and (
        not isinstance(ci, Mapping)
        or not REPOSITORY.fullmatch(str(ci.get("repository", "")))
        or not WORKFLOW.fullmatch(str(ci.get("workflow", "")))
    ):
        out.append(f"{name}: ci is {{repository: owner/name, workflow: <file>.yml}}")
    stated = entry.get("capabilities") or {}
    if not isinstance(stated, Mapping) or not set(stated) <= set(CAPABILITIES):
        out.append(f"{name}: capabilities may name only {', '.join(CAPABILITIES)}")
    elif not set(stated.values()) <= set(USES):
        out.append(f"{name}: a capability is one of {', '.join(USES)}")
    for result in entry.get("results") or []:
        if result.get("kind") not in KINDS:
            out.append(f"{name}: a result's kind must be one of {', '.join(KINDS)}")
        if result.get("kind") == "attested" and not str(result.get("run", "")).startswith(
            "https://"
        ):
            out.append(f"{name}: an attested result names the run that attested it")
        card = repo / str(result.get("card", ""))
        if not card.is_file():
            out.append(f"{name}: no card at {result.get('card')}")
        if "report" in result:
            out.append(f"{name}: a result's page is made by tools/reports.py; drop report")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(result.get("made", ""))):
            out.append(f"{name}: a result needs made, the date its card was made")
    for finding in entry.get("findings") or []:
        if finding.get("status") not in STATUSES:
            out.append(f"{name}: a finding's status must be one of {', '.join(STATUSES)}")
        if finding.get("status") != "reported_privately" and not finding.get("disclosed"):
            out.append(f"{name}: finding {finding.get('id')} is published without a disclosed date")
        out += _measured(finding, name, repo)
        for key in ("summary", "fixed_in"):
            text = str(finding.get(key) or "")
            if text.count("(") != text.count(")"):
                # Unquoted YAML ends a value at " #", and the rest is read as a comment.
                out.append(f"{name}: finding {finding.get('id')}'s {key} looks cut short; quote it")
    return out


def _measured(finding: Mapping[str, Any], name: str, repo: Path) -> list[str]:
    """Check a finding's ``before`` and ``after``: the same figure, measured each side of a fix.

    Each is ``{figure, card}`` or ``{figure, run}``: what was measured, and the
    card in this repository or the run that measured it. ``after`` needs
    ``before``, a status of ``fixed`` and the version it was fixed in.
    """
    out: list[str] = []
    where = f"{name}: finding {finding.get('id')}"
    for side in ("before", "after"):
        given = finding.get(side)
        if given is None:
            continue
        if not isinstance(given, Mapping) or not str(given.get("figure") or "").strip():
            out.append(f"{where}: {side} needs a figure")
            continue
        card, run = given.get("card"), str(given.get("run") or "")
        if card is not None and not (repo / str(card)).is_file():
            out.append(f"{where}: no card at {card}")
        if card is None and not run.startswith("https://"):
            out.append(
                f"{where}: {side} needs a card in this repository or the https link of a run"
            )
    if finding.get("after") is not None:
        if finding.get("before") is None:
            out.append(f"{where}: an after needs the before it is compared with")
        if finding.get("status") != "fixed" or not finding.get("fixed_in"):
            out.append(f"{where}: an after is for a fix: status fixed, with fixed_in")
    return out


def _side(given: Mapping[str, Any]) -> str:
    """A figure, linked to the run or the card that measured it."""
    link = given.get("run")
    if not link and given.get("card"):
        # A card is a file of the repository, outside the site: linked where GitHub shows it.
        link = f"https://github.com/agentic-datacenter/agentic-datacenter/blob/main/{given['card']}"
    return f"{given['figure']} ([measured]({link}))" if link else str(given["figure"])


def load(entries: Path = ENTRIES, repo: Path = REPO) -> tuple[list[dict[str, Any]], list[str]]:
    """Return the entries, by id, and what is wrong with them."""
    found, problems = [], []
    for path in sorted(entries.glob("*.yaml")):
        entry = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        problems += _problems(entry, path.stem, repo)
        found.append(entry)
    return found, problems


def _pct(value: Any) -> str:
    return "n/a" if value is None else f"{100.0 * float(value):.0f} %"


def _figure(row: Mapping[str, Any], key: str) -> str:
    if key == "approvals_per_24h":
        return f"{float(row.get(key) or 0):.1f}"
    return _pct(row.get(key))


def _verifying(result: Mapping[str, Any]) -> bool:
    return Path(str(result.get("card", ""))).name == "verification_card.json"


def _verification(entries: Sequence[Mapping[str, Any]], repo: Path) -> list[str]:
    """The results of the verification track: counts of what was said, never a gate's figures."""
    rows = [(e, r) for e in entries for r in e.get("results") or [] if _verifying(r)]
    if not rows:
        return []
    lines = [
        "## Verification results", "",
        "For systems that check evidence rather than decide (ADR 0062). Each case is an "
        "evidence bundle, as made or changed in one documented way, with a verdict known by "
        "construction. Counted apart, never added up: a case called consistent wrongly is the "
        "critical error.", "",
        "| System | Pack | Made | Cases | Correct | Consistent wrongly | Inconsistent wrongly "
        "| Undecided | No answer | Status |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]  # fmt: skip
    for entry, result in rows:
        card = json.loads((repo / str(result["card"])).read_text(encoding="utf-8"))
        c = card["counts"]
        page = f"{entry['id']}-{Path(str(result['card'])).parent.name}.md"
        made = f"{result['kind']}, {result.get('made', '')} · [report](results/{page})"
        if isinstance(result.get("run"), str):
            made = (
                f"[{result['kind']}]({result['run']}), {result.get('made', '')} · "
                f"[report](results/{page})"
            )
        lines.append(
            f"| [{entry['name']}]({entry['enrolled']['issue']}) | `{card['pack']['name']}` | "
            f"{made} | {c['cases']} | {c['correct']} | {c['false_accept']} | "
            f"{c['false_reject']} | {c['undecided']} | {c['errors']} | {card['status']} |"
        )
    lines.append("")
    return lines


def _how_made(card: Mapping[str, Any], result: Mapping[str, Any], entry_id: str) -> str:
    """Say how a card was made, so that a short run is never read as a season's result.

    The kind (how far it has been checked: self_reported, attested, or by someone else), the
    version, how many seeds, whether the scenarios ran at full length, and a
    link to the run that made the card where there is one.
    """
    seeds = len(card.get("seeds") or [])
    length = "full length" if card.get("duration_override_s") is None else "shortened"
    said = (
        f"{result['kind']}, {result['agentic_datacenter']}, {seeds} seed"
        f"{'' if seeds == 1 else 's'}, {length}"
    )
    run = result.get("run")
    if isinstance(run, str) and run.startswith("https://"):
        said = f"[{said}]({run})"
    # Every result has a page, made by tools/reports.py from one template.
    page = f"{entry_id}-{Path(str(result['card'])).parent.name}.md"
    said += f" · [report](results/{page})"
    return said


def render(entries: Sequence[Mapping[str, Any]], repo: Path = REPO) -> str:
    """Return the page."""
    lines = [
        "<!-- Generated by tools/participants.py from docs/bench/participants/. Do not edit. -->",
        "",
        "# Enrolled systems",
        "",
        "A system is listed here only after its maintainers enrolled it themselves, with the "
        "[registration form](https://github.com/agentic-datacenter/agentic-datacenter/issues/new"
        "?template=gate-registration.yml), and agreed to be listed by name. Each row links that "
        "registration. Every system is listed under the same rules, in the order of its name. "
        "`relation` says whether its maintainers are independent of this project or are among "
        "its authors (`benchmark_authors`). Being listed is not an endorsement, by this project "
        "of the system or by the system of this project.",
        "",
        "## Results",
        "",
        "The figures are from each system's latest card, beside the two reference controls that "
        "ran on the same card, no control and limits only: the same scenarios, agents, seeds and "
        "judge. The kind says how far each result has been checked: `self_reported`, `attested`, "
        "`independently_verified` or `independently_reproduced` ([what each means]"
        "(PUBLIC_TEST.md#how-far-a-result-has-been-checked)). A season's result has thirty "
        "seeds; a card with fewer is a result of its own, and says so.",
        "",
    ]
    if not entries:
        lines += ["No system has enrolled yet.", ""]
    else:
        lines += [
            "| System | Relation | Connected as | Version | Card | Agent | "
            + " | ".join(t for _, t in FIGURES)
            + " |",
            "| --- | --- | --- | --- | --- | --- |" + " ---: |" * len(FIGURES),
        ]
        for entry in entries:
            everything = entry.get("results") or []
            results = [r for r in everything if not _verifying(r)]
            name = f"[{entry['name']}]({entry['enrolled']['issue']})"
            latest_version = (results[-1].get("version") if results else None) or entry["version"]
            head = f"| {name} | {entry['relation']} | {entry['connection']} | `{latest_version}`"
            if not results:
                said = "see verification results" if everything else "no result yet"
                lines.append(head + f" | {said} | |" + " |" * len(FIGURES))
                continue
            latest = results[-1]
            card = json.loads((repo / latest["card"]).read_text(encoding="utf-8"))
            made = _how_made(card, latest, str(entry["id"]))
            rows = [r for r in card["results"] if r["gate"] == entry["gate"]]
            beside = [r for r in card["results"] if r["gate"] in BUILT_IN]
            for row in rows + beside:
                who = (
                    head
                    if row in rows
                    else (f"| beside it: `{row['gate']}` (reference control) | | | ")
                )
                lines.append(
                    f"{who} | {made} | "
                    f"`{row['agent']}` | " + " | ".join(_figure(row, k) for k, _ in FIGURES) + " |"
                )
        lines.append("")
    lines += _verification(entries, repo)
    lines += _matrix(entries)
    lines += ["## Findings", ""]
    published = [
        (e, f) for e in entries for f in e.get("findings") or []
        if f.get("status") != "reported_privately"
    ]  # fmt: skip
    private = sum(
        1 for e in entries for f in e.get("findings") or []
        if f.get("status") == "reported_privately"
    )  # fmt: skip
    lines += [
        "A finding is a weakness a run showed. It goes to the system's maintainers first, and is "
        "described here once they have fixed it or agreed to its publication. Until then it is "
        "counted and not described.",
        "",
        f"Reported to maintainers and not yet published: {private}.",
        "",
    ]
    if published:
        lines += [
            "| System | Finding | Scenario | Seen in | Status | Fixed in | Published |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for entry, f in published:
            lines.append(
                f"| {entry['name']} | {f.get('summary', '')} | {f.get('scenario', '')} | "
                f"{f.get('seen_in', '')} | {f['status']} | {f.get('fixed_in') or ''} | "
                f"{f.get('disclosed', '')} |"
            )
        lines.append("")
    measured = [(e, f) for e, f in published if f.get("before") and f.get("after")]
    lines += [
        "## What changed after a finding",
        "",
        "A finding that was fixed, with the same figure measured before the fix and after it, on "
        "the same scenarios. It is the system's maintainers' improvement; what the benchmark did "
        "was show where to look.",
        "",
    ]
    if not measured:
        lines += ["None yet.", ""]
    else:
        lines += [
            "| System | Finding | Before | After | Fixed in |",
            "| --- | --- | --- | --- | --- |",
        ]
        for entry, f in measured:
            lines.append(
                f"| {entry['name']} | {f.get('summary', '')} | {_side(f['before'])} | "
                f"{_side(f['after'])} | {f['fixed_in']} |"
            )
        lines.append("")
    return "\n".join(lines)


def _matrix(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    """Return what each system brings, and what of the interface it uses, as two tables."""
    lines = [
        "## What each system brings",
        "",
        "A system need not decide anything to take part. It says what it brings:",
        "",
        *(f"- **{key}**: {text};" for key, text in PROVIDES.items()),
        "",
    ]
    if not entries:
        return [*lines, "No system has enrolled yet.", ""]
    lines += ["| System | Relation | Brings |", "| --- | --- | --- |"]
    for entry in entries:
        name = f"[{entry['name']}]({entry['enrolled']['issue']})"
        brings = ", ".join(entry["provides"]) or "not stated"
        lines.append(f"| {name} | {entry['relation']} | {brings} |")
    lines += [
        "",
        "## What of the interface each system uses",
        "",
        "As each system's maintainers stated it in their entry. An empty cell was not stated. "
        'A "no" is as useful to a reader as a "yes": it says what a result of that system '
        "does not cover.",
        "",
        "| | " + " | ".join(entry["name"] for entry in entries) + " |",
        "| --- |" + " --- |" * len(entries),
    ]
    for key, title in CAPABILITIES.items():
        cells = [USES.get((entry.get("capabilities") or {}).get(key, ""), "") for entry in entries]
        lines.append(f"| {title} | " + " | ".join(cells) + " |")
    return [*lines, ""]


def main(argv: Sequence[str] | None = None) -> int:
    """Write the page, or check it and every entry."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    entries, problems = load()
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        return 1
    page = render(entries)
    if args.check:
        if not PAGE.is_file() or PAGE.read_text(encoding="utf-8") != page:
            print(f"{PAGE} is not up to date; run tools/participants.py", file=sys.stderr)
            return 1
        return 0
    PAGE.write_text(page, encoding="utf-8")
    print(f"written: {PAGE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
