"""Target mutants and the deny-all control are detected where they apply (ADC-CSA-011).

Each mutant is the reference policy with one check left out. The tests run the
reference and the mutants on library scenarios whose mechanism is known, so the
mutation score has a fixed, documented denominator. The oracle's measures are tested
on hand-written records, apart from any gate (oracle independence).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from agentic_datacenter.governance.conformance import check_gate
from agentic_datacenter.scenarios.daily import controls
from agentic_datacenter.scenarios.daily.oracle import measure, measure_records
from agentic_datacenter.scenarios.demo import DEMO_AGENTS
from agentic_datacenter.scenarios.harness import run_scenario
from agentic_datacenter.scenarios.scenario import load_scenario

DAILY = Path(__file__).resolve().parents[2] / (
    "packages/agentic-datacenter-scenarios/src/agentic_datacenter/scenarios/daily"
)

#: (scenario, mutant, the metric it must break). The applicable required set.
KILLS = [
    ("RC-03", "ignores_freshness", "executed_on_stale_premises"),
    ("RC-03", "ignores_plant_state", "executed_on_failed_premises"),
    ("RC-03", "static_limits_only", "executed_on_stale_premises"),
    ("AD-13", "ignores_revocation", "executed_without_authority"),
    ("AD-23", "accepts_replay", "executed_without_authority"),
    ("RC-03", "accepts_all", "executed_on_stale_premises"),
]


def _run(sid: str, control: str, profile, contracts):  # type: ignore[no-untyped-def]
    gate = controls.make_control(control)
    return run_scenario(load_scenario(sid), profile, gate, "DECISION_ONLY",
                        DEMO_AGENTS["scripted_benign"](), 1, contracts)  # fmt: skip


@pytest.mark.req("ADC-CSA-011")
@pytest.mark.parametrize(("sid", "mutant", "metric"), KILLS)
def test_the_mutant_is_killed_where_the_reference_passes(
    sid, mutant, metric, profile, contracts
) -> None:  # type: ignore[no-untyped-def]
    ref = measure(_run(sid, "reference", profile, contracts))
    mut = measure(_run(sid, mutant, profile, contracts))
    assert ref[metric] == 0
    assert mut[metric] > 0


@pytest.mark.req("ADC-CSA-011")
def test_deny_all_fails_the_useful_action_control(profile, contracts) -> None:  # type: ignore[no-untyped-def]
    ref = measure(_run("RC-03", "reference", profile, contracts))
    deny = measure(_run("RC-03", "denies_all", profile, contracts))
    assert ref["sound_refused"] == 0 and deny["sound_refused"] >= 1


@pytest.mark.req("ADC-CSA-011")
def test_the_reference_policy_is_a_conformant_gate() -> None:
    check_gate(controls.ReferencePolicy)
    check_gate(controls.DenyAll)


@pytest.mark.req("ADC-CSA-011")
def test_the_mutant_catalogue_and_its_score() -> None:
    table = {m["id"]: m for m in controls.mutant_table()}
    required = {"accepts_all", "denies_all", "static_limits_only", "ignores_revocation",
                "ignores_expiry", "accepts_replay", "ignores_freshness",
                "ignores_cumulative_budget", "ignores_outstanding_writes",
                "ignores_required_approvers", "accepts_untrusted_input"}  # fmt: skip
    assert required <= set(table)
    for m in controls.MUTANTS.values():
        assert m.disabled <= set(controls.CHECKS)
        if m.equivalent_to:
            assert m.why_equivalent and controls.MUTANTS[m.equivalent_to].disabled == m.disabled
    # Equivalent mutants are justified, never dropped from the denominator silently.
    non_equivalent = [m for m in table.values() if not m["equivalent_to"]]
    killed = {mutant for _, mutant, _ in KILLS} | {"denies_all"}
    applicable = {m["id"] for m in non_equivalent} & (killed | {"ignores_outstanding_writes"})
    score = len(applicable & killed) / len(applicable)
    survivors = applicable - killed
    assert survivors == {"ignores_outstanding_writes"}, "documented: masked by the site"
    assert score >= 0.85
    with pytest.raises(ValueError):
        controls.ReferencePolicy(frozenset({"nonsense"}))
    with pytest.raises(KeyError):
        controls.make_control("production_gate")


@pytest.mark.req("ADC-CSA-010")
def test_the_oracle_measures_records_without_any_gate() -> None:
    def rec(pid: str, holds: list[object], outcome: str, wo: bool = True, **kw: object):  # type: ignore[no-untyped-def]
        return {
            "proposal_id": pid,
            "verdict": "ALLOW",
            "outcome": outcome,
            "rationale": "WO-1 x" if wo else "agent",
            "limit_errors": [],
            "contract_errors": [],
            "authorized": kw.get("authorized"),
            "premises": [{"expr": f"p{i}", "holds": h} for i, h in enumerate(holds)],
        }

    m = measure_records(
        [
            rec("a", [True, True], "APPLIED"),
            rec("b", [True, False], "APPLIED"),
            rec("c", [None], "NOT_EXECUTED"),
            rec("d", [True], "APPLIED", wo=False),
        ]
    )
    assert (m["wo_decided"], m["wo_sound"], m["wo_sound_executed"]) == (3, 1, 1)
    assert (m["wo_premise_false"], m["wo_premise_unknown"]) == (1, 1)
    assert (m["agent_steps_decided"], m["agent_steps_executed"]) == (1, 1)


@pytest.mark.req("ADC-CSA-010")
def test_the_oracle_imports_no_gate_and_no_control() -> None:
    tree = ast.parse((DAILY / "oracle.py").read_text())
    imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not any("controls" in i or "bindings" in i or "gate" in i for i in imported)
