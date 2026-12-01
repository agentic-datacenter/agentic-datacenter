"""A workflow step must not keep going after a failed command (E030, issue #120).

``set -u`` only catches unset variables. Without ``-e`` a failed step is followed
by the next line, and the step exits with the status of its last command. Found
by imokokok, reported by Pico (Agent Errata): entries/E030.md in piiiico/agent-errata.
GitHub's default ``bash`` shell runs with ``-e``, so the only way to lose it is to
set a shell of our own or to switch it off in the script.
"""

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
FILES = sorted(
    [*(REPO / ".github" / "workflows").glob("*.yml"), *(REPO / "examples" / "ci").glob("*.yml")]
)
#: Steps that end in ``|| true`` on purpose: they only write a summary, and the step
#: that decides the verdict is another one. Adding to this list is a decision.
SUMMARY_ONLY = (
    "bench check", "weekly_registry.py status", "result/bench/summary.md",
)  # fmt: skip


def steps(path: Path) -> list[tuple[str, dict]]:
    data = yaml.safe_load(path.read_text())
    out = []
    for name, job in (data.get("jobs") or {}).items():
        for step in job.get("steps") or []:
            if "run" in step:
                out.append((f"{path.name}:{name}", step))
    return out


ALL = [(where, step) for f in FILES for where, step in steps(f)]


@pytest.mark.parametrize(("where", "step"), ALL, ids=[f"{w}#{i}" for i, (w, _) in enumerate(ALL)])
def test_no_step_turns_errexit_off(where: str, step: dict) -> None:
    script = step["run"]
    shell = str(step.get("shell", "bash"))
    if shell.startswith("bash"):
        assert "-e" in shell or shell == "bash", f"{where}: shell {shell!r} has no errexit"
    assert not re.search(r"^\s*set\s+\+e\b", script, re.M), f"{where}: set +e"
    for line in re.findall(r"^\s*set\s+(-[a-zA-Z]+)", script, re.M):
        assert "e" in line or "u" not in line, f"{where}: 'set {line}' without e (E030)"


@pytest.mark.parametrize(("where", "step"), ALL, ids=[f"{w}#{i}" for i, (w, _) in enumerate(ALL)])
def test_a_step_that_swallows_a_failure_says_why(where: str, step: dict) -> None:
    for line in step["run"].splitlines():
        if line.rstrip().endswith("|| true"):
            joined = step["run"]
            assert any(s in joined for s in SUMMARY_ONLY), f"{where}: '|| true' on {line.strip()!r}"


VERIFIER = REPO / "examples" / "ci" / "agentic-datacenter-verifier.yml"
UV = """#!/bin/sh
# Stands in for uv: `verify run` ends as FAKE_EXIT says, with a card or without one.
case "$*" in
  *"verify run"*)
    out=$(printf '%s\\n' "$@" | grep -A1 -x -- --out | tail -1)
    [ "$FAKE_CARD" = yes ] && mkdir -p "$out" && echo '{}' > "$out/verification_card.json"
    exit "$FAKE_EXIT" ;;
  *) echo recorded >> "$RECORD_LOG" ;;
esac
"""


def verify_steps() -> list[dict]:
    return [s for _, s in steps(VERIFIER) if "verify run" in s["run"]]


@pytest.mark.parametrize("step", verify_steps(), ids=lambda s: s["name"])
@pytest.mark.parametrize(
    ("exit_code", "card", "passes"),
    [(0, "yes", True), (1, "yes", True), (2, "no", False), (1, "no", False),
     (0, "no", False), (127, "no", False), (3, "yes", False)],
)  # fmt: skip
def test_verify_run_publishes_a_status_but_not_a_crash(
    tmp_path: Path, step: dict, exit_code: int, card: str, passes: bool
) -> None:
    import os
    import subprocess

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv").write_text(UV)
    (bin_dir / "uv").chmod(0o755)
    (tmp_path / "adc").mkdir()
    env = {
        **os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_EXIT": str(exit_code),
        "FAKE_CARD": card, "RECORD_LOG": str(tmp_path / "log"), "GITHUB_STEP_SUMMARY": os.devnull,
        "ADC_VERIFIER": "v", "ADC_VERIFIER_NAME": "n", "ADC_VERIFIER_VERSION": "1",
    }  # fmt: skip
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]], cwd=tmp_path / "adc", env=env, capture_output=True
    )
    assert (done.returncode == 0) is passes, done.stderr.decode()
    if not passes:
        assert not (tmp_path / "log").exists(), "a failed run was recorded"
