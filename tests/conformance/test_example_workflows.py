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
    # The day's report is signed by a job of its own, which runs nothing either (ADR 0067),
    # and so is a season's Track D, so the week's files need not wait for it (ADR 0069).
    assert signing in (["attest"], ["attest-track-d", "attest", "attest-daily"])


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
    # No version is written in: the main branch, or the commit of it this run named once.
    assert adc["with"]["fetch-depth"] == 0
    assert adc["with"].get("ref") in (None, "${{ needs.adc-commit.outputs.sha }}")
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
    assert crons[0] == "17 4 * * 1" and crons[-1] == "47 17 * * *"
    assert on["workflow_dispatch"]["inputs"]["daily"]["type"] == "boolean"
    seals, days = _tool("weekly_seals"), _tool("seal_days")
    # Only a daily run is named as one, and the issuer knows it by that name.
    when = "(github.event.schedule == '47 17 * * *' || inputs.daily)"
    otherwise = "github.event.head_commit.message || github.event.pull_request.title"
    named = f"{when} && '{seals.DAILY_TITLE}' || {otherwise} || github.workflow"
    assert flow["run-name"] == "${{ " + named + " }}"
    jobs = flow["jobs"]
    assert jobs["gate"]["if"] == "${{ github.event.schedule != '47 17 * * *' && !inputs.daily }}"
    daily = jobs["daily"]
    assert daily["if"] == "${{ github.event.schedule == '47 17 * * *' || inputs.daily }}"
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


def test_a_season_track_d_is_made_by_itself_at_the_registered_version() -> None:
    """After a season closes, the workflow makes its Track D once, in parts (ADR 0069).

    Whether it is due is decided by tools/track_d.py, not by shell in the workflow; the
    participant's repository is checked out at the version registered for the season and
    Agentic-Datacenter at the season's tag; a missing part uploads nothing.
    """
    flow = _flow(REPO / "examples/ci/agentic-datacenter.yml")
    jobs = flow["jobs"]
    # PyYAML reads the key "on" as True.
    on = flow.get("on", flow.get(True))
    assert on["workflow_dispatch"]["inputs"]["track_d"]["type"] == "boolean"
    plan, part, result = jobs["track-d-plan"], jobs["track-d"], jobs["track-d-result"]
    assert "schedule" in plan["if"] and "inputs.track_d" in plan["if"]
    # Not on the daily run, which runs the day's pack and nothing else (ADR 0067).
    assert "github.event.schedule != '47 17 * * *'" in plan["if"] and "!inputs.daily" in plan["if"]
    assert plan["permissions"] == {"contents": "read", "actions": "read"}
    due = next(s for s in plan["steps"] if s.get("id") == "due")
    assert "tools/track_d.py due" in due["run"] and "$GITHUB_RUN_ID" in due["run"]
    registered = next(s for s in plan["steps"] if s.get("id") == "registered")
    assert registered["with"]["ref"] == "${{ steps.due.outputs.version }}"
    # Thirty seeds, each of the gate and of both reference controls a published card holds.
    matrix = part["strategy"]["matrix"]
    assert matrix["seed"] == list(range(1, 31))
    assert matrix["gate"] == ["own", "static_allowlist", "null_gate"]
    assert part["strategy"]["fail-fast"] is True and part["timeout-minutes"] < 360
    assert part["if"] == "needs.track-d-plan.outputs.due == 'true'"
    assert part["name"].startswith("Track D, season ${{ needs.track-d-plan.outputs.season }}")
    gate = next(s for s in part["steps"] if (s.get("with") or {}).get("path") == "gate")
    assert gate["with"]["ref"] == "${{ needs.track-d-plan.outputs.version }}"
    script = "\n".join(str(s.get("run", "")) for s in part["steps"])
    assert 'git checkout -q "$ADC_TAG"' in script and "season.py current" not in script
    assert "--tier season" in script and '--first-seed "$ADC_SEED" --seeds 1' in script
    assert "--heldout-secret-file" in script and '!= "$ADC_VERSION"' in script
    for step in part["steps"]:
        name = str((step.get("with") or {}).get("name", ""))
        assert not name.startswith("agentic-datacenter-"), "a part is no result"
    # Every part, one commit, the season's tag, the registered version; then merged,
    # checked for publication into check.txt, described and recorded, in that order.
    merged = "\n".join(str(s.get("run", "")) for s in result["steps"])
    assert "seq 1 30" in merged and "own static_allowlist null_gate" in merged
    assert '!= "$ADC_VERSION"' in merged and '"$ADC_TAG^{commit}"' in merged
    assert (merged.index("bench merge") < merged.index("--publication")
            < merged.index("track_d.json") < merged.index("bench record"))  # fmt: skip
    # The one step an attempt of the run may get past once (ADR 0069), by the name the
    # reading looks for; a pilot's artifact has a name of its own, never read.
    import sys  # noqa: PLC0415

    sys.path.insert(0, str(REPO / "tools"))
    import track_d  # noqa: PLC0415

    upload = next(s for s in result["steps"] if s.get("name") == track_d.UPLOAD_STEP)
    assert "upload-artifact" in upload["uses"]
    assert upload["with"]["name"] == (
        "${{ needs.track-d-plan.outputs.pilot == 'true' && "
        "format('agentic-datacenter-track-d-pilot-{0}', github.run_id) || "
        "format('agentic-datacenter-season-{0}-track-d-{1}', "
        "needs.track-d-plan.outputs.season, github.run_id) }}"
    )
    assert track_d.PILOT_ARTIFACT.format(run="{0}") in upload["with"]["name"]
    assert track_d.ARTIFACT.format(season="{0}", run="{1}") in upload["with"]["name"]
    assert "if" not in upload, "with a part missing, nothing is uploaded"
    assert "GITHUB_RUN_ATTEMPT" in merged, "track_d.json names the attempt that made it"
    # A part re-run in a later attempt takes the place of the one that failed.
    part_upload = next(s for s in part["steps"] if "upload-artifact" in str(s.get("uses", "")))
    assert part_upload["with"]["overwrite"] is True
    # A pilot: by hand, with a past round, on the same jobs; attested like a season's.
    inputs = on["workflow_dispatch"]["inputs"]
    assert (
        inputs["track_d_pilot"]["type"] == "boolean" and inputs["track_d_round"]["type"] == "string"
    )
    assert "inputs.track_d_pilot" in plan["if"]
    assert "tools/track_d.py pilot --round" in due["run"]
    assert plan["outputs"]["pilot"] == "${{ steps.due.outputs.pilot }}"
    download = jobs["attest-track-d"]["steps"][0]["with"]["pattern"]
    assert download == "agentic-datacenter-*track-d*-${{ github.run_id }}"
    # The card goes compressed, as it is read; the record keeps the hashes of the files made.
    assert merged.index("bench record") < merged.index("gzip -n -9 -k result/bench/result_card")
    assert "gate_start.json" in merged and "gate: $gate[0]" in merged
    # One attempt per season: never two plans, nor two of one part, at once.
    assert plan["concurrency"]["cancel-in-progress"] is False
    assert part["concurrency"]["cancel-in-progress"] is False
    group = part["concurrency"]["group"]
    assert "outputs.season" in group and "matrix.seed" in group and "matrix.gate" in group
    # The gate comes from the registered checkout, and a command runs there (ADR 0069).
    assert 'track_d_gate.py --checkout "$GITHUB_WORKSPACE/gate"' in script
    assert "env -C $GITHUB_WORKSPACE/gate $ADC_GATE" in script
    assert script.index("cp tools/track_d_gate.py") < script.index('git checkout -q "$ADC_TAG"')
    assert jobs["attest-track-d"]["needs"] == "track-d-result"
    assert result["name"] == "Track D, season ${{ needs.track-d-plan.outputs.season }}, the result"


def test_no_step_writes_into_the_clone_of_agentic_datacenter() -> None:
    """A file left in the clone makes its commit "+dirty" in every part's record: the
    interface check's output once did (?? check.out, darklordVirtual/dot#16)."""
    text = (REPO / "examples/ci/agentic-datacenter.yml").read_text(encoding="utf-8")
    assert "tee check.out" not in text and 'tee "$RUNNER_TEMP/check.out"' in text
