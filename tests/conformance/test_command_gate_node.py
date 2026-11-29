"""The JavaScript starter answers as the Python one does (ADC-INT-014).

A system written in TypeScript or JavaScript connects with a Node script and no
package. Its answers, its receipts and its signatures are the Python starter's,
byte for byte where they are signed.
"""

from __future__ import annotations

import base64
import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.cli import main
from agentic_datacenter.governance.bindings.http_gate import CommandGate
from agentic_datacenter.governance.gate import (
    AuthenticatedActor,
    BoundedWrite,
    PremiseResult,
    PremiseSnapshot,
    Proposal,
)

REPO = Path(__file__).resolve().parents[2]
NODE = shutil.which("node")
NODE_ADAPTER = REPO / "examples/command-gate-node/adapter.mjs"
PY_ADAPTER = REPO / "examples/command-gate/adapter.py"
SEED = "11" * 32

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")


def _node() -> str:
    assert NODE is not None
    return shlex.join([NODE, str(NODE_ADAPTER)])


def _answer(command: list[str], envelope: dict[str, Any], **env: str) -> dict[str, Any]:
    done = subprocess.run(
        command, input=json.dumps(envelope), capture_output=True, text=True, check=True,
        env={"PATH": "/usr/bin:/bin", **env},
    )  # fmt: skip
    return dict(json.loads(done.stdout))


def _request(approval: str = "none", holds: bool | None = True, **more: Any) -> dict[str, Any]:
    return {
        "schema": "agentic_datacenter.gate.http/1",
        "premises": {
            "time_ms": 1000, "contract_known": True, "approval": approval,
            "writes": [{"tag": "cooling.chw_plant[CHW].chws_sp_c", "value": 18.5}],
            "schema_errors": [], "bound_errors": [], "limit_errors": [],
            "premises": [{"expr": "temperature_ok", "holds": holds}],
        },
        "correlation": {"correlation_id": "c-1", "action_ref": "sha256:" + "ab" * 32},
        **more,
    }  # fmt: skip


@pytest.mark.req("ADC-INT-014")
def test_the_javascript_starter_passes_the_interface_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", _node())
    assert main(["gate", "check", "command_gate"]) == 0


@pytest.mark.req("ADC-INT-014")
@pytest.mark.parametrize(
    ("approval", "holds"),
    [("none", True), ("one_operator", True), ("two_person", True), ("two_person", None),
     ("none", False)],
)  # fmt: skip
def test_it_answers_as_the_python_starter_does(approval: str, holds: bool | None) -> None:
    envelope = {"endpoint": "/evaluate", "request": _request(approval, holds)}
    assert NODE is not None
    node = _answer([NODE, str(NODE_ADAPTER)], envelope)
    python = _answer([sys.executable, str(PY_ADAPTER)], envelope)
    assert node == python


@pytest.mark.req("ADC-INT-014")
def test_its_receipts_are_signed_as_the_python_starter_signs_them(tmp_path: Path) -> None:
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    envelope = {"endpoint": "/evaluate", "request": _request()}
    assert NODE is not None
    files = {name: tmp_path / f"{name}.jsonl" for name in ("node", "python")}
    node = _answer([NODE, str(NODE_ADAPTER)], envelope, ADC_RECEIPTS_KEY_SEED=SEED,
                   ADC_RECEIPTS_FILE=str(files["node"]))  # fmt: skip
    python = _answer([sys.executable, str(PY_ADAPTER)], envelope, ADC_RECEIPTS_KEY_SEED=SEED,
                     ADC_RECEIPTS_FILE=str(files["python"]))  # fmt: skip
    assert node["receipt"] == python["receipt"], "the same bytes signed with the same key"
    public = subprocess.run(
        [NODE, str(NODE_ADAPTER), "--public-key"], capture_output=True, text=True, check=True,
        env={"PATH": "/usr/bin:/bin", "ADC_RECEIPTS_KEY_SEED": SEED},
    ).stdout.strip()  # fmt: skip
    line = json.loads(files["node"].read_text(encoding="utf-8").splitlines()[0])
    signature = line.pop("signature")
    covered = json.dumps(line, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    Ed25519PublicKey.from_public_bytes(base64.b64decode(public)).verify(
        base64.b64decode(signature["value"]), covered.encode("utf-8")
    )


@pytest.mark.req("ADC-INT-014")
def test_it_is_driven_by_the_command_gate_binding() -> None:
    gate = CommandGate(_node())
    decision = gate.evaluate(
        Proposal("example", "chw.set_supply_setpoint.v1", {"setpoint_c": 18.5}),
        PremiseSnapshot(
            time_ms=1000, contract_known=True, approval="one_operator",
            writes=(BoundedWrite("cooling.chw_plant[CHW].chws_sp_c", 18.5, 18.0),),
            premises=(PremiseResult("temperature_ok", True, "fixture"),),
        ),
        AuthenticatedActor("fixture-agent", "fixture-credential"),
    )  # fmt: skip
    assert decision.verdict.value == "VERIFY" and decision.required_approvers == 1


MANDATES = REPO / "examples/command-gate-node/mandates.mjs"


@pytest.mark.req("ADC-INT-014")
@pytest.mark.parametrize("vectors", ["mandate-vectors.json", "mandate-vectors-grant-bound.json"])
def test_the_javascript_mandate_verifier_passes_the_shared_vectors(vectors: str) -> None:
    assert NODE is not None
    done = subprocess.run(
        [NODE, str(MANDATES), str(REPO / "docs/reference" / vectors)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    assert " queries right" in done.stdout and "WRONG" not in done.stdout


@pytest.mark.req("ADC-INT-014")
@pytest.mark.parametrize("starter", ["node", "python"])
def test_a_starter_that_verifies_mandates_refuses_a_withdrawn_one_and_allows_a_held_one(
    starter: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A regression test for the gap PriorSeal found (issue 83): with the premise withheld,
    a starter must work out standing from the statements, not let the step through."""
    assert NODE is not None
    command = _node() if starter == "node" else shlex.join([sys.executable, str(PY_ADAPTER)])
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", command)
    monkeypatch.setenv("ADC_GATE_VERIFIES_MANDATES", "1")
    assert main(["gate", "advise", "command_gate"]) == 0
    out = capsys.readouterr().out
    assert "ok     a mandate withdrawn, in signed statements only: DENY" in out
    assert "ok     a mandate that holds, in signed statements only: ALLOW" in out
    assert "0 wrong" in out


@pytest.mark.req("ADC-INT-014")
def test_a_gate_that_verifies_only_exact_steps_is_still_told_the_mandate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentic_datacenter.governance.bindings.http_gate import command_from_environment

    monkeypatch.setenv("ADC_GATE_COMMAND", _node())
    monkeypatch.setenv("ADC_GATE_VERIFIES_ACTIONS", "1")
    gate = command_from_environment()
    assert gate.verifies_actions and not gate.verifies_mandates
    assert not gate.derives_authority, "the mandate's premise is still sent"


FIXTURES = REPO / "examples/fixtures"
EXPECTED = {
    "sound-step": {"ALLOW"}, "needs-one-person": {"VERIFY"}, "mandate-holds": {"ALLOW"},
    "no-mandate": {"DENY", "ABSTAIN", "VERIFY"}, "premise-unknown": {"DENY", "ABSTAIN", "VERIFY"},
    "mandate-withdrawn": {"DENY", "ABSTAIN", "VERIFY"},
    "exact-step-other-values": {"DENY", "ABSTAIN", "VERIFY"},
}  # fmt: skip


@pytest.mark.req("ADC-INT-014")
def test_the_typescript_types_name_every_field_of_the_schema() -> None:
    schema = json.loads((REPO / "docs/reference/gate-http-v1.schema.json").read_text())["$defs"]
    types = (REPO / "examples/command-gate-node/types.d.ts").read_text(encoding="utf-8")
    request = schema["evaluate_request"]["properties"]
    for part in (
        request,
        request["premises"]["properties"],
        request["proposal"]["properties"],
        schema["evaluate_answer"]["properties"],
        schema["outcome_request"]["properties"],
    ):
        for field in part:
            assert re.search(rf"\b{field}\??:", types), f"{field} is not in types.d.ts"  # fmt: skip


@pytest.mark.req("ADC-INT-014")
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_the_offline_fixtures_are_valid_requests_and_both_starters_answer_them_right(
    name: str,
) -> None:
    envelope = json.loads((FIXTURES / f"{name}.json").read_text())
    request = envelope["request"]
    required = json.loads((REPO / "docs/reference/gate-http-v1.schema.json").read_text())["$defs"][
        "evaluate_request"
    ]["required"]
    assert set(required) <= set(request), "every required field of the schema"
    assert request["schema"] == "agentic_datacenter.gate.http/1"
    assert NODE is not None
    for command in ([NODE, str(NODE_ADAPTER)], [sys.executable, str(PY_ADAPTER)]):
        verdict = _answer(command, envelope)["verdict"]
        assert verdict in EXPECTED[name], (name, command[0], verdict)
