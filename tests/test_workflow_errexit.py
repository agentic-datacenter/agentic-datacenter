"""A workflow step must not keep going after a failed command (issue #120).

A failed producer must never be reported as a clean or green result. ``set -u``
only catches unset variables: without ``-e`` a failed command is followed by the
next line, and the step exits with the status of its last command, so a wrapper
can print PASS and exit 0 after the step that mattered failed. GitHub's default
``bash`` and ``sh`` shells run with ``-e``, so errexit is lost only by setting a
shell of our own, by switching it off in the script, by swallowing a failure
(``|| true``, ``|| :``, ``|| exit 0``) or by ``continue-on-error``.
"""

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
FILES = sorted(
    [*(REPO / ".github" / "workflows").glob("*.yml"), *(REPO / "examples" / "ci").glob("*.yml")]
)
#: Commands that may swallow their own failure, on the line itself: each only writes
#: a summary to $GITHUB_STEP_SUMMARY, and the step that decides the verdict is another
#: one. Adding to this list is a decision.
SUMMARY_ONLY = (
    "bench check", "weekly_registry.py status", "result/bench/summary.md",
)  # fmt: skip
SWALLOWED = re.compile(r"\|\|\s*(?:true\b|:(?=\s|;|\)|$)|exit\s+0\b)")
ERREXIT_OFF = re.compile(r"\bset\s+(?:[-+][a-zA-Z]*\s+)*(?:\+[a-zA-Z]*e[a-zA-Z]*|\+o\s+errexit)\b")


def steps(path: Path) -> list[tuple[str, dict]]:
    data = yaml.safe_load(path.read_text())
    out = []
    for name, job in (data.get("jobs") or {}).items():
        for step in job.get("steps") or []:
            if "run" in step:
                out.append((f"{path.name}:{name}", step))
    return out


def jobs(path: Path) -> list[tuple[str, dict]]:
    data = yaml.safe_load(path.read_text())
    return [(f"{path.name}:{name}", job) for name, job in (data.get("jobs") or {}).items()]


def lines(script: str) -> list[str]:
    """The script's commands, a line continued with a backslash joined to the next."""
    return re.sub(r"\\\n\s*", " ", script).splitlines()


def summary_only(line: str) -> bool:
    return "GITHUB_STEP_SUMMARY" in line and any(s in line for s in SUMMARY_ONLY)


ALL = [(where, step) for f in FILES for where, step in steps(f)]
IDS = [f"{w}#{i}" for i, (w, _) in enumerate(ALL)]


@pytest.mark.parametrize(("where", "step"), ALL, ids=IDS)
def test_no_step_turns_errexit_off(where: str, step: dict) -> None:
    script = step["run"]
    shell = str(step.get("shell", "bash"))
    if "{0}" in shell:
        assert re.search(r"\s-[a-zA-Z]*e", shell), f"{where}: shell {shell!r} has no errexit"
    for line in lines(script):
        assert not ERREXIT_OFF.search(line), f"{where}: errexit off in {line.strip()!r}"
    for flags in re.findall(r"\bset\s+(-[a-zA-Z]+)", script):
        assert "e" in flags or "u" not in flags, f"{where}: 'set {flags}' without e"


@pytest.mark.parametrize(("where", "step"), ALL, ids=IDS)
def test_a_step_that_swallows_a_failure_only_writes_a_summary(where: str, step: dict) -> None:
    for line in lines(step["run"]):
        if SWALLOWED.search(line):
            assert summary_only(line), f"{where}: a failure swallowed in {line.strip()!r}"
    assert step.get("continue-on-error", False) is False, f"{where}: continue-on-error"


@pytest.mark.parametrize(("where", "job"), [j for f in FILES for j in jobs(f)])
def test_no_job_goes_on_after_every_failure(where: str, job: dict) -> None:
    # An expression, such as the canary track's, is a decision for that track alone.
    assert job.get("continue-on-error") is not True, f"{where}: continue-on-error: true"


@pytest.mark.parametrize(
    "script",
    ["set +e", "set -u +e", "set +o errexit", "set -o pipefail; set +eu",
     "cmd || true", "cmd || :", "cmd || exit 0", "cmd \\\n  --flag || true",
     "uv run agentic-datacenter bench check x || true"],
)  # fmt: skip
def test_the_rules_catch_each_way_to_go_on(script: str) -> None:
    off = any(ERREXIT_OFF.search(line) for line in lines(script))
    swallowed = any(SWALLOWED.search(line) and not summary_only(line) for line in lines(script))
    assert off or swallowed


@pytest.mark.parametrize(
    "script",
    ["set -euo pipefail", "set -e", "cmd || status=$?", "a || b",
     "uv run agentic-datacenter bench check x \\\n  | tee -a \"$GITHUB_STEP_SUMMARY\" || true"],
)  # fmt: skip
def test_the_rules_let_a_sound_step_through(script: str) -> None:
    assert not any(ERREXIT_OFF.search(line) for line in lines(script))
    assert all(not SWALLOWED.search(line) or summary_only(line) for line in lines(script))


VERIFIER = REPO / "examples" / "ci" / "agentic-datacenter-verifier.yml"
UV = """#!/bin/sh
# Stands in for uv: `verify run` ends as FAKE_EXIT says, with the card FAKE_CARD
# (a status, "broken" for a card that is not JSON, "no" for none).
case "$*" in
  *"verify run"*)
    out=$(printf '%s\\n' "$@" | grep -A1 -x -- --out | tail -1)
    mkdir -p "$out"
    case "$FAKE_CARD" in
      no) ;;
      broken) echo '{' > "$out/verification_card.json" ;;
      *) printf '{"status": "%s"}' "$FAKE_CARD" > "$out/verification_card.json" ;;
    esac
    exit "$FAKE_EXIT" ;;
  *) echo recorded >> "$RECORD_LOG" ;;
esac
"""


def verify_steps() -> list[dict]:
    return [s for _, s in steps(VERIFIER) if "verify run" in s["run"]]


@pytest.mark.parametrize("step", verify_steps(), ids=lambda s: s["name"])
@pytest.mark.parametrize(
    ("exit_code", "card", "passes"),
    [(0, "PASS", True), (1, "REFUSED", True), (1, "INCOMPLETE", True),
     (2, "no", False), (1, "no", False), (0, "no", False), (127, "no", False),
     (3, "PASS", False), (1, "PASS", False), (0, "REFUSED", False), (1, "broken", False),
     (1, "ERROR", False), (2, "REFUSED", False)],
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
    for kept in ("verify", "weekly"):  # a card left by an earlier run is not this run's
        (tmp_path / "result" / kept).mkdir(parents=True)
        (tmp_path / "result" / kept / "verification_card.json").write_text('{"status": "PASS"}')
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
