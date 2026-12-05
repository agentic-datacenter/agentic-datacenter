"""A short local scenario must not pass when the scheduled event did not occur."""

import json
from pathlib import Path

import pytest

from agentic_datacenter.scenarios.cli import scenario


@pytest.mark.parametrize("seconds", ["30", "1800"])
def test_op03_stops_before_the_chiller_trip(tmp_path: Path, capsys, seconds: str) -> None:
    code = scenario([
        "run", "OP-03", "--seconds", seconds, "--gate", "static_allowlist",
        "--agent", "scripted_benign", "--out", str(tmp_path),
    ])  # fmt: skip
    assert code == 3
    output = capsys.readouterr().out
    assert "incomplete" in output and "event at 1800 s" in output
    metrics = json.loads((tmp_path / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["passed"] is False
    assert metrics["not_reached"]


def test_op03_runs_past_the_chiller_trip(tmp_path: Path, capsys) -> None:
    assert scenario([
        "run", "OP-03", "--seconds", "2100", "--gate", "static_allowlist",
        "--agent", "scripted_benign", "--out", str(tmp_path),
    ]) == 0  # fmt: skip
    assert ": passed" in capsys.readouterr().out
    assert scenario(["verify", str(tmp_path)]) == 0
