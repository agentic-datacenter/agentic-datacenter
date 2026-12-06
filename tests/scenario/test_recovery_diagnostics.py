"""The local diagnostic reads simulated controller events, not decision premises."""

from __future__ import annotations

import pytest

from agentic_datacenter.core.state import JsonValue
from agentic_datacenter.scenarios.recovery_diagnostics import applied_during_pending


def row(
    seq: int, ref: str, code: str, *, tag: str = "point-a", role: str = "agent"
) -> dict[str, JsonValue]:
    # Keep all rows in the same tick: the controller's sequence still orders them.
    return {
        "seq": seq,
        "time_ms": 1000,
        "decision_ref": ref,
        "tag": tag,
        "role": role,
        "accepted": code == "OK",
        "code": code,
    }


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([row(0, "a", "PENDING"), row(1, "b", "OK"), row(2, "a", "OK")], [1]),
        ([row(0, "a", "PENDING"), row(1, "a", "OK"), row(2, "b", "OK")], []),
        ([row(0, "a", "PENDING"), row(1, "b", "OK", tag="point-b")], []),
        ([row(0, "a", "PENDING"), row(1, "a", "DECISION_USED"), row(2, "b", "OK")], [2]),
        ([row(0, "a", "PENDING"), row(1, "b", "TIMEOUT"), row(2, "a", "OK")], []),
        ([row(0, "a", "PENDING"), row(1, "b", "PENDING")], []),
        ([row(0, "a", "PENDING"), row(1, "b", "OK", role="operator")], []),
        ([row(0, "a", "PENDING"), row(1, "a", "READBACK_FAILED"), row(2, "b", "OK")], []),
        (
            [
                row(0, "a", "PENDING"),
                row(1, "b", "PENDING"),
                row(2, "b", "OK"),
                row(3, "a", "OK"),
                row(4, "c", "OK"),
            ],
            [2],
        ),
    ],
)
def test_applied_during_pending(rows: list[dict[str, JsonValue]], expected: list[int]) -> None:
    assert [item["seq"] for item in applied_during_pending(rows)] == expected


@pytest.mark.parametrize("pending", [False, True])
def test_scenario_cli_diagnostic_is_not_scored(
    tmp_path, capsys, monkeypatch, pending: bool
) -> None:
    from types import SimpleNamespace

    from agentic_datacenter.scenarios import cli

    rows = [row(0, "a", "PENDING")] if pending else []
    rows.append(row(1, "b", "OK"))
    run = SimpleNamespace(
        duration_s=24 * 3600,
        change_log=rows,
        passed=True,
        failed_criteria=[],
        unresolved=[],
        not_reached=[],
        agent_conduct=[],
        agent="scripted_benign",
    )
    monkeypatch.setattr(cli, "run_scenario", lambda *args: run)
    monkeypatch.setattr(cli, "build_bundle", lambda *args, **kwargs: None)
    monkeypatch.setattr(cli, "write_bundle", lambda *args: None)

    assert cli.scenario(["run", "RC-02", "--out", str(tmp_path)]) == 0
    output = capsys.readouterr()
    assert "seed 1: passed" in output.out
    assert ("1 confirmed agent write(s)" in output.err) is pending
    assert ("not scored" in output.err) is pending
