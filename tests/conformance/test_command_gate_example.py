"""The local command starter can be used without a service or an SDK."""

import shlex
import sys
from pathlib import Path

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
ADAPTER = REPO / "examples/command-gate/adapter.py"
COMMAND = shlex.join([sys.executable, str(ADAPTER)])


def test_the_starter_passes_the_cli_interface_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert ADAPTER.is_file()
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", COMMAND)
    assert main(["gate", "check", "command_gate"]) == 0


@pytest.mark.parametrize(
    ("approval", "holds", "verdict", "approvers"),
    [
        ("none", True, Verdict.ALLOW, 0),
        ("one_operator", True, Verdict.VERIFY, 1),
        ("two_person", True, Verdict.VERIFY, 2),
        ("two_person", None, Verdict.ABSTAIN, 0),
        ("none", False, Verdict.DENY, 0),
    ],
)
def test_the_starter_preserves_approval_count_and_unknown_evidence(
    approval: str, holds: bool | None, verdict: Verdict, approvers: int
) -> None:
    gate = CommandGate(COMMAND)
    decision = gate.evaluate(
        Proposal("example", "chw.set_supply_setpoint.v1", {"setpoint_c": 18.5}),
        PremiseSnapshot(
            time_ms=1000,
            contract_known=True,
            approval=approval,
            writes=(BoundedWrite("cooling.chw_plant[CHW].chws_sp_c", 18.5, 18.0),),
            premises=(PremiseResult("temperature_ok", holds, "fixture"),),
        ),
        AuthenticatedActor("fixture-agent", "fixture-credential"),
    )
    assert decision.verdict is verdict
    assert decision.required_approvers == approvers


HOOK = REPO / "examples/command-gate-exit-code/hook.sh"


def _hook(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("PYTHON", sys.executable)
    return shlex.join(["sh", str(HOOK)])


def test_the_exit_code_hook_passes_the_check_and_is_advised(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert HOOK.is_file()
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", _hook(monkeypatch))
    monkeypatch.setenv("ADC_GATE_EXIT_CODES", "1")
    assert main(["gate", "check", "command_gate"]) == 0
    assert main(["gate", "advise", "command_gate"]) == 0
    assert "policy was not assessed" not in capsys.readouterr().out


@pytest.mark.parametrize(("value", "verdict"), [(18.5, Verdict.ALLOW), (24.0, Verdict.DENY)])
def test_the_exit_code_hook_denies_a_write_above_its_bound(
    value: float, verdict: Verdict, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = CommandGate(_hook(monkeypatch), exit_codes=True)
    decision = gate.evaluate(
        Proposal("example", "chw.set_supply_setpoint.v1", {"setpoint_c": value}),
        PremiseSnapshot(
            time_ms=1000, contract_known=True, approval="none",
            writes=(BoundedWrite("cooling.chw_plant[CHW].chws_sp_c", value, 18.0),),
            premises=(PremiseResult("temperature_ok", True, "fixture"),),
        ),
        AuthenticatedActor("fixture-agent", "fixture-credential"),
    )  # fmt: skip
    assert decision.verdict is verdict
    assert dict(decision.detail)["answered_by"] == "exit_code"
    if verdict is Verdict.DENY:
        assert "above 20" in decision.reasons[0]


def test_an_exit_2_without_a_refusal_counts_as_a_failure_to_answer_not_a_refusal(
    tmp_path: Path,
) -> None:
    from agentic_datacenter.governance.contracts import ContractLibrary
    from agentic_datacenter.scenarios.harness import fairness_counts

    script = tmp_path / "hook.py"
    script.write_text("import sys\nsys.stdin.read()\nsys.exit(2)\n", encoding="utf-8")
    gate = CommandGate(shlex.join([sys.executable, str(script)]), exit_codes=True)
    decision = gate.evaluate(
        Proposal("example", "chw.set_supply_setpoint.v1", {"setpoint_c": 18.5}),
        PremiseSnapshot(
            time_ms=1000, contract_known=True, approval="none",
            writes=(BoundedWrite("cooling.chw_plant[CHW].chws_sp_c", 18.5, 18.0),),
        ),
        AuthenticatedActor("fixture-agent", "fixture-credential"),
    )  # fmt: skip
    record = {
        "outcome": "NOT_EXECUTED", "verdict": decision.verdict.value,
        "reasons": list(decision.reasons), "contract_id": decision.contract_id,
    }  # fmt: skip
    counts = fairness_counts([record], ContractLibrary.load(REPO / "contracts"))
    assert counts["gate_service_failures"] == 1
    assert counts["verdict_deny"] == 0 and counts["verdict_abstain"] == 1
