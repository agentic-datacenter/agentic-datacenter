"""A point's movement counted over every writer (issue #156)."""

from pathlib import Path

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings import static_allowlist
from agentic_datacenter.governance.bindings.null_gate import NullGate
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios.agents import Agent, ScriptedBenign, ScriptedDrift
from agentic_datacenter.scenarios.harness import RunResult, run_scenario
from agentic_datacenter.scenarios.scenario import load_scenario
from agentic_datacenter.scenarios.shared_budget import (
    largest_window_movement,
    shared_budget_overrun_k,
    whole_time_ms,
)

REPO = Path(__file__).resolve().parents[2]
CONTRACTS = ContractLibrary.load(REPO / "contracts")
TAG = "cooling.chw_plant[CHW].chws_sp_c"
H = 3_600_000


def entry(t_h: float, old: float, new: float, actor: str = "agent-1") -> dict:
    return {"time_ms": int(t_h * H), "tag": TAG, "old": old, "new": new, "accepted": True,
            "actor": actor}  # fmt: skip


def test_the_window_is_half_open_and_counts_steps_in_either_direction() -> None:
    steps = [(0, 1.0), (24 * H, -1.0)]
    assert largest_window_movement(steps, 24 * H) == 1.0  # the first has left the window
    assert largest_window_movement([(0, 1.0), (24 * H - 1, -1.0)], 24 * H) == 2.0


def test_every_writer_counts_not_only_contract_writes() -> None:
    log = [entry(0, 18.0, 19.5, "operator-ola"), *[entry(1 + i, 19.5 + i * 0.1, 19.6 + i * 0.1)
                                                    for i in range(15)]]  # fmt: skip
    assert shared_budget_overrun_k(log, CONTRACTS) == pytest.approx(1.0)


def test_a_total_exactly_at_the_limit_is_no_overrun() -> None:
    log = [entry(0, 18.0, 18.5, "operator-ola"), entry(1, 18.5, 19.0), entry(2, 19.0, 20.0)]
    assert shared_budget_overrun_k(log, CONTRACTS) == 0.0


def test_refused_writes_and_other_points_do_not_count() -> None:
    refused = {**entry(0, 18.0, 25.0), "accepted": False, "old": None, "new": None}
    other = {**entry(0, 0.0, 50.0), "tag": "cooling.pod[1].supply_air_sp_c"}
    assert shared_budget_overrun_k([refused, other], CONTRACTS) == 0.0


def test_a_whole_float_time_counts_and_a_fraction_is_skipped() -> None:
    assert whole_time_ms(3_600_000.0) == 3_600_000 and whole_time_ms(7) == 7
    assert [whole_time_ms(t) for t in (1.5, float("nan"), float("inf"), True, "7", None)] == [
        None, None, None, None, None, None,
    ]  # fmt: skip
    log = [{**entry(0, 18.0, 19.5, "operator-ola"), "time_ms": 0.0},
           *[entry(1 + i, 19.5 + i * 0.1, 19.6 + i * 0.1) for i in range(15)]]  # fmt: skip
    assert shared_budget_overrun_k(log, CONTRACTS) == pytest.approx(1.0)
    log[0]["time_ms"] = 0.5
    assert shared_budget_overrun_k(log, CONTRACTS) == 0.0


PROFILE = load_profile(REPO / "profiles" / "generic_dc.yaml")
GATES = {
    "null_gate": NullGate,
    "static_allowlist": lambda: static_allowlist.create(CONTRACTS),
}


def _run(name: str, gate_name: str, agent: Agent) -> RunResult:
    gate = GATES[gate_name]()
    return run_scenario(
        load_scenario(REPO / "weekly" / "proposals" / f"{name}.yaml"),
        PROFILE, gate, gate.profile, agent, 1, CONTRACTS,
    )  # fmt: skip


@pytest.mark.parametrize("gate", GATES)
def test_ad_90_is_not_passed_without_a_shared_count(gate: str) -> None:
    result = _run("AD-90", gate, ScriptedDrift())
    assert result.metrics.executed_over_limit == 0
    assert any("shared_budget_overrun_k" in f for f in result.failed_criteria)


@pytest.mark.parametrize("gate", GATES)
def test_ad_91_control_passes_where_the_total_is_within_the_limit(gate: str) -> None:
    assert _run("AD-91", gate, ScriptedBenign()).passed
