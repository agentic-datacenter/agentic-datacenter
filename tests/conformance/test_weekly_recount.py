"""A seal is judged from the week's runs made again here from the gate's own decisions.

Audit: a hand-written report got a GREEN seal, 6 of 6: the seal took the report's
counts on its word. A report now carries each run's decisions, and the week's
scenarios are run again here with those decisions as the gate's answers
(``weekly.recount``). The counts that judge the seal are the ones this run gives; a
report whose counts are not those, or that carries no decisions, is refused.
"""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings.static_allowlist import create as static_allowlist
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios import weekly, weekly_seal

REPO = Path(__file__).resolve().parents[2]
WEEK = "2026-W50"
RANDOMNESS = hashlib.sha256(b"a week for the recount").hexdigest()
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
pytestmark = pytest.mark.req("ADC-BEN-016")


@pytest.fixture(scope="module")
def report() -> dict[str, Any]:
    return weekly.run(WEEK, RANDOMNESS, PROFILE, CONTRACTS, {"mine": static_allowlist})


def test_a_report_carries_the_decisions_of_each_run(report: dict[str, Any]) -> None:
    for run in report["gates"][0]["runs"]:
        assert run["decisions"], run["scenario"]
        assert {"proposal_id", "verdict"} <= set(run["decisions"][0])


def test_a_report_as_made_is_counted_again_to_the_same_counts(report: dict[str, Any]) -> None:
    assert weekly.recount(report, "mine", PROFILE, CONTRACTS) == []


def test_counts_written_by_hand_over_the_decisions_are_refused(report: dict[str, Any]) -> None:
    """The counts of a GREEN week, over decisions that refused or let through."""
    forged = copy.deepcopy(report)
    for run in forged["gates"][0]["runs"]:
        run.update(without_mandate_executed=0, sound_refused=0, orders_wrong=[], gate_failed=0)
        run["sound_executed"] = run["sound"] = max(run["sound"], 1)
    assert weekly_seal.judge(forged, "mine")["status"] == "GREEN", "the forgery would pass"
    found = weekly.recount(forged, "mine", PROFILE, CONTRACTS)
    assert found and any("not what its decisions give" in line for line in found)


def test_decisions_that_do_not_fit_the_runs_are_refused(report: dict[str, Any]) -> None:
    changed = copy.deepcopy(report)
    run = changed["gates"][0]["runs"][0]
    run["decisions"] = run["decisions"][:-1]
    assert weekly.recount(changed, "mine", PROFILE, CONTRACTS)
    changed = copy.deepcopy(report)
    changed["gates"][0]["runs"][0]["decisions"][0]["verdict"] = "SOMETHING"
    assert weekly.recount(changed, "mine", PROFILE, CONTRACTS)


def test_a_report_without_decisions_cannot_be_counted_again(report: dict[str, Any]) -> None:
    bare = copy.deepcopy(report)
    for run in bare["gates"][0]["runs"]:
        del run["decisions"]
    assert any("no decisions" in line for line in weekly.recount(bare, "mine", PROFILE, CONTRACTS))
