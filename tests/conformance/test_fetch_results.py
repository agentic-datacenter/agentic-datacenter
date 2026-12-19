"""A result is read from the system's own attested run, checked again, and only then proposed.

tools/fetch_results.py is given a stand-in GitHub serving one run and its artifact.
It reads only the benchmark's files from the artifact, checks them as every published
result is checked, and proposes the result; one that does not check out is not
proposed and the registration is told why.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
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


def _run(run_id: int, number: int, created: str = "2026-12-01T02:17:00Z",
         event: str = "schedule", branch: str = "main") -> dict[str, Any]:  # fmt: skip
    return {"id": run_id, "run_number": number, "head_sha": SHA, "created_at": created,
            "event": event, "head_branch": branch, "status": "completed",
            "conclusion": "success"}  # fmt: skip


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    # The runs here are made up from 2026-11-20; the date a run counts from has its own test.
    monkeypatch.setattr(fetch, "RESULTS_FROM", "2026-11-01T00:00:00Z")
    shutil.copytree(REPO / "docs/bench/versions", tmp_path / "docs/bench/versions")
    (tmp_path / "docs/bench/participants").mkdir()
    entry = tmp_path / "docs/bench/participants/acme.yaml"
    entry.write_text(ENTRY.format(sha=SHA))
    seen: dict[str, Any] = {"root": tmp_path, "entry": entry, "zip": _zip(), "proposed": [],
                            "told": [], "attested": True,
                            "runs": [_run(RUN, 7)]}  # fmt: skip

    def get(url: str) -> Any:
        if url.endswith("/comments?per_page=100"):
            return []
        if "/workflows/" in url:
            page = int(url.split("&page=")[1].split("&")[0]) if "&page=" in url else 1
            return {"workflow_runs": seen["runs"] if page == 1 else []}
        if "/actions/artifacts?" in url:
            return {"artifacts": []}  # the listing: each run is then asked by itself
        if url.endswith("/artifacts"):
            run = int(url.rsplit("/", 2)[1])
            name = f"agentic-datacenter-stable-result-{run}"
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
                "sourceRepositoryDigest": SHA}  # fmt: skip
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
        fetch.check_results.attestation, "__defaults__", (fetch.check_results.REPO, verify)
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
        "counted": {"month": "2026-12", "run_number": 7, "result_runs_in_month": 1},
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


# --- Audit: no picking the best run ---------------------------------------------------


def test_the_first_result_run_of_the_month_counts_and_a_later_one_never_replaces_it(
    world: dict,
) -> None:
    """A system could start its result run again until the figures pleased it."""
    later = RUN + 1
    world["runs"] = [_run(later, 8, "2026-12-03T09:00:00Z", "workflow_dispatch"), _run(RUN, 7)]
    assert fetch.sync(world["root"]) == [f"acme: run {RUN} proposed: https://github.com/x/pull/9"]
    result = yaml.safe_load(world["entry"].read_text())["results"][0]
    assert result["counted"] == {"month": "2026-12", "run_number": 7, "result_runs_in_month": 2}
    assert fetch.candidates(yaml.safe_load(world["entry"].read_text())) == [], (
        "the month's run is listed: the later run is never read"
    )


def test_no_result_run_before_the_workflow_could_make_one_counts(
    world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before #187 no participant's result run fitted a hosted job, so none could count.

    The month's run is then the first from 2026-12-03, a run started by hand as well.
    """
    monkeypatch.setattr(fetch, "RESULTS_FROM", "2026-12-03T00:00:00Z")
    first = _run(RUN - 1, 7)  # 1 December: refused by any check, and not the month's run
    world["runs"] = [_run(RUN, 8, "2026-12-09T14:00:00Z", "workflow_dispatch"), first]
    assert fetch.sync(world["root"]) == [f"acme: run {RUN} proposed: https://github.com/x/pull/9"]
    result = yaml.safe_load(world["entry"].read_text())["results"][0]
    assert result["counted"] == {"month": "2026-12", "run_number": 8, "result_runs_in_month": 1}
    world["runs"] = [first]
    assert fetch.candidates(yaml.safe_load(ENTRY.format(sha=SHA))) == []


def test_a_run_of_another_branch_or_event_does_not_count(world: dict) -> None:
    world["runs"] = [_run(RUN + 5, 9, "2026-12-02T09:00:00Z", "push", "try"), _run(RUN, 7)]
    assert fetch.sync(world["root"])[0].endswith("proposed: https://github.com/x/pull/9")


def test_a_deleted_run_before_the_one_that_counts_refuses_the_month(world: dict) -> None:
    world["runs"] = [_run(RUN, 7), _run(RUN - 9, 5, "2026-11-20T02:00:00Z")]
    lines = fetch.sync(world["root"])
    assert "not taken" in lines[0] and world["proposed"] == []
    assert "run 6" in world["told"][0] and "missing" in world["told"][0]


def test_two_attested_results_of_one_month_are_refused() -> None:
    import importlib.util as util

    spec = util.spec_from_file_location("check_results", REPO / "tools/check_results.py")
    assert spec and spec.loader
    check = util.module_from_spec(spec)
    spec.loader.exec_module(check)
    one = {"kind": "attested", "agentic_datacenter": "benchmark-v1.9",
           "run": "https://github.com/acme/gate/actions/runs/1",
           "counted": {"month": "2027-01", "run_number": 3, "result_runs_in_month": 2}}  # fmt: skip
    counted = {"month": "2027-01", "run_number": 4, "result_runs_in_month": 2}
    other = one | {"run": "https://github.com/acme/gate/actions/runs/2", "counted": counted}
    assert check.counted_problems([one]) == [[]]
    assert all(found for found in check.counted_problems([one, other]))
    uncounted = {k: v for k, v in one.items() if k != "counted"}
    assert check.counted_problems([uncounted])[0], "a participant's result says which run counted"
    here = uncounted | {
        "run": "https://github.com/agentic-datacenter/agentic-datacenter/actions/runs/1"
    }
    assert check.counted_problems([here]) == [[]], "this project's own runs are not monthly"


def test_an_entry_that_names_its_branch_counts_runs_of_that_branch_only(world: dict) -> None:
    entry = yaml.safe_load(world["entry"].read_text())
    entry["ci"]["branch"] = "master"
    assert fetch.candidates(entry) == [], "a run on main does not count for master"
    world["runs"] = [_run(RUN, 7, branch="master")]
    assert [c["run"]["id"] for c in fetch.candidates(entry)] == [RUN]


def test_a_proposed_result_brings_its_summary_and_every_page_made_from_it(
    world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The system's page and the report of the run are in the same proposal as the result."""
    ran: list[str] = []
    paths: list[Any] = []

    def propose(repo: Path, branch: str, given: Any, *rest: Any) -> str:
        paths.append(given)
        return "https://github.com/x/pull/1"

    monkeypatch.setattr(fetch.subprocess, "run", lambda args, **k: ran.append(args[-1]))
    monkeypatch.setattr(fetch.github_api, "propose", propose)
    assert fetch.sync(world["root"])[0].endswith("proposed: https://github.com/x/pull/1")
    assert [Path(r).name for r in ran] == ["participants.py", "reports.py"]
    assert {"docs/bench/participants", "docs/bench/results"} <= set(paths[0])
    summary = world["root"] / f"docs/bench/participants/acme/runs/run-{RUN}.json"
    assert json.loads(summary.read_text())["runs"] > 0


def test_a_run_kept_for_information_is_never_read_as_a_result(world: dict) -> None:
    """A run in the entry's reports is not a result: not listed, not counted, not checked."""
    import check_results

    entry = world["entry"]
    entry.write_text(
        entry.read_text() + "reports:\n  - kind: first_run\n"
        f"    summary: docs/bench/participants/acme/runs/first-run-{RUN}.json\n"
        "    agentic_datacenter: benchmark-v1.7\n"
        f"    run: https://github.com/acme/gate/actions/runs/{RUN}\n"
        "    made: '2026-12-01'\n"
    )
    read = yaml.safe_load(entry.read_text())
    assert fetch.candidates(read), "the month's run is read as if the report were not there"
    assert check_results.results(entry.parent) == []


def test_an_entry_with_no_result_to_read_is_told_why(
    world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ "no new result to read" said nothing about why; each entry now says its reason."""
    monkeypatch.setattr(fetch, "RESULTS_FROM", "2026-12-03T00:00:00Z")
    world["runs"] = [_run(RUN - 1, 7)]  # 1 December only: before results could count
    (said,) = fetch.sync(world["root"])
    assert said.startswith("acme: no result to read: no scheduled or started run on main")
    assert "since 2026-12-03" in said and "result" in said
    # Runs that count, none with a result artifact.
    world["runs"] = [_run(RUN, 8, "2026-12-09T14:00:00Z", "workflow_dispatch")]
    get = fetch.github_api.get
    monkeypatch.setattr(fetch.github_api, "get", lambda url: {"artifacts": []}
                        if url.endswith("/artifacts") else get(url))  # fmt: skip
    (said,) = fetch.sync(world["root"])
    assert "1 run on main since 2026-12-03, none with a result artifact" in said


def _entry(**ci: Any) -> dict[str, Any]:
    entry = yaml.safe_load(ENTRY.format(sha=SHA))
    entry["ci"] = {**entry["ci"], **ci}
    return entry


def test_a_run_under_way_is_named_and_no_new_run_is_asked_for(
    world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A participant whose run is queued or running is not told to start one (dot#25)."""
    monkeypatch.setattr(fetch, "RESULTS_FROM", "2026-12-03T00:00:00Z")
    for status in ("queued", "in_progress"):
        run = {**_run(RUN, 8, "2026-12-09T14:00:00Z", "workflow_dispatch"), "status": status}
        said = fetch.why_none(_entry(), [run])
        assert "under way" in said and f"/actions/runs/{RUN}" in said, said
        assert "start one" not in said and "Run workflow" not in said
    # Control: no run at all still says how to start one.
    assert "Run workflow with result" in fetch.why_none(_entry(), [])


def test_listed_already_only_when_the_run_is_listed(world: dict) -> None:
    """Selection and explanation read the same runs; "listed" rests on the entry (dot#25)."""
    run = _run(RUN, 8, "2026-12-09T14:00:00Z", "workflow_dispatch")
    said = fetch.why_none(_entry(), [run])
    assert "listed already" not in said and f"run {RUN}" in said
    listed = {**_entry(), "results": [{"run": f"https://github.com/acme/gate/actions/runs/{RUN}"}]}
    assert "listed already" in fetch.why_none(listed, [run])


def test_a_verifier_is_told_of_the_verifier_workflow_and_artifact(
    world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An offline verifier is not sent to the gate workflow (dot#25)."""
    monkeypatch.setattr(fetch, "RESULTS_FROM", "2026-12-03T00:00:00Z")
    get = fetch.github_api.get
    monkeypatch.setattr(fetch.github_api, "get", lambda url: {"artifacts": []}
                        if url.endswith("/artifacts") else get(url))  # fmt: skip
    run = _run(RUN, 8, "2026-12-09T14:00:00Z", "workflow_dispatch")
    verifier = {**_entry(workflow="agentic-datacenter-verifier.yml"),
                "provides": ["verification"], "connection": "offline_verification"}  # fmt: skip
    said = fetch.why_none(verifier, [run])
    assert fetch.VERIFY_ARTIFACT in said and "agentic-datacenter-verifier.yml" in said
    assert "examples/ci/agentic-datacenter.yml" not in said
    gate = fetch.why_none(_entry(), [run])
    assert fetch.ARTIFACT in gate and "examples/ci/agentic-datacenter.yml" in gate


def test_a_run_under_way_is_named_beside_an_older_run_without_a_result(
    world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mixed: a finished run made no result and a newer one is running (dot#26)."""
    monkeypatch.setattr(fetch, "RESULTS_FROM", "2026-12-03T00:00:00Z")
    get = fetch.github_api.get
    monkeypatch.setattr(fetch.github_api, "get", lambda url: {"artifacts": []}
                        if url.endswith("/artifacts") else get(url))  # fmt: skip
    older = _run(RUN, 8, "2026-12-09T14:00:00Z", "workflow_dispatch")
    newer = {**_run(RUN + 1, 9, "2026-12-10T14:00:00Z", "workflow_dispatch"),
             "status": "in_progress"}  # fmt: skip
    said = fetch.why_none(_entry(), [newer, older])
    assert "under way" in said and f"/actions/runs/{RUN + 1}" in said, said
    assert "start one" not in said


def test_selection_and_explanation_read_each_artifact_list_once(
    world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One snapshot: an artifact that appears between two readings cannot split them (dot#26)."""
    monkeypatch.setattr(fetch, "RESULTS_FROM", "2026-12-03T00:00:00Z")
    world["runs"] = [_run(RUN, 8, "2026-12-09T14:00:00Z", "workflow_dispatch")]
    asked: list[str] = []
    get = fetch.github_api.get

    def counting(url: str) -> Any:
        if url.endswith("/artifacts"):
            asked.append(url)
            return {"artifacts": []} if len(asked) == 1 else get(url)
        return get(url)

    monkeypatch.setattr(fetch.github_api, "get", counting)
    (said,) = fetch.sync(world["root"])
    assert len(asked) == 1, asked
    assert "none with a result artifact" in said


def test_many_runs_are_read_in_a_few_calls_and_the_choice_is_the_same(monkeypatch) -> None:
    """At scale: pages stop once before RESULTS_FROM, and artifacts come from a listing of
    the repository, not one call per run; the run chosen is the one chosen before."""
    runs = []
    for i in range(400):
        day = "2026-11-20" if i >= 300 else f"2026-12-{28 - i // 20:02d}"
        runs.append({"id": 5000 - i, "run_number": 400 - i, "head_branch": "main",
                     "event": "schedule", "status": "completed",
                     "created_at": f"{day}T05:00:00Z"})  # fmt: skip
    artifacts = [{"name": f"agentic-datacenter-stable-result-{r['id']}",
                  "workflow_run": {"id": r["id"]}} for r in runs[:300]]  # fmt: skip
    calls: list[str] = []

    def get(url: str) -> Any:
        calls.append(url)
        page = int(url.split("&page=")[1]) if "&page=" in url else 1
        if "/workflows/" in url:
            return {"workflow_runs": runs[(page - 1) * 100 : page * 100]}
        if "/actions/artifacts?" in url:
            return {"artifacts": artifacts[(page - 1) * 100 : page * 100]}
        run = int(url.rsplit("/", 2)[1])
        return {"artifacts": [a for a in artifacts if a["workflow_run"]["id"] == run]}

    monkeypatch.setattr(fetch.github_api, "get", get)
    entry = {"id": "acme", "ci": {"repository": "acme/gate", "workflow": "w.yml"}, "results": []}
    every = fetch._all_runs("acme/gate", "w.yml")
    found = fetch.candidates(entry, every, {})
    assert len([c for c in calls if "/workflows/" in c]) == 4, "stops at the page before"
    per_run = [c for c in calls if c.endswith("/artifacts")]
    listing = [c for c in calls if "/actions/artifacts?" in c]
    assert not per_run and len(listing) == 4, (len(per_run), len(listing))
    calls.clear()
    before = fetch.candidates(entry, every, None)  # the old way: a call per run
    assert len([c for c in calls if c.endswith("/artifacts")]) > 100
    assert found[0]["run"]["id"] == before[0]["run"]["id"]


def test_every_file_the_participant_workflow_puts_beside_its_card_is_read() -> None:
    """A file the workflow writes into the result before `bench record` is named by the
    record; reading the artifact without it refuses the result as incomplete. That was
    checked_with.json, missing from FILES, so every participant's result was refused
    (found with participant-canary-2, dot#16)."""
    import re

    workflow = (REPO / "examples/ci/agentic-datacenter.yml").read_text(encoding="utf-8")
    written = set(re.findall(r"\.\./result/bench/([A-Za-z_]+\.[a-z]+)", workflow))
    assert "checked_with.json" in written
    assert written <= set(fetch.FILES), written - set(fetch.FILES)


def test_overlapping_monthly_runs_wait_for_the_earlier_candidate(world: dict) -> None:
    earlier = _run(RUN - 1, 7, "2026-12-03T09:00:00Z", "workflow_dispatch")
    later = _run(RUN, 8, "2026-12-03T09:02:00Z", "workflow_dispatch")
    earlier["status"] = "in_progress"
    world["runs"] = [later, earlier]
    entry = yaml.safe_load(world["entry"].read_text())
    assert fetch.candidates(entry) == []
    reason = fetch.why_none(entry)
    assert str(earlier["id"]) in reason
    assert "earlier" in reason
    assert world["proposed"] == []

    earlier["status"] = "completed"
    [candidate] = fetch.candidates(entry)
    assert candidate["run"]["id"] == earlier["id"]


def test_an_earlier_completed_run_without_report_does_not_block(world: dict) -> None:
    earlier = _run(RUN - 1, 7, "2026-12-03T09:00:00Z", "workflow_dispatch")
    later = _run(RUN, 8, "2026-12-03T09:02:00Z", "workflow_dispatch")
    entry = yaml.safe_load(world["entry"].read_text())
    [candidate] = fetch.candidates(
        entry,
        [later, earlier],
        {fetch.LISTED: None, earlier["id"]: None, later["id"]: {"name": "a report"}},
    )
    assert candidate["run"]["id"] == later["id"]


def test_other_branches_or_months_do_not_delay_current_month(world: dict) -> None:
    earlier_branch = _run(RUN - 2, 6, "2026-12-03T08:00:00Z", "workflow_dispatch", "feature")
    earlier_month = _run(RUN - 1, 7, "2026-11-30T23:00:00Z", "workflow_dispatch")
    later = _run(RUN, 8, "2026-12-03T09:02:00Z", "workflow_dispatch")
    for run in (earlier_branch, earlier_month):
        run["status"] = "in_progress"
    world["runs"] = [later, earlier_month, earlier_branch]
    entry = yaml.safe_load(world["entry"].read_text())
    [candidate] = fetch.candidates(entry)
    assert candidate["run"]["id"] == later["id"]


@pytest.mark.parametrize("include_sidecar", [True, False])
def test_intake_preserves_the_attested_checked_with_sidecar(
    world: dict, include_sidecar: bool
) -> None:
    """Exercise the ZIP-to-proposal path, not only its configured filenames."""
    record = json.loads((SOURCE / "provenance.json").read_bytes())
    sidecar = json.dumps(
        {
            "schema": "adc-checked-with/1",
            "simulator": "fixture",
            "simulator_commit": record["code_commit"],
            "receipts_checked_by": SHA,
        }
    ).encode()
    record["files"]["checked_with.json"] = hashlib.sha256(sidecar).hexdigest()
    incoming = {"bench/provenance.json": json.dumps(record).encode()}
    if include_sidecar:
        incoming["bench/checked_with.json"] = sidecar
    world["zip"] = _zip(incoming, drop="provenance.json")

    (said,) = fetch.sync(world["root"], dry_run=True)
    folder = world["root"] / f"results/acme/run-{RUN}"
    assert world["told"] == []
    if include_sidecar:
        assert "proposed" in said and world["proposed"] == [f"results/acme-{RUN}"]
        assert (folder / "checked_with.json").read_bytes() == sidecar
    else:
        assert "not taken" in said and "checked_with.json is missing" in said
        assert world["proposed"] == [] and not folder.exists()
