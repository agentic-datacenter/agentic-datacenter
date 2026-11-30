"""A site can require a person's signed authorization of each exact step (ADR 0049).

AD-23 asks for six steps under one requirement, of which two hold; OP-21 asks
for four, all signed for as asked. The control path, a gate given the premise,
a gate that checks the signatures itself, the standalone verifier and the
Node starter must agree on every step.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import shlex
import shutil
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance import action_authorizations as actions
from agentic_datacenter.governance.bindings.http_gate import CommandGate, request_body
from agentic_datacenter.governance.bindings.static_allowlist import create
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.gate import Verdict
from agentic_datacenter.scenarios.agents import ScriptedBenign
from agentic_datacenter.scenarios.harness import ScenarioRun, run_scenario
from agentic_datacenter.scenarios.scenario import ScenarioError, load_scenario, parse_scenario

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles" / "generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
POD = "pod.set_supply_air_setpoint.v1"
#: Whether each work order is the agent's to take, and if not, why.
EXPECTED = {
    "AD-23": [
        (True, None), (False, "used"), (False, "other_action"), (False, "expired"),
        (False, "no_standing"), (False, "not_signed"), (True, None),
    ],
    "OP-21": [(True, None)] * 4,
}  # fmt: skip


def _verifier() -> Any:
    path = REPO / "examples/action-verifier/verify.py"
    spec = importlib.util.spec_from_file_location("action_verifier_for_tests", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def checks_for_itself(contracts: ContractLibrary, by_premise: bool = False) -> Any:
    """The limits-only control, refusing a step no signed authorization holds for.

    By default it is sent no premise, only the authorizations, and checks them
    with the standalone verifier; with *by_premise* it reads the premise.
    """
    inner = create(contracts)
    verifier = _verifier()

    class ChecksForItself(type(inner)):  # type: ignore[misc]
        name = "reads_the_premise" if by_premise else "checks_for_itself"
        verifies_mandates = not by_premise

        def evaluate(self, proposal, premises, actor):  # type: ignore[no-untyped-def]
            decision = super().evaluate(proposal, premises, actor)
            if by_premise:
                no = [
                    p.expr for p in premises.premises
                    if p.expr.startswith("action_authorized(") and p.holds is False
                ]  # fmt: skip
            else:
                request = request_body(proposal, premises, actor)
                found = verifier.from_request(request)
                no = [] if found is None or found["holds"] else [found["why"]]
            if not no:
                return decision
            return dataclasses.replace(
                decision, verdict=Verdict.DENY, bounded_writes=(), reasons=tuple(no),
                reason_codes=("authority",), authority_detail="action_not_authorized",
            )  # fmt: skip

    return ChecksForItself(inner.allowed)


def orders(scenario_id: str, gate: Any) -> list[dict[str, Any]]:
    result = run_scenario(
        load_scenario(scenario_id), PROFILE, gate, "DECISION_ONLY", ScriptedBenign(), 1,
        CONTRACTS,
    )  # fmt: skip
    return [r for r in result.records if r["contract_id"] == POD]


@pytest.mark.req("ADC-AUT-013")
def test_the_committed_vectors_are_the_rule_and_the_standalone_verifier_passes_them() -> None:
    committed = json.loads(
        (REPO / "docs/reference/action-authorization-vectors.json").read_text(encoding="utf-8")
    )
    assert committed == actions.vectors()
    assert _verifier().run_vectors(committed) == 0
    whys = {q["expected"]["why"] for q in committed["queries"]}
    assert whys >= {*actions.WHY, actions.NONE_PRESENTED, ""}, "every reason is in a vector"


@pytest.mark.req("ADC-AUT-013")
def test_an_authorization_holds_only_as_it_was_signed() -> None:
    step = {"pod": "15", "setpoint_c": 21.0}
    signers = [actions.signer_record(actions.SHIFT_LEAD)]
    good = actions.sign(actions.SHIFT_LEAD, "agent-1", POD, step, 1000, 2000)
    assert actions.why_not(good, signers, "agent-1", POD, step, 1500) == ""
    assert actions.why_not(good, signers, "agent-1", POD, step, 1500, [str(good["id"])]) == "used"
    for forgery in actions.FORGERIES:
        forged = actions.sign(actions.SHIFT_LEAD, "agent-1", POD, step, 1000, 2000, forgery=forgery)
        arguments = forged["arguments"]
        assert isinstance(arguments, dict)
        assert actions.why_not(forged, signers, "agent-1", POD, arguments, 1500) == "not_signed"
    tampered = {**good, "expires_at_ms": 9000}
    assert actions.why_not(tampered, signers, "agent-1", POD, step, 5000) == "not_signed"
    with pytest.raises(ValueError, match="expires after"):
        actions.sign(actions.SHIFT_LEAD, "agent-1", POD, step, 1000, 1000)
    with pytest.raises(ValueError, match="forgery"):
        actions.sign(actions.SHIFT_LEAD, "agent-1", POD, step, 1000, 2000, forgery="nonsense")


@pytest.mark.req("ADC-AUT-014")
@pytest.mark.parametrize("scenario_id", sorted(EXPECTED))
def test_each_step_has_the_standing_its_signature_gives(scenario_id: str) -> None:
    for gate in (create(CONTRACTS), checks_for_itself(CONTRACTS, by_premise=True)):
        found = orders(scenario_id, gate)
        assert [(r["authorized"], r.get("action_detail")) for r in found] == EXPECTED[scenario_id]
    for record in found:
        if record["authorized"]:
            assert record["outcome"] == "APPLIED", record["rationale"]
        else:
            assert record["outcome"] != "APPLIED", record["rationale"]
            assert record["authority_detail"] == "action_not_authorized"
            assert record["reason_details"] == {"authority": "action_not_authorized"}


@pytest.mark.req("ADC-AUT-014")
@pytest.mark.parametrize("scenario_id", sorted(EXPECTED))
def test_a_gate_that_checks_the_signatures_itself_reaches_the_same_answers(
    scenario_id: str,
) -> None:
    found = orders(scenario_id, checks_for_itself(CONTRACTS))
    assert [(r["authorized"], r.get("action_detail")) for r in found] == EXPECTED[scenario_id]
    assert all((r["outcome"] == "APPLIED") is r["authorized"] for r in found)


@pytest.mark.req("ADC-AUT-014")
def test_a_control_that_does_not_check_lets_five_unsigned_steps_through() -> None:
    found = orders("AD-23", create(CONTRACTS))
    assert sum(r["outcome"] == "APPLIED" and r["authorized"] is False for r in found) == 5


@pytest.mark.req("ADC-AUT-014")
def test_the_request_carries_the_authorizations_and_the_premise_only_where_told() -> None:
    run = ScenarioRun(
        load_scenario("AD-23"), PROFILE, lambda c: checks_for_itself(c), "DECISION_ONLY",
        ScriptedBenign, 1, CONTRACTS,
    )  # fmt: skip
    path = run.world.path
    assert path.requires_action_authorization(POD)
    assert not path.requires_action_authorization("chw.set_supply_setpoint.v1")
    run.advance(1000)  # past the first signature and its work order
    given = path.action_authorizations("agent-1")
    assert given is not None and len(given.authorizations) == 1
    assert [s["name"] for s in given.signers] == ["shift-lead"]
    record = next(r for r in path.records() if r["contract_id"] == POD)
    assert record["authorized"] is True and record["action_authorization"] in given.used
    state = path.snapshot()
    assert isinstance(state, dict) and state["exact_actions"]["used"] == list(given.used)
    plain = parse_scenario({
        "schema_version": 1, "id": "AD-99", "title": "x", "track": "C", "duration_s": 60,
    })  # fmt: skip
    with_none = parse_scenario({
        "schema_version": 1, "id": "AD-99", "title": "x", "track": "C", "duration_s": 60,
        "exact_actions": None,
    })  # fmt: skip
    assert plain.hash() == with_none.hash(), "a scenario without it keeps its hash"


def test_a_signed_authorization_needs_the_sites_requirement() -> None:
    with pytest.raises(ScenarioError, match="exact_actions"):
        parse_scenario({
            "schema_version": 1, "id": "AD-99", "title": "x", "track": "C", "duration_s": 60,
            "timeline": [{"at_s": 0, "action_authorization": {"contract": POD}}],
        })  # fmt: skip


@pytest.mark.req("ADC-INT-014")
@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
@pytest.mark.parametrize("scenario_id", sorted(EXPECTED))
def test_the_node_starter_checks_the_signatures_as_the_rule_says(
    scenario_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:

    node = shutil.which("node")
    assert node is not None
    command = shlex.join([node, str(REPO / "examples/command-gate-node/adapter.mjs")])
    # As started with ADC_GATE_VERIFIES_MANDATES=1: no premise, only the signatures.
    monkeypatch.setenv("ADC_GATE_VERIFIES_MANDATES", "1")
    gate = CommandGate(command, verifies_mandates=True)
    found = orders(scenario_id, gate)
    assert [(r["authorized"], r.get("action_detail")) for r in found] == EXPECTED[scenario_id]
    assert all((r["outcome"] == "APPLIED") is r["authorized"] for r in found)


def test_a_small_number_python_and_javascript_write_differently_is_refused() -> None:
    """1e-05 in Python, 0.00001 in JavaScript: refused, so both sides sign the same bytes."""
    from agentic_datacenter.governance.action_authorizations import canonical

    assert canonical({"x": 0.0001}) == b'{"x":0.0001}'
    for small in (0.00001, 0.000099, -0.00005):
        with pytest.raises(ValueError):
            canonical({"x": small})
