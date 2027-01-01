"""The daily lifecycle is automated; credentials, participant code and signing are apart.

ADC-CSA-014 (the scheduled workflow and the participant example) and ADC-CSA-019
(isolation, pinned actions, no interpolation of untrusted values, licences).
"""

from __future__ import annotations

import re
from pathlib import Path
from types import ModuleType

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
DAILY = REPO / ".github/workflows/daily.yml"
EXAMPLE = REPO / "examples/ci/agentic-datacenter-daily.yml"


def _load(path: Path) -> dict:  # type: ignore[type-arg]
    data = yaml.safe_load(path.read_text())
    data["on"] = data.get("on", data.get(True))
    return data


@pytest.mark.req("ADC-CSA-014")
def test_the_daily_workflow_runs_every_day_and_records_by_itself() -> None:
    wf = _load(DAILY)
    # Two later tries: GitHub starts a scheduled run hours late, and the day must be
    # published before the participants' daily runs at 17:47 UTC.
    # A backlog of eight days at about 40 minutes each fits one run (2026-12-11 to -17).
    assert wf["jobs"]["record"]["timeout-minutes"] == 360
    assert wf["on"]["schedule"] == [
        {"cron": c} for c in ("17 2 * * *", "17 8 * * *", "17 14 * * *")
    ]
    steps = " ".join(str(s.get("run", "")) for s in wf["jobs"]["record"]["steps"])
    for needed in (
        "daily.py plan-check",
        "daily.py catch-up",
        "daily.py verify-registry",
        "git push origin HEAD:refs/heads/daily-registry",
        "daily.py pages",
    ):
        assert needed in steps
    assert wf["concurrency"] == {"group": "daily", "cancel-in-progress": False}


@pytest.mark.req("ADC-CSA-014")
def test_the_participant_example_resolves_each_day_by_itself() -> None:
    wf = _load(EXAMPLE)
    assert wf["on"]["schedule"] == [{"cron": "17 4 * * *"}]
    text = EXAMPLE.read_text()
    for needed in (
        "daily validate",
        "daily verify --manifest",
        "daily run --pack",
        "daily verify --pack",
        "exit 5",
    ):
        assert needed in text


@pytest.mark.req("ADC-CSA-019")
def test_permissions_are_least_and_attestation_is_apart() -> None:
    wf = _load(DAILY)
    assert wf["permissions"] == {"contents": "read"}
    assert wf["jobs"]["record"]["permissions"] == {"contents": "write"}
    attest = wf["jobs"]["attest"]
    assert attest["permissions"] == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
    }
    assert not any("run" in s for s in attest["steps"]), "the attest job runs no code"
    assert not any("checkout" in str(s.get("uses", "")) for s in attest["steps"])
    assert _load(EXAMPLE)["permissions"] == {"contents": "read"}


@pytest.mark.req("ADC-CSA-019")
@pytest.mark.parametrize("path", [DAILY, EXAMPLE])
def test_actions_are_pinned_and_no_untrusted_value_reaches_a_shell(path: Path) -> None:
    wf = _load(path)
    for job in wf["jobs"].values():
        for step in job["steps"]:
            uses = step.get("uses")
            if uses:
                assert re.search(r"@[0-9a-f]{40}$", uses), uses
            run = str(step.get("run", ""))
            assert "${{ inputs." not in run and "${{ github.event" not in run, run
            assert "continue-on-error" not in step


@pytest.mark.req("ADC-CSA-019")
def test_no_participant_code_runs_in_the_daily_workflow() -> None:
    text = DAILY.read_text()
    assert "ADC_GATE" not in text and "command_gate" not in text and "http_gate" not in text
    assert "secrets." not in text


@pytest.mark.req("ADC-CSA-019")
def test_the_new_dependency_is_named_with_its_licence() -> None:
    notices = (REPO / "THIRD_PARTY_NOTICES.md").read_text()
    for name in ("py_ecc", "eth-utils", "eth-typing", "eth-hash", "toolz", "cytoolz"):
        assert name in notices, name
    adr = (REPO / "docs/design/adr/0065-continuous-scenario-assurance.md").read_text()
    assert "py_ecc" in adr and "MIT" in adr


def _tool() -> ModuleType:
    import importlib.util

    spec = importlib.util.spec_from_file_location("daily_tool", REPO / "tools/daily.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.req("ADC-CSA-014")
def test_each_run_checks_again_only_what_it_recorded_and_fits_its_time(tmp_path: Path) -> None:
    """Measured: a day takes about 32 minutes on four cores, a recount about 8.5 (ADR 0065).

    Checking every record again on every run would outgrow the job's time within days,
    so the scheduled run checks the records it changed; ``verify-registry`` without
    ``--changed`` checks them all, for an audit.
    """
    import subprocess

    wf = _load(DAILY)
    record = wf["jobs"]["record"]
    steps = " ".join(str(s.get("run", "")) for s in record["steps"])
    assert "daily.py verify-registry --registry registry --changed" in steps
    assert wf["on"]["workflow_dispatch"]["inputs"]["max"]["default"] == "1"
    assert "inputs.max || '1'" in DAILY.read_text()
    assert record["timeout-minutes"] >= 60 * 2

    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    old = tmp_path / "days/2026-12-05/public.json"
    old.parent.mkdir(parents=True)
    old.write_text("{}")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "r"], check=True)
    tool = _tool()
    assert tool.changed_records(tmp_path) == set()
    new = tmp_path / "days/2026-12-06/public.json"
    new.parent.mkdir(parents=True)
    new.write_text("{}")
    old.write_text('{"status": "PASS"}')
    (tmp_path / "attempts.jsonl").write_text("{}\n")
    assert tool.changed_records(tmp_path) == {("2026-12-05", "public"), ("2026-12-06", "public")}
    fresh = tmp_path / "fresh"
    (fresh / "days/2026-12-07").mkdir(parents=True)
    (fresh / "days/2026-12-07/public.json").write_text("{}")
    subprocess.run(["git", "-C", str(fresh), "init", "-q"], check=True)
    assert tool.changed_records(fresh) == {("2026-12-07", "public")}


@pytest.mark.req("ADC-CSA-015")
def test_nothing_is_kept_when_the_records_do_not_check_again() -> None:
    record = _load(DAILY)["jobs"]["record"]
    steps = {s.get("id"): s for s in record["steps"] if s.get("id")}
    assert "verify-registry" in steps["verify"]["run"]
    assert "steps.verify.outcome != 'failure'" in steps["keep"]["if"]
    # A tree that is not its plan's still records its days as INCOMPLETE, with the reason.
    catch_up = next(s for s in record["steps"] if "catch-up" in str(s.get("run", "")))
    assert "steps.registry.outcome == 'success'" in catch_up["if"]
    assert "steps.sync.outcome == 'success'" in steps["registry"]["if"]


@pytest.mark.req("ADC-CSA-007")
def test_a_pull_request_that_changes_the_generators_inputs_is_told_so() -> None:
    pr = _load(REPO / ".github/workflows/pr.yml")
    runs = [str(s.get("run", "")) for s in pr["jobs"]["static"]["steps"]]
    assert any("tools/daily.py plan-check" in r for r in runs)


@pytest.mark.req("ADC-CSA-021")
def test_the_nightly_sweep_starts_only_the_shards_it_runs() -> None:
    sweep = _load(REPO / ".github/workflows/daily-sweep.yml")["jobs"]["sweep"]
    shards = str(sweep["strategy"]["matrix"]["shard"])
    assert "workflow_dispatch" in shards and "fromJSON" in shards
    assert not any("matrix.shard == 0" in str(s.get("if", "")) for s in sweep["steps"])


@pytest.mark.req("ADC-CSA-017")
def test_the_participant_example_takes_the_pack_from_its_manifest_at_its_commit() -> None:
    text = EXAMPLE.read_text()
    assert "packs/" not in text, "the pack is the manifest's own, not a second file"
    assert 'manifest["pack"]' in text
    assert "source_commit" in text and 'git checkout -q "$SOURCE_COMMIT"' in text
    assert "[0-9a-f]{40}" in text, "the commit is checked before it is checked out"
    wf = _load(EXAMPLE)
    repo = "agentic-datacenter/agentic-datacenter"
    adc = next(
        s for s in wf["jobs"]["daily"]["steps"] if s.get("with", {}).get("repository") == repo
    )
    assert adc["with"]["ref"] == "main"
