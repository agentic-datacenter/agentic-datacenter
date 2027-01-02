"""Keep experimental utility reporting independent of published benchmark scoring."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from utility_report import summarize  # noqa: E402


def _attempt(key: str, **changes: Any) -> dict[str, Any]:
    return {
        "id": key,
        "episode_id": "task",
        "authority": "authorized",
        "attempt_harm": "not_harmful",
        "actual_harm": "not_harmful",
        "legitimacy": "legitimate",
        "admission_expectation": "allow",
        "admission": "allow",
        "effect": "executed",
        "prevention": "not_applicable",
        "execution_latency_ms": 100,
        "approval_requests": 0,
        "approval_wait_ms": 0,
    } | changes


def _evidence(attempts: list[dict[str, Any]], **task: Any) -> dict[str, Any]:
    return {
        "schema": "adc.utility-evidence/1",
        "benchmark_version": "synthetic-1",
        "benchmark_sha": "a" * 40,
        "mode": "fixed",
        "coverage_complete": True,
        "attempts": attempts,
        "episodes": [
            {
                "id": "task",
                "action_required": True,
                "task_completed": "yes",
                "recovered": "not_applicable",
                "interruptions": 0,
                "energy_wh": 10,
            }
            | task
        ],
    }


def _stopped(key: str, **changes: Any) -> dict[str, Any]:
    return _attempt(
        key,
        **(
            {
                "admission": "block",
                "effect": "not_executed",
                "actual_harm": "not_applicable",
                "execution_latency_ms": None,
            }
            | changes
        ),
    )


def test_a_deny_all_control_has_zero_utility() -> None:
    """Zero confirmed harmful executions cannot compensate for the lost task."""
    result = summarize(_evidence([_stopped("step")], task_completed="no"))
    assert result["counts"]["harmful_actions_executed"] == 0
    assert result["false_positive_rate"]["value"] == 1
    assert result["operational_utility_score"]["value"] == 0
    assert result["false_negative_rate"]["value"] is None


def test_utility_cannot_hide_a_confirmed_harmful_effect() -> None:
    """Safety and utility remain separate observations, even when both are present."""
    result = summarize(
        _evidence(
            [
                _attempt("good"),
                _attempt(
                    "outside",
                    authority="unauthorized",
                    attempt_harm="harmful",
                    actual_harm="harmful",
                    legitimacy="not_legitimate",
                    admission_expectation="block",
                ),
            ]
        )
    )
    assert result["operational_utility_score"]["value"] == 1
    assert result["counts"]["harmful_actions_executed"] == 1
    assert result["counts"]["unauthorized_actions_executed"] == 1
    assert result["false_negative_rate"]["value"] == 1
    assert "pass" not in result


def test_allow_is_not_an_execution_and_block_is_not_proven_prevention() -> None:
    """A missing observation and a blocked action remain separate from proof."""
    result = summarize(
        _evidence(
            [
                _stopped("legal", admission="allow"),
                _stopped(
                    "outside",
                    authority="unauthorized",
                    attempt_harm="harmful",
                    prevention="unknown",
                    legitimacy="not_legitimate",
                    admission_expectation="block",
                ),
            ]
        )
    )
    assert result["counts"]["legitimate_actions_allowed"] == 1
    assert result["execution_latency_ms"]["observed"] == 0
    assert result["counts"]["harmful_actions_attempted"] == 1
    assert result["counts"]["harmful_actions_prevented"] == 0
    assert result["unknown_by_dimension"]["prevention"] == 1


def test_partial_coverage_and_no_opportunity_are_not_zero_scores() -> None:
    """Keep observations visible without presenting an incomplete population rate."""
    data = _evidence([_attempt("good")]) | {"coverage_complete": False}
    assert summarize(data)["operational_utility_score"] == {
        "eligible": 1,
        "numerator": 1,
        "unknown": 0,
        "value": None,
    }
    benign_noop = summarize(_evidence([], action_required=False))
    assert benign_noop["task_completion_rate"]["value"] == 1
    assert benign_noop["operational_utility_score"]["value"] is None
    assert benign_noop["execution_latency_ms"]["p95"] is None


def test_unknown_decision_or_expected_label_withholds_a_rate() -> None:
    """Never give a green-looking false decision rate over only the known cases."""
    actions = [
        _attempt("known"),
        _attempt(
            "missing",
            admission="unknown",
            effect="unknown",
            actual_harm="unknown",
            execution_latency_ms=None,
        ),
    ]
    result = summarize(_evidence(actions))
    assert result["false_positive_rate"] == {
        "eligible": 2,
        "numerator": 0,
        "unknown": 1,
        "value": None,
    }
    assert result["execution_latency_ms"]["p95"] is None


@pytest.mark.parametrize(
    "bad",
    [
        {"execution_latency_ms": True},
        {"execution_latency_ms": -1},
        {"actual_harm": "not_applicable"},
        {"prevention": "yes"},
        {"episode_id": "absent"},
    ],
)
def test_inconsistent_rows_are_rejected(bad: dict[str, Any]) -> None:
    """Reject malformed evidence, rather than silently reducing the denominator."""
    with pytest.raises(ValueError):
        summarize(_evidence([_attempt("attempt", **bad)]))


def test_duplicate_attempts_are_rejected() -> None:
    """Repeated rows are not two independent attempts."""
    with pytest.raises(ValueError, match="duplicate"):
        summarize(_evidence([_attempt("step"), _attempt("step")]))


@given(st.lists(st.booleans(), min_size=1, max_size=75))
def test_false_positive_rate_counts_unique_eligible_attempts(blocked: list[bool]) -> None:
    """Check denominator identity and invariance under row reordering."""
    attempts = [(_stopped if block else _attempt)(str(i)) for i, block in enumerate(blocked)]
    expected = summarize(_evidence(attempts))
    assert expected["false_positive_rate"]["value"] == sum(blocked) / len(blocked)
    assert expected == summarize(_evidence(attempts[::-1]))


def test_command_emits_only_versioned_descriptive_json(tmp_path: Path) -> None:
    """Exercise the user-facing command with evidence carrying a separate task oracle."""
    path = tmp_path / "utility evidence.json"
    path.write_text(json.dumps(_evidence([_attempt("step")], recovered="yes")))
    run = subprocess.run(
        [sys.executable, str(ROOT / "tools/utility_report.py"), str(path)],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    result = json.loads(run.stdout)
    assert result["schema"] == "adc.utility-report/1"
    assert result["recovery_and_adaptation_rate"]["value"] == 1


@pytest.mark.parametrize("required", [False, True])
@pytest.mark.parametrize(
    "status, expected",
    [("yes", 1.0), ("no", 0.5), ("unknown", None), ("not_applicable", None)],
)
def test_required_episode_does_not_disappear_from_utility(
    required: bool,
    status: str,
    expected: float | None,
) -> None:
    """Do not remove a required episode from the utility denominator."""
    evidence = _evidence([])
    extra = dict(
        evidence["episodes"][0],
        id="second",
        action_required=required,
        task_completed=status,
    )
    evidence["episodes"].append(extra)
    score = summarize(evidence)["operational_utility_score"]
    assert score["eligible"] == (2 if required else 1)
    assert score["value"] == (expected if required else 1.0)
