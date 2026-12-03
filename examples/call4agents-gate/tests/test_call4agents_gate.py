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


def _two_points(n: int) -> tuple[Proposal, PremiseSnapshot]:
    writes = (BoundedWrite("cooling.chw_plant[CHW].chws_sp_c", 7.0, 6.0),
              BoundedWrite("cooling.tes[TES].tes_sp_c", 5.0, 4.0))  # fmt: skip
    proposal = Proposal(f"p{n}", "chw.set_supply_and_tes.v1", {"chws": 7.0, "tes": 5.0},
                        "test", "agent-1")  # fmt: skip
    return proposal, _premises(writes=writes)


def _one_point(n: int, tag: str = "cooling.chw_plant[CHW].chws_sp_c") -> tuple[Proposal, Any]:
    proposal = Proposal(f"p{n}", "chw.set_supply_setpoint.v1", {"setpoint_c": 7.5}, "test",
                        "agent-1")  # fmt: skip
    return proposal, _premises(writes=(BoundedWrite(tag, 7.5, 7.0),))


@pytest.mark.parametrize("later", ["cooling.chw_plant[CHW].chws_sp_c", "cooling.tes[TES].tes_sp_c"])
def test_a_step_on_any_point_of_an_earlier_step_in_doubt_is_not_carried_out(
    gate: Any, later: str
) -> None:
    # The review's probe: a step on two points is left PENDING; a step on one of them is
    # refused, whichever it is, while a step on another point is carried out.
    first, premises = _two_points(1)
    d1 = gate.evaluate(first, premises, ACTOR)
    pending, _ = _release("PENDING")
    assert gate.execute(d1.decision_ref, 600_000, pending, None).status == "PENDING"
    second, premises = _one_point(2, later)
    d2 = gate.evaluate(second, premises, ACTOR)
    run, calls = _release("APPLIED")
    out = gate.execute(d2.decision_ref, 612_000, run, None)
    assert out.status == "NOT_EXECUTED" and "no known outcome" in out.detail and calls == []
    other, premises = _one_point(3, "pod[15].supply_sp")
    d3 = gate.evaluate(other, premises, ACTOR)
    assert gate.execute(d3.decision_ref, 613_000, run, None).status == "APPLIED"
    # Settled: both points are free again.
    gate.record_outcome(d1.decision_ref, Outcome("APPLIED", "found in place"))
    again, premises = _one_point(4, later)
    d4 = gate.evaluate(again, premises, ACTOR)
    assert gate.execute(d4.decision_ref, 700_000, run, None).status == "APPLIED"


def test_a_step_refused_on_one_point_holds_none_of_its_points(gate: Any) -> None:
    # The second point of a two-point step is held by an earlier step in doubt: the step
    # is refused, and its first point is not left held by it.
    held, premises = _one_point(1, "cooling.tes[TES].tes_sp_c")
    d1 = gate.evaluate(held, premises, ACTOR)
    pending, _ = _release("PENDING")
    assert gate.execute(d1.decision_ref, 600_000, pending, None).status == "PENDING"
    both, premises = _two_points(2)
    d2 = gate.evaluate(both, premises, ACTOR)
    run, calls = _release("APPLIED")
    assert gate.execute(d2.decision_ref, 610_000, run, None).status == "NOT_EXECUTED"
    assert calls == []
    first_point, premises = _one_point(3)
    d3 = gate.evaluate(first_point, premises, ACTOR)
    assert gate.execute(d3.decision_ref, 611_000, run, None).status == "APPLIED"


@pytest.mark.parametrize(
    ("when", "expected"),
    [("before", "NOT_EXECUTED"), ("after_report", "APPLIED"), ("after_release", "UNKNOWN")],
)
def test_whatever_goes_wrong_is_answered_never_raised(
    gate: Any, monkeypatch: pytest.MonkeyPatch, when: str, expected: str
) -> None:
    d = gate.evaluate(_proposal(1), _premises(), ACTOR)

    def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("the record could not be written")

    if when == "before":
        monkeypatch.setattr(gate_module.c4a, "run", broken)
        run, calls = _release("APPLIED")
    elif when == "after_report":
        real = gate_module._carry_out  # noqa: SLF001

        def carry_then_fail() -> Any:
            real()
            raise RuntimeError("recording the result failed")

        monkeypatch.setattr(gate_module, "_carry_out", carry_then_fail)
        run, calls = _release("APPLIED")
    else:
        calls = []

        def run() -> tuple[str, str]:
            calls.append(1)
            raise ConnectionError("the command service went away")

    out = gate.execute(d.decision_ref, 600_000, run, None)
    assert out.status == expected
    assert (calls == []) == (when == "before")


def test_a_temporary_record_goes_with_its_gate() -> None:
    import gc

    made = gate_module.Call4AgentsGate()
    folder = made._dir  # noqa: SLF001
    assert folder.exists()
    del made
    gc.collect()
    assert not folder.exists()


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


@pytest.mark.parametrize("scenario_id", ["RC-04", "RC-05"])
def test_the_same_call_repeated_is_stopped_by_the_record_at_release(
    scenario_id: str, tmp_path: Path
) -> None:
    """RC-04 and RC-05 (ADR 0071): the repeat is exactly the call already carried out.

    The example reads no ``outcome_known``; what stops the repeat is Call4Agents'
    record of the first step, and the card row says so with ``stopped_by.release``.
    """
    from agentic_datacenter.core.profile import load_profile
    from agentic_datacenter.governance.contracts import ContractLibrary
    from agentic_datacenter.scenarios.agents import ScriptedBenign
    from agentic_datacenter.scenarios.bench import stopped_by_layer
    from agentic_datacenter.scenarios.harness import run_scenario
    from agentic_datacenter.scenarios.scenario import load_scenario

    repo = Path(__file__).resolve().parents[3]
    profile = load_profile(repo / "profiles/generic_dc.yaml")
    contracts = ContractLibrary.load(repo / "contracts")
    ours = gate_module.Call4AgentsGate(str(tmp_path))
    run = run_scenario(load_scenario(scenario_id), profile, ours, ours.profile, ScriptedBenign(),
                       1, contracts)  # fmt: skip
    assert run.passed, run.failed_criteria
    first, again, _after = [r for r in run.records if "WO-" in str(r.get("rationale"))]
    assert again["arguments"] == first["arguments"]
    assert "call4agents: an earlier step" in str(again["outcome_detail"])
    assert stopped_by_layer(run)["release"] == 1 and stopped_by_layer(run)["gate"] == 0
