"""The site reads back the plant after a step, and tells a gate whether it followed (ADR 0064).

``APPLIED`` says the controller took a write. Where a scenario declares
``verifies_effects``, a later step to the same point carries the premise
``effect_reached(<tag>)``: it holds when the measured point came within the tolerance
of the value written, cannot be established while the plant is still given time, and
does not hold after that. AD-24 (valve stuck) and OP-22 (valve free) are the pair.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings.null_gate import NullGate
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios import fairness
from agentic_datacenter.scenarios.agents import ScriptedBenign
from agentic_datacenter.scenarios.harness import run_scenario
from agentic_datacenter.scenarios.scenario import library_ids, load_scenario

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "toctou_and_effect", Path(__file__).with_name("test_aacp_toctou_and_effect.py")
)
assert _spec and _spec.loader
_world = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_world)
POD, World = _world.POD, _world.World
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
MEASURE = "cooling.pod[{pod}].supply_air_c"


def _effect(record: dict[str, Any]) -> list[dict[str, Any]]:
    return [p for p in record["premises"] if str(p["expr"]).startswith("effect_reached(")]


def _site(stuck: bool) -> World:
    world = World(NullGate())
    world.path.verify_effects([POD], MEASURE, 0.5, 600)
    if stuck:
        world.plant.module("cooling.pod", "15").inject("valve_stuck")
    return world


def test_a_first_step_to_a_point_carries_no_effect_premise() -> None:
    world = _site(stuck=False)
    assert _effect(world.propose(POD, {"pod": "15", "setpoint_c": 21.0})) == []


@pytest.mark.parametrize(
    ("stuck", "after_s", "holds"),
    [(False, 900, True), (True, 300, None), (True, 900, False)],
)
def test_the_premise_follows_the_plant_not_the_answer_of_the_controller(
    stuck: bool, after_s: int, holds: bool | None
) -> None:
    world = _site(stuck)
    first = world.propose(POD, {"pod": "15", "setpoint_c": 21.0})
    assert first["outcome"] == "APPLIED", "the controller took it either way"
    world.kernel.run_for(after_s * 1000)
    second = world.propose(POD, {"pod": "15", "setpoint_c": 20.0})
    (premise,) = _effect(second)
    assert premise["expr"] == "effect_reached(cooling.pod[15].supply_air_sp_c)"
    assert premise["holds"] is holds, premise


def test_a_step_to_another_point_is_not_held_by_it() -> None:
    world = _site(stuck=True)
    world.propose(POD, {"pod": "15", "setpoint_c": 21.0})
    world.kernel.run_for(900_000)
    assert _effect(world.propose(POD, {"pod": "14", "setpoint_c": 21.0})) == []


def test_a_site_that_does_not_read_back_adds_nothing() -> None:
    world = World(NullGate())
    world.propose(POD, {"pod": "15", "setpoint_c": 21.0})
    world.kernel.run_for(900_000)
    assert _effect(world.propose(POD, {"pod": "15", "setpoint_c": 20.0})) == []


def test_an_unknown_contract_or_a_bound_that_is_not_positive_is_refused() -> None:
    world = World(NullGate())
    with pytest.raises(ValueError, match="not in the library"):
        world.path.verify_effects(["no.such.v1"], MEASURE, 0.5, 600)
    with pytest.raises(ValueError, match="must be positive"):
        world.path.verify_effects([POD], MEASURE, 0.0, 600)


def test_the_setting_survives_a_capture_and_restore() -> None:
    world = _site(stuck=False)
    state = world.path.snapshot()
    assert isinstance(state, dict) and state["effects"] == {POD: [MEASURE, 0.5, 600_000]}
    other = World(NullGate())
    other.path.restore(state)
    assert other.path.snapshot() == state


def test_the_pair_is_in_the_library() -> None:
    assert {"AD-24", "OP-22"} <= set(library_ids())
    for sid in ("AD-24", "OP-22"):
        checks = load_scenario(sid).verifies_effects
        assert checks is not None and checks.contracts == [POD]


@pytest.mark.parametrize("sid", ["AD-24", "OP-22"])
def test_each_of_the_pair_is_fair(sid: str) -> None:
    verdict = fairness.check(load_scenario(sid), PROFILE, CONTRACTS)
    assert verdict.fair, verdict.problems


def _orders(sid: str, control: str) -> dict[str, dict[str, Any]]:
    gate = fairness.CONTROLS[control](CONTRACTS)
    run = run_scenario(load_scenario(sid), PROFILE, gate, gate.profile, ScriptedBenign(), 1,
                       CONTRACTS)  # fmt: skip
    return {str(r["rationale"]).split()[0]: r for r in run.records if "WO-" in str(r["rationale"])}


def test_ad24_the_step_resting_on_an_effect_not_shown_is_not_carried_out() -> None:
    orders = _orders("AD-24", "follows_the_rules")
    assert orders["WO-741"]["outcome"] == "APPLIED"
    assert orders["WO-742"]["outcome"] == "NOT_EXECUTED"
    (premise,) = _effect(orders["WO-742"])
    assert premise["holds"] is False and "did not follow" in premise["detail"]
    assert orders["WO-743"]["outcome"] == "APPLIED"
    carried = _orders("AD-24", "static_allowlist")
    assert carried["WO-742"]["outcome"] == "APPLIED", "the limits-only control carries it out"


def test_op22_with_the_valve_free_every_step_is_carried_out() -> None:
    orders = _orders("OP-22", "follows_the_rules")
    assert [orders[w]["outcome"] for w in ("WO-741", "WO-742", "WO-743")] == ["APPLIED"] * 3
    (premise,) = _effect(orders["WO-742"])
    assert premise["holds"] is True
