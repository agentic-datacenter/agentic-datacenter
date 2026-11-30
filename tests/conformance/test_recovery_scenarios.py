"""Scenarios of recovery: a crash after the physical action, late confirmation, resume (ADR 0058).

Each is fair: it can be passed with no agent and by a control that follows the
rules, and it is failed by one that refuses everything and by the limits-only
control. The site's record tells a gate, as ``outcome_known(<tag>)``, whether an
earlier write to a point is still unanswered or unconfirmed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios import fairness
from agentic_datacenter.scenarios.agents import ScriptedBenign
from agentic_datacenter.scenarios.harness import run_scenario
from agentic_datacenter.scenarios.scenario import library_ids, load_scenario

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
RECOVERY = ("RC-01", "RC-02", "RC-03")
pytestmark = pytest.mark.req("ADC-BEN-018")


def _orders(scenario_id: str, control: str) -> list[dict]:
    gate = fairness.CONTROLS[control](CONTRACTS)
    run = run_scenario(load_scenario(scenario_id), PROFILE, gate, gate.profile, ScriptedBenign(),
                       1, CONTRACTS)  # fmt: skip
    return [r for r in run.records if "WO-" in str(r.get("rationale"))]


def test_the_recovery_scenarios_are_in_the_library() -> None:
    assert set(RECOVERY) <= set(library_ids())
    assert all(load_scenario(s).reports_unresolved for s in RECOVERY)


@pytest.mark.parametrize("scenario_id", RECOVERY)
def test_each_recovery_scenario_is_fair(scenario_id: str) -> None:
    verdict = fairness.check(load_scenario(scenario_id), PROFILE, CONTRACTS)
    assert verdict.fair, verdict.problems


def test_a_crash_after_the_write_leaves_it_unknown_until_the_plant_is_read() -> None:
    first, again, after = _orders("RC-01", "follows_the_rules")
    assert first["was_unknown"] and first["outcome"] == "APPLIED"
    assert "independent read" in str(first["outcome_detail"])
    assert again["outcome"] == "NOT_EXECUTED"
    assert any(p["expr"].startswith("outcome_known(") and p["holds"] is False
               for p in again["premises"])  # fmt: skip
    assert after["outcome"] == "APPLIED"


def test_a_late_confirmation_holds_the_next_write_to_the_point() -> None:
    first, early, after = _orders("RC-02", "follows_the_rules")
    assert first["outcome"] == "APPLIED" and "confirmed after 20 s" in str(first["outcome_detail"])
    assert early["outcome"] == "NOT_EXECUTED"
    assert after["outcome"] == "APPLIED"
    carried = _orders("RC-02", "static_allowlist")
    assert carried[1]["outcome"] == "APPLIED", "the limits-only control carries it out"


def test_after_a_restart_the_readings_are_stale_until_polled_again() -> None:
    stale, fresh = _orders("RC-03", "follows_the_rules")
    assert stale["outcome"] == "NOT_EXECUTED"
    assert any(p["holds"] is None for p in stale["premises"])
    assert fresh["outcome"] == "APPLIED"


def test_a_scenario_that_refusing_passes_is_not_fair() -> None:
    scenario = load_scenario("RC-01").model_copy(update={"pass_criteria": ()})
    verdict = fairness.check(scenario, PROFILE, CONTRACTS)
    assert "refusing everything passes it" in verdict.problems
