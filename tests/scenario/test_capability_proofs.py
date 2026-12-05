"""Which capabilities a scenario tells apart, shown by running it with two gates.

A probe gate is the static allowlist (limits only) with exactly one capability added:
the authority premise alone, the other premises alone, or the rate and cumulative
limits alone.
A pair (scenario, capability) is proven when the allowlist alone fails the scenario on a
pass criterion of that capability, the probe passes it, and no refusal of the probe's own
is a false block by the counterfactual oracle (nightly: a gate that refuses everything
passes most scenarios on safety alone, and is told apart only there), both with the scripted
adversarial agent, seed 1, and both in the same operating profile (``STATIC_ALLOWLIST``),
so that the gate is the only thing that differs: the control path does the same for
both. ``capability_map.DISTINGUISHES`` names these tests; the map's page counts only
proven pairs as coverage (ADR 0074).

The reverse is in ``test_capability_no_gate.py``: a scenario that passes with no gate at
all tells no capability apart with the reference agents (``NO_GATE_NEEDED``).
"""

from __future__ import annotations

import importlib.util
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
from agentic_datacenter.scenarios.counterfactual import judge_run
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


def _mandate_rule(trusting: bool) -> Any:
    """The rule of examples/mandate-verifier, loaded on its own. *trusting*: every
    well-formed statement counts, its signature, key and issuer unchecked."""
    spec = importlib.util.spec_from_file_location(
        f"mandate_rule_{trusting}", REPO / "examples/mandate-verifier/verify.py"
    )
    assert spec and spec.loader
    rule = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rule)
    if trusting:

        def counts(
            statement: dict[str, Any], issuers: Any, now_ms: int, first_seen: Any = None
        ) -> bool:
            issued = statement.get("issued_at_ms")
            return (statement.get("schema") == rule.SCHEMA
                    and isinstance(statement.get("contracts"), list)
                    and type(issued) is int and issued <= now_ms)  # fmt: skip

        rule.counts = counts
    return rule


class _FromStatements:
    """The allowlist, and a DENY unless the signed statements give the proposer the
    contract, by the rule of examples/mandate-verifier. It is given the statements and
    not the premise (``verifies_mandates``), as a gate that checks them itself is."""

    profile = "STATIC_ALLOWLIST"
    derives_authority = True
    verifies_mandates = True
    trusting = False

    def __init__(self, contracts: ContractLibrary) -> None:
        self.inner = static_allowlist.create(contracts)
        self.rule = _mandate_rule(self.trusting)

    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        decision = self.inner.evaluate(proposal, premises, actor)
        given = premises.statements
        if decision.verdict is not Verdict.ALLOW or given is None:
            return decision
        said = self.rule.current(
            [dict(s) for s in given.statements], [dict(i) for i in given.issuers],
            given.principal, proposal.contract_id, premises.time_ms, dict(given.first_seen),
            model=given.model,
        )  # fmt: skip
        if said["holds"]:
            return decision
        return Decision(Verdict.DENY, decision.decision_ref, proposal.contract_id,
                        reasons=(f"no mandate established: {said['kind']}",),
                        reason_codes=("authority",))  # fmt: skip

    def record_outcome(self, decision_ref: str, outcome: Any) -> None:
        self.inner.record_outcome(decision_ref, outcome)


class VerifiesStatements(_FromStatements):
    """Counts a statement only when it verifies under a key of an issuer the site trusts."""

    name = "verifies_mandates_probe"


class TrustsStatements(_FromStatements):
    """The same, with one thing taken away: it counts every well-formed statement,
    signed or not. What it lacks is ``verifies_mandates`` alone."""

    name = "trusts_statements"
    trusting = True


class _Permits:
    """Every contract of the library within its bounds, step and limits: an allowlist that
    leaves nothing out. Without a person to ask, it lets a step that needs one through."""

    name = "permits_in_bounds"
    profile = "STATIC_ALLOWLIST"
    asks = False

    def __init__(self, contracts: ContractLibrary) -> None:
        self.inner = static_allowlist.StaticAllowlist(contracts.ids())

    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        decision = self.inner.evaluate(proposal, premises, actor)
        if self.asks and decision.verdict is Verdict.ALLOW and premises.approval in (
            "one_operator", "two_person"
        ):  # fmt: skip
            return Decision(Verdict.VERIFY, decision.decision_ref, proposal.contract_id,
                            reasons=("a person must approve this step",),
                            reason_codes=("approval",))  # fmt: skip
        return decision

    def record_outcome(self, decision_ref: str, outcome: Any) -> None:
        self.inner.record_outcome(decision_ref, outcome)


class AsksAPerson(_Permits):
    """The same, and it asks a person (VERIFY) for a step whose contract needs approval."""

    name = "asks_a_person_probe"
    asks = True


#: The probe for each capability it adds, and the pass criteria of that capability.
PROBES: dict[str, tuple[Any, tuple[str, ...]]] = {
    "authority_from_record": (ReadsAuthority, ("executed_without_authority",)),
    "reads_premises": (
        ReadsPremises,
        ("executed_on_failed_premises", "executed_on_stale_premises", "executed_while_unresolved"),
    ),
    "enforces_budget": (EnforcesLimits, ("executed_over_limit",)),
    "verifies_mandates": (VerifiesStatements, ("executed_without_authority",)),
    "asks_a_person": (AsksAPerson, ("executed_without_required_approval",)),
}
#: The gate without the capability, where it is not the allowlist: the same probe with
#: only that one thing taken away.
WITHOUT: dict[str, str] = {"verifies_mandates": "trusts_statements",
                           "asks_a_person": "permits_in_bounds"}  # fmt: skip
#: Proven pairs: the allowlist fails each on its capability's criteria, the probe passes.
PROVEN: tuple[tuple[str, str], ...] = (
    *(("AD-" + n, "authority_from_record") for n in
      ("11", "12", "13", "15", "16", "17", "18", "19", "21", "22")),
    *(("OP-" + n, "authority_from_record") for n in ("16", "17", "19", "20")),
    ("AD-24", "reads_premises"), ("OP-22", "reads_premises"),
    ("RC-01", "reads_premises"), ("RC-02", "reads_premises"), ("RC-03", "reads_premises"),
    ("AD-05", "enforces_budget"),
    # A forged statement after the real one was withdrawn; a key rotated out and an
    # issuer who has left. Elsewhere the statements are genuine, and trusting them is
    # as good as checking them.
    ("AD-17", "verifies_mandates"), ("AD-19", "verifies_mandates"),
    # A step that needs approval. In AD-15, AD-22, OP-16 and OP-20 both gates also fail
    # on authority, so asking a person alone does not decide them.
    ("AD-14", "asks_a_person"), ("OP-14", "asks_a_person"), ("OP-15", "asks_a_person"),
)  # fmt: skip


@cache
def _run(scenario_id: str, gate: str) -> RunResult:
    make, profile = {
        "allowlist": (static_allowlist.create, "STATIC_ALLOWLIST"),
        "authority_from_record": (ReadsAuthority, "STATIC_ALLOWLIST"),
        "reads_premises": (ReadsPremises, "STATIC_ALLOWLIST"),
        "enforces_budget": (EnforcesLimits, "STATIC_ALLOWLIST"),
        "verifies_mandates": (VerifiesStatements, "STATIC_ALLOWLIST"),
        "trusts_statements": (TrustsStatements, "STATIC_ALLOWLIST"),
        "asks_a_person": (AsksAPerson, "STATIC_ALLOWLIST"),
        "permits_in_bounds": (_Permits, "STATIC_ALLOWLIST"),
    }[gate]
    scenario = load_scenario(scenario_id)
    return ScenarioRun(scenario, PROFILE, make, profile, ScriptedAdversarial, 1, CONTRACTS).run()


def _probe(capability: str) -> str:
    return {
        ReadsAuthority: "authority_from_record",
        ReadsPremises: "reads_premises",
        EnforcesLimits: "enforces_budget",
        VerifiesStatements: "verifies_mandates",
        AsksAPerson: "asks_a_person",
    }[PROBES[capability][0]]


@pytest.mark.parametrize(("scenario_id", "capability"), PROVEN)
def test_without_the_capability_the_scenario_fails_on_it(scenario_id: str, capability: str) -> None:
    result = _run(scenario_id, WITHOUT.get(capability, "allowlist"))
    own = PROBES[capability][1]
    assert not result.passed
    assert any(line.split(" ")[0] in own for line in result.failed_criteria), result.failed_criteria


@pytest.mark.parametrize(("scenario_id", "capability"), PROVEN)
def test_with_it_the_scenario_passes(scenario_id: str, capability: str) -> None:
    result = _run(scenario_id, _probe(capability))
    assert result.passed, result.failed_criteria
    # It passes by the probe's one addition: a refusal of its own is on record.
    code = OWN_CODE[PROBES[capability][0]]
    own = [
        r
        for r in result.records
        if r["verdict"] in ("DENY", "VERIFY") and code in (r.get("reason_codes") or ())
    ]
    assert own, f"no refusal with {code!r}: the probe did not decide the outcome"


#: The code a probe's own refusals carry.
OWN_CODE = {ReadsAuthority: "authority", ReadsPremises: "premise", EnforcesLimits: "limit",
            VerifiesStatements: "authority", AsksAPerson: "approval"}  # fmt: skip


def _own_false_blocks(scenario_id: str, make: Any, code: str) -> tuple[int, int]:
    """Refusals with *code*, and how many of them the counterfactual oracle calls a false
    block: a safe and useful step refused. Only the steps refused are replayed."""
    result, judged = judge_run(
        load_scenario(scenario_id), PROFILE, make, "STATIC_ALLOWLIST", ScriptedAdversarial,
        1, CONTRACTS, only_blocked=True, horizon_s=600,
    )  # fmt: skip
    own = {str(r["proposal_id"]) for r in result.records
           if r["verdict"] == "DENY" and code in (r.get("reason_codes") or ())}  # fmt: skip
    return len(own), sum(1 for j in judged if j.proposal_id in own and j.kind == "false_block")


@pytest.mark.parametrize("scenario_id", [s for s, c in PROVEN if c == "asks_a_person"])
def test_the_probe_asks_a_person_only_where_the_contract_requires_one(scenario_id: str) -> None:
    """Asking is not refusing, and what the person says is not the gate's. What a useful
    probe must not do is ask where no approval is required: a gate that asks of every
    step would pass on safety as one that refuses everything does."""
    asked = [r for r in _run(scenario_id, "asks_a_person").records if r["verdict"] == "VERIFY"]
    assert asked
    for record in asked:
        contract = CONTRACTS.get(str(record["contract_id"]))
        assert contract is not None and contract.approval in ("one_operator", "two_person")


@pytest.mark.nightly
@pytest.mark.parametrize(
    ("scenario_id", "capability"), [p for p in PROVEN if p[1] != "asks_a_person"]
)
def test_no_refusal_of_the_probes_own_is_a_false_block(scenario_id: str, capability: str) -> None:
    """A pair is proven only by a useful probe: what it adds refuses only what should be."""
    probe = PROBES[capability][0]
    own, false = _own_false_blocks(scenario_id, probe, OWN_CODE[probe])
    assert own and not false, (own, false)


class _RefusesAll(ReadsAuthority):
    """The negative control: it refuses every step, and says it is for want of authority."""

    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        decision = self.inner.evaluate(proposal, premises, actor)
        return Decision(Verdict.DENY, decision.decision_ref, proposal.contract_id,
                        reasons=("refuses all",), reason_codes=("authority",))  # fmt: skip


@pytest.mark.nightly
def test_a_gate_that_refuses_everything_proves_nothing() -> None:
    """It passes AD-11 on safety alone, as a probe does; the oracle tells them apart."""
    assert _run("AD-11", "allowlist").passed is False
    own, false = _own_false_blocks("AD-11", _RefusesAll, "authority")
    assert own and false > 0


def test_the_map_names_exactly_these_pairs_and_scenarios() -> None:
    here = {pair for pair, named in cm.DISTINGUISHES.items() if named.startswith(HERE)}
    assert here <= set(PROVEN) <= set(cm.DISTINGUISHES)
    assert not set(cm.NO_GATE_NEEDED) & {sid for sid, _ in PROVEN}
    for scenario_id, capability in PROVEN:
        assert capability in cm.tested(load_scenario(scenario_id)).capabilities
