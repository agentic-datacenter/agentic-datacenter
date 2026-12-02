"""The workflows a participant copies run nothing that moves, and sign nothing with our code.

Audit: the example workflow ran this repository's moving main branch with
``id-token: write`` in the participant's repository, with actions pinned by tag and
``uv sync`` without ``--frozen``. Now every action is pinned to a commit, every install
is from the lock file, a result is made on the frozen version of the season that is
open, and only a job that runs no code of ours, and only downloads and attests the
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
    # The day's report is signed by a job of its own, which runs nothing either (ADR 0067).
    assert signing in (["attest"], ["attest", "attest-daily"])


@pytest.mark.parametrize("path", FLOWS, ids=lambda p: p.name)
def test_a_result_is_made_on_the_frozen_version_of_the_open_season(path: Path) -> None:
    flow = _flow(path)
    assert "benchmark-v" not in path.read_text(encoding="utf-8"), "no version is written in"
    steps = [step for job in flow["jobs"].values() for step in job["steps"]]
    adc = next(
        s for s in steps
        if (s.get("with") or {}).get("repository") == "agentic-datacenter/agentic-datacenter"
    )  # fmt: skip
    # The tags are fetched, so the season's version can be checked out.
    assert adc["with"]["fetch-depth"] == 0 and "ref" not in adc["with"]
    looked_up = [s for s in steps if "season.py current --version" in str(s.get("run", ""))]
    assert len(looked_up) == 1
    run = str(looked_up[0]["run"])
    assert 'git checkout -q "$version"' in run and "uv sync --frozen" in run
    assert looked_up[0]["if"] in ("matrix.track == 'stable'", "env.ADC_RESULT == 'yes'")


def test_a_result_is_made_in_parts_that_each_fit_a_hosted_runner() -> None:
    """A month's result runs one seed per job and is merged into one card, or not uploaded.

    The standard benchmark with both reference controls takes longer than a hosted job
    may run (six hours); one seed of it takes a third of that.
    """
    flow = _flow(REPO / "examples/ci/agentic-datacenter.yml")
    gate, result = flow["jobs"]["gate"], flow["jobs"]["result"]
    parts = str(gate["strategy"]["matrix"]["part"])
    assert "'[1, 2, 3]'" in parts and "17 2 1 * *" in parts
    assert {"track": "canary", "part": 2} in gate["strategy"]["matrix"]["exclude"]
    bench = next(str(s["run"]) for s in gate["steps"] if "bench run" in str(s.get("run", "")))
    assert "--first-seed $ADC_PART --seeds 1" in bench and "tier=standard" in bench
    for name in (s.get("with", {}).get("name", "") for s in gate["steps"]):
        assert not str(name).startswith("agentic-datacenter-stable-result"), "a part is no result"
    # The parts are checked to be all there and of one commit, then merged and recorded.
    script = "\n".join(str(s.get("run", "")) for s in result["steps"])
    assert "for part in 1 2 3" in script and "code_commit" in script
    assert 'git checkout -q "$ADC_COMMIT"' in script
    assert script.index("bench merge") < script.index("check.txt") < script.index("bench record")
    upload = next(s for s in result["steps"] if "upload-artifact" in str(s.get("uses", "")))
    assert upload["with"]["name"] == "agentic-datacenter-stable-result-${{ github.run_id }}"
    assert "if" not in upload, "with a part missing, no result is uploaded"
    assert "id-token" not in (result.get("permissions") or {})
    assert flow["jobs"]["attest"]["needs"] == ["gate", "result"]


def _tool(name: str) -> Any:
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, REPO / f"tools/{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_daily_run_is_short_named_apart_and_attested_and_runs_nothing_else() -> None:
    """The day under the seal (ADR 0067): its own schedule, name, job and attestation."""
    path = REPO / "examples/ci/agentic-datacenter.yml"
    flow, text = _flow(path), path.read_text(encoding="utf-8")
    on = flow.get("on", flow.get(True))
    crons = [c["cron"] for c in on["schedule"]]
    # Monday's schedule stays the first, and the daily one comes last.
    assert crons[0] == "17 4 * * 1" and crons[-1] == "47 5 * * *"
    assert on["workflow_dispatch"]["inputs"]["daily"]["type"] == "boolean"
    seals, days = _tool("weekly_seals"), _tool("seal_days")
    # Only a daily run is named as one, and the issuer knows it by that name.
    when = "(github.event.schedule == '47 5 * * *' || inputs.daily)"
    otherwise = "github.event.head_commit.message || github.event.pull_request.title"
    named = f"{when} && '{seals.DAILY_TITLE}' || {otherwise} || github.workflow"
    assert flow["run-name"] == "${{ " + named + " }}"
    jobs = flow["jobs"]
    assert jobs["gate"]["if"] == "${{ github.event.schedule != '47 5 * * *' && !inputs.daily }}"
    daily = jobs["daily"]
    assert daily["if"] == "${{ github.event.schedule == '47 5 * * *' || inputs.daily }}"
    assert daily["timeout-minutes"] <= 30 and daily["permissions"] == {"contents": "read"}
    script = "\n".join(str(s.get("run", "")) for s in daily["steps"])
    assert "daily run --pack ../daily/pack.json --whole-pack" in script
    assert "FETCH_HEAD:days/$day/public.json" in script and "daily validate" in script
    assert 'git checkout -q "$(cat ../daily/source_commit)"' in script
    assert "${{" not in script, "no value of the event reaches a shell"
    upload = next(s for s in daily["steps"] if "upload-artifact" in str(s.get("uses", "")))
    assert upload["with"]["name"] == f"{days.ARTIFACT_PREFIX}${{{{ github.run_id }}}}"
    # The weekly attestation's pattern does not take the day's report.
    weekly = jobs["attest"]["steps"][0]["with"]["pattern"]
    assert not upload["with"]["name"].startswith(weekly.split("*")[0])
    attest = jobs["attest-daily"]
    assert attest["needs"] == "daily"
    assert attest["steps"][0]["with"]["name"] == upload["with"]["name"]
    assert attest["steps"][1]["with"]["subject-path"] == "made/daily-run-*.json"
    assert "ADR 0067" in text
