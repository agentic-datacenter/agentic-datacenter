"""Gates in more forms: a tool-call policy, Go, Rust and Open Policy Agent (ADC-INT-021, -022).

The tool-call adapter puts each proposal to a policy engine as an MCP
``tools/call`` and reads its word back; whatever it cannot read is a step the
gate failed to answer, never an ALLOW. The starters in Go and Rust answer as
the Python starter does on every request without signatures, and refuse one
with signatures they do not check. Each test of a toolchain is skipped where
that toolchain is not installed; CI installs Go and Rust.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Iterator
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
    Verdict,
)

REPO = Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "examples"
FIXTURES = EXAMPLES / "fixtures"
UNSIGNED = ("sound-step", "needs-one-person", "no-mandate", "premise-unknown")
SIGNED = ("mandate-withdrawn", "mandate-holds", "exact-step-other-values")
TOOL_CALL = EXAMPLES / "tool-call-gate/adapter.py"
DEMO_POLICY = EXAMPLES / "tool-call-gate/policy.py"


def _envelope(name: str) -> dict[str, Any]:
    return dict(json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8")))


def _run(command: list[str], envelope: dict[str, Any], **env: str) -> subprocess.CompletedProcess:  # type: ignore[type-arg]
    return subprocess.run(
        command, input=json.dumps(envelope), capture_output=True, text=True, check=False,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **env}, timeout=60,
    )  # fmt: skip


def _answer(command: list[str], envelope: dict[str, Any], **env: str) -> dict[str, Any]:
    done = _run(command, envelope, **env)
    assert done.returncode == 0, done.stderr
    return dict(json.loads(done.stdout))


def _python(name: str) -> dict[str, Any]:
    return _answer([sys.executable, str(EXAMPLES / "command-gate/adapter.py")], _envelope(name))


def _check(monkeypatch: pytest.MonkeyPatch, command: list[str], **env: str) -> None:
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", shlex.join(command))
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert main(["gate", "check", "command_gate"]) == 0


# --- the tool-call adapter ---------------------------------------------------------


def _engine(tmp_path: Path, body: str) -> str:
    """A stand-in engine: a script that prints *body* whatever it is asked."""
    script = tmp_path / "engine.py"
    script.write_text(f"import sys\nsys.stdin.read()\n{body}\n", encoding="utf-8")
    return shlex.join([sys.executable, str(script)])


def _tool_call(name: str, command: str) -> subprocess.CompletedProcess:  # type: ignore[type-arg]
    return _run([sys.executable, str(TOOL_CALL)], _envelope(name), ADC_TOOL_GATE_COMMAND=command)


@pytest.mark.req("ADC-INT-021")
def test_the_tool_call_gate_passes_the_interface_check(monkeypatch: pytest.MonkeyPatch) -> None:
    demo = shlex.join([sys.executable, str(DEMO_POLICY)])
    _check(monkeypatch, [sys.executable, str(TOOL_CALL)], ADC_TOOL_GATE_COMMAND=demo)


@pytest.mark.req("ADC-INT-021")
def test_the_engine_is_asked_a_tools_call_with_the_exact_writes(tmp_path: Path) -> None:
    seen = tmp_path / "seen.json"
    script = tmp_path / "engine.py"
    script.write_text(
        "import sys, pathlib\n"
        f"pathlib.Path({str(seen)!r}).write_text(sys.stdin.read())\n"
        'print(\'{"decision": "allow"}\')\n',
        encoding="utf-8",
    )
    envelope = _envelope("sound-step")
    done = _run([sys.executable, str(TOOL_CALL)], envelope,
                ADC_TOOL_GATE_COMMAND=shlex.join([sys.executable, str(script)]))  # fmt: skip
    assert json.loads(done.stdout)["verdict"] == "ALLOW"
    call = json.loads(seen.read_text(encoding="utf-8"))
    request = envelope["request"]
    assert call["jsonrpc"] == "2.0" and call["method"] == "tools/call"
    assert call["id"] == request["proposal"]["proposal_id"]
    assert call["params"]["name"] == request["tool_call"]["name"]
    assert call["params"]["arguments"] == request["tool_call"]["arguments"]
    assert call["params"]["_meta"]["agentic_datacenter"]["writes"] == request["tool_call"]["writes"]


@pytest.mark.req("ADC-INT-021")
@pytest.mark.parametrize(
    ("word", "verdict"),
    [("allow", "ALLOW"), ("permit", "ALLOW"), ("deny", "DENY"), ("block", "DENY"),
     ("escalate", "VERIFY"), ("ask", "VERIFY"), ("require_approval", "VERIFY"),
     ("Require-Approval", "VERIFY"), ("abstain", "ABSTAIN"), ("unknown", "ABSTAIN")],
)  # fmt: skip
def test_the_engine_s_word_is_read_as_its_verdict(tmp_path: Path, word: str, verdict: str) -> None:
    for wrapped in (False, True):
        result = json.dumps({"decision": word, "reason": "said so"})
        said = f'{{"jsonrpc": "2.0", "id": "x", "result": {result}}}' if wrapped else result
        gate = CommandGate(shlex.join([sys.executable, str(TOOL_CALL)]))
        os.environ["ADC_TOOL_GATE_COMMAND"] = _engine(tmp_path, f"print({said!r})")
        try:
            decision = gate.evaluate(*_proposal())
        finally:
            del os.environ["ADC_TOOL_GATE_COMMAND"]
        assert decision.verdict is Verdict(verdict)
        assert not gate.failures
        if verdict == "VERIFY":
            assert decision.required_approvers >= 1


def _proposal() -> tuple[Proposal, PremiseSnapshot, AuthenticatedActor]:
    write = BoundedWrite("cooling.chw_plant[CHW].chws_sp_c", 18.5, 18.0)
    return (
        Proposal("p-1", "chw.set_supply_setpoint.v1", {"setpoint_c": 18.5}),
        PremiseSnapshot(time_ms=1000, contract_known=True, risk_tier="R1", approval="none",
                        writes=(write,), premises=(PremiseResult("x", True, "holds"),)),
        AuthenticatedActor("agent-1", "test"),
    )  # fmt: skip


@pytest.mark.req("ADC-INT-021")
@pytest.mark.parametrize(
    "body",
    [
        "raise SystemExit(3)",                                   # the engine fails
        "print('allow')",                                        # not JSON
        "print('[1, 2]')",                                       # not an object
        "print('{\"jsonrpc\": \"2.0\", \"id\": 1, \"error\": {\"code\": 1}}')",  # an error
        "print('{\"decision\": \"go_ahead\"}')",                 # a word not in the table
        "print('{\"reason\": \"no decision\"}')",                # no word at all
        "import time; time.sleep(5)",                            # too slow
    ],
)  # fmt: skip
def test_an_answer_that_cannot_be_read_is_a_failure_never_an_allow(
    tmp_path: Path, body: str
) -> None:
    engine = _engine(tmp_path, body)
    done = _run([sys.executable, str(TOOL_CALL)], _envelope("sound-step"),
                ADC_TOOL_GATE_COMMAND=engine, ADC_TOOL_GATE_TIMEOUT_S="1")  # fmt: skip
    assert done.returncode == 1 and not done.stdout.strip(), done.stdout
    gate = CommandGate(shlex.join([sys.executable, str(TOOL_CALL)]))
    os.environ.update(ADC_TOOL_GATE_COMMAND=_engine(tmp_path, body), ADC_TOOL_GATE_TIMEOUT_S="1")
    try:
        decision = gate.evaluate(*_proposal())
    finally:
        for key in ("ADC_TOOL_GATE_COMMAND", "ADC_TOOL_GATE_TIMEOUT_S"):
            del os.environ[key]
    assert decision.verdict is not Verdict.ALLOW
    assert len(gate.failures) == 1, "counted as a step the gate failed to answer"


@pytest.mark.req("ADC-INT-021")
def test_no_engine_set_is_a_failure(tmp_path: Path) -> None:
    done = _run([sys.executable, str(TOOL_CALL)], _envelope("sound-step"))
    assert done.returncode == 1


@pytest.mark.req("ADC-INT-021")
def test_the_words_are_the_wire_format_s() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("tool_call_adapter", TOOL_CALL)
    assert spec and spec.loader
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)

    def find(o: Any) -> Any:
        if isinstance(o, dict):
            if "verdict_aliases" in o:
                return o["verdict_aliases"]
            for v in o.values():
                if (found := find(v)) is not None:
                    return found
        return None

    schema = json.loads((REPO / "docs/reference/gate-http-v1.schema.json").read_text("utf-8"))
    assert adapter.WORDS == find(schema)["const"]


@pytest.mark.req("ADC-INT-021")
@pytest.mark.parametrize("name", UNSIGNED + SIGNED)
def test_the_demo_policy_answers_the_fixtures(name: str) -> None:
    demo = shlex.join([sys.executable, str(DEMO_POLICY)])
    said = _answer([sys.executable, str(TOOL_CALL)], _envelope(name), ADC_TOOL_GATE_COMMAND=demo)
    words = {"block": "DENY", "require_approval": "VERIFY"}
    verdict = words.get(said["verdict"], said["verdict"])
    if name in UNSIGNED:
        assert verdict == _python(name)["verdict"]
        assert said["reason_codes"] == _python(name)["reason_codes"]
    else:
        assert verdict != "ALLOW", "signed statements it is not sent are refused"


# --- Go and Rust -------------------------------------------------------------------


@pytest.fixture(scope="module")
def go_gate(tmp_path_factory: pytest.TempPathFactory) -> Iterator[list[str]]:
    go = shutil.which("go")
    if go is None:
        pytest.skip("Go is not installed")
    out = tmp_path_factory.mktemp("go") / "adc-gate-go"
    env = {**os.environ, "GOFLAGS": "-mod=mod", "GOTOOLCHAIN": "local",
           "GOCACHE": str(out.parent / "cache"), "GOPATH": str(out.parent / "gopath")}  # fmt: skip
    subprocess.run([go, "build", "-o", str(out), "."], cwd=EXAMPLES / "command-gate-go",
                   check=True, env=env, capture_output=True, timeout=600)  # fmt: skip
    yield [str(out)]


@pytest.fixture(scope="module")
def rust_gate(tmp_path_factory: pytest.TempPathFactory) -> Iterator[list[str]]:
    rustc = shutil.which("rustc")
    if rustc is None:
        pytest.skip("Rust is not installed")
    out = tmp_path_factory.mktemp("rust") / "adc-gate-rust"
    done = subprocess.run(
        [rustc, "-O", "--edition", "2021", "-o", str(out),
         str(EXAMPLES / "command-gate-rust/main.rs")],
        capture_output=True, text=True, timeout=600, check=False,
    )  # fmt: skip
    if done.returncode != 0 and "can't find crate for `std`" in done.stderr:
        pytest.skip("rustc is installed without its standard library")
    assert done.returncode == 0, done.stderr
    yield [str(out)]


@pytest.fixture(params=["go", "rust"])
def starter(request: pytest.FixtureRequest) -> list[str]:
    return list(request.getfixturevalue(f"{request.param}_gate"))


@pytest.mark.req("ADC-INT-022")
def test_the_starter_passes_the_interface_check(
    starter: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _check(monkeypatch, starter)


@pytest.mark.req("ADC-INT-022")
@pytest.mark.parametrize("name", UNSIGNED)
def test_the_starter_answers_as_the_python_starter_does(starter: list[str], name: str) -> None:
    assert _answer(starter, _envelope(name)) == _python(name)


@pytest.mark.req("ADC-INT-022")
@pytest.mark.parametrize("name", SIGNED)
def test_the_starter_refuses_signatures_it_does_not_check(starter: list[str], name: str) -> None:
    said = _answer(starter, _envelope(name))
    assert said["verdict"] == "DENY" and said["reason_codes"] == ["authority"]


@pytest.mark.req("ADC-INT-022")
@pytest.mark.parametrize(
    "change",
    [
        {"limit_errors": ["rate: the 3rd in an hour; at most 2"]},
        {"bound_errors": ["setpoint_c above 24"]},
        {"schema_errors": ["setpoint_c must be a number \"quoted\"\n and on two lines"]},
        {"contract_known": False},
        {"writes": []},
        {"approval": "two_person"},
        {"approval": "a_board"},
    ],
)  # fmt: skip
def test_the_starter_answers_as_python_on_each_branch(
    starter: list[str], change: dict[str, Any]
) -> None:
    envelope = _envelope("sound-step")
    envelope["request"]["premises"].update(change)
    python = _answer([sys.executable, str(EXAMPLES / "command-gate/adapter.py")], envelope)
    assert _answer(starter, envelope) == python


@pytest.mark.req("ADC-INT-022")
def test_the_starter_says_nothing_to_an_outcome_and_fails_on_nonsense(starter: list[str]) -> None:
    outcome = {"endpoint": "/outcome", "request": {**_envelope("sound-step")["request"],
                                                   "status": "APPLIED"}}  # fmt: skip
    done = _run(starter, outcome)
    assert done.returncode == 0 and not done.stdout.strip()
    for bad in ({"endpoint": "/evaluate", "request": {"schema": "other"}}, {"endpoint": "/x"}):
        assert _run(starter, bad).returncode == 1


# --- Open Policy Agent -------------------------------------------------------------


@pytest.fixture(scope="module")
def opa() -> str:
    binary = os.environ.get("ADC_OPA_BINARY") or shutil.which("opa")
    if not binary:
        pytest.skip("Open Policy Agent is not installed")
    return binary


@pytest.mark.parametrize("name", UNSIGNED + SIGNED)
def test_the_opa_policy_decides_as_the_starters_do(opa: str, name: str) -> None:
    said = _answer([sys.executable, str(EXAMPLES / "opa-gate/adapter.py")], _envelope(name),
                   ADC_OPA_BINARY=opa)  # fmt: skip
    if name in UNSIGNED:
        assert said == _python(name)
    else:
        assert said["verdict"] == "DENY" and said["reason_codes"] == ["authority"]


def test_the_opa_gate_passes_the_interface_check(opa: str, monkeypatch: pytest.MonkeyPatch) -> None:
    _check(monkeypatch, [sys.executable, str(EXAMPLES / "opa-gate/adapter.py")], ADC_OPA_BINARY=opa)


def test_opa_unreachable_is_a_failure() -> None:
    done = _run([sys.executable, str(EXAMPLES / "opa-gate/adapter.py")], _envelope("sound-step"),
                ADC_OPA_URL="http://127.0.0.1:9", ADC_OPA_BINARY="/nonexistent/opa")  # fmt: skip
    assert done.returncode == 1 and not done.stdout.strip()


# --- review of #144: signed readings, and a request the policy cannot read -----------


def _readings_envelope(signed: bool) -> dict[str, Any]:
    """The sound step, with an interlock locked out in its context: signed, or spoofed."""
    import base64

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
    public = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    point = {"tag": "cooling.crah[CRAH-01].alarm_lockout", "value": True, "unit": "",
             "quality": "good", "time_ms": 1000, "source": "bms"}  # fmt: skip
    text = json.dumps({k: point[k] for k in ("tag", "value", "unit", "quality", "time_ms")})
    signature = key.sign(text.encode()) if signed else bytes(64)
    signed_by = {"key_id": "bms-1", "value": base64.b64encode(signature).decode()}
    point.update(reading=text, signature=signed_by)
    envelope = _envelope("sound-step")
    envelope["request"]["context"] = {
        "interlocks": [point],
        "sources": [{"name": "bms", "key_id": "bms-1", "public_key": public}],
    }
    return envelope


PYTHON_STARTER = [sys.executable, str(EXAMPLES / "command-gate/adapter.py")]


@pytest.mark.req("ADC-INT-022")
@pytest.mark.parametrize("signed", [True, False], ids=["signed", "spoofed"])
def test_the_go_starter_believes_only_a_signed_reading_as_python_does(
    go_gate: list[str], signed: bool
) -> None:
    envelope = _readings_envelope(signed)
    # Without the setting every interlock is believed: both refuse.
    assert _answer(go_gate, envelope)["verdict"] == "DENY"
    python = _answer(PYTHON_STARTER, envelope, ADC_VERIFY_READINGS="1")
    assert python["verdict"] == ("DENY" if signed else "ALLOW")
    assert _answer(go_gate, envelope, ADC_VERIFY_READINGS="1") == python


@pytest.mark.req("ADC-INT-022")
def test_the_rust_starter_fails_to_answer_rather_than_guess_a_reading(
    rust_gate: list[str],
) -> None:
    envelope = _readings_envelope(signed=False)
    assert _answer(rust_gate, envelope)["verdict"] == "DENY", "control: believed without it"
    done = _run(rust_gate, envelope, ADC_VERIFY_READINGS="1")
    assert done.returncode == 1 and not done.stdout.strip()
    assert "cannot check a reading's signature" in done.stderr


def test_the_opa_policy_has_no_allow_that_a_missing_field_can_reach() -> None:
    policy = (EXAMPLES / "opa-gate/policy.rego").read_text(encoding="utf-8")
    last = policy.rsplit("else :=", 1)[1]
    assert '"ALLOW"' in last and "well_formed" in last, (
        "the last rule allows a well-formed request only"
    )
    assert policy.count('answer("ALLOW"') == 1
    assert 'answer("DENY", ["the request is not one this policy can read"]' in policy


@pytest.mark.parametrize("missing", ["approval", "writes", "schema_errors", "contract_known"])
def test_a_request_missing_a_field_is_refused_by_the_opa_policy(opa: str, missing: str) -> None:
    whole = _answer([sys.executable, str(EXAMPLES / "opa-gate/adapter.py")],
                    _envelope("sound-step"), ADC_OPA_BINARY=opa)  # fmt: skip
    assert whole["verdict"] == "ALLOW", "control: the whole request is allowed"
    envelope = _envelope("sound-step")
    del envelope["request"]["premises"][missing]
    said = _answer([sys.executable, str(EXAMPLES / "opa-gate/adapter.py")], envelope,
                   ADC_OPA_BINARY=opa)  # fmt: skip
    assert said["verdict"] == "DENY" and said["reason_codes"] == ["malformed"]
