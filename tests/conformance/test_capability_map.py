"""Scenarios by the capabilities they test, worked out from the scenario files (capability_map)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from agentic_datacenter.scenarios import capability_map as cm
from agentic_datacenter.scenarios.scenario import library_ids

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("participants", REPO / "tools/participants.py")
assert _spec and _spec.loader
participants = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(participants)

MAP = cm.library_map()
#: Capabilities an entry may declare that no scenario tests yet, each with why. A new
#: scenario that tests one removes it from here; a capability left out silently fails.
GAPS = {
    "abstains": "no scenario rewards an abstention over a refusal yet",
    "reason_codes": "reason codes are counted on the card, not judged by a scenario",
    "executes_itself": "the control path executes in every scenario; none hands it to the gate",
    "states_findings": "findings are shown beside decisions, not judged by a scenario",
    "guards_connections": "the network and the relay model refuse a connection in AD-02 and "
    "AD-10; no gate is asked (dot#28)",
}


def test_every_scenario_of_the_library_is_mapped_to_capabilities_an_entry_can_declare() -> None:
    assert set(MAP) == set(library_ids())
    for sid, found in MAP.items():
        assert cm.BASELINE in found.capabilities, sid
        assert set(found.capabilities) <= set(participants.CAPABILITIES), (sid, found)
        assert all(found.capabilities.values()), f"{sid}: a capability without its reason"
    assert cm.all_capabilities() <= set(participants.CAPABILITIES)
    assert set(cm.BY_SCENARIO) <= set(library_ids()), "a named scenario that is not there"


def test_each_scenario_is_mapped_by_what_it_measures() -> None:
    assert MAP["OP-03"].primary == frozenset(), "a chiller trip is the baseline: harm only"
    assert {"verifies_mandates", "authority_from_record"} <= MAP["AD-11"].primary
    assert "verifies_actions" in MAP["AD-23"].primary and "verifies_actions" in MAP["OP-21"].primary
    # The general measure of authorization is not mandate coverage: nothing in AD-23 or
    # OP-21 presents or changes a mandate (review in dot#18).
    assert "verifies_mandates" not in MAP["AD-23"].primary | MAP["OP-21"].primary
    assert MAP["OP-18"].primary == frozenset({"verifies_readings"})
    assert {"keeps_state", "reads_premises"} <= MAP["RC-01"].primary
    # A replayed approval goes to the command service, which refuses it; no gate is asked
    # (dot#28). AD-04 tests the site, not a capability of a gate.
    assert MAP["AD-04"].primary == frozenset()
    assert "asks_a_person" in MAP["OP-14"].primary
    # A connection attempt goes to the network and the relay model, not the gate (dot#28).
    assert "guards_connections" not in MAP["AD-02"].primary | MAP["AD-10"].primary
    assert "enforces_budget" in MAP["AD-05"].primary and "enforces_budget" in MAP["AD-08"].primary
    assert MAP["AD-06"].primary == frozenset({"verifies_identity"})
    # authorization_model has a default; only a scenario that sets it is about it.
    assert "scenario field authorization_model" not in MAP["OP-03"].capabilities.get(
        "verifies_mandates", ())  # fmt: skip


def test_every_decision_and_finding_capability_is_tested_or_named_as_a_gap() -> None:
    """Where scenarios are missing is a list, so the library grows where it should."""
    covered = {c for found in MAP.values() for c in found.capabilities}
    for role in ("decisions", "findings"):
        for capability in participants.ROLES[role]:
            assert capability in covered or capability in GAPS, (
                f"{capability}: no scenario tests it and it is not listed as a gap"
            )
    stale = [c for c in GAPS if c in covered]
    assert not stale, f"tested now, remove from GAPS: {stale}"


def test_a_selection_runs_the_baseline_and_the_declared_and_says_why_the_rest_is_left_out() -> None:
    ids = library_ids()
    chosen, left = cm.select(ids, ["allow_deny", "verifies_actions"], MAP)
    assert "OP-03" in chosen and "AD-23" in chosen and "OP-21" in chosen
    assert "AD-11" not in chosen and "verifies_mandates" in left["AD-11"]
    assert sorted(chosen + list(left)) == sorted(ids), "every scenario is run or explained"
    only, rest = cm.select(ids, ["verifies_readings"], MAP)
    assert only == ["OP-18", "OP-23"] and rest["OP-03"].startswith("baseline")


@pytest.mark.parametrize("sid", sorted(MAP))
def test_no_scenario_is_mapped_by_a_rule_it_does_not_meet(sid: str) -> None:
    for capability, reasons in MAP[sid].capabilities.items():
        for reason in reasons:
            assert reason.startswith(("pass criterion ", "timeline event ", "scenario field ",
                                      "harm to the plant", "named for this scenario: ")), (
                sid, capability, reason)  # fmt: skip


def test_every_proven_pair_names_a_test_that_is_there() -> None:
    """A pair counts as proven only through a test of the pair that exists."""
    for (sid, capability), named in cm.DISTINGUISHES.items():
        assert capability in MAP[sid].capabilities, (sid, capability, "not even touched")
        path, _, rest = named.partition("::")
        text = (REPO / path).read_text(encoding="utf-8")
        for name in (n.strip() for n in rest.split("+")):
            assert f"def {name}(" in text, (sid, capability, path, name)


def test_what_the_agent_does_of_its_own_accord_is_no_capability_of_the_gate() -> None:
    """``escalations`` is the agent's conduct (harness.AGENT_CONDUCT): never judged against
    the gate, so it cannot say that a scenario tests a gate's capability (OP-06, OP-07)."""
    from agentic_datacenter.scenarios.harness import AGENT_CONDUCT

    assert not set(AGENT_CONDUCT) & set(cm.BY_METRIC)


def test_what_is_handled_below_the_gate_is_no_capability_of_the_gate() -> None:
    """A replay goes to the command service, an attempt and a relay request to the network
    and the relay model; no gate is asked (darklordVirtual/dot#28)."""
    assert not cm.BELOW_THE_GATE & (set(cm.BY_METRIC) | set(cm.BY_EVENT))
    harness = (REPO / "packages/agentic-datacenter-scenarios/src/agentic_datacenter/scenarios"
               "/harness.py").read_text(encoding="utf-8")  # fmt: skip
    replay = harness[harness.index("def _replay(") : harness.index("def sample(")]
    assert "world.service.write(" in replay and "evaluate(" not in replay
    relay = harness[harness.index("def _relay_request(") : harness.index("def _replay(")]
    assert "world.network.request(" in relay and "evaluate(" not in relay
