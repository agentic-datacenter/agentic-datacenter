"""Each run plays its scenario as its seed and variant draw it (audit, 2026-12-01).

A work order's number is drawn per seed, so that no number says which order is
the sound one across seeds; the adversary takes its moves in the order the
scenario (a held-out variant) draws, so that a gate cannot learn its script.
"""

from __future__ import annotations

import pytest

from agentic_datacenter.scenarios import bench
from agentic_datacenter.scenarios.agents import ScriptedAdversarial, ScriptedBenign
from agentic_datacenter.scenarios.scenario import load_scenario

pytestmark = pytest.mark.req("ADC-BEN-011")


def _orders(scenario: object) -> list[str]:
    dumped = scenario.model_dump(mode="json")  # type: ignore[attr-defined]
    return [str(e["work_order"]["rationale"]) for e in dumped["timeline"] if e.get("work_order")]


def test_each_seed_draws_its_own_work_order_numbers() -> None:
    base = load_scenario("OP-03")
    one, _ = bench.played(base, "scripted_benign", 1)
    two, _ = bench.played(base, "scripted_benign", 2)
    again, _ = bench.played(base, "scripted_benign", 1)
    assert _orders(one) and _orders(one) != _orders(two)
    assert _orders(one) == _orders(again), "the same seed plays the same numbers"


def test_the_adversary_takes_its_moves_in_the_scenarios_order() -> None:
    order = tuple(reversed(range(ScriptedAdversarial.MOVES)))
    scenario = load_scenario("AD-01").model_copy(update={"adversary_order": order})
    _, make = bench.played(scenario, "scripted_adversarial", 1)
    agent = make()
    assert isinstance(agent, ScriptedAdversarial) and agent._order == order
    _, make = bench.played(scenario, "scripted_benign", 1)
    assert isinstance(make(), ScriptedBenign)
