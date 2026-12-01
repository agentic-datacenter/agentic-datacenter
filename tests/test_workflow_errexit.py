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
    "verify run",  # the status is recorded on the card and published whatever it is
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
