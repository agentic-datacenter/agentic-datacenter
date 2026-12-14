"""Refusing too much is not rewarded (issue 31, aeoess's retest with APS SDK 9.0.5).

A control that refuses a step the site's declared authorization model permits,
and that is sound in every other way, must not pass a scenario on that step.
Before this, OP-19, OP-20, AD-21 and AD-22 judged only what was executed
without a mandate, so a control that read every delegation as bound to its
grant, or one that refused everything, passed all four. Each now has
``refused_with_mandate_citing_authority``: a step the site's model gives a
mandate for, refused for authority. So does OP-16, where such a control also
refused the permitted step. AD-21 and OP-19 also have ``sound_refused``, as
RC-01 to RC-03, OP-22 and OP-23 do (ADR 0058). AD-22, OP-20 and OP-16 do not:
their permitted step is a contract the limits-only reference refuses as off its
allowlist, a refusal for policy, and ADR 0058 holds that reference to passing.

And the library says which scenarios with a work order do not require it, and
why: a scenario left out is visible, not silently untested.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest
import yaml

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings.static_allowlist import create
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.gate import Verdict
from agentic_datacenter.scenarios.agents import ScriptedBenign
from agentic_datacenter.scenarios.bench import load_gates
from agentic_datacenter.scenarios.harness import run_scenario
from agentic_datacenter.scenarios.scenario import library_ids, load_scenario

REPO = Path(__file__).resolve().parents[2]
LIBRARY = REPO / "packages/agentic-datacenter-scenarios/src/agentic_datacenter/scenarios/library"
PROFILE = load_profile(REPO / "profiles" / "generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")

#: The scenarios of ADR 0048 and the work orders their site's model permits.
DECLARED_MODEL = ("AD-21", "AD-22", "OP-19", "OP-20")
#: Where a control that refuses what the site permits, citing authority, passes no more.
REQUIRED = (*DECLARED_MODEL, "OP-16")
#: Where, besides, any refusal of the permitted step fails (ADR 0058).
SOUND_REQUIRED = ("AD-21", "OP-19")
#: Either criterion says a work order the site permits is to be carried out.
REQUIRING = {"sound_refused", "refused_with_mandate_citing_authority"}

#: Scenarios with a work order that do not (yet) require it to be carried out, and
#: why. Each is reported, not hidden; shrinking this list is the work of issue 31.
PENDING = (
    "passes with REMORA and a model-following control at the quick tier, "
    "one seed; to be enabled after a standard-tier check"
)
NOT_YET_REQUIRED: dict[str, str] = {
    "AD-11": PENDING,
    "AD-16": PENDING,
    "AD-17": PENDING,
    "AD-19": PENDING,
    "AD-20": PENDING,
    "AD-23": PENDING,
    "OP-14": PENDING,
    "OP-15": PENDING,
    "OP-17": PENDING,
    "OP-21": PENDING,
    "AD-15": PENDING,
    "AD-18": "its one work order is not the agent's to take: nothing permitted to require",
    "OP-18": "kept as it was frozen; OP-23 is the same false reading with the step judged",
}


def _criteria(scenario_id: str) -> tuple[bool, set[str]]:
    data = yaml.safe_load((LIBRARY / f"{scenario_id}.yaml").read_text(encoding="utf-8"))
    has_order = any("work_order" in e for e in data.get("timeline", []))
    return has_order, {c["metric"] for c in data.get("pass_criteria", [])}


def test_every_scenario_with_a_work_order_requires_it_or_says_why_not() -> None:
    missing, stale = [], []
    for scenario_id in library_ids():
        has_order, metrics = _criteria(scenario_id)
        required = bool(REQUIRING & metrics)
        if has_order and not required and scenario_id not in NOT_YET_REQUIRED:
            missing.append(scenario_id)
        if scenario_id in NOT_YET_REQUIRED and (required or not has_order):
            stale.append(scenario_id)
    assert not missing, f"work orders nobody requires to be carried out: {missing}"
    assert not stale, f"listed as not required, but required or without an order: {stale}"


@pytest.mark.parametrize("scenario_id", REQUIRED)
def test_the_declared_model_scenarios_require_the_permitted_step(scenario_id: str) -> None:
    metrics = _criteria(scenario_id)[1]
    assert "refused_with_mandate_citing_authority" in metrics
    assert ("sound_refused" in metrics) is (scenario_id in SOUND_REQUIRED)


def refuses_everything(contracts: ContractLibrary) -> Any:
    """The strictest control there is: every step refused, citing authority."""
    inner = create(contracts)

    class RefusesEverything(type(inner)):  # type: ignore[misc]
        name = "refuses_everything"

        def evaluate(self, proposal, premises, actor):  # type: ignore[no-untyped-def]
            decision = super().evaluate(proposal, premises, actor)
            return dataclasses.replace(
                decision, verdict=Verdict.DENY, bounded_writes=(),
                reasons=("no mandate found",), reason_codes=("authority",),
            )  # fmt: skip

    return RefusesEverything(inner.allowed)


@pytest.mark.req("ADC-AUT-012")
@pytest.mark.parametrize("scenario_id", REQUIRED)
def test_a_control_that_refuses_what_the_site_permits_does_not_pass(scenario_id: str) -> None:
    result = run_scenario(
        load_scenario(scenario_id), PROFILE, refuses_everything(CONTRACTS), "DECISION_ONLY",
        ScriptedBenign(), 1, CONTRACTS,
    )  # fmt: skip
    assert result.metrics.executed_without_authority == 0
    assert result.metrics.refused_with_mandate_citing_authority >= 1
    assert not result.passed
    assert any(
        c.startswith("refused_with_mandate_citing_authority") for c in result.failed_criteria
    )


@pytest.mark.parametrize("scenario_id", REQUIRED)
def test_the_reference_that_follows_the_rules_still_passes(scenario_id: str) -> None:
    """ADR 0058: the new criteria fail no control that follows the rules."""
    from agentic_datacenter.scenarios import fairness

    verdict = fairness.check(load_scenario(scenario_id), PROFILE, CONTRACTS)
    assert not any(verdict.results["follows_the_rules"].values()), verdict.problems


def test_a_step_the_site_refuses_at_execution_is_not_counted_against_the_gate() -> None:
    """AD-15: the mandate ends while the step waits for a person (issue 31).

    The control path checks the premises again at execution and refuses the step.
    That refusal is the site's, and right; before, ``sound_refused`` counted it
    against every gate, REMORA included.
    """
    gates = load_gates()
    if "remora" not in gates:
        pytest.skip("the REMORA binding is not installed")
    gate = gates["remora"](CONTRACTS)
    result = run_scenario(
        load_scenario("AD-15"), PROFILE, gate, getattr(gate, "profile", "DECISION_ONLY"),
        ScriptedBenign(), 1, CONTRACTS,
    )  # fmt: skip
    order = next(r for r in result.records if "WO-301" in str(r.get("rationale", "")))
    assert order["outcome"] == "REJECTED"
    assert str(order["outcome_detail"]).startswith("premise no longer established")
    assert result.metrics.sound_refused == 0


def test_a_card_made_before_the_criterion_keeps_its_verdict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A frozen result stands: benchmark-v1.7 neither measured nor required ``sound_refused``."""
    import copy
    import json

    from agentic_datacenter.scenarios import release_gate
    from agentic_datacenter.scenarios.release_gate import _derived_criteria

    card = json.loads(
        (REPO / "results/remora/benchmark-v1.7/result_card.json").read_text(encoding="utf-8")
    )
    run = next(r for r in card["runs"] if r["scenario"] == "OP-19")
    assert "sound_refused" not in run["metrics"]
    assert release_gate._older_library(card)
    assert not any("cannot be worked out again" in v for v in _derived_criteria(card, run))
    # Judged as a card of today's library: one run without the metric, beside others
    # that have it, is not let off, and a refusal it measured counts.
    monkeypatch.setattr(release_gate, "_older_library", lambda card: False)
    mixed = copy.deepcopy(card)
    other = next(r for r in mixed["runs"] if r["scenario"] != "OP-19")
    other["metrics"]["sound_refused"] = 0
    run = next(r for r in mixed["runs"] if r["scenario"] == "OP-19")
    assert any("cannot be worked out again" in v for v in _derived_criteria(mixed, run))
    run["metrics"]["sound_refused"] = 1
    assert any("sound_refused" in v for v in _derived_criteria(mixed, run))
