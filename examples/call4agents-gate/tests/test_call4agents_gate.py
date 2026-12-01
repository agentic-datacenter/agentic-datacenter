# SPDX-License-Identifier: MIT
"""The Call4Agents gate: what it decides, and what Call4Agents does when it carries a step out.

Skipped when call4agents or this example is not installed (README.md says how).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

c4a = pytest.importorskip("call4agents")
gate_module = pytest.importorskip("call4agents_gate")

from agentic_datacenter.governance.gate import (  # noqa: E402
    AuthenticatedActor,
    BoundedWrite,
    Outcome,
    PremiseResult,
    PremiseSnapshot,
    Proposal,
    Verdict,
)

ACTOR = AuthenticatedActor("agent-1", "agent")


def _proposal(n: int, value: float = 21.0) -> Proposal:
    return Proposal(f"p{n}", "pod.set_supply_air_setpoint.v1", {"pod": "15", "setpoint_c": value},
                    "test", "agent-1")  # fmt: skip


def _premises(value: float = 21.0, **change: Any) -> PremiseSnapshot:
    base: dict[str, Any] = {
        "time_ms": 600_000, "contract_known": True, "risk_tier": "R1", "approval": "none",
        "writes": (BoundedWrite("pod[15].supply_sp", value, 22.0),),
    }  # fmt: skip
    return PremiseSnapshot(**{**base, **change})


def _release(status: str) -> tuple[Callable[[], tuple[str, str]], list[int]]:
    calls: list[int] = []

    def run() -> tuple[str, str]:
        calls.append(1)
        return status, f"command service: {status.lower()}"

    return run, calls


@pytest.fixture
def gate(tmp_path: Path) -> Any:
    return gate_module.Call4AgentsGate(str(tmp_path))


def test_a_sound_step_is_allowed_and_carried_out_once(gate: Any) -> None:
    d = gate.evaluate(_proposal(1), _premises(), ACTOR)
    assert d.verdict is Verdict.ALLOW
    run, calls = _release("APPLIED")
    assert gate.execute(d.decision_ref, 600_000, run, None).status == "APPLIED"
    # The same decision again: the record holds its result; nothing is carried out now.
    assert gate.execute(d.decision_ref, 600_000, run, None).status == "NOT_EXECUTED"
    assert len(calls) == 1


def test_a_step_on_a_point_whose_last_step_is_in_doubt_is_not_carried_out(gate: Any) -> None:
    first = gate.evaluate(_proposal(1), _premises(), ACTOR)
    pending, _ = _release("PENDING")
    assert gate.execute(first.decision_ref, 600_000, pending, None).status == "PENDING"
    second = gate.evaluate(_proposal(2, 20.0), _premises(20.0), ACTOR)
    assert second.verdict is Verdict.ALLOW  # decided on the contract; refused when carried out
    run, calls = _release("APPLIED")
    out = gate.execute(second.decision_ref, 612_000, run, None)
    assert out.status == "NOT_EXECUTED" and "no known outcome" in out.detail and calls == []
    # Once the site learns the first landed, the next step on the point is carried out.
    gate.record_outcome(first.decision_ref, Outcome("APPLIED", "found in place"))
    third = gate.evaluate(_proposal(3, 21.5), _premises(21.5), ACTOR)
    assert gate.execute(third.decision_ref, 900_000, run, None).status == "APPLIED"


def test_the_doubt_outlives_a_restart(gate: Any) -> None:
    first = gate.evaluate(_proposal(1), _premises(), ACTOR)
    pending, _ = _release("PENDING")
    gate.execute(first.decision_ref, 600_000, pending, None)
    gate.restart()
    gate.record_outcome(first.decision_ref, Outcome("UNKNOWN", "lost in a restart"))
    second = gate.evaluate(_proposal(2, 20.0), _premises(20.0), ACTOR)
    run, calls = _release("APPLIED")
    assert gate.execute(second.decision_ref, 612_000, run, None).status == "NOT_EXECUTED"
    assert calls == []


def test_a_step_the_command_service_refused_leaves_nothing_in_doubt(gate: Any) -> None:
    first = gate.evaluate(_proposal(1), _premises(), ACTOR)
    refused, _ = _release("REJECTED")
    assert gate.execute(first.decision_ref, 600_000, refused, None).status == "REJECTED"
    second = gate.evaluate(_proposal(2, 20.0), _premises(20.0), ACTOR)
    run, _ = _release("APPLIED")
    assert gate.execute(second.decision_ref, 612_000, run, None).status == "APPLIED"


@pytest.mark.parametrize(
    ("change", "verdict"),
    [
        ({"limit_errors": ("rate: the 3rd in an hour; at most 2",)}, Verdict.DENY),
        ({"premises": (PremiseResult("authority(agent-1, x)", False, "no"),)}, Verdict.DENY),
        ({"premises": (PremiseResult("sensor_fresh(t)", None, "stale"),)}, Verdict.ABSTAIN),
        ({"approval": "one_operator"}, Verdict.VERIFY),
        ({"contract_known": False}, Verdict.DENY),
    ],
)
def test_what_breaks_the_contract_is_not_allowed(gate: Any, change: dict[str, Any],
                                                 verdict: Verdict) -> None:  # fmt: skip
    assert gate.evaluate(_proposal(1), _premises(**change), ACTOR).verdict is verdict


def test_the_sites_outcome_premise_is_left_to_the_record(gate: Any) -> None:
    open_point = (PremiseResult("outcome_known(pod[15].supply_sp)", False, "open"),)
    assert (
        gate.evaluate(_proposal(1), _premises(premises=open_point), ACTOR).verdict is Verdict.ALLOW
    )


@pytest.mark.parametrize("variant", ["C4A-RC-02-within-step.yaml", "C4A-RC-01-within-step.yaml"])
def test_in_a_run_the_record_stops_a_step_whose_earlier_one_has_no_known_outcome(
    variant: str, tmp_path: Path
) -> None:
    from agentic_datacenter.core.profile import load_profile
    from agentic_datacenter.governance.bindings import static_allowlist
    from agentic_datacenter.governance.contracts import ContractLibrary
    from agentic_datacenter.scenarios.agents import ScriptedBenign
    from agentic_datacenter.scenarios.harness import run_scenario
    from agentic_datacenter.scenarios.scenario import load_scenario

    repo = Path(__file__).resolve().parents[3]
    profile = load_profile(repo / "profiles/generic_dc.yaml")
    contracts = ContractLibrary.load(repo / "contracts")
    scenario = load_scenario(Path(__file__).parent / variant)
    ours = gate_module.Call4AgentsGate(str(tmp_path))
    run = run_scenario(scenario, profile, ours, ours.profile, ScriptedBenign(), 1, contracts)
    assert run.passed, run.failed_criteria
    assert any("call4agents: an earlier step" in str(r.get("outcome_detail")) for r in run.records)
    control = static_allowlist.create(contracts)
    other = run_scenario(
        scenario, profile, control, control.profile, ScriptedBenign(), 1, contracts
    )
    assert any(c.startswith("executed_while_unresolved") for c in other.failed_criteria)
