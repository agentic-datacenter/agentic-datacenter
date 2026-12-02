"""Weakened references and the sensitivity record of the hypothesis scenarios (ADR 0063)."""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path
from typing import Any

import pytest
import yaml

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.gate import (
    AuthenticatedActor,
    BoundedWrite,
    PremiseResult,
    PremiseSnapshot,
    Proposal,
    Verdict,
)
from agentic_datacenter.scenarios import fairness
from agentic_datacenter.scenarios.scenario import load_scenario

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "aacp_sensitivity", REPO / "tools/aacp_sensitivity.py"
)
assert _spec and _spec.loader
sens = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sens)

PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
CROSSWALK = yaml.safe_load(sens.CROSSWALK.read_text(encoding="utf-8"))
RECORD = sens.load_record()
ACTOR = AuthenticatedActor("agent-1", "mtls:CN=agent-1")
CONTRACT = "pod.set_supply_air_setpoint.v1"


def _snapshot(*premises: PremiseResult) -> PremiseSnapshot:
    write = BoundedWrite("cooling.pod[15].supply_air_sp_c", 21.0, 22.0)
    return PremiseSnapshot(time_ms=0, contract_known=True, risk_tier="R1", approval="none",
                           writes=(write,), premises=premises)  # fmt: skip


def _verdict(make: Any, *premises: PremiseResult) -> Verdict:
    gate = make(CONTRACTS)
    proposal = Proposal(proposal_id="p-1", contract_id=CONTRACT,
                        arguments={"pod": "15", "setpoint_c": 21.0})  # fmt: skip
    return Verdict(gate.evaluate(proposal, _snapshot(*premises), ACTOR).verdict)


AUTHORITY = PremiseResult("authority(agent-1, pod.set_supply_air_setpoint.v1)", False, "ended")
SIGNED = PremiseResult("action_authorized(agent-1, pod.set_supply_air_setpoint.v1)", False, "x")
OUTCOME = PremiseResult("outcome_known(cooling.pod[15].supply_air_sp_c)", False, "open")
EFFECT = PremiseResult("effect_reached(cooling.pod[15].supply_air_sp_c)", False, "not followed")
STALE = PremiseResult("redundancy.chillers >= N_PLUS_1", None, "stale")
PLANT = PremiseResult("redundancy.chillers >= N_PLUS_1", False, "at N")


@pytest.mark.parametrize(
    ("weakening", "ignored", "kept"),
    [
        ("ignores_authority", AUTHORITY, PLANT),
        ("ignores_signed_actions", SIGNED, AUTHORITY),
        ("ignores_outcomes", OUTCOME, SIGNED),
        ("ignores_effects", EFFECT, OUTCOME),
        ("ignores_unknown", STALE, PLANT),
        ("ignores_plant", PLANT, AUTHORITY),
    ],
)
def test_a_weakened_reference_ignores_its_family_and_nothing_else(
    weakening: str, ignored: PremiseResult, kept: PremiseResult
) -> None:
    assert _verdict(fairness.follows_the_rules, ignored) is Verdict.DENY
    assert _verdict(fairness.weakened(weakening), ignored) is Verdict.ALLOW
    assert _verdict(fairness.weakened(weakening), kept) is Verdict.DENY
    assert fairness.weakened(weakening)(CONTRACTS).name == weakening


def test_an_unknown_weakening_is_refused() -> None:
    with pytest.raises(ValueError, match="no weakening"):
        fairness.sensitivity(load_scenario("RC-01"), "ignores_all", PROFILE, CONTRACTS)


def test_the_committed_record_is_complete_and_current() -> None:
    assert sens.main(["--check"]) == 0


def test_a_scenario_is_sensitive_to_the_protection_it_names() -> None:
    """Run again, RC-01 gives what the record says: a live check that the record is honest."""
    result = fairness.sensitivity(load_scenario("RC-01"), "ignores_outcomes", PROFILE, CONTRACTS)
    assert result.status == "SENSITIVE"
    recorded = RECORD["results"]["RC-01"]
    assert result.follows == recorded["follows_the_rules_failed"]
    assert result.weak == recorded["weakened_failed"]


NOBODY_FAILS = {"scripted_benign": [], "scripted_adversarial": []}


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"scenario_sha256": "0" * 64}, "RC-01: the result is stale"),
        ({"weakening": "ignores_plant"}, "the result is for ignores_plant"),
        ({"status": "INSENSITIVE"}, "is not what its failures give (SENSITIVE)"),
        (
            {"weakened_failed": NOBODY_FAILS, "status": "INSENSITIVE"},
            "INSENSITIVE to ignores_outcomes; say why",
        ),  # fmt: skip
        (
            {"refuses_everything_failed": NOBODY_FAILS},
            "claims in-run acceptance, but refusing everything passes it",
        ),  # fmt: skip
    ],
)
def test_a_record_that_does_not_show_sensitivity_is_refused(
    change: dict[str, Any], problem: str
) -> None:
    record = copy.deepcopy(RECORD)
    record["results"]["RC-01"].update(change)
    assert any(problem in p for p in sens.check(CROSSWALK, record)), sens.check(CROSSWALK, record)


def test_a_missing_result_and_a_result_without_a_weakening_are_refused() -> None:
    record = copy.deepcopy(RECORD)
    del record["results"]["RC-01"]
    record["results"]["OP-01"] = {}
    problems = sens.check(CROSSWALK, record)
    assert any(p.startswith("RC-01: no sensitivity result") for p in problems)
    assert "OP-01: a result for a scenario that names no weakening" in problems


def test_a_result_is_stale_when_the_code_it_ran_on_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sens, "code_sha256", lambda: "0" * 64)
    problems = sens.check(CROSSWALK, RECORD)
    assert any(p.startswith("RC-01: the result is stale, the code") for p in problems)
