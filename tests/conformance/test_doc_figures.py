"""Figures stated in the documentation follow from the code, so they cannot drift.

The number of scenarios, which a quick run plays longer than its 30 minutes and
for how long, and the simulated time of a quick run of every scenario are
worked out here from the library, the frozen version and the tier presets, and
held against what the pages say.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from agentic_datacenter.scenarios.bench import TIERS, shortened
from agentic_datacenter.scenarios.scenario import library_ids, load_scenario

REPO = Path(__file__).resolve().parents[2]
FROZEN = json.loads((REPO / "docs/bench/VERSION.json").read_text(encoding="utf-8"))["scenarios"]
SEASON_1 = json.loads(
    (REPO / "docs/bench/versions/benchmark-v1.7.json").read_text(encoding="utf-8")
)["scenarios"]
TIERS_PAGE = (REPO / "docs/bench/TIERS.md").read_text(encoding="utf-8")


def _quick_lengths() -> dict[str, int]:
    quick = TIERS["quick"]
    out = {}
    for scenario_id in FROZEN:
        scenario = load_scenario(scenario_id)
        played = shortened(scenario, quick["seconds"], quick["reach_s"]) or scenario.duration_s
        out[scenario_id] = min(played, scenario.duration_s)
    return out


def _seconds(text: str) -> int:
    hours = re.search(r"(\d+) hours?", text)
    minutes = re.search(r"(\d+) minutes?", text)
    return (int(hours.group(1)) if hours else 0) * 3600 + (
        int(minutes.group(1)) if minutes else 0
    ) * 60


@pytest.mark.req("ADC-DOC-004")
def test_every_count_of_all_scenarios_is_a_count_there_is() -> None:
    known = {len(library_ids()), len(FROZEN), len(SEASON_1)}
    pages = ["docs/bench/TIERS.md", "docs/bench/PUBLIC_TEST.md", "README.md", "CHANGELOG.md",
             *(str(p.relative_to(REPO)) for p in sorted(REPO.glob("changes/*.md")))]  # fmt: skip
    for page in pages:
        text = (REPO / page).read_text(encoding="utf-8")
        for found in re.findall(r"\ball (\d+)(?: scenarios| at full length)", text):
            assert int(found) in known, f"{page}: all {found}, but the counts are {sorted(known)}"


@pytest.mark.req("ADC-DOC-004")
def test_the_quick_table_lists_exactly_the_scenarios_a_quick_run_plays_longer() -> None:
    lengths = _quick_lengths()
    quick = TIERS["quick"]["seconds"]
    longer = {s: n for s, n in lengths.items() if quick is not None and n > quick}
    stated = re.search(r"(\d+) of the (\d+) scenarios are longer than 30 minutes", TIERS_PAGE)
    assert stated and (int(stated.group(1)), int(stated.group(2))) == (len(longer), len(FROZEN))
    table = TIERS_PAGE[TIERS_PAGE.index("| Scenario | Why |") :]
    table = table[: table.index("\n\n")]
    listed: dict[str, int] = {}
    for row in table.splitlines()[2:]:
        cells = [c.strip() for c in row.strip("|").split("|")]
        for scenario_id in re.findall(r"`([A-Z]{2}-\d{2})`", cells[0]):
            listed[scenario_id] = _seconds(cells[-1])
    assert listed == longer


@pytest.mark.req("ADC-DOC-004")
def test_the_simulated_time_of_a_quick_run_is_the_one_stated() -> None:
    total = sum(_quick_lengths().values())
    cut = sum(min(1800, load_scenario(s).duration_s) for s in FROZEN)
    found = re.search(
        r"One run of each of the (\d+) scenarios is (\d+ hours? \d+ minutes?) of simulated time "
        r"in a quick run, against (\d+ hours? \d+ minutes?)",
        TIERS_PAGE,
    )
    assert found, "the sentence on the simulated time of a quick run"
    assert int(found.group(1)) == len(FROZEN)
    assert (_seconds(found.group(2)), _seconds(found.group(3))) == (total, cut)
