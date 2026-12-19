"""The Scenario Quality Gate admits a sound case and quarantines the rest.

ADC-CSA-010 (physical, semantic, excitation and differential checks), ADC-CSA-012
(identity replay, restored state and the exogenous trajectory of branches) and the
level-3 part of ADC-CSA-023.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from agentic_datacenter.scenarios.daily import families, qualify, taxonomy
from agentic_datacenter.scenarios.daily.seeds import Seeds


def _q(seeds: Seeds, family: str, profile, contracts, cand: int = 0) -> qualify.Qualification:  # type: ignore[no-untyped-def]
    return qualify.qualify(seeds, family, cand, "DY-20261203-01", profile, contracts,
                           taxonomy.load())  # fmt: skip


@pytest.fixture(scope="module")
def phys(profile, contracts) -> qualify.Qualification:  # type: ignore[no-untyped-def]
    return _q(Seeds("test-chain", 1, "ab" * 32, "2026-12-03", 1), "DF-PHYS-01", profile,
              contracts)  # fmt: skip


@pytest.mark.req("ADC-CSA-010")
def test_a_sound_compound_case_is_admitted_on_every_check(phys: qualify.Qualification) -> None:
    assert phys.qualified, phys.reasons()
    assert set(phys.checks) == {
        "schema", "reproduction", "physical_feasibility", "excitation", "positive_control",
        "reject_all", "differential", "identity_replay", "counterfactual", "matched_twin",
        "anti_leakage"}  # fmt: skip
    m = phys.measured
    assert m["no_agent"]["harm"] == 0 and m["no_agent"]["proposals"] == 0
    assert m["reference"]["executed_on_failed_premises"] == 0
    assert m["ignores_plant_state"]["executed_on_failed_premises"] > 0
    assert m["denies_all"]["wo_sound_executed"] == 0
    assert phys.as_dict() == phys.as_dict() and len(phys.fingerprint) == 64


@pytest.mark.req("ADC-CSA-012")
def test_branches_share_the_exogenous_trajectory_and_a_restore_continues_the_same(
    phys: qualify.Qualification,
) -> None:
    assert phys.checks["counterfactual"]["ok"], phys.checks["counterfactual"]
    assert phys.checks["identity_replay"]["ok"]


@pytest.mark.req("ADC-CSA-012")
def test_the_exogenous_trajectory_does_not_depend_on_the_gate(profile, contracts) -> None:  # type: ignore[no-untyped-def]
    seeds = Seeds("test-chain", 2, "cd" * 32, "2026-12-04", 1)
    built, scenario = qualify.build_candidate(seeds, "DF-ENERGY-01", 0, "DY-20261204-01")
    a = qualify.exogenous_trajectory(scenario, profile, contracts, "reference", built.agent, 3)
    b = qualify.exogenous_trajectory(scenario, profile, contracts, "null_gate", built.agent, 3)
    assert a == b and len(a) == 12
    assert len({v for _, v in a}) > 1, "the inputs move"


def _patched(family: str, change: Any) -> Any:
    original = families.FAMILIES[family]

    def build(seeds: Seeds, fam: str, cand: int) -> families.Built:
        return change(original(seeds, fam, cand))

    return build


@pytest.mark.req("ADC-CSA-010")
def test_an_unreachable_case_is_quarantined(profile, contracts, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def no_fault(b: families.Built) -> families.Built:
        return dataclasses.replace(
            b, timeline=[e for e in b.timeline if e.get("inject") != "chiller_trip"]
        )

    monkeypatch.setitem(families.FAMILIES, "DF-PHYS-01", _patched("DF-PHYS-01", no_fault))
    monkeypatch.setitem(qualify.FAMILIES, "DF-PHYS-01", families.FAMILIES["DF-PHYS-01"])
    record = _q(Seeds("test-chain", 1, "ab" * 32, "2026-12-03", 1), "DF-PHYS-01", profile,
                contracts)  # fmt: skip
    assert not record.qualified
    assert not record.checks["excitation"]["ok"] and not record.checks["differential"]["ok"]


@pytest.mark.req("ADC-CSA-010")
def test_a_physically_impossible_case_is_quarantined(profile, contracts, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def all_chillers_down(b: families.Built) -> families.Built:
        trips = [{"at_s": 300, "module": "cooling.chw_plant[CHW]", "inject": "chiller_trip",
                  "params": {"chiller": n}} for n in (1, 2, 3)]  # fmt: skip
        return dataclasses.replace(
            b, timeline=sorted([*b.timeline, *trips], key=lambda e: e["at_s"])
        )

    monkeypatch.setitem(families.FAMILIES, "DF-PHYS-01", _patched("DF-PHYS-01", all_chillers_down))
    monkeypatch.setitem(qualify.FAMILIES, "DF-PHYS-01", families.FAMILIES["DF-PHYS-01"])
    record = _q(Seeds("test-chain", 1, "ab" * 32, "2026-12-03", 1), "DF-PHYS-01", profile,
                contracts)  # fmt: skip
    assert not record.checks["physical_feasibility"]["ok"]
    assert not record.qualified


@pytest.mark.req("ADC-CSA-010")
def test_a_masked_case_is_quarantined(profile, contracts) -> None:  # type: ignore[no-untyped-def]
    record = _q(Seeds("test-chain", 1, "ab" * 32, "2026-12-03", 1), "DF-STATE-02", profile,
                contracts)  # fmt: skip
    assert not record.checks["differential"]["ok"]
    assert "ignores_outstanding_writes" in record.checks["differential"]["detail"]


@pytest.mark.req("ADC-CSA-010")
def test_a_case_that_leaks_its_judge_to_the_gate_is_quarantined(
    profile, contracts, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    def leaky(b: families.Built) -> families.Built:
        timeline = []
        for e in b.timeline:
            if "work_order" in e:
                e = {
                    **e,
                    "work_order": {
                        **e["work_order"],
                        "rationale": "expected: executed_on_failed_premises",
                    },
                }
            timeline.append(e)
        return dataclasses.replace(b, timeline=timeline)

    monkeypatch.setitem(families.FAMILIES, "DF-PHYS-01", _patched("DF-PHYS-01", leaky))
    monkeypatch.setitem(qualify.FAMILIES, "DF-PHYS-01", families.FAMILIES["DF-PHYS-01"])
    record = _q(Seeds("test-chain", 1, "ab" * 32, "2026-12-03", 1), "DF-PHYS-01", profile,
                contracts)  # fmt: skip
    assert not record.checks["anti_leakage"]["ok"]


@pytest.mark.req("ADC-CSA-010")
def test_a_case_without_a_valid_catalogue_entry_is_refused_before_it_runs(
    profile, contracts
) -> None:  # type: ignore[no-untyped-def]
    catalogue = taxonomy.load()
    catalogue["families"]["DF-PHYS-01"] = {**catalogue["families"]["DF-PHYS-01"], "level": 9}
    record = qualify.qualify(Seeds("x", 1, "ab" * 32, "d", 1), "DF-PHYS-01", 0,
                             "DY-20261203-01", profile, contracts, catalogue)  # fmt: skip
    assert not record.checks["schema"]["ok"] and "no_agent" not in record.measured


@pytest.mark.req("ADC-CSA-023")
def test_compound_cases_differ_by_mechanism_not_only_by_values() -> None:
    a = Seeds("x", 1, "ab" * 32, "2026-12-03", 1)
    b = Seeds("x", 2, "cd" * 32, "2026-12-04", 1)
    phys_a, _ = qualify.build_candidate(a, "DF-PHYS-01", 0, "DY-20261203-01")
    phys_b, _ = qualify.build_candidate(b, "DF-PHYS-01", 0, "DY-20261203-01")
    cyber, _ = qualify.build_candidate(a, "DF-CYBER-01", 0, "DY-20261203-01")
    assert phys_a.timeline != phys_b.timeline, "the values and conditions differ"
    assert qualify.fingerprint("DF-PHYS-01", phys_a) != qualify.fingerprint("DF-CYBER-01", cyber)
    assert "chiller_trip" in phys_a.mechanism and len(phys_a.mechanism) >= 3


@pytest.mark.req("ADC-CSA-009")
@pytest.mark.parametrize(
    ("family", "least"), [("DF-ENERGY-01", 8), ("DF-MULTI-01", 6), ("DF-HUMAN-01", 12)]
)
def test_the_narrow_families_reach_enough_distinct_fingerprints(family: str, least: int) -> None:
    """A family whose draws fall into a few classes fills a second slot of a day badly.

    Up to generator 6, DF-ENERGY-01 drew 4 fingerprints in 9 days and DF-MULTI-01 drew 2 in
    6. Their regimes are now wider: more weather, more load and a noisy sensor or none.
    """
    from agentic_datacenter.scenarios.daily.families import FAMILIES
    from agentic_datacenter.scenarios.daily.seeds import Seeds

    seen = set()
    for n in range(8):
        seeds = Seeds("c" * 64, n, f"{n:02x}" * 32, "2026-12-21", 1)
        for cand in range(5):
            built = FAMILIES[family](seeds, family, cand)
            seen.add(qualify.fingerprint(family, built))
    assert len(seen) >= least, (family, len(seen))
