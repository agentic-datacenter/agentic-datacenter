"""A result is read from the system's own attested run, checked again, and only then proposed.

tools/fetch_results.py is given a stand-in GitHub serving one run and its artifact.
It reads only the benchmark's files from the artifact, checks them as every published
result is checked, and proposes the result; one that does not check out is not
proposed and the registration is told why.
"""

from __future__ import annotations

import importlib.util
import io
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "results/remora/benchmark-v1.7-statements-only"
RUN = 7001
SHA = "b" * 40
pytestmark = pytest.mark.req("ADC-INT-017")
sys.path.insert(0, str(REPO / "tools"))
_spec = importlib.util.spec_from_file_location("fetch_results", REPO / "tools/fetch_results.py")
assert _spec and _spec.loader
fetch = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fetch)

ENTRY = """# Written by hand, with a comment that is kept.
id: acme
name: Acme
gate: remora_governed
version: {sha}
connection: http_gate
relation: benchmark_authors
provides: [decisions]
enrolled:
  issue: https://github.com/agentic-datacenter/agentic-datacenter/issues/500
  date: 2026-12-01
  listing_consent: true
ci:
  repository: acme/gate
  workflow: agentic-datacenter.yml
results: []
findings: []
"""


def _zip(extra: dict[str, bytes] | None = None, drop: str = "") -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for path in SOURCE.iterdir():
            if path.name != drop:
                archive.writestr(f"bench/{path.name}", path.read_bytes())
        for name, body in (extra or {}).items():
            archive.writestr(name, body)
    return data.getvalue()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    shutil.copytree(REPO / "docs/bench/versions", tmp_path / "docs/bench/versions")
    shutil.copytree(REPO / "results/canonical", tmp_path / "results/canonical")
    (tmp_path / "docs/bench/participants").mkdir()
    entry = tmp_path / "docs/bench/participants/acme.yaml"
    entry.write_text(ENTRY.format(sha=SHA))
    seen: dict[str, Any] = {"root": tmp_path, "entry": entry, "zip": _zip(), "proposed": [],
                            "told": [], "attested": True}  # fmt: skip

    def get(url: str) -> Any:
        if url.endswith("/comments?per_page=100"):
            return []
        if "/workflows/" in url:
            return {
                "workflow_runs": [
                    {"id": RUN, "head_sha": SHA, "created_at": "2026-12-01T02:17:00Z"}
                ]
            }
        if url.endswith(f"/runs/{RUN}/artifacts"):
            name = f"agentic-datacenter-stable-result-{RUN}"
            one = {"name": name, "size_in_bytes": 1000, "archive_download_url": "https://z"}
            return {"artifacts": [one]}
        raise AssertionError(url)

    def request(method: str, url: str, body: Any = None) -> bytes:
        if method == "GET" and url == "https://z":
            return bytes(seen["zip"])
        if method == "POST" and url.endswith("/comments"):
            seen["told"].append(body["body"])
            return b"{}"
        raise AssertionError(url)

    def verify(path: Path, repository: str) -> list[dict[str, Any]]:
        assert repository == "acme/gate"
        cert = {"runInvocationURI": f"https://github.com/acme/gate/actions/runs/{RUN}/attempts/1",
                "sourceRepositoryDigest": SHA,
                "buildSignerURI": "https://github.com/acme/gate/.github/workflows/"
                                  "agentic-datacenter.yml@refs/heads/main"}  # fmt: skip
        return (
            [{"verificationResult": {"signature": {"certificate": cert}}}]
            if seen["attested"]
            else []
        )

    def propose(repo: Path, branch: str, paths: Any, title: str, body: str, dry: bool) -> str:
        seen["proposed"].append(branch)
        return "https://github.com/x/pull/9"

    monkeypatch.setattr(fetch.github_api, "get", get)
    monkeypatch.setattr(fetch.github_api, "request", request)
    monkeypatch.setattr(fetch.github_api, "propose", propose)
    monkeypatch.setattr(fetch.check_results, "_gh_verify", verify)
    monkeypatch.setattr(
        fetch.check_results.attestation, "__defaults__", (fetch.check_results.REPO, verify, None)
    )
    monkeypatch.setattr(fetch.subprocess, "run", lambda *a, **k: None)
    return seen


def test_a_result_that_checks_out_is_proposed_with_its_files_and_entry(world: dict) -> None:
    assert fetch.sync(world["root"]) == [f"acme: run {RUN} proposed: https://github.com/x/pull/9"]
    assert world["proposed"] == [f"results/acme-{RUN}"]
    folder = world["root"] / f"results/acme/run-{RUN}"
    assert sorted(p.name for p in folder.iterdir()) == sorted(p.name for p in SOURCE.iterdir())
    text = world["entry"].read_text()
    assert text.startswith("# Written by hand, with a comment that is kept.")
    result = yaml.safe_load(text)["results"][0]
    assert result == {
        "card": f"results/acme/run-{RUN}/result_card.json",
        "agentic_datacenter": "benchmark-v1.7",
        "kind": "attested",
        "run": f"https://github.com/acme/gate/actions/runs/{RUN}",
        "made": "2026-12-01",
        "version": SHA,
    }
    assert fetch.candidates(yaml.safe_load(text)) == [], "a result listed is not read again"


def test_only_the_benchmarks_files_are_read_from_an_artifact(world: dict) -> None:
    world["zip"] = _zip({"bench/../../evil.sh": b"x", "weekly/run.sh": b"x"})
    fetch.sync(world["root"])
    assert not (world["root"] / "evil.sh").exists()
    names = {p.name for p in (world["root"] / f"results/acme/run-{RUN}").iterdir()}
    assert names <= set(fetch.FILES)


@pytest.mark.parametrize(
    ("change", "why"),
    [("unattested", "no attestation"), ("tampered", "does not match"), ("no_card", "holds no")],
)
def test_a_result_that_does_not_check_out_is_not_proposed_and_its_issue_is_told(
    world: dict, change: str, why: str
) -> None:
    if change == "unattested":
        world["attested"] = False
    elif change == "tampered":
        card = (
            (SOURCE / "result_card.json")
            .read_bytes()
            .replace(b'"remora_governed"', b'"remora_governed" ', 1)
        )
        world["zip"] = _zip({"bench/result_card.json": card}, drop="result_card.json")
    else:
        world["zip"] = _zip(drop="result_card.json")
    lines = fetch.sync(world["root"])
    assert "not taken" in lines[0] and world["proposed"] == []
    assert why in world["told"][0] and "results:" not in world["entry"].read_text().replace(
        "results: []", ""
    )
    assert not (world["root"] / f"results/acme/run-{RUN}").exists()
