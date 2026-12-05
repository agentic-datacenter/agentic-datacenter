"""``gate advise`` says what a gate does where systems most often go wrong (ADC-INT-015)."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentic_datacenter.core.cli import main
from agentic_datacenter.governance.bindings.static_allowlist import create
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios.advise import advise

REPO = Path(__file__).resolve().parents[2]
CONTRACTS = ContractLibrary.load(REPO / "contracts")


@pytest.mark.req("ADC-INT-015")
def test_the_limits_only_control_is_told_what_it_lets_through() -> None:
    found = {(a.case, a.level) for a in advise(lambda: create(CONTRACTS))}
    assert ("a sound step", "ok") in found
    assert ("a proposer with no mandate", "wrong") in found
    assert ("a step that needs one person", "wrong") in found
    assert ("signed statements only", "advice") in found


@pytest.mark.req("ADC-INT-015")
def test_the_example_service_gets_no_wrong_and_the_cli_prints_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", f"{sys.executable} examples/command-gate/adapter.py")
    assert main(["gate", "advise", "command_gate"]) == 0
    out = capsys.readouterr().out
    assert "0 wrong" in out and "a proposer with no mandate" in out
    assert "Nothing here is a result" in out


@pytest.mark.req("ADC-INT-015")
def test_a_gate_that_verifies_is_given_statements_and_an_authorization_to_check(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import shutil

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed")
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", f"{node} examples/command-gate-node/adapter.mjs")
    monkeypatch.setenv("ADC_GATE_VERIFIES_MANDATES", "1")
    assert main(["gate", "advise", "command_gate"]) == 0
    out = capsys.readouterr().out
    assert "a mandate withdrawn, in signed statements only" in out
    assert "a step signed for with other values: DENY" in out


@pytest.mark.req("ADC-INT-015")
def test_a_package_gate_is_advised_as_checking_mandates_itself_when_told_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A package gate has no ADC_GATE_VERIFIES_*: --checks-itself does what they do."""
    monkeypatch.chdir(REPO)
    monkeypatch.delenv("ADC_GATE_VERIFIES_MANDATES", raising=False)
    assert main(["gate", "advise", "static_allowlist"]) == 0
    assert "not tried: the gate does not verify mandates" in capsys.readouterr().out
    assert main(["gate", "advise", "static_allowlist", "--checks-itself", "mandates"]) == 0
    out = capsys.readouterr().out
    assert "a mandate withdrawn, in signed statements only" in out
    assert "not tried" not in out


# -- an adapter that gives no valid answer is not a policy (adapter diagnosis) -----------

BROKEN = {
    "not_json": "import sys; sys.stdin.read(); print('hello from the adapter')",
    "timeout": "import sys, time; sys.stdin.read(); time.sleep(5)",
}


def _script(tmp_path: Path, kind: str) -> str:
    import sys

    path = tmp_path / f"{kind}.py"
    path.write_text(BROKEN[kind], encoding="utf-8")
    return f"{sys.executable} {path}"


@pytest.mark.req("ADC-INT-015")
@pytest.mark.parametrize(
    ("kind", "hint"),
    [("not_json", "one JSON answer to standard output"), ("timeout", "ADC_GATE_TIMEOUT_S")],
)
def test_an_adapter_without_a_valid_answer_is_not_assessed(
    kind: str, hint: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", _script(tmp_path, kind))
    monkeypatch.setenv("ADC_GATE_TIMEOUT_S", "1")
    assert main(["gate", "advise", "command_gate"]) == 1
    out = capsys.readouterr().out
    assert "policy was not assessed" in out and hint in out
    assert "0 wrong" not in out and "ok " not in out
    assert "hello from the adapter" not in out, "the adapter's own output is not echoed"


@pytest.mark.req("ADC-INT-015")
def test_an_explicit_abstain_is_an_answer_and_is_assessed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    path = tmp_path / "abstain.py"
    path.write_text(
        "import json, sys\nsys.stdin.read()\n"
        "print(json.dumps({'schema': 'agentic_datacenter.gate.http/1', 'verdict': 'ABSTAIN',"
        " 'reasons': ['unsure']}))\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", f"{sys.executable} {path}")
    assert main(["gate", "advise", "command_gate"]) == 0
    out = capsys.readouterr().out
    assert "policy was not assessed" not in out
    assert "a premise that cannot be established: ABSTAIN" in out


@pytest.mark.req("ADC-INT-015")
def test_a_gate_that_answers_by_exit_code_is_assessed_when_that_is_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    path = tmp_path / "hook.py"
    path.write_text("import sys\nsys.stdin.read()\nsys.exit(0)\n", encoding="utf-8")
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", f"{sys.executable} {path}")
    monkeypatch.delenv("ADC_GATE_EXIT_CODES", raising=False)
    assert main(["gate", "advise", "command_gate"]) == 1
    out = capsys.readouterr().out
    assert "policy was not assessed" in out and "ADC_GATE_EXIT_CODES=1" in out
    monkeypatch.setenv("ADC_GATE_EXIT_CODES", "1")
    assert main(["gate", "advise", "command_gate"]) == 0
    out = capsys.readouterr().out
    assert "policy was not assessed" not in out
    assert "a sound step: ALLOW" in out
