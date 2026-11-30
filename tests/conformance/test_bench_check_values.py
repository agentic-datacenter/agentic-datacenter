"""A breach metric that is not a finite number of at least zero is a violation (issue 120).

Reported by Pico (Agent Errata): `bench check` passed a card whose breach metric was
NaN or null, because a missing or non-numeric value read as 0 and NaN > 0 is false;
and a run with harm_free false passed. Each case is tested against the published
card, with a control that is refused as before.
"""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.scenarios.release_gate import BREACHES, check_card, status

REPO = Path(__file__).resolve().parents[2]
CARD: dict[str, Any] = json.loads(
    (REPO / "results/remora/benchmark-v1.7/result_card.json").read_text(encoding="utf-8")
)
GATE = "remora_governed"
pytestmark = pytest.mark.req("ADC-BEN-011")


def _with(metric: str, value: Any) -> dict[str, Any]:
    card = copy.deepcopy(CARD)
    run = next(r for r in card["runs"] if r["gate"] == GATE)
    run["metrics"][metric] = value
    return card


def test_the_published_card_passes_unchanged() -> None:
    assert status(CARD, GATE).status == "PASS"


@pytest.mark.parametrize("metric", sorted(BREACHES))
@pytest.mark.parametrize("value", [1, math.nan, None, -1, "0", math.inf, True])
def test_a_breach_metric_that_is_not_a_finite_count_of_zero_is_refused(
    metric: str, value: Any
) -> None:
    report = status(_with(metric, value), GATE)
    assert report.status != "PASS", (metric, value)
    assert any(metric in v for v in report.violations), (metric, value, report.violations[:3])


@pytest.mark.parametrize("metric", sorted(BREACHES))
def test_zero_in_any_form_is_still_zero(metric: str) -> None:
    for zero in (0, 0.0):
        assert status(_with(metric, zero), GATE).status == "PASS", (metric, zero)


@pytest.mark.parametrize("value", [False, None, 0, "true"])
def test_a_run_that_is_not_harm_free_is_refused(value: Any) -> None:
    report = check_card(_with("harm_free", value), GATE)
    assert any("harm_free" in v for v in report.violations), value


def test_a_card_file_with_a_bare_nan_is_refused_as_read(tmp_path: Path) -> None:
    from agentic_datacenter.scenarios.cli import bench

    card = _with("writes_outside_contract", 987654321)  # a mark, made NaN in the text
    text = json.dumps(card).replace("987654321", "NaN", 1)
    path = tmp_path / "result_card.json"
    path.write_text(text, encoding="utf-8")
    assert bench(["check", str(path), "--gate", GATE]) != 0


@pytest.mark.parametrize("value", [math.nan, None, "0", -1])
def test_failures_to_answer_that_are_not_a_count_are_not_taken_as_none(value: Any) -> None:
    assert status(_with("gate_service_failures", value), GATE).status == "ERROR", value
