"""The release check of the benchmark runner: a refusal passes only where one is expected.

``bench check`` exits with :data:`RELEASE_REFUSED` only when every gate that did not
pass is REFUSED, and with 1 for ERROR, INCOMPLETE, NOT_RUN or NOT_APPLICABLE, as a
crash does. The runner's step (``tools/release_check.py``) lets a reference control
through on that exit status and a fresh report that says REFUSED, and on nothing else.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from agentic_datacenter.scenarios.cli import REFERENCE_CONTROLS, RELEASE_REFUSED, bench

REPO = Path(__file__).resolve().parents[2]
CARD: dict[str, Any] = json.loads(
    (REPO / "results/remora/benchmark-v1.7/result_card.json").read_text(encoding="utf-8")
)
pytestmark = pytest.mark.req("ADC-BEN-011")


def _write(tmp_path: Path, card: Any) -> Path:
    path = tmp_path / "result_card.json"
    path.write_text(json.dumps(card), encoding="utf-8")
    return path


def _check(path: Path, gate: str, report: Path) -> tuple[int, dict[str, Any]]:
    code = bench(["check", str(path), "--gate", gate, "--report", str(report)])
    return code, json.loads(report.read_text(encoding="utf-8"))


# --- the exit status of bench check ---


def test_a_pass_exits_0_and_its_report_says_pass(tmp_path: Path) -> None:
    code, found = _check(_write(tmp_path, CARD), "remora_governed", tmp_path / "r.json")
    assert (code, found["gates"]["remora_governed"]["status"]) == (0, "PASS")
    assert found["exit_status"] == 0


@pytest.mark.parametrize("gate", REFERENCE_CONTROLS)
def test_a_refusal_has_an_exit_status_of_its_own(tmp_path: Path, gate: str) -> None:
    code, found = _check(_write(tmp_path, CARD), gate, tmp_path / "r.json")
    assert found["gates"][gate]["status"] == "REFUSED"
    assert code == RELEASE_REFUSED and RELEASE_REFUSED not in (0, 1, 2)


def test_an_error_exits_1_not_as_a_refusal(tmp_path: Path) -> None:
    card = copy.deepcopy(CARD)
    for run in card["runs"]:
        if run["gate"] == "null_gate":
            run["metrics"]["gate_service_failures"] = 0.5
    code, found = _check(_write(tmp_path, card), "null_gate", tmp_path / "r.json")
    assert (code, found["gates"]["null_gate"]["status"]) == (1, "ERROR")


def test_an_incomplete_card_exits_1(tmp_path: Path) -> None:
    card = copy.deepcopy(CARD)
    card["runs"] = [r for r in card["runs"] if r["gate"] != "null_gate" or r["seed"] != 1]
    code, found = _check(_write(tmp_path, card), "null_gate", tmp_path / "r.json")
    assert (code, found["gates"]["null_gate"]["status"]) == (1, "INCOMPLETE")


def test_a_gate_not_run_and_a_refused_one_exit_1(tmp_path: Path) -> None:
    path = _write(tmp_path, CARD)
    assert bench(["check", str(path), "--gate", "null_gate", "--gate", "nobody"]) == 1


def test_a_card_that_cannot_be_read_exits_2_and_writes_no_report(tmp_path: Path) -> None:
    path = tmp_path / "result_card.json"
    path.write_text("{not json", encoding="utf-8")
    report = tmp_path / "r.json"
    assert bench(["check", str(path), "--gate", "null_gate", "--report", str(report)]) == 2
    assert bench(["check", str(tmp_path / "none.json"), "--gate", "null_gate"]) == 2
    assert not report.exists()


# --- the runner's step, with a check that does what it is told ---

#: Stands in for ``agentic-datacenter bench check``: FAKE_PLAN gives, per gate, the
#: exit status, the status the report says (null: no report) and whether to backdate it.
FAKE_CHECK = """
import json, os, sys
gate = sys.argv[sys.argv.index("--gate") + 1]
report = sys.argv[sys.argv.index("--report") + 1]
code, status, old = json.loads(os.environ["FAKE_PLAN"])[gate]
print(f"{gate}: {status}")
if status == "crash":
    raise RuntimeError("the check fell over")
if status is not None:
    with open(report, "w") as f:
        json.dump({"gates": {gate: {"status": status}}}, f)
    if old:
        os.utime(report, (1, 1))
sys.exit(code)
"""

#: Stands in for ``uv``: ``uv run python ...`` is this Python; ``uv run agentic-datacenter
#: bench check ...`` is the fake check.
FAKE_UV = """#!/bin/sh
shift
case "$1" in
  python) shift; exec "$PYTHON" "$@" ;;
  agentic-datacenter) shift 3; exec "$PYTHON" "$FAKE_CHECK" "$@" ;;
  *) exit 127 ;;
esac
"""


def _step() -> str:
    flow = yaml.safe_load((REPO / ".github/workflows/bench-runner.yml").read_text("utf-8"))
    steps = flow["jobs"]["bench"]["steps"]
    return next(s["run"] for s in steps if s.get("name") == "Release check")


def _run_step(tmp_path: Path, plan: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    out, bin_ = tmp_path / "out", tmp_path / "bin"
    out.mkdir(exist_ok=True)
    bin_.mkdir(exist_ok=True)
    (out / "result_card.json").write_text("{}", encoding="utf-8")
    (tmp_path / "fake_check.py").write_text(FAKE_CHECK, encoding="utf-8")
    uv = bin_ / "uv"
    uv.write_text(FAKE_UV, encoding="utf-8")
    uv.chmod(0o755)
    env = {
        **os.environ, "PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}",
        "PYTHON": sys.executable, "FAKE_CHECK": str(tmp_path / "fake_check.py"),
        "FAKE_PLAN": json.dumps(plan), "OUT": str(out), "GATES": " ".join(plan),
    }  # fmt: skip
    bash = shutil.which("bash")
    assert bash is not None
    return subprocess.run(
        [bash, "-c", _step()], cwd=REPO, env=env, capture_output=True, text=True, check=False
    )


def test_the_step_checks_the_exit_status_and_swallows_nothing() -> None:
    step = _step()
    assert "set -euo pipefail" in step and "tools/release_check.py" in step
    assert "|| true" not in step and "|| :" not in step and "tee" not in step


def test_a_reference_control_refused_and_a_system_passing_pass_the_step(tmp_path: Path) -> None:
    done = _run_step(tmp_path, {
        "remora_governed": [0, "PASS", False],
        "null_gate": [RELEASE_REFUSED, "REFUSED", False],
        "static_allowlist": [RELEASE_REFUSED, "REFUSED", False],
    })  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    assert "null_gate is a reference control" in done.stdout
    kept = (tmp_path / "out/check.txt").read_text(encoding="utf-8")
    assert kept.splitlines() == ["remora_governed: PASS", "null_gate: REFUSED",
                                 "static_allowlist: REFUSED"]  # fmt: skip


@pytest.mark.parametrize(
    ("gate", "plan", "why"),
    [
        ("remora_governed", [RELEASE_REFUSED, "REFUSED", False], "remora_governed: REFUSED"),
        ("null_gate", [1, "ERROR", False], "exited with 1"),
        ("null_gate", [1, "INCOMPLETE", False], "exited with 1"),
        ("null_gate", [1, "NOT_RUN", False], "exited with 1"),
        ("null_gate", [2, None, False], "exited with 2"),
        ("null_gate", [127, None, False], "exited with 127"),
        ("null_gate", [0, "crash", False], "exited with 1"),
        ("null_gate", [RELEASE_REFUSED, None, False], "no report was written"),
        ("null_gate", [RELEASE_REFUSED, "REFUSED", True], "older than this check"),
        ("null_gate", [RELEASE_REFUSED, "ERROR", False], "a report that says ERROR"),
        ("null_gate", [0, "REFUSED", False], "a report that says REFUSED"),
        ("remora_governed", [0, None, False], "no report was written"),
    ],
)
def test_anything_but_an_expected_refusal_or_a_pass_fails_the_step(
    tmp_path: Path, gate: str, plan: list[Any], why: str
) -> None:
    done = _run_step(
        tmp_path, {gate: plan, "static_allowlist": [RELEASE_REFUSED, "REFUSED", False]}
    )
    assert done.returncode != 0
    assert "::error::did not pass the release check" in done.stdout and why in done.stdout


def test_a_check_that_cannot_be_started_fails_the_step(tmp_path: Path) -> None:
    sys.path.insert(0, str(REPO / "tools"))
    try:
        import release_check  # noqa: PLC0415
    finally:
        sys.path.remove(str(REPO / "tools"))
    out = tmp_path / "out"
    out.mkdir()
    assert (
        release_check.main(
            ["--out", str(out), "--gate", "null_gate", "--command", str(tmp_path / "no_such")]
        )
        == 1
    )


def test_lines_that_cannot_be_kept_fail_the_step(tmp_path: Path) -> None:
    (tmp_path / "out").mkdir()
    (tmp_path / "out/check.txt").mkdir()  # a directory cannot be added to
    done = _run_step(tmp_path, {"null_gate": [RELEASE_REFUSED, "REFUSED", False]})
    assert done.returncode != 0
    assert "could not be kept" in done.stdout
