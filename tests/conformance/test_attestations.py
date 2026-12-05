"""Releases and result cards are attested where the workflow runs (ADR 0025)."""

from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((REPO / ".github/workflows").glob("*.yml"))
#: The daily records are attested by a job of their own that runs no code of this
#: repository, apart from the job that computes them (ADR 0065).
ATTESTING = {("release", "build"), ("bench-runner", "bench"), ("daily", "attest")}
SIGNING = {"contents": "read", "id-token": "write", "attestations": "write"}
PUBLIC_ONLY = "${{ !github.event.repository.private }}"


def job(workflow: str, name: str) -> dict[str, Any]:
    data = yaml.safe_load((REPO / f".github/workflows/{workflow}.yml").read_text("utf-8"))
    return data["jobs"][name]  # type: ignore[no-any-return]


def attests(step: dict[str, Any]) -> bool:
    return str(step.get("uses", "")).startswith("actions/attest@")


#: The one job that publishes the documentation site: Pages asks for an identity
#: token of the run, and nothing in that job attests or reads the repository.
PUBLISHING = {("docs", "deploy"): {"pages": "write", "id-token": "write"}}


PROPOSING = {("enroll", "enroll"), ("results", "fetch")}
#: The jobs that write records, each to its own registry branch and to nothing else.
RECORDING = {("weekly", "record"): "weekly-registry", ("daily", "record"): "daily-registry"}
#: Jobs that read the runs of this repository and their artifacts, and nothing more: the
#: plan of a pull request's checks finds the main branch's newest run that passed, and
#: traceability reads its requirement reports (tools/ci_select.py).
READING = {("pr", "plan"), ("pr", "traceability")}


def test_only_the_attesting_jobs_may_ask_for_a_signing_identity() -> None:
    for path in WORKFLOWS:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name, body in data["jobs"].items():
            if (path.stem, name) in PUBLISHING:
                assert body.get("permissions") == PUBLISHING[(path.stem, name)], name
                assert not any(attests(s) for s in body["steps"])
                assert [s.get("uses", "").split("@")[0] for s in body["steps"]] == [
                    "actions/deploy-pages"
                ]
                continue
            if (path.stem, name) in RECORDING:
                # A job that writes records to its registry branch, and nothing else. It
                # asks for no signing identity and pushes to no other ref (ADR 0053, 0065).
                branch = RECORDING[(path.stem, name)]
                # The weekly one also comments on registration issues: the notice before
                # a seal turns (ADR 0066). Nothing else may be added.
                extra = {"issues": "write"} if (path.stem, name) == ("weekly", "record") else {}
                assert body.get("permissions") == {"contents": "write", **extra}
                pushes = [s["run"] for s in body["steps"] if "git push" in str(s.get("run", ""))]
                assert pushes and all(f"HEAD:refs/heads/{branch}" in p for p in pushes)
                assert all(p.count("git push") == 1 for p in pushes)
                assert not any(attests(s) for s in body["steps"])
                continue
            if (path.stem, name) in READING:
                assert body.get("permissions") == {"contents": "read", "actions": "read"}, name
                assert not any(attests(s) for s in body["steps"])
                assert not any("git push" in str(s.get("run", "")) for s in body["steps"])
                continue
            if (path.stem, name) in PROPOSING:
                # The two jobs that propose: an entry from a registration, a result from a
                # system's own run. Each pushes only a branch of its own, through
                # tools/github_api.propose, and opens a pull request; never main, never a
                # signing identity, and no step of theirs runs git push itself.
                assert body.get("permissions") == {
                    "contents": "write", "pull-requests": "write",
                    "issues": "write", "actions": "write",
                }  # fmt: skip
                assert not any(attests(s) for s in body["steps"])
                assert not any("git push" in str(s.get("run", "")) for s in body["steps"])
                continue
            wanted = SIGNING if (path.stem, name) in ATTESTING else None
            assert body.get("permissions") == wanted, (path.name, name)
            assert any(attests(s) for s in body["steps"]) == (wanted is not None), path.name


def test_an_attestation_is_made_on_a_public_repository_only() -> None:
    """A private repository of a personal account cannot store one; the step would fail."""
    for workflow, name in ATTESTING:
        steps = [s for s in job(workflow, name)["steps"] if attests(s)]
        assert steps and all(s.get("if") == PUBLIC_ONLY for s in steps), workflow


def test_a_release_attests_every_distribution_and_its_bill_of_materials() -> None:
    steps = job("release", "build")["steps"]
    runs = [s.get("run", "") for s in steps]
    sbom = [i for i, r in enumerate(runs) if "uv export" in r and "cyclonedx1.5" in r]
    assert sbom and "--frozen" in runs[sbom[0]] and "dist/sbom.cdx.json" in runs[sbom[0]]
    checked = [i for i, r in enumerate(runs) if "tools/check_dist_licences.py" in r][0]
    provenance, materials = [i for i, s in enumerate(steps) if attests(s)]
    upload = [i for i, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))][0]
    assert checked < sbom[0] < provenance < materials < upload
    for index in (provenance, materials):
        subject = steps[index]["with"]["subject-path"]
        assert "dist/*.whl" in subject and "dist/*.tar.gz" in subject
    assert "sbom-path" not in steps[provenance]["with"]
    assert steps[materials]["with"]["sbom-path"] == "dist/sbom.cdx.json"


def test_the_benchmark_runner_records_what_it_made_and_attests_the_record() -> None:
    steps = job("bench-runner", "bench")["steps"]
    runs = [s.get("run", "") for s in steps]
    checked = [i for i, r in enumerate(runs) if "bench check" in r][0]
    recorded = [i for i, r in enumerate(runs) if 'bench record "$OUT"' in r][0]
    (attested,) = [i for i, s in enumerate(steps) if attests(s)]
    kept = [i for i, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))][0]
    assert checked < recorded < attested < kept
    assert steps[attested]["with"]["subject-path"] == "${{ env.OUT }}/provenance.json"


def test_a_proposal_pushes_only_a_branch_of_its_own() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("github_api", REPO / "tools/github_api.py")
    assert spec and spec.loader
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    for branch in ("main", "refs/heads/main", "weekly-registry", "enroll/../main", "x"):
        with pytest.raises(ValueError):
            api.propose(REPO, branch, ["docs"], "t", "b")
