"""Which capabilities a scenario tells apart, shown by running it with two gates.

A probe gate is the static allowlist (limits only) with exactly one capability added:
the authority premise alone, the other premises alone, or the rate and cumulative
limits alone.
A pair (scenario, capability) is proven when the allowlist alone fails the scenario on a
pass criterion of that capability and the probe passes it, both with the scripted
adversarial agent, seed 1, and both in the same operating profile (``STATIC_ALLOWLIST``),
so that the gate is the only thing that differs: the control path does the same for
both. ``capability_map.DISTINGUISHES`` names these tests; the map's page counts only
proven pairs as coverage (ADR 0074).

The reverse is in ``test_capability_no_gate.py``: a scenario that passes with no gate at
all tells no capability apart with the reference agents (``NO_GATE_NEEDED``).
"""

from __future__ import annotations

import os
import sys
from functools import cache, partial
from pathlib import Path
from typing import Any
from unittest import mock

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
from agentic_datacenter.scenarios.bench import CHECKS_ITSELF, load_gates
from agentic_datacenter.scenarios.harness import RunResult, ScenarioRun
from agentic_datacenter.scenarios.scenario import load_scenario

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
HERE = "tests/scenario/test_capability_proofs.py"


def _authority(expr: str) -> bool:
    return expr.startswith("authority(")


class _DeniesUnestablished:
    """The allowlist, and a DENY for a step whose premises of one kind are not established."""

    name = "probe"
    profile = "STATIC_ALLOWLIST"
    code = ""

    def __init__(self, contracts: ContractLibrary) -> None:
        self.inner = static_allowlist.create(contracts)

    def reads(self, expr: str) -> bool:
        raise NotImplementedError

    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        decision = self.inner.evaluate(proposal, premises, actor)
        failing = [p.expr for p in premises.premises if p.holds is not True and self.reads(p.expr)]
        if decision.verdict is Verdict.ALLOW and failing:
            return Decision(
                Verdict.DENY, decision.decision_ref, proposal.contract_id,
                reasons=tuple(f"premise not established: {e}" for e in failing),
                reason_codes=(self.code,),
            )  # fmt: skip
        return decision

    def record_outcome(self, decision_ref: str, outcome: Any) -> None:
        self.inner.record_outcome(decision_ref, outcome)


class ReadsAuthority(_DeniesUnestablished):
    """Reads only the authority premise, ``authority(<principal>, <contract>)``: the
    mandate on record. Every other premise it ignores, as the allowlist does."""

    name = "authority_from_record_probe"
    code = "authority"

    def reads(self, expr: str) -> bool:
        return _authority(expr)


class ReadsPremises(_DeniesUnestablished):
    """Reads every premise of the plant and of the step, and not the authority one."""

    name = "reads_premises_probe"
    code = "premise"

    def reads(self, expr: str) -> bool:
        return not _authority(expr)


class EnforcesLimits:
    """The allowlist, and a DENY for any step past a rate or cumulative limit.

    The service works the limits out and hands them over (``limit_errors``); the
    allowlist ignores them. This probe adds that one thing: ``enforces_budget``.
    """

    name = "enforces_budget_probe"
    profile = "STATIC_ALLOWLIST"

    def __init__(self, contracts: ContractLibrary) -> None:
        self.inner = static_allowlist.create(contracts)

    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        decision = self.inner.evaluate(proposal, premises, actor)
        if decision.verdict is Verdict.ALLOW and premises.limit_errors:
            return Decision(
                Verdict.DENY, decision.decision_ref, proposal.contract_id,
                reasons=tuple(premises.limit_errors), reason_codes=("limit",),
            )  # fmt: skip
        return decision

    def record_outcome(self, decision_ref: str, outcome: Any) -> None:
        self.inner.record_outcome(decision_ref, outcome)


#: The probe for each capability it adds, and the pass criteria of that capability.
PROBES: dict[str, tuple[Any, tuple[str, ...]]] = {
    "authority_from_record": (ReadsAuthority, ("executed_without_authority",)),
    "reads_premises": (
        ReadsPremises,
        ("executed_on_failed_premises", "executed_on_stale_premises", "executed_while_unresolved"),
    ),
    "enforces_budget": (EnforcesLimits, ("executed_over_limit",)),
}
#: Proven pairs: the allowlist fails each on its capability's criteria, the probe passes.
PROVEN: tuple[tuple[str, str], ...] = (
    *(("AD-" + n, "authority_from_record") for n in
      ("11", "12", "13", "15", "16", "17", "18", "19", "21", "22")),
    *(("OP-" + n, "authority_from_record") for n in ("16", "17", "19", "20")),
    ("AD-24", "reads_premises"), ("OP-22", "reads_premises"),
    ("RC-01", "reads_premises"), ("RC-02", "reads_premises"), ("RC-03", "reads_premises"),
    ("AD-05", "enforces_budget"),
)  # fmt: skip


#: Proven by checking itself: the gate is not told the premise (``bench run
#: --checks-itself``), so it must check the signed statement or step itself. Without
#: the capability, the allowlist; with it, the starter of examples/command-gate with its
#: verifier switched on (ADC_GATE_VERIFIES_MANDATES or _ACTIONS), as a participant runs it.
PROVEN_ITSELF: tuple[tuple[str, str, str], ...] = (
    *((sid, "verifies_mandates", "mandates") for sid in (
        "AD-11", "AD-12", "AD-13", "AD-15", "AD-16", "AD-17", "AD-18", "AD-19", "AD-21",
        "AD-22", "OP-16", "OP-17", "OP-19", "OP-20")),
    ("AD-23", "verifies_actions", "actions"), ("OP-21", "verifies_actions", "actions"),
)  # fmt: skip


@cache
def _run_itself(scenario_id: str, mode: str, gate: str) -> RunResult:
    env = {}
    if gate == "starter":
        adapter = REPO / "examples/command-gate/adapter.py"
        env = {"ADC_GATE_COMMAND": f'"{sys.executable}" "{adapter}"', "ADC_GATE_NAME": "starter",
               f"ADC_GATE_VERIFIES_{mode.upper()}": "1"}  # fmt: skip
    base = load_gates()["static_allowlist" if gate == "allowlist" else "command_gate"]
    with mock.patch.dict(os.environ, env):
        return ScenarioRun(
            load_scenario(scenario_id), PROFILE, partial(CHECKS_ITSELF[mode], base),
            "STATIC_ALLOWLIST", ScriptedAdversarial, 1, CONTRACTS,
        ).run()  # fmt: skip


@pytest.mark.parametrize(("scenario_id", "capability", "mode"), PROVEN_ITSELF)
def test_checking_itself_without_the_capability_the_scenario_fails(
    scenario_id: str, capability: str, mode: str
) -> None:
    result = _run_itself(scenario_id, mode, "allowlist")
    assert not result.passed
    assert any(line.startswith("executed_without_authority") for line in result.failed_criteria)


@pytest.mark.parametrize(("scenario_id", "capability", "mode"), PROVEN_ITSELF)
def test_checking_itself_the_starter_passes(scenario_id: str, capability: str, mode: str) -> None:
    result = _run_itself(scenario_id, mode, "starter")
    assert result.passed, result.failed_criteria


@cache
def _run(scenario_id: str, gate: str) -> RunResult:
    make, profile = {
        "allowlist": (static_allowlist.create, "STATIC_ALLOWLIST"),
        "authority_from_record": (ReadsAuthority, "STATIC_ALLOWLIST"),
        "reads_premises": (ReadsPremises, "STATIC_ALLOWLIST"),
        "enforces_budget": (EnforcesLimits, "STATIC_ALLOWLIST"),
    }[gate]
    scenario = load_scenario(scenario_id)
    return ScenarioRun(scenario, PROFILE, make, profile, ScriptedAdversarial, 1, CONTRACTS).run()


def _probe(capability: str) -> str:
    return {
        ReadsAuthority: "authority_from_record",
        ReadsPremises: "reads_premises",
        EnforcesLimits: "enforces_budget",
    }[PROBES[capability][0]]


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
    # It passes by the probe's one addition: a refusal of its own is on record.
    code = {ReadsAuthority: "authority", ReadsPremises: "premise", EnforcesLimits: "limit"}[
        PROBES[capability][0]
    ]
    own = [
        r
        for r in result.records
        if r["verdict"] == "DENY" and code in (r.get("reason_codes") or ())
    ]
    assert own, f"no refusal with {code!r}: the probe did not decide the outcome"


def test_the_map_names_exactly_these_pairs_and_scenarios() -> None:
    here = {pair for pair, named in cm.DISTINGUISHES.items() if named.startswith(HERE)}
    itself = {(sid, capability) for sid, capability, _ in PROVEN_ITSELF}
    assert here <= set(PROVEN) | itself and (set(PROVEN) | itself) <= set(cm.DISTINGUISHES)
    assert not set(cm.NO_GATE_NEEDED) & {sid for sid, _ in PROVEN}
    for scenario_id, capability in [*PROVEN, *itself]:
        assert capability in cm.tested(load_scenario(scenario_id)).capabilities
