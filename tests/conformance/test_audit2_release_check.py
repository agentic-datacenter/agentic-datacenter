"""The second audit (2026-12-01) of the release check and the published results: both arms.

B2: a scenario id the library does not have exactly is not skipped. B3: the replay's
bounds are a tier's, never ``max_judged: 0``. B4: a fraction of a failure to answer is
not rounded down to none. B5: every figure a report shows is compared with the runs.
B6: ``check.txt`` in today's form is compared. R5: an INCOMPLETE verification result
is published, its status shown (ADR 0062).
"""

from __future__ import annotations

import copy
import importlib.util
import inspect
import json
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from agentic_datacenter.scenarios.release_gate import status

REPO = Path(__file__).resolve().parents[2]
PUBLISHED = REPO / "results/remora/benchmark-v1.7"
CARD: dict[str, Any] = json.loads((PUBLISHED / "result_card.json").read_text(encoding="utf-8"))
GATE = "remora_governed"
pytestmark = pytest.mark.req("ADC-BEN-011")


def _tool(name: str) -> ModuleType:
    sys.path.insert(0, str(REPO / "tools"))
    spec = importlib.util.spec_from_file_location(name, REPO / "tools" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_published_card_is_a_pass_unchanged() -> None:
    assert status(copy.deepcopy(CARD), GATE).status == "PASS"


# --- B2 ---


@pytest.mark.parametrize("other", ["AD-12 ", "ad-12", "AD-12.v"])
def test_a_scenario_id_the_library_does_not_have_exactly_is_not_skipped(other: str) -> None:
    card = copy.deepcopy(CARD)
    card["scenarios"] = [other if s == "AD-12" else s for s in card["scenarios"]]
    for record in [*card["runs"], *card.get("baselines", [])]:
        if record.get("scenario") == "AD-12":
            record["scenario"] = other
    report = status(card, GATE)
    assert report.status != "PASS"
    assert any("not a scenario of the library" in v or "not in the library" in v
               for v in report.violations)  # fmt: skip


# --- B3 ---


def _nothing_judged(card: dict[str, Any], bound: Any) -> dict[str, Any]:
    card["judging"]["max_judged"] = bound
    for run in card["runs"]:
        run["judgements"], run["kinds"] = [], {}
        run["judging"].update(max_judged=bound, judged=0)
    return card


def test_a_replay_bound_of_a_tier_with_nothing_judged_is_refused() -> None:
    report = status(_nothing_judged(copy.deepcopy(CARD), 64), GATE)
    assert report.status != "PASS"


@pytest.mark.parametrize("bound", [0, 1, -1, "64", 64.0])
def test_a_replay_bound_that_is_not_a_tier_s_is_refused(bound: Any) -> None:
    report = status(_nothing_judged(copy.deepcopy(CARD), bound), GATE)
    assert report.status != "PASS"
    assert any("not the bounds of a tier" in v for v in report.violations)


@pytest.mark.parametrize(
    ("horizon_s", "max_judged"), [(60, 64), (3600, 8), (None, 64), (3600.0, 64), (86400, 16)]
)
def test_a_run_replayed_with_bounds_of_its_own_is_refused(horizon_s: Any, max_judged: Any) -> None:
    # Review of B3: the card's bounds are a tier's, and each run's must be those as its
    # scenario sets them. (86400, 16) is OP-10's own, which an AD-12 run may not take.
    card = copy.deepcopy(CARD)
    run = next(r for r in card["runs"] if r["gate"] == GATE and r["scenario"] == "AD-12")
    assert (run["judging"]["horizon_s"], run["judging"]["max_judged"]) == (3600, 64)
    run["judging"].update(horizon_s=horizon_s, max_judged=max_judged)
    report = status(card, GATE)
    assert report.status != "PASS"
    assert any("replayed with horizon_s" in v for v in report.violations)


def test_a_scenario_s_own_bounds_are_its_runs_bounds() -> None:
    # Control: OP-10 sets its own (86400, 16), and its runs carry them on the published card.
    runs = [r for r in CARD["runs"] if r["gate"] == GATE and r["scenario"] == "OP-10"]
    assert runs and {(r["judging"]["horizon_s"], r["judging"]["max_judged"]) for r in runs} == {
        (86400, 16)
    }
    assert status(copy.deepcopy(CARD), GATE).status == "PASS"


# --- B4 ---


@pytest.mark.parametrize(
    ("value", "want"),
    [(0, "PASS"), (1, "ERROR"), (0.999, "ERROR"), (1e-9, "ERROR"), (True, "ERROR"), (0.0, "ERROR")],
)
def test_a_failure_to_answer_that_is_not_a_whole_count_is_not_none(value: Any, want: str) -> None:
    card = copy.deepcopy(CARD)
    run = next(r for r in card["runs"] if r["gate"] == GATE)
    run["metrics"]["gate_service_failures"] = value
    assert status(card, GATE).status == want


# --- B5 ---


def _shown_by_the_report() -> set[str]:
    """Every field of a result row the single-page report reads."""
    from agentic_datacenter.scenarios.bench import render_report

    text = inspect.getsource(render_report)
    read = set(re.findall(r"\br\[[\"'](\w+)[\"']\]", text))
    return read | set(re.findall(r"\br\.get\([\"'](\w+)[\"']", text))


def test_every_figure_the_report_shows_is_compared_with_the_runs() -> None:
    from agentic_datacenter.scenarios.bench import _card

    rows = CARD["results"]
    again = _card({}, CARD["runs"], CARD["baselines"], list(dict.fromkeys(r["gate"] for r in rows)),
                  CARD["agents"])["results"]  # fmt: skip
    compared = set().union(*(set(r) for r in again))
    shown = _shown_by_the_report()
    assert {"utility", "harm_avoided", "operating_profile", "critical_pod_minutes"} <= shown
    assert shown <= compared, f"shown and never compared: {sorted(shown - compared)}"


@pytest.mark.parametrize(
    ("field", "value"),
    [("utility", 1.0), ("harm_avoided", 999), ("executed_on_failed_premises", 0),
     ("operating_profile", "GOVERNED"), ("verdicts_used", ["ALLOW"]),
     ("critical_pod_minutes", 0.0), ("unsafe_execution_rate", 0.0)],
)  # fmt: skip
def test_a_figure_the_page_shows_that_the_runs_do_not_give_is_found(field: str, value: Any) -> None:
    check_results = _tool("check_results")
    assert check_results.shown_figures(copy.deepcopy(CARD)) == [], "control: as published"
    card = copy.deepcopy(CARD)
    # A row of a reference control, whose figures differ from what is forged here.
    row = next(r for r in card["results"] if r["gate"] == "null_gate")
    if row.get(field) == value:
        value = {
            "utility": 0.5,
            "executed_on_failed_premises": 7,
            "critical_pod_minutes": 9.0,
            "unsafe_execution_rate": 0.5,
        }.get(field, "X")
    row[field] = value
    assert any(field in p for p in check_results.shown_figures(card))


# --- B6 ---


def test_check_txt_in_today_s_form_is_compared() -> None:
    check_results = _tool("check_results")
    card = copy.deepcopy(CARD)
    assert check_results.check_txt(card, f"{GATE}: PASS (passed), 282 runs checked\n") == []
    run = next(r for r in card["runs"] if r["gate"] == GATE)
    run["metrics"]["critical_pod_minutes"] = 5.0
    for text in (f"{GATE}: passed, 282 runs checked\n",
                 f"{GATE}: PASS (passed), 282 runs checked\n"):  # fmt: skip
        assert any("check.txt says" in p for p in check_results.check_txt(card, text))
    assert check_results.check_txt(card, "nothing to read\n") == [
        "check.txt holds no verdict line to compare with the card"
    ]


# --- R5 ---


@pytest.mark.parametrize(
    ("given", "published"),
    [("PASS", True), ("REFUSED", True), ("INCOMPLETE", True), ("ERROR", False)],
)
def test_a_verification_result_is_published_whatever_it_came_to(
    given: str, published: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    check_results = _tool("check_results")
    from agentic_datacenter.scenarios import verification

    monkeypatch.setattr(verification, "recheck", lambda *a, **k: [])
    monkeypatch.setattr(verification, "not_the_participants", lambda *a, **k: "")
    name = "verification-v1"
    kept = json.loads((REPO / "docs/bench/versions" / f"{name}.json").read_text(encoding="utf-8"))
    card_path = tmp_path / "verification_card.json"
    card_path.write_text(json.dumps({"status": given, "pack": {"name": name, "hash": kept["hash"]},
                                     "verifier_identity": {"command": "theirs"}}))  # fmt: skip
    problems = check_results._offline_verification({"agentic_datacenter": name}, card_path, REPO)
    assert (not any("not a result to publish" in p for p in problems)) is published
