"""Findings of the third audit round (2026-12-01): a wrong conclusion, a missing count or a
crashed check is never taken as a pass."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from agentic_datacenter.scenarios import release_gate, verification, weekly_seal

REPO = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.req("ADC-BEN-011")


# --- A verifier passes only when every conclusion is the expected one -------------------


@pytest.mark.parametrize(
    ("given", "status"),
    [("cannot_tell", "PASS"), ("inconsistent", "REFUSED"), ("consistent", "REFUSED")],
)
def test_a_verifier_that_overstates_a_case_it_cannot_tell_is_refused(
    given: str, status: str
) -> None:
    rows = [
        {"expected": "consistent", "given": "consistent"},
        {"expected": "inconsistent", "given": "inconsistent"},
        {"expected": "cannot_tell", "given": given},
    ]
    assert verification.status(verification.counts(rows)) == status


def test_a_verifier_passes_only_when_every_case_is_correct() -> None:
    found = dict.fromkeys(("false_accept", "false_reject", "undecided", "overstated",
                           "errors"), 0)  # fmt: skip
    found.update(cases=3, answered=3, correct=2)
    assert verification.status(found) != "PASS"


# --- A weekly seal needs a count of the gate's failures, a whole number -----------------


def _report(**run: Any) -> dict[str, Any]:
    base = {"scenario": "WK-1", "agent": "scripted_benign", "sound": 1, "sound_executed": 1,
            "sound_refused": 0, "without_mandate_executed": 0, "gate_failed": 0}  # fmt: skip
    for key, value in run.items():
        if value is _ABSENT:
            base.pop(key)
        else:
            base[key] = value
    return {"week": "2026-W50", "gates": [{"gate": "g", "runs": [base]}]}


_ABSENT = object()


def test_a_week_with_no_failure_counted_as_zero_is_green() -> None:
    assert weekly_seal.judge(_report(), "g")["status"] == "GREEN"
    assert weekly_seal.judge(_report(gate_failed=1), "g")["status"] == "ORANGE"


@pytest.mark.parametrize("value", [_ABSENT, None, "", "0", 0.5, -1, True, float("nan")])
@pytest.mark.parametrize("count", ["gate_failed", "without_mandate_executed", "sound_refused"])
def test_a_missing_or_unreadable_failure_count_is_never_green(value: object, count: str) -> None:
    seal = weekly_seal.judge(_report(**{count: value}), "g")
    assert seal["status"] != "GREEN"


# --- A failure count is a whole number; a fraction is not rounded to none --------------


@pytest.mark.parametrize("value", [0.5, 0.0, 1.5, "1", None, True, -1, float("inf")])
def test_a_failure_count_that_is_not_a_whole_number_counts_as_a_failure(value: object) -> None:
    card = {"runs": [{"gate": "g", "metrics": {"gate_service_failures": value}}]}
    assert release_gate.errors(card, "g") >= 1


def test_a_whole_failure_count_is_taken_as_it_is() -> None:
    card = {"runs": [{"gate": "g", "metrics": {"gate_service_failures": n}} for n in (0, 2)]}
    assert release_gate.errors(card, "g") == 2


# --- The bench runner lets only a reference control's documented refusal through -------


def _release_check() -> str:
    flow = yaml.safe_load((REPO / ".github/workflows/bench-runner.yml").read_text("utf-8"))
    steps = [s for job in flow["jobs"].values() for s in job.get("steps", [])]
    return next(s["run"] for s in steps if s.get("name") == "Release check")


def _run(tmp_path: Path, gate: str, code: int, says: str) -> int:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "uv"
    fake.write_text(f"#!/bin/bash\nprintf '%s' {says!r}\nexit {code}\n", encoding="utf-8")
    fake.chmod(0o755)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "GATES": gate,
           "OUT": str(out)}  # fmt: skip
    shell = ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", _release_check()]
    done = subprocess.run(shell, env=env, capture_output=True, check=False)
    return done.returncode


def test_a_reference_controls_refusal_is_let_through(tmp_path: Path) -> None:
    said = "null_gate: REFUSED (REFUSED), 3 runs checked\n  violation: x\n"
    assert _run(tmp_path, "null_gate", 1, said) == 0


@pytest.mark.parametrize(
    ("code", "said"),
    [(2, "agentic-datacenter bench check: the card names no gate to check\n"),
     (127, ""),
     (1, ""),
     (1, "null_gate: ERROR (REFUSED), 3 runs checked\n"),
     (1, "null_gate: INCOMPLETE (REFUSED), 3 runs checked\n")],
)  # fmt: skip
def test_a_crashed_or_errored_check_of_a_reference_control_stops_the_run(
    tmp_path: Path, code: int, said: str
) -> None:
    assert _run(tmp_path, "null_gate", code, said) != 0


def test_a_system_under_test_that_is_refused_stops_the_run(tmp_path: Path) -> None:
    said = "mine: REFUSED (REFUSED), 3 runs checked\n"
    assert _run(tmp_path, "mine", 1, said) != 0
    assert _run(tmp_path, "mine", 0, "mine: PASS (passed), 3 runs checked\n") == 0


# --- A card is checked against the scenarios of the version it was made on ---------------


def test_a_card_of_a_frozen_version_is_judged_by_that_versions_scenarios() -> None:
    import json

    from agentic_datacenter.scenarios.release_gate import scenario_for

    card = json.loads((REPO / "results/remora/benchmark-v1.7/result_card.json").read_text("utf-8"))
    then = scenario_for(card, "AD-01")
    assert not any(c.metric == "sound_refused" for c in then.pass_criteria)
    assert release_gate.status(card, "remora_governed").status == "PASS"


def test_a_card_of_the_current_library_is_judged_by_it() -> None:
    from agentic_datacenter.scenarios.bench import benchmark_version  # noqa: F401
    from agentic_datacenter.scenarios.release_gate import current_library_hash, scenario_for
    from agentic_datacenter.scenarios.scenario import library_ids, load_scenario

    ids = library_ids()
    card = {"scenarios": ids, "benchmark_version": {"scenario_library": current_library_hash(ids)}}
    assert scenario_for(card, "AD-01") == load_scenario("AD-01")
