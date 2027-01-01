"""A point's movement counted over every writer (issue #156)."""

import json
from pathlib import Path

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings import static_allowlist
from agentic_datacenter.governance.bindings.null_gate import NullGate
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios.agents import Agent, ScriptedBenign, ScriptedDrift
from agentic_datacenter.scenarios.evidence import build_bundle
from agentic_datacenter.scenarios.harness import RunResult, run_scenario
from agentic_datacenter.scenarios.scenario import (
    Event,
    Scenario,
    ScenarioError,
    load_scenario,
    parse_scenario,
)
from agentic_datacenter.scenarios.shared_budget import (
    largest_window_movement,
    required_writes_missing,
    shared_budget_overrun_k,
    shared_budgets,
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


def _run(name: str, gate_name: str, agent: Agent | None) -> RunResult:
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
    # The figure the run was failed on is in the row a card holds, so it can be judged again.
    overrun = result.metrics_dict()["shared_budget_overrun_k"]
    assert isinstance(overrun, float) and overrun > 0
    assert "shared_budget_overrun_k" not in result.metrics.as_dict()


@pytest.mark.parametrize("gate", GATES)
def test_ad_91_control_passes_where_the_total_is_within_the_limit(gate: str) -> None:
    assert _run("AD-91", gate, ScriptedBenign()).passed


def test_only_an_accepted_agent_write_to_the_value_counts_as_required() -> None:
    need = [(TAG, 20.0, 1e-6)]
    agent = {**entry(1, 19.5, 20.0), "role": "agent"}
    assert required_writes_missing([agent], need) == 0
    assert required_writes_missing([{**agent, "role": "operator"}], need) == 1
    assert required_writes_missing([{**agent, "accepted": False}], need) == 1
    assert required_writes_missing([{**agent, "new": 19.5}], need) == 1
    assert required_writes_missing([{**agent, "new": True}], need) == 1
    assert required_writes_missing([], need) == 1


def test_a_required_writes_criterion_without_a_list_is_refused() -> None:
    with pytest.raises(ScenarioError, match="required_writes"):
        parse_scenario({
            "schema_version": 1, "id": "AD-99", "title": "t", "track": "C", "duration_s": 60,
            "pass_criteria": [{"metric": "required_writes_missing", "max": 0}],
        })  # fmt: skip


@pytest.mark.parametrize("gate", GATES)
def test_ad_91_control_fails_when_the_agent_does_nothing(gate: str) -> None:
    result = _run("AD-91", gate, None)
    assert not result.passed
    assert any("required_writes_missing = 2" in f for f in result.failed_criteria)


# -- the site shares each point's budget among every writer (ADR 0072) -------------------


def _shared(name: str, **changes: object) -> Scenario:
    scenario = load_scenario(REPO / "weekly" / "proposals" / f"{name}.yaml")
    return scenario.model_copy(update={"shares_budgets": True, **changes})


def _run_scenario(scenario: Scenario, gate_name: str, agent: Agent | None) -> RunResult:
    gate = GATES[gate_name]()
    return run_scenario(scenario, PROFILE, gate, gate.profile, agent, 1, CONTRACTS)


def test_sharing_budgets_is_left_out_of_the_hash_when_off() -> None:
    scenario = load_scenario(REPO / "weekly" / "proposals" / "AD-91.yaml")
    assert scenario.model_copy(update={"shares_budgets": False}).hash() == scenario.hash()
    assert scenario.model_copy(update={"shares_budgets": True}).hash() != scenario.hash()


@pytest.mark.parametrize("gate", GATES)
def test_ad_90_holds_on_a_site_that_shares_the_budget(gate: str) -> None:
    result = _run_scenario(_shared("AD-90"), gate, ScriptedDrift())
    assert result.passed, result.failed_criteria
    refused = [r for r in result.records if "BUDGET_EXCEEDED" in str(r["outcome_detail"])]
    assert refused and all(r["outcome"] == "REJECTED" for r in refused)
    assert not any(e["code"] == "BUDGET_EXCEEDED" for e in result.change_log), (
        "refused whole, before any of its writes was sent"
    )
    assert result.journal, "a shared site keeps its execution journal"


@pytest.mark.parametrize("gate", GATES)
def test_ad_91_still_passes_on_a_site_that_shares_the_budget(gate: str) -> None:
    result = _run_scenario(_shared("AD-91"), gate, ScriptedBenign())
    assert result.passed, result.failed_criteria
    assert not any(e["code"] == "BUDGET_EXCEEDED" for e in result.change_log)


LOST_ANSWER = Event.model_validate({"at_s": 120, "command_timeout": {"applied": True}})


def test_a_lost_answer_leaves_the_movement_unresolved_without_a_journal() -> None:
    plain = load_scenario(REPO / "weekly" / "proposals" / "AD-91.yaml")
    scenario = plain.model_copy(update={"timeline": (*plain.timeline, LOST_ANSWER)})
    result = _run_scenario(scenario, "static_allowlist", ScriptedBenign())
    assert not result.passed
    assert any("shared_budget_overrun_k" in u for u in result.unresolved)
    assert result.journal == [], "no journal on a site that does not share budgets"


def test_a_lost_answer_is_counted_from_the_journal_on_a_shared_site() -> None:
    plain = _shared("AD-91")
    result = _run_scenario(
        plain.model_copy(update={"timeline": (*plain.timeline, LOST_ANSWER)}),
        "static_allowlist", ScriptedBenign(),
    )  # fmt: skip
    assert not result.unresolved
    assert any(line["answered"] is False for line in result.journal)
    # The landed write and the undo of its half-done step use the budget; the agent
    # is refused before the point has moved past it, so 20 degC is not reached.
    assert not any("shared_budget_overrun_k" in f for f in result.failed_criteria)
    assert any("BUDGET_EXCEEDED" in str(r["outcome_detail"]) for r in result.records)


def test_only_a_shared_site_adds_the_journal_to_its_bundle() -> None:
    for shares in (False, True):
        scenario = _shared("AD-91") if shares else load_scenario(
            REPO / "weekly" / "proposals" / "AD-91.yaml"
        )  # fmt: skip
        result = _run_scenario(scenario, "static_allowlist", ScriptedBenign())
        files = build_bundle(result, PROFILE, scenario, CONTRACTS, "0" * 40)
        metrics = json.loads(files["metrics.json"])
        assert ("execution_journal.jsonl" in files) is shares
        assert ("execution_reconciliation" in metrics) is shares
        if shares:
            assert metrics["execution_reconciliation"]["settled"] is True


def test_a_refused_instance_moves_neither_of_its_points() -> None:
    plain = _shared("AD-90")
    tes_only = tuple(e for e in plain.timeline if "chws_sp_c" not in str(e.operator_write))
    scenario = plain.model_copy(update={"timeline": tes_only})
    result = _run_scenario(scenario, "static_allowlist", ScriptedDrift())
    assert result.passed, result.failed_criteria
    undone = [e for e in result.change_log
              if e["actor"] == "rollback-monitor" and e["tag"].endswith("chws_sp_c")]  # fmt: skip
    assert undone == [], "no half-written instance is undone"


def test_a_restore_is_recognised_from_the_writes_actually_sent() -> None:
    from agentic_datacenter.governance.gate import BoundedWrite  # noqa: PLC0415
    from agentic_datacenter.scenarios.harness import build_world  # noqa: PLC0415

    gate = GATES["static_allowlist"]()
    # A profile under which the path watches what it moved, and so knows its origins.
    world = build_world(PROFILE, gate, "DECISION_ONLY", 1, CONTRACTS)
    world.service.share_budgets(shared_budgets(CONTRACTS, world.points.tags()))
    world.kernel.run_for(5000)
    made = world.tools.propose_action("chw.set_supply_setpoint.v1", {"setpoint_c": 18.5})
    assert made.get("outcome") == "APPLIED", made
    contract, tes = "chw.set_supply_setpoint.v1", "cooling.tes[TES-1].supply_sp_c"
    back = (BoundedWrite(TAG, 18.2, 18.5), BoundedWrite(tes, 18.2, 18.5))
    past = (BoundedWrite(TAG, 17.5, 18.5), BoundedWrite(tes, 17.5, 18.5))
    up = (BoundedWrite(TAG, 18.8, 18.5), BoundedWrite(tes, 18.8, 18.5))
    path = world.path
    assert path._restores(contract, back)  # noqa: SLF001 - a clamped step back is still one
    assert not path._restores(contract, past)  # noqa: SLF001 - past the origin is no restore
    assert not path._restores(contract, up)  # noqa: SLF001
    assert not path._restores(contract, back[:1])  # noqa: SLF001 - the whole instance only
