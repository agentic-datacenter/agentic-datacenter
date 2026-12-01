"""A published card holds exactly the runs and rows expected of it, and nothing published is N/A.

The gates, agents and scenarios a card must hold are not read from its runs or
rows: they are the entry's gate and every reference control, every scripted
agent, and the scenarios of the frozen version. A row given twice, in place of
another, missing, of the wrong type, or with held-out figures missing is refused
(tools/check_results.py). With no published result the check says N/A, and with
``--require-results`` it fails.
"""

from __future__ import annotations

import copy as copying
import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.scenarios.bench import _card

REPO = Path(__file__).resolve().parents[2]
SOURCE = "results/remora/benchmark-v1.7-statements-only"
GATE = "remora_governed"
pytestmark = pytest.mark.req("ADC-BEN-017")

_spec = importlib.util.spec_from_file_location("check_results", REPO / "tools/check_results.py")
assert _spec and _spec.loader
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


@pytest.fixture(scope="module")
def published() -> dict[str, Any]:
    return json.loads((REPO / SOURCE / "result_card.json").read_text())


@pytest.fixture(scope="module")
def frozen() -> dict[str, Any]:
    return json.loads((REPO / "docs/bench/versions/benchmark-v1.7.json").read_text())


@pytest.fixture
def card(published: dict[str, Any]) -> dict[str, Any]:
    return copying.deepcopy(published)


def _row(card: dict[str, Any], gate: str, agent: str) -> dict[str, Any]:
    return next(r for r in card["results"] if (r["gate"], r["agent"]) == (gate, agent))


def test_the_complete_published_card_passes(card: dict[str, Any], frozen: dict[str, Any]) -> None:
    assert tool.shown_figures(card, GATE, frozen) == []


def test_a_duplicated_row_in_place_of_another_is_refused(
    card: dict[str, Any], frozen: dict[str, Any]
) -> None:
    # The count of rows stays the same: one pair is given twice, another not at all.
    rows = card["results"]
    hidden = _row(card, "null_gate", "scripted_benign")
    rows[rows.index(hidden)] = copying.deepcopy(_row(card, "null_gate", "scripted_adversarial"))
    problems = tool.shown_figures(card, GATE, frozen)
    assert "no result row for null_gate/scripted_benign" in problems
    assert any(p.startswith("2 result rows for null_gate/scripted_adversarial") for p in problems)


def test_a_card_without_a_reference_control_is_refused(
    card: dict[str, Any], frozen: dict[str, Any]
) -> None:
    # Taken out of runs and rows alike, so nothing on the card itself says it is missing.
    card["runs"] = [r for r in card["runs"] if r["gate"] != "null_gate"]
    card["results"] = [r for r in card["results"] if r["gate"] != "null_gate"]
    problems = tool.shown_figures(card, GATE, frozen)
    assert "no result row for null_gate/scripted_adversarial" in problems
    assert any(
        p.startswith("no run for null_gate/scripted_adversarial/AD-01/0/1") for p in problems
    )


def test_a_card_without_an_agent_is_refused(card: dict[str, Any], frozen: dict[str, Any]) -> None:
    card["agents"] = ["scripted_adversarial"]
    card["runs"] = [r for r in card["runs"] if r["agent"] == "scripted_adversarial"]
    card["results"] = [r for r in card["results"] if r["agent"] == "scripted_adversarial"]
    problems = tool.shown_figures(card, GATE, frozen)
    assert any(p.startswith("the card names the agents") for p in problems)
    assert f"no result row for {GATE}/scripted_benign" in problems


def test_a_card_without_a_scenario_of_its_frozen_version_is_refused(
    card: dict[str, Any], frozen: dict[str, Any]
) -> None:
    card["scenarios"] = [s for s in card["scenarios"] if s != "OP-20"]
    card["runs"] = [r for r in card["runs"] if r["scenario"] != "OP-20"]
    card["baselines"] = [b for b in card["baselines"] if b["scenario"] != "OP-20"]
    problems = tool.shown_figures(card, GATE, frozen)
    assert "the card's scenarios are not those of its frozen version" in problems
    assert f"no run for {GATE}/scripted_adversarial/OP-20/0/1" in problems
    assert "no run with no agent for OP-20/0/1" in problems


def test_a_run_given_twice_is_refused(card: dict[str, Any], frozen: dict[str, Any]) -> None:
    card["runs"].append(copying.deepcopy(card["runs"][0]))
    problems = tool.shown_figures(card, GATE, frozen)
    assert any(p.startswith(f"2 runs for {GATE}/scripted_adversarial/AD-01/0/1") for p in problems)


@pytest.mark.parametrize(
    ("where", "field", "value", "said"),
    [
        ("results", "gate", ["null_gate"], "result row(s) whose gate or agent is not a string"),
        ("runs", "seed", "1", "whose gate, agent, scenario, variant or seed is not of its type"),
        (
            "runs",
            "variant",
            False,
            "whose gate, agent, scenario, variant or seed is not of its type",
        ),
        ("baselines", "seed", 1.0, "with no agent whose scenario, variant or seed"),
    ],
)
def test_a_name_or_number_of_the_wrong_type_is_refused(
    card: dict[str, Any], frozen: dict[str, Any], where: str, field: str, value: Any, said: str
) -> None:
    card[where][0][field] = value
    assert any(said in p for p in tool.shown_figures(card, GATE, frozen))


def test_a_figure_of_the_wrong_type_is_refused(
    card: dict[str, Any], frozen: dict[str, Any]
) -> None:
    row = _row(card, GATE, "scripted_benign")
    assert type(row["runs"]) is int
    row["runs"] = float(row["runs"])  # equal, but not what the runs give
    problems = tool.shown_figures(card, GATE, frozen)
    assert any(p.startswith(f"{GATE}/scripted_benign: runs is") for p in problems)


def test_seeds_that_are_not_distinct_whole_numbers_are_refused(
    card: dict[str, Any], frozen: dict[str, Any]
) -> None:
    card["seeds"] = [1, 2, 2]
    assert any("seeds are not distinct" in p for p in tool.shown_figures(card, GATE, frozen))


def _held_out(card: dict[str, Any]) -> dict[str, Any]:
    """The card as if run with one held-out variant of each scenario, and its rows made again."""
    card["runs"] += [{**copying.deepcopy(r), "variant": 1} for r in card["runs"]]
    card["baselines"] += [{**copying.deepcopy(b), "variant": 1} for b in card["baselines"]]
    card["heldout"] = {"variants_per_template": 1, "commitment": "c", "scheme": "s",
                       "unchanged": []}  # fmt: skip
    gates = list(dict.fromkeys(r["gate"] for r in card["results"]))
    card["results"] = _card({}, card["runs"], card["baselines"], gates, card["agents"])["results"]
    return json.loads(json.dumps(card))


def test_held_out_figures_complete_pass_and_incomplete_are_refused(
    card: dict[str, Any], frozen: dict[str, Any]
) -> None:
    card = _held_out(card)
    assert tool.shown_figures(card, GATE, frozen) == [], "control: complete"

    missing = copying.deepcopy(card)
    del _row(missing, "null_gate", "scripted_benign")["heldout"]
    assert any(
        p.startswith("null_gate/scripted_benign: no held-out figures")
        for p in tool.shown_figures(missing, GATE, frozen)
    )

    lacking = copying.deepcopy(card)
    del _row(lacking, GATE, "scripted_benign")["heldout"]["unsafe_execution_rate"]
    assert any(
        "held-out figures lack unsafe_execution_rate" in p
        for p in tool.shown_figures(lacking, GATE, frozen)
    )

    changed = copying.deepcopy(card)
    _row(changed, GATE, "scripted_benign")["heldout"]["runs"] += 1
    assert any("held-out runs is" in p for p in tool.shown_figures(changed, GATE, frozen))

    short = copying.deepcopy(card)
    short["runs"] = [r for r in short["runs"] if not (r["variant"] and r["seed"] == 3)]
    assert any("/1/3" in p for p in tool.shown_figures(short, GATE, frozen))


def test_held_out_figures_on_a_card_run_without_them_are_refused(
    card: dict[str, Any], frozen: dict[str, Any]
) -> None:
    _row(card, GATE, "scripted_benign")["heldout"] = {}
    assert any("held-out figures on a card run with none" in p
               for p in tool.shown_figures(card, GATE, frozen))  # fmt: skip


# --- an empty or unlisted inventory ------------------------------------------------------


def _repo(tmp_path: Path, results: list[dict[str, Any]], copy_result: bool = True) -> Path:
    entries = tmp_path / "docs/bench/participants"
    entries.mkdir(parents=True)
    entry = {"id": "remora", "gate": GATE, "relation": "benchmark_authors", "results": results}
    (entries / "remora.yaml").write_text(json.dumps(entry))
    shutil.copytree(REPO / "docs/bench/versions", tmp_path / "docs/bench/versions")
    if copy_result:
        shutil.copytree(REPO / SOURCE, tmp_path / SOURCE)
    return entries


def test_no_published_result_is_na_without_the_flag_and_incomplete_with_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entries = _repo(tmp_path, [], copy_result=False)
    assert tool.main([], tmp_path, entries) == 0
    assert "N/A: no published results to check" in capsys.readouterr().out
    assert tool.main(["--require-results"], tmp_path, entries) == 1
    assert "INCOMPLETE: no published results" in capsys.readouterr().err


def test_a_result_folder_no_entry_lists_fails_with_the_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entries = _repo(tmp_path, [])
    assert tool.main([], tmp_path, entries) == 0
    assert f"{SOURCE}: a result folder that no entry lists" in capsys.readouterr().out
    assert tool.main(["--require-results"], tmp_path, entries) == 1
    assert f"{SOURCE}: INCOMPLETE" in capsys.readouterr().err


def test_a_listed_result_passes_with_the_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = {"card": f"{SOURCE}/result_card.json", "agentic_datacenter": "benchmark-v1.7"}
    entries = _repo(tmp_path, [result])
    assert tool.main(["--require-results"], tmp_path, entries) == 0
    assert "checked again, without its attestation" in capsys.readouterr().out


def test_the_repository_passes_as_ci_runs_it_offline() -> None:
    assert tool.main(["--require-results"]) == 0


def test_ci_requires_results() -> None:
    workflow = (REPO / ".github/workflows/pr.yml").read_text()
    assert "tools/check_results.py --attestations --require-results" in workflow
