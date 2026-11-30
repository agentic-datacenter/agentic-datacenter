# SPDX-License-Identifier: MIT
"""Run every onboarding fixture end to end, and write its contribution report (ADR 0059).

    python examples/onboarding/run_fixtures.py            # write the reports
    python examples/onboarding/run_fixtures.py --check    # fail if a report would change

Each fixture is synthetic: no maker, operator or authority took part. A fixture
goes through the same intake as a real contribution, in a staging directory of
its own outside the repository, on a fixed date so its report is the same each
time.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "tools"))
import intake  # noqa: E402

TODAY = dt.date(2026, 11, 30)
MODULE = "cooling.chw_plant"


def _receive(folder: Path, base: Path, subject: dict[str, str]) -> intake.Contribution:
    documents = [(p.name, p.read_bytes()) for p in sorted(folder.glob("*.csv"))]
    return intake.receive("equipment", subject, documents, "email", "fixture <none>", base, TODAY)


def _grant(c: intake.Contribution, attribution: str) -> None:
    c.rights.update(inspect="granted", extract_values="granted", publish_values="granted",
                    commercial_use="granted", redistribute_document="not_granted",
                    use_trademarks="not_granted")  # fmt: skip
    c.attribution = attribution


def _simulate(entry: dict[str, Any]) -> str:
    """A short run of the generic facility with the entry's values, and one without."""
    from agentic_datacenter.core.profile import parse_profile
    from agentic_datacenter.governance.bindings.null_gate import create as null_gate
    from agentic_datacenter.governance.contracts import ContractLibrary
    from agentic_datacenter.scenarios.harness import ScenarioRun
    from agentic_datacenter.scenarios.scenario import load_scenario

    def run(params: dict[str, Any] | None) -> float:
        generic = yaml.safe_load((REPO / "profiles/generic_dc.yaml").read_text("utf-8"))
        for use in generic["modules"]:
            if use["id"] == entry["module"] and params is not None:
                use["params"] = params
        result = ScenarioRun(load_scenario("OP-03"), parse_profile(generic), null_gate,
                             "BASELINE_RULES", None, 1, ContractLibrary.load(REPO / "contracts"),
                             900).run()  # fmt: skip
        return float(result.metrics.facility_kwh)

    with_entry, without = run(entry["params"]), run(None)
    return (f"- Example simulation (OP-03, 900 s, no agent): facility energy {with_entry:.1f} kWh "
            f"with this entry, {without:.1f} kWh with the generic plant. A model's figure, not "
            "a measurement.")  # fmt: skip


def fixture_a(base: Path) -> str:
    """One datasheet, two values the module uses, one it does not."""
    c = _receive(HERE / "equipment/a-simple", base,
                 {"maker": "Fictional Cooling Co.", "product": "FC-850",
                  "document": "datasheet rev A"})  # fmt: skip
    intake.move(c, "RIGHTS_REVIEW", "sent by email", TODAY)
    _grant(c, "Fictional Cooling Co., FC-850 datasheet rev A, under CC BY 4.0")
    intake.move(c, "DATA_EXTRACTION", "rights granted", TODAY)
    intake.extract(c, base)
    intake.move(c, "MODEL_MAPPING", "values read", TODAY)
    mapped = intake.map_equipment(c, MODULE)
    intake.move(c, "VALIDATION", "mapped", TODAY)
    assert mapped.entry is not None
    found = intake.validate_equipment(mapped.entry, intake.source_record(c))
    extra = [] if found else [_simulate(mapped.entry)]
    intake.move(c, "CONTRIBUTOR_REVIEW", "report sent", TODAY)
    intake.save(c, base)
    entry_text = yaml.safe_dump(mapped.entry, sort_keys=False)
    return intake.report(c, mapped, found, [*extra, "", "## The entry, as it would be published",
                                           "", "```yaml", entry_text.rstrip(), "```"])  # fmt: skip


def fixture_b(base: Path) -> str:
    """A performance curve in other units, checked against the rated point."""
    c = _receive(HERE / "equipment/b-curve", base,
                 {"maker": "Fictional Cooling Co.", "product": "FC-300",
                  "document": "performance curve sheet 1"})  # fmt: skip
    intake.move(c, "RIGHTS_REVIEW", "sent by email", TODAY)
    _grant(c, "Fictional Cooling Co., FC-300 performance curve, under CC BY 4.0")
    intake.move(c, "DATA_EXTRACTION", "rights granted", TODAY)
    intake.extract(c, base)
    intake.move(c, "MODEL_MAPPING", "values read", TODAY)
    mapped = intake.map_equipment(c, MODULE)
    rated = mapped.params["cop"]["value"]
    # The rated point (its own row) against the curve's own 100 % row: two values the
    # sheet gives separately, so a difference between them is a real one.
    full = next(e for e in c.extracted if e.parameter == "COP at 100 %")
    curve = [e for e in c.extracted if e.parameter.startswith("COP at") and e is not full]
    residual = abs(full.normalized_value - rated) / rated  # type: ignore[operator]
    lines = ["", "## Reference check of the curve", "",
             f"- Rated point: COP {rated:g}; the curve's own 100 % row: "
             f"{full.normalized_value:g}; {residual:.2%} apart, against a tolerance of 1 %: "
             f"{'PASS' if residual <= 0.01 else 'FAIL'}.",
             f"- {len(curve)} part-load points are kept as given. `cooling.chw_plant` uses the "
             "rated point only, so they are not used and nothing is fitted to them: NOT_TESTED "
             "against the model.",
             "- Units normalized: capacity 300 TR to "
             f"{mapped.params['chiller_kw']['value']:g} kW; rated temperatures 44 F and 85 F "
             "to 6.667 and 29.444 degC."]  # fmt: skip
    intake.move(c, "VALIDATION", "mapped", TODAY)
    assert mapped.entry is not None
    found = intake.validate_equipment(mapped.entry, intake.source_record(c))
    intake.move(c, "CONTRIBUTOR_REVIEW", "report sent", TODAY)
    intake.save(c, base)
    return intake.report(c, mapped, found, lines)


def fixture_c(base: Path) -> str:
    """Incomplete, ambiguous and without rights: nothing is made or published."""
    c = _receive(HERE / "equipment/c-incomplete", base,
                 {"maker": "Fictional Cooling Co.", "product": "FC-1200"})  # fmt: skip
    intake.move(c, "RIGHTS_REVIEW", "sent by email", TODAY)
    # Read for review, with permission to read; nothing is permitted to be published.
    c.rights.update(inspect="granted", extract_values="granted")
    intake.move(c, "DATA_EXTRACTION", "permitted to read; publication not permitted", TODAY)
    intake.extract(c, base)
    mapped = intake.map_equipment(c, MODULE)
    assert mapped.entry is None, "nothing is made from an incomplete contribution"
    intake.move(c, "NEEDS_INFORMATION", "capacity unit ambiguous, COP missing", TODAY)
    intake.save(c, base)
    try:
        intake.move(c, "APPROVED", "tried", TODAY)
        refused = "FAIL: it could be approved"
    except intake.IntakeError as exc:
        refused = f"approval refused, as it must be: {exc}"
    return intake.report(c, mapped, None, ["", "## Publication", "", f"- {refused}"])


GRID_DOCUMENT = {
    "where": "Example Land", "authority": "Fictional System Operator (synthetic)",
    "publisher": "Fictional System Operator", "published": "2026-11-01",
    "title": "Requirements for data centers as consumers of power, issue 1",
    "url": "https://example.invalid/requirements-issue-1.pdf", "sections": "4.2 to 4.5",
    "status": "consultation", "revision": "issue 1",
    "applies_to": "Synthetic: consumption facilities of 50 MW or more.",
}  # fmt: skip


Grid = tuple[intake.Contribution, intake.GridMapped]


def _grid(folder: Path, base: Path, subject: dict[str, str], version: int = 1,
          supersedes: str = "", source: str = "") -> Grid:  # fmt: skip
    """The authority's document (a synthetic PDF, read by a person) and the table read from it."""
    documents = [(p.name, p.read_bytes()) for p in sorted(folder.glob("*.csv"))]
    if source:
        documents.insert(0, (source, (folder / source).read_bytes()))
    c = intake.receive("grid", subject, documents, "email", "fixture <none>", base, TODAY)
    intake.move(c, "RIGHTS_REVIEW", "sent by email", TODAY)
    c.rights.update(inspect="granted", extract_values="granted", publish_values="granted",
                    commercial_use="granted", redistribute_document="not_granted",
                    use_trademarks="not_granted")  # fmt: skip
    c.attribution = f"{subject.get('authority', '')}, {subject.get('title', '')}"
    intake.move(c, "DATA_EXTRACTION", "a public document", TODAY)
    intake.extract(c, base)
    intake.move(c, "MODEL_MAPPING", "values read", TODAY)
    return c, intake.map_grid(c, version, supersedes)


#: Files a fixture makes beside it, with their text: written, or with --check compared.
MADE: dict[Path, str] = {}


def _play(profile: dict[str, Any], folder: Path, base: Path) -> list[str]:
    """Play the requirements file against the generic facility; keep it to be written."""
    from agentic_datacenter.core.profile import load_profile
    from agentic_datacenter.scenarios.grid_check import check, load_requirements, problems, render

    found = problems(profile)
    if found:
        return [f"- FAIL: {p}" for p in found]
    text = yaml.safe_dump(profile, sort_keys=False)
    MADE[folder / f"{profile['id']}.yaml"] = text
    played = base / f"{profile['id']}.yaml"
    played.parent.mkdir(parents=True, exist_ok=True)
    played.write_text(text, "utf-8")
    result = check(load_requirements(played), load_profile(REPO / "profiles/generic_dc.yaml"))
    return ["- PASS: the requirements file is valid", "", "```text",
            render(result).rstrip(), "```"]  # fmt: skip


def grid_a(base: Path) -> str:
    """One public document: a requirements file, played, reported."""
    c, mapped = _grid(HERE / "grid/a-public-document", base, dict(GRID_DOCUMENT),
                      source="requirements-issue-1.pdf")  # fmt: skip
    intake.move(c, "VALIDATION", "mapped", TODAY)
    assert mapped.profile is not None
    lines = _play(mapped.profile, HERE / "grid/a-public-document", base)
    intake.move(c, "CONTRIBUTOR_REVIEW", "report sent", TODAY)
    return intake.report(c, mapped, [], ["", "## Played against the generic facility", "", *lines])


def grid_b(base: Path) -> str:
    """A revised requirement: version 2 supersedes version 1, both kept, outcomes compared."""
    from agentic_datacenter.scenarios.grid_check import versions

    one_c, one = _grid(HERE / "grid/a-public-document", base, dict(GRID_DOCUMENT),
                       source="requirements-issue-1.pdf")  # fmt: skip
    revised = {**GRID_DOCUMENT, "revision": "issue 2", "published": "2026-11-20",
               "title": "Requirements for data centers as consumers of power, issue 2",
               "url": "https://example.invalid/requirements-issue-2.pdf"}  # fmt: skip
    assert one.profile is not None
    c, two = _grid(HERE / "grid/b-revised", base, revised, 2, one.profile["id"],
                   source="requirements-issue-2.pdf")  # fmt: skip
    intake.move(c, "VALIDATION", "mapped", TODAY)
    assert two.profile is not None
    folder = HERE / "grid/b-revised"
    first = _play(one.profile, folder, base / "b")
    second = _play(two.profile, folder, base / "b")
    chain = versions(base / "b")
    del one_c
    intake.move(c, "CONTRIBUTOR_REVIEW", "report sent", TODAY)
    return intake.report(c, two, [], [
        "", "## Versions", "",
        f"- `{two.profile['id']}` supersedes `{one.profile['id']}`; both are kept: "
        + ("PASS" if not chain else "FAIL: " + "; ".join(chain)),
        "", "## Version 1, played", "", *first, "", "## Version 2, played", "", *second,
    ])  # fmt: skip


def grid_c(base: Path) -> str:
    """Unclear, unsupported, of unknown status: nothing is made and nothing claimed."""
    subject = {k: v for k, v in GRID_DOCUMENT.items() if k not in ("status", "applies_to")}
    c, mapped = _grid(HERE / "grid/c-unclear", base, {**subject, "status": "not sure"})
    assert mapped.profile is None, "nothing is made from an unclear contribution"
    intake.move(c, "NEEDS_INFORMATION", "status unknown; values unclear", TODAY)
    return intake.report(c, mapped, None, ["", "## Result", "",
                                           "- NOT_TESTED: no requirements file, so nothing was "
                                           "played and no result is claimed."])  # fmt: skip


FIXTURES: dict[str, Callable[[Path], str]] = {
    "equipment/a-simple": fixture_a,
    "equipment/b-curve": fixture_b,
    "equipment/c-incomplete": fixture_c,
    "grid/a-public-document": grid_a,
    "grid/b-revised": grid_b,
    "grid/c-unclear": grid_c,
}


def main(argv: list[str] | None = None) -> int:
    """Run the fixtures."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--only", action="append", default=[])
    args = parser.parse_args(argv)
    stale = []
    MADE.clear()
    for name, run in FIXTURES.items():
        if args.only and name not in args.only:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            text = run(Path(tmp) / "intake")
        out = HERE / name / "report.md"
        if args.check:
            if not out.is_file() or out.read_text("utf-8") != text:
                stale.append(str(out.relative_to(REPO)))
        else:
            out.write_text(text, "utf-8")
            print(f"wrote {out.relative_to(REPO)}")
    for path, text in MADE.items():
        if args.check:
            if not path.is_file() or path.read_text("utf-8") != text:
                stale.append(str(path.relative_to(REPO)))
        else:
            path.write_text(text, "utf-8")
            print(f"wrote {path.relative_to(REPO)}")
    if stale:
        print(f"not current: {', '.join(stale)}; run {Path(__file__).name}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
