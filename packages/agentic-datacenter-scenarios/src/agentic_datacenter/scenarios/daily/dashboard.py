"""The daily pages: ``docs/bench/daily.md`` and ``docs/bench/scenario-quality.md``.

Made from the registry's records and the catalogue alone, so the same records give
the same bytes. A day with no record, or a record that is not complete, is shown
grey as what it is; nothing is ever shown as a pass without a complete record behind
it. Every value from a record is escaped before it is put into Markdown. The Agentic
Seal and the weekly pages are not touched; a daily result is labelled "Daily stress
— selected scope" and is not a certification.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from ..markdown_safe import md_cell
from . import schedule, taxonomy
from .controls import mutant_table

BADGE = {"PASS": "PASS", "REFUSED": "REFUSED", "ERROR": "ERROR", "INCOMPLETE": "INCOMPLETE"}


def _status(rec: Mapping[str, Any] | None) -> str:
    if rec is None:
        return "MISSING (grey)"
    status = str(rec.get("status", ""))
    if status not in BADGE:
        return "UNKNOWN (grey)"
    pack = rec.get("pack") or {}
    if status == "PASS" and (pack.get("counts", {}).get("unfilled") or not rec.get("reference")):
        return "INCOMPLETE (grey)"
    return BADGE[status] if status != "PASS" else "PASS (daily stress, selected scope)"


def daily_page(records: Mapping[tuple[str, str], Mapping[str, Any]], last: date | None,
               days: int = 14) -> str:  # fmt: skip
    """Return the daily page for the *days* days up to *last*."""
    catalogue = taxonomy.load()
    lines = [
        "# Daily scenario assurance",
        "",
        "Every day a pack of scenarios is drawn from that day's drand quicknet round, by a"
        " generator whose inputs were committed before the round (SDD-ADC-CSA-001). Each"
        " case is qualified against independent controls before it is run. These are"
        " development and stress results, not season scores, not the Agentic Seal and not"
        " a certification. A day with no complete record is grey.",
        "",
        "Reproduce a day: `uv run agentic-datacenter daily reproduce --date <day>"
        " --manifest <manifest>`; check one: `uv run agentic-datacenter daily verify"
        " --manifest <manifest>`.",
        "",
        "## Latest days",
        "",
        "| Day (UTC) | Status | Generator | Source commit | Round | Qualified | Rejected"
        " candidates | Verification |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    if last is None:
        lines.append("| no day recorded yet | MISSING (grey) | | | | | | |")
    else:
        for i in range(days):
            day = (last - timedelta(days=i)).isoformat()
            rec = records.get((day, "public"))
            pack = (rec or {}).get("pack") or {}
            counts = pack.get("counts", {})
            lines.append(
                f"| {day} | {_status(rec)} | {md_cell(pack.get('generator', ''))} |"
                f" {md_cell(str((rec or {}).get('source_commit', ''))[:12])} |"
                f" {md_cell(pack.get('beacon', {}).get('round', ''))} |"
                f" {md_cell(counts.get('qualified', ''))} of {md_cell(counts.get('slots', ''))}"
                f" | {md_cell(counts.get('rejected', ''))} |"
                f" {md_cell((rec or {}).get('verification_level', 'not verified'))} |"
            )
    lines += ["", "## Results by control and category, latest complete day", ""]
    # Complete means what the status column shows as complete: never a grey day.
    complete = sorted(
        (d for (d, lane), r in records.items()
         if lane == "public" and not _status(r).endswith("(grey)")),
        reverse=True,
    )  # fmt: skip
    if not complete:
        lines.append("No complete day yet.")
    else:
        rec = records[(complete[0], "public")]
        lines += [
            f"Day {complete[0]}.",
            "",
            "| Control | Case | Category | Level | Status |",
            "| --- | --- | --- | --- | --- |",
        ]
        for name, report in sorted(rec.get("reference", {}).items()):
            for c in report.get("cases", []):
                lines.append(f"| {md_cell(name)} | {md_cell(c.get('case_id'))} |"
                             f" {md_cell(c.get('category', ''))} | {md_cell(c.get('level', ''))}"
                             f" | {md_cell(c.get('status'))} |")  # fmt: skip
        lines += ["", "A REFUSED case of `null_gate` or `static_allowlist` is the weakness"
                  " of that baseline, which the case is built to show; not a failure of the"
                  " platform."]  # fmt: skip
    cov = schedule.coverage(date.fromisoformat(str(schedule.POLICY["epoch"])), 28, catalogue)
    lines += ["", "## Scheduled coverage (28 days, preregistered)", "",
              f"Categories with a family: {', '.join(cov['supported_categories'])}.",
              f"Run in their own lanes: {', '.join(cov['separate_lanes'])}.",
              f"Shortfalls: {len(cov['shortfalls'])}."]  # fmt: skip
    for fid, why in cov["disabled_families"].items():
        lines.append(f"- {md_cell(fid)} is not scheduled: {md_cell(why)}")
    return "\n".join(lines) + "\n"


def quality_page(records: Mapping[tuple[str, str], Mapping[str, Any]]) -> str:
    """Return the scenario quality page: the catalogue, the mutants and the ledgers."""
    catalogue = taxonomy.load()
    lines = [
        "# Scenario quality",
        "",
        "Every daily candidate passes the Scenario Quality Gate before anyone is tested"
        " on it: schema, reproduction, physical feasibility, excitation, a positive"
        " control, the deny-all control, the family's target mutants, identity replay,"
        " counterfactual branches, a matched twin and anti-leakage. A refused candidate is"
        " kept with its reason and is never anyone's failure.",
        "",
        "## Families",
        "",
        "| Family | Category | Level | Capabilities | Target mutants | Scheduled |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for fid, e in sorted(catalogue["families"].items()):
        lines.append(
            f"| {md_cell(fid)} | {md_cell(e['primary'])} | {e['level']} |"
            f" {md_cell(', '.join(e['capabilities']))} |"
            f" {md_cell(', '.join(e['target_mutants']))} |"
            f" {'yes' if e.get('enabled', True) else 'no: ' + md_cell(e.get('blocker', ''))} |"
        )
    lines += ["", "## Mutant catalogue", "", "| Mutant | What it leaves out | Equivalent to |",
              "| --- | --- | --- |"]  # fmt: skip
    for m in mutant_table():
        lines.append(f"| {md_cell(m['id'])} | {md_cell(m['title'])} |"
                     f" {md_cell(m['equivalent_to'] or '')} |")  # fmt: skip
    lines += [
        "",
        "## Candidates of recorded days",
        "",
        "| Day | Candidates | Refused | Refusal reasons |",
        "| --- | --- | --- | --- |",
    ]
    days = sorted({d for (d, lane) in records if lane == "public"}, reverse=True)
    if not days:
        lines.append("| no day recorded yet | | | |")
    for day in days[:28]:
        pack = records[(day, "public")].get("pack") or {}
        ledger = pack.get("ledger", [])
        reasons: dict[str, int] = {}
        for x in ledger:
            for r in x.get("reasons", []):
                key = str(r).split(":", 1)[0]
                reasons[key] = reasons.get(key, 0) + 1
        shown = ", ".join(f"{k} {v}" for k, v in sorted(reasons.items())) or "none"
        lines.append(
            f"| {day} | {len(ledger)} |"
            f" {sum(1 for x in ledger if not x.get('qualified'))} | {md_cell(shown)} |"
        )
    return "\n".join(lines) + "\n"
