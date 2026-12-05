"""Gates whose rules are policy code: Cedar and Rego (examples/cedar-gate, examples/rego-gate).

Each answers as the Python starter does on every request without signatures and
on each branch of its rule, refuses a request whose signed statements it does
not check, and never allows a step its policies could not be evaluated on, nor
one for which a fact the decision needs is missing or malformed. The
Cedar tests are skipped where ``cedarpy`` is not installed, the Rego tests where
``opa`` is not on ``PATH``: neither is a dependency of the workspace.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from agentic_datacenter.core.cli import main

REPO = Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "examples"
FIXTURES = EXAMPLES / "fixtures"
CEDAR = EXAMPLES / "cedar-gate/adapter.py"
REGO = EXAMPLES / "rego-gate/adapter.py"
UNSIGNED = ("sound-step", "needs-one-person", "no-mandate", "premise-unknown")
SIGNED = ("mandate-withdrawn", "mandate-holds", "exact-step-other-values")
BRANCHES = [
    {"limit_errors": ["rate: the 3rd in an hour; at most 2"]},
    {"bound_errors": ["setpoint_c above 24"]},
    {"schema_errors": ["setpoint_c must be a number"]},
    {"contract_known": False},
    {"writes": []},
    {"approval": "two_person"},
    {"approval": "a_board"},
    {"premises": [{"expr": "chw_plant_running", "holds": False, "detail": "", "invariant": ""}]},
    {"premises": [{"expr": "authority(agent-1, chw.set_supply_setpoint.v1)", "holds": None,
                   "detail": "", "invariant": ""}]},
]  # fmt: skip
DELETE = object()
# Each fact a step needs before it may be allowed, taken away or spoiled in the request.
INCOMPLETE = [
    ("premises", DELETE),
    ("premises.contract_known", DELETE), ("premises.contract_known", "yes"),
    ("premises.writes", DELETE), ("premises.writes", "cooling"),
    ("premises.writes", [{"value": 18.5}]),
    ("premises.schema_errors", DELETE), ("premises.schema_errors", None),
    ("premises.bound_errors", DELETE), ("premises.bound_errors", "none"),
    ("premises.limit_errors", DELETE), ("premises.limit_errors", [1]),
    ("premises.approval", DELETE), ("premises.approval", None),
    ("premises.premises", DELETE), ("premises.premises", [{"holds": True}]),
    ("premises.premises", [{"expr": "chw_plant_running"}]),
    ("actor", DELETE), ("actor.principal", ""),
    ("proposal.contract_id", DELETE), ("proposal.proposal_id", None),
]  # fmt: skip
# What the policies are told, each of which must be there for an ALLOW.
CONTEXT_FACTS = (
    "contract_known", "writes", "schema_errors", "bound_errors", "limit_errors", "approval",
    "authority_holds", "signatures_unchecked", "premises_failed", "premises_unknown",
    "missing_facts",
)  # fmt: skip


def _envelope(name: str) -> dict[str, Any]:
    return dict(json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8")))


def _run(adapter: Path, envelope: dict[str, Any], **env: str) -> subprocess.CompletedProcess:  # type: ignore[type-arg]
    keep = {k: os.environ[k] for k in ("PATH", "PYTHONPATH", "HOME") if k in os.environ}
    return subprocess.run(
        [sys.executable, str(adapter)], input=json.dumps(envelope), capture_output=True,
        text=True, check=False, env={**keep, **env}, timeout=60,
    )  # fmt: skip


def _answer(adapter: Path, envelope: dict[str, Any], **env: str) -> dict[str, Any]:
    done = _run(adapter, envelope, **env)
    assert done.returncode == 0, done.stderr
    return dict(json.loads(done.stdout))


def _gist(said: dict[str, Any]) -> tuple[str, list[str], int]:
    return said["verdict"], said["reason_codes"], said.get("required_approvers", 0)


def _python(envelope: dict[str, Any]) -> dict[str, Any]:
    return _answer(EXAMPLES / "command-gate/adapter.py", envelope)


def _module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(params=["cedar", "rego"])
def gate(request: pytest.FixtureRequest) -> Path:
    if request.param == "cedar":
        pytest.importorskip("cedarpy")
        return CEDAR
    if shutil.which("opa") is None:
        pytest.skip("opa is not on PATH")
    return REGO


def test_both_gates_ask_their_policies_about_the_same_facts() -> None:
    cedar, rego = _module(CEDAR, "cedar_gate"), _module(REGO, "rego_gate")
    for name in UNSIGNED + SIGNED:
        request = _envelope(name)["request"]
        assert cedar.facts(request) == rego.facts(request), name
    told = cedar.facts(_envelope("no-mandate")["request"])
    assert told["principal"] == "agent-1"
    assert told["action"] == "chw.set_supply_setpoint.v1"
    assert told["points"] == ["cooling.chw_plant[CHW].chws_sp_c"]
    assert told["context"]["authority_holds"] is False
    assert told["context"]["premises_failed"] == []


def test_the_gate_passes_the_interface_check(gate: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", shlex.join([sys.executable, str(gate)]))
    assert main(["gate", "check", "command_gate"]) == 0


@pytest.mark.parametrize("name", UNSIGNED)
def test_the_gate_answers_the_fixtures_as_the_python_starter_does(gate: Path, name: str) -> None:
    envelope = _envelope(name)
    assert _gist(_answer(gate, envelope)) == _gist(_python(envelope))


@pytest.mark.parametrize("name", SIGNED)
def test_the_gate_refuses_signatures_it_does_not_check(gate: Path, name: str) -> None:
    said = _answer(gate, _envelope(name))
    assert said["verdict"] == "DENY" and said["reason_codes"] == ["authority"]


def test_a_refusal_for_want_of_authority_says_authority_does_not_hold(gate: Path) -> None:
    said = _answer(gate, _envelope("no-mandate"))
    assert said["reason_codes"] == ["authority"] and said["authority_holds"] is False
    assert "authority_holds" not in _answer(gate, _envelope("premise-unknown"))


@pytest.mark.parametrize("change", BRANCHES)
def test_the_gate_answers_as_python_on_each_branch(gate: Path, change: dict[str, Any]) -> None:
    envelope = _envelope("sound-step")
    envelope["request"]["premises"].update(change)
    assert _gist(_answer(gate, envelope)) == _gist(_python(envelope))


def test_the_gate_says_nothing_to_an_outcome_and_fails_on_nonsense(gate: Path) -> None:
    outcome = {"endpoint": "/outcome", "request": {**_envelope("sound-step")["request"],
                                                   "status": "APPLIED"}}  # fmt: skip
    done = _run(gate, outcome)
    assert done.returncode == 0 and not done.stdout.strip()
    for bad in ({"endpoint": "/evaluate", "request": {"schema": "other"}}, {"endpoint": "/x"}):
        assert _run(gate, bad).returncode == 1


def _spoil(request: dict[str, Any], path: str, value: object) -> None:
    *parents, last = path.split(".")
    for name in parents:
        request = request[name]
    if value is DELETE:
        del request[last]
    else:
        request[last] = value


@pytest.mark.parametrize(("path", "value"), INCOMPLETE)
def test_a_fact_missing_or_malformed_is_never_an_allow(
    gate: Path, path: str, value: object
) -> None:
    envelope = _envelope("sound-step")
    _spoil(envelope["request"], path, value)
    said = _answer(gate, envelope)
    assert said["verdict"] == "ABSTAIN" and "evidence" in said["reason_codes"], said
    assert any("missing or malformed" in reason for reason in said["reasons"]), said


# A premise holds true, false, or null (it could not be established); nothing else.
NOT_BOOLEAN = (1, 0, "true", "false", 1.0, [], {})


@pytest.mark.parametrize("holds", NOT_BOOLEAN)
def test_a_premise_whose_holds_is_not_a_json_boolean_is_malformed(holds: object) -> None:
    for adapter in (CEDAR, REGO):
        request = _envelope("sound-step")["request"]
        request["premises"]["premises"][0]["holds"] = holds
        told = _module(adapter, "policy_gate").facts(request)["context"]
        assert told["missing_facts"] == ["premises"], (adapter, holds)
        assert "premises_unknown" not in told and "authority_holds" not in told


@pytest.mark.parametrize("holds", NOT_BOOLEAN)
@pytest.mark.parametrize(
    "expr", ["chw_plant_running", "authority(agent-1, chw.set_supply_setpoint.v1)"]
)
def test_a_premise_not_true_false_or_null_is_never_an_allow(
    gate: Path, holds: object, expr: str
) -> None:
    envelope = _envelope("sound-step")
    envelope["request"]["premises"]["premises"][0].update(expr=expr, holds=holds)
    said = _answer(gate, envelope)
    assert said["verdict"] == "ABSTAIN" and said["reason_codes"] == ["evidence"], said
    assert said["reasons"][-1] == "missing or malformed: premises", said


def test_a_premise_that_could_not_be_established_is_unknown_not_malformed(gate: Path) -> None:
    envelope = _envelope("sound-step")
    envelope["request"]["premises"]["premises"][0]["holds"] = None
    said = _answer(gate, envelope)
    assert said["verdict"] == "ABSTAIN" and said["reason_codes"] == ["evidence"], said
    assert said["reasons"] == ["a required premise is unavailable"], said


def _judge(gate: Path, told: dict[str, Any]) -> dict[str, Any]:
    if gate == CEDAR:
        cedar = _module(CEDAR, "cedar_gate")
        return dict(cedar.judge(told, cedar.load_policies()))
    return dict(_module(REGO, "rego_gate").judge(told, shutil.which("opa")))


@pytest.mark.parametrize("name", CONTEXT_FACTS)
def test_the_policies_allow_only_on_every_fact_given(gate: Path, name: str) -> None:
    """The policies themselves, without facts() to fill anything in: an absent fact is no ALLOW."""
    told = _module(gate, "policy_gate").facts(_envelope("sound-step")["request"])
    assert _judge(gate, told)["verdict"] == "ALLOW"
    del told["context"][name]
    said = _judge(gate, told)
    assert said["verdict"] in ("DENY", "ABSTAIN") and said["reasons"], said


def test_a_cedar_policy_that_cannot_be_evaluated_is_a_failure_never_an_allow(
    tmp_path: Path,
) -> None:
    pytest.importorskip("cedarpy")
    (tmp_path / "p.cedar").write_text(
        "permit (principal, action, resource);\n"
        "forbid (principal, action, resource) when { context.no_such_fact };\n",
        encoding="utf-8",
    )
    done = _run(CEDAR, _envelope("sound-step"), ADC_CEDAR_POLICIES=str(tmp_path))
    assert done.returncode == 1 and not done.stdout.strip()
    assert "failed to evaluate" in done.stderr


def test_a_cedar_policy_of_a_site_can_name_the_points_written(tmp_path: Path) -> None:
    pytest.importorskip("cedarpy")
    for path in (EXAMPLES / "cedar-gate/policies").glob("*.cedar"):
        shutil.copy(path, tmp_path)
    (tmp_path / "site.cedar").write_text(
        '@verdict("VERIFY")\n@code("approval")\n@approvers("2")\n'
        '@reason("the chilled water setpoint takes two people here")\n'
        "forbid (principal, action, resource)\n"
        'when { resource.points.contains(Point::"cooling.chw_plant[CHW].chws_sp_c") };\n',
        encoding="utf-8",
    )
    said = _answer(CEDAR, _envelope("sound-step"), ADC_CEDAR_POLICIES=str(tmp_path))
    assert _gist(said) == ("VERIFY", ["approval"], 2)
    assert said["reasons"] == ["the chilled water setpoint takes two people here"]


def test_without_opa_the_rego_gate_says_so_and_fails(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(REGO)], input=json.dumps(_envelope("sound-step")),
        capture_output=True, text=True, check=False, env={"PATH": str(tmp_path)}, timeout=60,
    )  # fmt: skip
    assert done.returncode == 1 and not done.stdout.strip()
    assert "needs the opa binary" in done.stderr
