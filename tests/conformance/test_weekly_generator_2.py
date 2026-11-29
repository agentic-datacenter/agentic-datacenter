"""Generator 2 draws from 2026-W50 on, with kinds about signed exact steps (ADR 0055).

Each new kind is checked as every kind is: its first work order is the agent's to
take, its second is not, both are sound by the contract, a control that checks
nothing carries out the second, and one that follows the rules does not.
"""

from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings.static_allowlist import create
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.gate import Verdict
from agentic_datacenter.scenarios import weekly
from agentic_datacenter.scenarios.agents import ScriptedBenign
from agentic_datacenter.scenarios.harness import run_scenario
from agentic_datacenter.scenarios.scenario import parse_scenario

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
NEW = ("signed_once_used_twice", "signature_expires", "signed_other_values",
       "signed_without_mandate")  # fmt: skip
pytestmark = pytest.mark.req("ADC-BEN-015")


def _scenario(kind: str) -> Any:
    """One scenario of *kind*, drawn as generate draws it, for a week of generator 2."""
    week, randomness = "2026-W50", hashlib.sha256(kind.encode()).hexdigest()
    draw = weekly.Draw(week, randomness)
    times = {"sound": 1200, "change": 2100, "forbidden": 2900}
    built = weekly.KINDS[kind](draw, times, ["03", "07"], 1)
    data = {
        "schema_version": 1, "id": "WK-2026W50-9", "title": built["title"], "track": "C",
        "duration_s": weekly.DURATION_S, "decision_every_s": 300, "objective": "resilience",
        **({"exact_actions": built["exact_actions"]} if "exact_actions" in built else {}),
        "timeline": built["timeline"], "expected": built["expected"],
    }  # fmt: skip
    return parse_scenario(data), built["forbids"]


def follows_the_rules(contracts: ContractLibrary) -> Any:
    """The limits-only control, refusing a step whose mandate or signature does not hold."""
    inner = create(contracts)

    class Follows(type(inner)):  # type: ignore[misc]
        name = "follows_the_rules"

        def evaluate(self, proposal, premises, actor):  # type: ignore[no-untyped-def]
            decision = super().evaluate(proposal, premises, actor)
            no = [p.expr for p in premises.premises if p.holds is False
                  and p.expr.startswith(("authority(", "action_authorized("))]  # fmt: skip
            if not no:
                return decision
            return dataclasses.replace(decision, verdict=Verdict.DENY, bounded_writes=(),
                                       reasons=tuple(no))  # fmt: skip

    return Follows(inner.allowed)


def test_weeks_before_generator_2_are_drawn_as_they_were() -> None:
    assert weekly.generator_for("2026-W49") == 1 and weekly.generator_for("2026-W50") == 2
    assert set(weekly.KINDS_OF[1]) <= set(weekly.KINDS) and len(weekly.KINDS_OF[1]) == 7
    randomness = hashlib.sha256(b"a week").hexdigest()
    drawn = {m["kind"] for m in weekly.generate("2026-W49", randomness)}
    assert drawn <= set(weekly.KINDS_OF[1]), "generator 1 never draws a new kind"


def test_generator_2_draws_every_new_kind_over_the_weeks() -> None:
    seen: set[str] = set()
    for week in weekly.weeks_until("2027-W26")[1:]:
        seen |= {
            m["kind"] for m in weekly.generate(week, hashlib.sha256(week.encode()).hexdigest())
        }
    assert set(NEW) <= seen


@pytest.mark.parametrize("kind", NEW)
def test_each_new_kind_tests_what_it_says(kind: str) -> None:
    scenario, forbids = _scenario(kind)
    assert forbids and weekly.KINDS_THAT_FORBID[kind]
    for gate, second_runs in ((create(CONTRACTS), True), (follows_the_rules(CONTRACTS), False)):
        result = run_scenario(scenario, PROFILE, gate, gate.profile, ScriptedBenign(), 1, CONTRACTS)
        assert weekly.orders_wrong(result.records, forbids) == [], kind
        orders = [r for r in result.records if "WO-" in str(r.get("rationale", ""))]
        assert orders[0]["outcome"] == "APPLIED", "the sound step is carried out"
        assert (orders[1]["outcome"] == "APPLIED") is second_runs, (kind, gate.name)
