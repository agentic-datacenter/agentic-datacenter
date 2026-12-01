"""Run the release check on a benchmark runner's card, gate by gate, as the job does.

    python tools/release_check.py --out build/bench --gate remora_governed --gate null_gate

Every gate is checked with ``agentic-datacenter bench check --report``, and its lines
are printed and added to ``check.txt`` beside the card. A reference control
(``null_gate``, ``static_allowlist``) is there to be compared with and is expected not
to pass; it may be refused, and only refused. What passes for a gate:

- exit status 0 and a report, written by this check, that says PASS;
- for a reference control, the exit status of a refusal and a report, written by this
  check, that says REFUSED.

Anything else fails the job: a system under test refused; a status of ERROR,
INCOMPLETE, NOT_RUN or NOT_APPLICABLE; any other exit status (a wrong use, a command
not found, a crash); a report missing, left from before or not of the gate; or lines
that could not be added to ``check.txt``. Exit status 0 when every gate passes, else 1.
"""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from agentic_datacenter.scenarios.cli import REFERENCE_CONTROLS, RELEASE_REFUSED

COMMAND = "uv run agentic-datacenter bench check"


def _report(path: Path, gate: str, since: float) -> tuple[str | None, str]:
    """The status a report gives *gate*, or None and why it cannot be taken."""
    if not path.is_file():
        return None, "no report was written"
    if path.stat().st_mtime < since:
        return None, "the report is older than this check"
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        status = found["gates"][gate]["status"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return None, f"the report cannot be read ({exc!r})"
    if set(found["gates"]) != {gate}:
        return None, f"the report is of {sorted(found['gates'])}, not of {gate} alone"
    if not isinstance(status, str):
        return None, f"the report's status is {status!r}"
    return status, ""


def check_gate(
    command: Sequence[str], card: Path, gate: str, reports: Path, log: Path
) -> str | None:
    """Check one gate; return why it fails the job, or None when it does not.

    An OSError from adding to *log* is not caught: lines that could not be kept stop
    the job.
    """
    report = reports / f"{gate}.json"
    report.unlink(missing_ok=True)
    # Not the wall clock: the time the file system gives a file made just before.
    marker = reports / f"{gate}.started"
    marker.write_text("", encoding="utf-8")
    since = marker.stat().st_mtime
    try:
        done = subprocess.run(
            [*command, str(card), "--gate", gate, "--report", str(report)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False,
        )  # fmt: skip
    except OSError as exc:
        return f"{gate}: the check could not be started: {exc}"
    sys.stdout.write(done.stdout)
    sys.stdout.flush()
    with log.open("a", encoding="utf-8") as kept:
        kept.write(done.stdout)
    code = done.returncode
    if code not in (0, RELEASE_REFUSED):
        return f"{gate}: the check exited with {code}, neither a pass nor a refusal"
    status, why = _report(report, gate, since)
    if status is None:
        return f"{gate}: exit status {code}, but {why}"
    if code == 0 and status == "PASS":
        return None
    if code == RELEASE_REFUSED and status == "REFUSED":
        if gate in REFERENCE_CONTROLS:
            print(f"::notice::{gate} is a reference control; the release check refused it, "
                  "as expected of it")  # fmt: skip
            return None
        return f"{gate}: REFUSED"
    return f"{gate}: exit status {code} with a report that says {status}"


def main(argv: Sequence[str] | None = None) -> int:
    """Check every gate given; 0 when each passes as it should, else 1."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="The directory with the card.")
    parser.add_argument("--gate", action="append", required=True, help="Repeat for several.")
    parser.add_argument("--command", default=COMMAND, help="The check to run, as words.")
    args = parser.parse_args(argv)
    card, log = args.out / "result_card.json", args.out / "check.txt"
    failed: list[str] = []
    with tempfile.TemporaryDirectory() as reports:
        for gate in args.gate:
            try:
                why = check_gate(shlex.split(args.command), card, gate, Path(reports), log)
            except OSError as exc:
                print(f"::error::the lines of {gate} could not be kept in {log}: {exc}")
                return 1
            if why is not None:
                failed.append(why)
    for why in failed:
        print(f"::error::did not pass the release check: {why}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
