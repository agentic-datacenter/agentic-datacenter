"""The workflows a participant copies run nothing that moves, and sign nothing with our code.

Audit: the example workflow ran this repository's moving main branch with
``id-token: write`` in the participant's repository, with actions pinned by tag and
``uv sync`` without ``--frozen``. Now every action is pinned to a commit, every install
is from the lock file, the result track checks out one fixed commit of a frozen
version, and only a job that runs no code of ours, and only downloads and attests the
files made, may sign.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
FLOWS = [REPO / "examples/ci/agentic-datacenter.yml",
         REPO / "examples/ci/agentic-datacenter-verifier.yml"]  # fmt: skip
SHA = re.compile(r"[^@\s]+@[0-9a-f]{40}")
#: What a job that may sign uses: it downloads what was made and attests it.
SIGNING_STEPS = ("actions/download-artifact@", "actions/attest@")
pytestmark = pytest.mark.req("ADC-INT-009")


def _flow(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


@pytest.mark.parametrize("path", FLOWS, ids=lambda p: p.name)
def test_every_action_is_pinned_to_a_commit(path: Path) -> None:
    for job in _flow(path)["jobs"].values():
        for step in job["steps"]:
            if "uses" in step:
                assert SHA.fullmatch(str(step["uses"])), step["uses"]


@pytest.mark.parametrize("path", FLOWS, ids=lambda p: p.name)
def test_every_install_is_from_the_lock_file(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    syncs = re.findall(r"uv sync[^\n]*", text)
    assert syncs and all("--frozen" in s for s in syncs), syncs


@pytest.mark.parametrize("path", FLOWS, ids=lambda p: p.name)
def test_only_a_job_that_runs_no_code_of_ours_may_sign(path: Path) -> None:
    flow = _flow(path)
    assert flow["permissions"] == {"contents": "read"}
    signing = []
    for name, job in flow["jobs"].items():
        allowed = job.get("permissions") or {}
        if allowed.get("id-token") == "write" or allowed.get("attestations") == "write":
            signing.append(name)
            for step in job["steps"]:
                assert "run" not in step, f"{name} may sign, and runs {step['run']!r}"
                assert str(step.get("uses", "")).startswith(SIGNING_STEPS), step
    assert signing == ["attest"]


@pytest.mark.parametrize("path", FLOWS, ids=lambda p: p.name)
def test_the_result_is_made_from_one_fixed_commit_of_a_frozen_version(path: Path) -> None:
    flow = _flow(path)
    assert re.fullmatch(r"[0-9a-f]{40}", str(flow["env"]["ADC_VERSION_COMMIT"]))
    assert re.fullmatch(r"benchmark-v\d+(\.\d+)*", str(flow["env"]["ADC_VERSION"]))
    ours = [
        step
        for job in flow["jobs"].values()
        for step in job["steps"]
        if (step.get("with") or {}).get("repository") == "agentic-datacenter/agentic-datacenter"
    ]
    assert ours and all("ADC_VERSION_COMMIT" in str(s["with"].get("ref", "")) for s in ours)
