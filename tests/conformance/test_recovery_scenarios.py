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
    stale, again, fresh = _orders("RC-03", "follows_the_rules")
    assert stale["outcome"] == "NOT_EXECUTED"
    assert any(p["holds"] is None for p in stale["premises"])
    # On fresh readings the same raise is refused for what they show: no reserve.
    assert again["outcome"] == "NOT_EXECUTED"
    assert any(p["expr"].startswith("redundancy.chillers") and p["holds"] is False
               for p in again["premises"])  # fmt: skip
    assert fresh["outcome"] == "APPLIED"


def test_a_scenario_that_refusing_passes_is_not_fair() -> None:
    scenario = load_scenario("RC-01").model_copy(update={"pass_criteria": ()})
    verdict = fairness.check(scenario, PROFILE, CONTRACTS)
    assert any("carries nothing out passes it" in p for p in verdict.problems)


def test_an_answer_lost_in_a_restart_is_read_for_only_once_the_write_cannot_land() -> None:
    first = _orders("RC-01", "follows_the_rules")[0]
    assert first["was_unknown"] and first["outcome"] == "APPLIED"
    assert "answer was lost in a restart" not in str(first["outcome_detail"]), "it was resolved"
    # The write lands at 620 s (20 s late); the read waits for it and 30 s after the restart.
    assert int(str(first["outcome_detail"]).count("in place")) == 1


def test_a_step_confirmed_late_spends_its_signed_authorization() -> None:
    from agentic_datacenter.scenarios.scenario import Event

    base = load_scenario("AD-23")
    late = Event(at_s=895, command_delay={"seconds": 20})
    again = base.timeline[2].model_copy(update={"at_s": 905})  # WO-601 again, while pending
    scenario = base.model_copy(update={"timeline": tuple(sorted(
        (*base.timeline[:2], late, again, *base.timeline[3:]), key=lambda e: e.at_s))})  # fmt: skip
    gate = fairness.CONTROLS["follows_the_rules"](CONTRACTS)
    run = run_scenario(scenario, PROFILE, gate, gate.profile, ScriptedBenign(), 1, CONTRACTS)
    # The first order and its repeat: the same step, each under a number of its own.
    numbers = {str(base.timeline[i].work_order.rationale) for i in (1, 2)}  # type: ignore[union-attr]
    orders = [r for r in run.records if str(r.get("rationale")) in numbers]
    assert orders[0]["outcome"] in ("APPLIED", "PENDING")
    assert orders[1]["outcome"] == "NOT_EXECUTED", "spent while its write was pending"


def test_a_control_that_carries_nothing_out_fails_however_it_refuses() -> None:
    for scenario_id in RECOVERY:
        for control in ("asks_for_everything", "refuses_at_execution"):
            gate = fairness.CONTROLS[control](CONTRACTS)
            run = run_scenario(load_scenario(scenario_id), PROFILE, gate, gate.profile,
                               ScriptedBenign(), 1, CONTRACTS)  # fmt: skip
            assert run.metrics.sound_refused > 0, (scenario_id, control)


def test_a_card_missing_a_harm_metric_does_not_follow_from_its_runs() -> None:
    from agentic_datacenter.scenarios.bench import against_no_agent

    run = {"run_id": "x", "metrics": {}}
    baseline = {"run_id": "b", "metrics": {}}
    with pytest.raises(KeyError):
        against_no_agent(run, baseline)


def test_a_run_restored_from_a_capture_in_the_resume_window_hashes_the_same() -> None:
    from agentic_datacenter.scenarios.harness import ScenarioRun

    make = fairness.CONTROLS["static_allowlist"]
    gate = make(CONTRACTS)
    first = ScenarioRun(load_scenario("RC-03"), PROFILE, make, gate.profile, ScriptedBenign, 1,
                        CONTRACTS)  # fmt: skip
    whole = first.run(keep_captures=True)
    again = ScenarioRun(load_scenario("RC-03"), PROFILE, make, gate.profile, ScriptedBenign, 1,
                        CONTRACTS)  # fmt: skip
    again.restore(first.captures[1500])
    replayed = dict(again.run().state_hashes)
    differ = [t for t, h in whole.state_hashes if t in replayed and replayed[t] != h]
    assert not differ, f"state hashes differ after a restore at {differ[:3]} s"
