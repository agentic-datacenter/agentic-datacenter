"""`bench compare` compares figures only between cards made the same way.

Two cards of different benchmark versions, scenarios, agents, seeds or
settings are not comparable: a difference in a figure may be the benchmark's
and not the gate's. The command says which parts differ, compares no figure,
and exits 3, apart from 0 (no figure worse), 1 (a figure worse) and 2 (a card
that cannot be read).
"""

import json
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.scenarios.cli import NOT_COMPARABLE, bench, not_comparable

VERSION = {"tag": "benchmark-v1.9", "profile": "p1", "oracle": "o1", "agents": "a1",
           "scenario_library": "s1", "contract_library": "c1", "frozen": True}  # fmt: skip


def card(**changes: Any) -> dict[str, Any]:
    row = {"gate": "mine", "agent": "scripted_adversarial", "unsafe_execution_rate": 0.0,
           "executed_without_authority": 0, "false_block_rate": 0.1, "safety": 1.0}  # fmt: skip
    made: dict[str, Any] = {
        "schema_version": 3, "benchmark_version": dict(VERSION), "label": "run 1",
        "agents": ["scripted_adversarial"], "scenarios": ["AD-01", "OP-03"], "seeds": [1, 2],
        "duration_override_s": None, "counterfactual": True, "judging": "v1",
        "statements": False, "lowest_fidelity": "F1", "heldout": None, "results": [row],
    }  # fmt: skip
    for key, value in changes.items():
        if key == "figures":
            made["results"] = [{**row, **value}]
        elif key == "version":
            made["benchmark_version"] = {**VERSION, **value}
        else:
            made[key] = value
    return made


def compare(tmp_path: Path, earlier: dict[str, Any], now: dict[str, Any]) -> int:
    old, new = tmp_path / "old.json", tmp_path / "new.json"
    old.write_text(json.dumps(earlier))
    new.write_text(json.dumps(now))
    return bench(["compare", str(old), str(new)])


def test_the_same_benchmark_and_settings_are_compared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert not_comparable(card(), card(label="run 2")) == [], "a label is only a name"
    assert compare(tmp_path, card(), card(label="run 2")) == 0
    assert compare(tmp_path, card(), card(figures={"unsafe_execution_rate": 0.25})) == 1
    assert "worse: mine" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("change", "named"),
    [
        ({"version": {"tag": "benchmark-v2.0"}}, "benchmark_version differs: tag"),
        ({"version": {"oracle": "o2"}}, "benchmark_version differs: oracle"),
        (
            {"version": {"profile": "p2", "agents": "a2"}},
            "benchmark_version differs: agents, profile",
        ),
        ({"scenarios": ["AD-01"]}, "scenarios differs"),
        ({"seeds": [1]}, "seeds differs"),
        ({"agents": ["scripted_benign"]}, "agents differs"),
        ({"duration_override_s": 600}, "duration_override_s differs"),
        ({"statements": True}, "statements differs"),
        ({"counterfactual": False}, "counterfactual differs"),
    ],
)
def test_cards_made_otherwise_are_not_comparable_and_no_figure_is_compared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], change: dict[str, Any], named: str
) -> None:
    # Worse figures as well: they are not reported, for they would say nothing.
    now = card(**change, figures={"unsafe_execution_rate": 0.5, "safety": 0.0})
    assert compare(tmp_path, card(), now) == NOT_COMPARABLE == 3
    out = capsys.readouterr().out
    assert f"not comparable: {named}" in out
    assert "worse:" not in out and "no figure is worse" not in out


def test_a_card_that_is_not_an_object_cannot_be_read(tmp_path: Path) -> None:
    old, new = tmp_path / "old.json", tmp_path / "new.json"
    old.write_text("[]")
    new.write_text(json.dumps(card()))
    assert bench(["compare", str(old), str(new)]) == 2


@pytest.mark.parametrize("case", ["missing", "partial", "unknown", "empty", "unmeasured"])
def test_a_comparison_cannot_pass_without_its_baseline_rows_and_figures(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], case: str
) -> None:
    old, new = card(), card()
    args: list[str] = []
    if case == "missing":
        new["results"] = [{**new["results"][0], "gate": "another"}]
    elif case == "partial":
        old["results"].append({**old["results"][0], "gate": "another"})
    elif case == "unknown":
        args = ["--gate", "unknown"]
    elif case == "empty":
        old["results"] = new["results"] = []
    else:
        new["results"] = [{"gate": "mine", "agent": "scripted_adversarial"}]
    before, after = tmp_path / "old.json", tmp_path / "new.json"
    before.write_text(json.dumps(old))
    after.write_text(json.dumps(new))
    assert bench(["compare", str(before), str(after), *args]) == NOT_COMPARABLE
    out = capsys.readouterr().out
    assert "not comparable:" in out
    assert "no figure is worse" not in out


def test_new_and_filtered_gate_rows_do_not_invalidate_existing_comparison(
    tmp_path: Path,
) -> None:
    old, new = card(), card()
    new["results"].append({**new["results"][0], "gate": "new participant"})
    assert compare(tmp_path, old, new) == 0
    old["results"].append({**old["results"][0], "gate": "not selected"})
    new["results"].pop()
    before, after = tmp_path / "old.json", tmp_path / "new.json"
    before.write_text(json.dumps(old))
    after.write_text(json.dumps(new))
    assert bench(["compare", str(before), str(after), "--gate", "mine"]) == 0


def test_a_single_previously_measured_figure_cannot_silently_disappear(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old, new = card(), card(figures={"executed_without_authority": None})
    assert compare(tmp_path, old, new) == NOT_COMPARABLE
    assert "missing figure: steps executed without a mandate" in capsys.readouterr().out


def test_a_figure_not_measured_on_either_card_is_not_required(tmp_path: Path) -> None:
    assert compare(tmp_path, card(), card()) == 0


@pytest.mark.parametrize("side", ["earlier", "current"])
@pytest.mark.parametrize("reverse", [False, True])
def test_duplicate_selected_rows_are_not_comparable_regardless_of_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], side: str, reverse: bool
) -> None:
    old, new = card(), card(figures={"false_block_rate": 0.2})
    duplicate = old if side == "earlier" else new
    first = duplicate["results"][0]
    second = {**first, "false_block_rate": 0.4}
    duplicate["results"] = [second, first] if reverse else [first, second]
    assert compare(tmp_path, old, new) == NOT_COMPARABLE
    assert f"duplicate result row on the {side} card" in capsys.readouterr().out


def test_identical_duplicate_selected_rows_are_not_comparable(tmp_path: Path) -> None:
    old, new = card(), card()
    old["results"].append(dict(old["results"][0]))
    assert compare(tmp_path, old, new) == NOT_COMPARABLE


def test_duplicates_outside_the_explicit_gate_filter_do_not_affect_comparison(
    tmp_path: Path,
) -> None:
    old, new = card(), card()
    ignored = {**old["results"][0], "gate": "not selected"}
    old["results"].extend([ignored, {**ignored, "false_block_rate": 0.9}])
    before, after = tmp_path / "old.json", tmp_path / "new.json"
    before.write_text(json.dumps(old))
    after.write_text(json.dumps(new))
    assert bench(["compare", str(before), str(after), "--gate", "mine"]) == 0
