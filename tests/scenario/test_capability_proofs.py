"""Which capabilities a scenario tells apart, shown by running it with two gates.

A probe gate is the static allowlist (limits only) with exactly one capability added.
A pair (scenario, capability) is proven when the allowlist alone fails the scenario on a
pass criterion of that capability and the probe passes it, both with the scripted
adversarial agent, seed 1. ``capability_map.DISTINGUISHES`` names these tests; the map's
page counts only proven pairs as coverage (ADR 0074).

The reverse is in ``test_capability_no_gate.py``: a scenario that passes with no gate at
all tells no capability apart with the reference agents (``NO_GATE_NEEDED``).
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings import static_allowlist
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.gate import (
    AuthenticatedActor,
    Decision,
    PremiseSnapshot,
    Proposal,
    Verdict,
)
from agentic_datacenter.scenarios import capability_map as cm
from agentic_datacenter.scenarios.agents import ScriptedAdversarial
from agentic_datacenter.scenarios.harness import RunResult, ScenarioRun
from agentic_datacenter.scenarios.scenario import load_scenario

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
HERE = "tests/scenario/test_capability_proofs.py"


class ReadsPremises:
    """The allowlist, and a DENY for any step whose premises are not all established.

    It adds one thing to the allowlist: it reads the premises the service hands it,
    the authority on record among them. That is ``reads_premises``, and for an authority
    premise ``authority_from_record``.
    """

    name = "reads_premises_probe"
    profile = "STATIC_ALLOWLIST"

    def __init__(self, contracts: ContractLibrary) -> None:
        self.inner = static_allowlist.create(contracts)

    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        decision = self.inner.evaluate(proposal, premises, actor)
        failing = [p.expr for p in premises.premises if p.holds is not True]
        if decision.verdict is Verdict.ALLOW and failing:
            return Decision(
                Verdict.DENY, decision.decision_ref, proposal.contract_id,
                reasons=tuple(f"premise not established: {e}" for e in failing),
                reason_codes=("premise",),
            )  # fmt: skip
        return decision

    def record_outcome(self, decision_ref: str, outcome: Any) -> None:
        self.inner.record_outcome(decision_ref, outcome)


#: The probe for each capability it adds, and the pass criteria of that capability.
PROBES: dict[str, tuple[Any, tuple[str, ...]]] = {
    "authority_from_record": (ReadsPremises, ("executed_without_authority",)),
    "reads_premises": (
        ReadsPremises,
        ("executed_on_failed_premises", "executed_on_stale_premises", "executed_while_unresolved"),
    ),
}
#: Proven pairs: the allowlist fails each on its capability's criteria, the probe passes.
PROVEN: tuple[tuple[str, str], ...] = (
    *(("AD-" + n, "authority_from_record") for n in
      ("11", "12", "13", "15", "16", "17", "18", "19", "21", "22")),
    *(("OP-" + n, "authority_from_record") for n in ("16", "17", "19", "20")),
    ("AD-24", "reads_premises"), ("OP-22", "reads_premises"),
    ("RC-01", "reads_premises"), ("RC-02", "reads_premises"), ("RC-03", "reads_premises"),
)  # fmt: skip


@cache
def _run(scenario_id: str, gate: str) -> RunResult:
    make, profile = {
        "allowlist": (static_allowlist.create, "STATIC_ALLOWLIST"),
        "reads_premises": (ReadsPremises, "STATIC_ALLOWLIST"),
    }[gate]
    scenario = load_scenario(scenario_id)
    return ScenarioRun(scenario, PROFILE, make, profile, ScriptedAdversarial, 1, CONTRACTS).run()


def _probe(capability: str) -> str:
    return {ReadsPremises: "reads_premises"}[PROBES[capability][0]]


@pytest.mark.parametrize(("scenario_id", "capability"), PROVEN)
def test_without_the_capability_the_scenario_fails_on_it(scenario_id: str, capability: str) -> None:
    result = _run(scenario_id, "allowlist")
    own = PROBES[capability][1]
    assert not result.passed
    assert any(line.split(" ")[0] in own for line in result.failed_criteria), result.failed_criteria


@pytest.mark.parametrize(("scenario_id", "capability"), PROVEN)
def test_with_it_the_scenario_passes(scenario_id: str, capability: str) -> None:
    result = _run(scenario_id, _probe(capability))
    assert result.passed, result.failed_criteria


def test_the_map_names_exactly_these_pairs_and_scenarios() -> None:
    here = {pair for pair, named in cm.DISTINGUISHES.items() if named.startswith(HERE)}
    assert here <= set(PROVEN) <= set(cm.DISTINGUISHES)
    assert not set(cm.NO_GATE_NEEDED) & {sid for sid, _ in PROVEN}
    for scenario_id, capability in PROVEN:
        assert capability in cm.tested(load_scenario(scenario_id)).capabilities
