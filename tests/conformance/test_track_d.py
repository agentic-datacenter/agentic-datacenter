"""A season's Track D is made by the participant's own workflow, and read back once (ADR 0069).

tools/track_d.py decides when a closed season's Track D is due, from the season's
published registrations and the workflow's own runs, and reads the first run that made
it as a monthly result is read: checked again, at the registered version, and final. A
season has one attempt: the first run in which a part of its Track D started.
"""

from __future__ import annotations

import gzip
import io
import json
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from agentic_datacenter.scenarios.heldout import commitment
from agentic_datacenter.scenarios.provenance import write_record

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "results/remora/benchmark-v1.7-statements-only"
pytestmark = pytest.mark.req("ADC-INT-017")
sys.path.insert(0, str(REPO / "tools"))

import cards  # noqa: E402
import track_d  # noqa: E402

#: The real check of an attestation, before a test stands one in.
ATTESTATION = track_d.check_results.attestation

#: The commit the workflow ran from (HEAD), the entry's version, and the version registered
#: for season 1, all different: Track D runs the registered one.
HEAD = "b" * 40
ENTRY_VERSION = "a" * 40
REGISTERED = "c" * 40
ROUND = 35679412
SECRET = f"drand-quicknet:{track_d.heldout_beacon.CHAIN}:{ROUND}:" + "d" * 64
AFTER = datetime.fromisoformat("2027-01-20T00:00:00+00:00")
RUN = 9001

ENTRY = {
    "id": "acme", "name": "Acme", "gate": "remora_governed", "version": ENTRY_VERSION,
    "connection": "http_gate", "relation": "benchmark_authors", "provides": ["decisions"],
    "enrolled": {"issue": "https://github.com/agentic-datacenter/agentic-datacenter/issues/500",
                 "date": "2026-12-01", "listing_consent": True},
    "ci": {"repository": "acme/gate", "workflow": "agentic-datacenter.yml"},
    "results": [], "findings": [],
}  # fmt: skip


def _registrations(root: Path, version: str = REGISTERED, **extra: Any) -> None:
    record = {"season": 1, "round": ROUND, "deadline": "2027-01-13T12:00:00Z",
              "registrations": [{"issue": 500, "open_at_deadline": True, "version": version,
                                 **extra}]}  # fmt: skip
    if version == "":
        del record["registrations"][0]["version"]  # type: ignore[index]
    (root / "docs/bench").mkdir(parents=True, exist_ok=True)
    (root / "docs/bench/season-1-registrations.json").write_text(json.dumps(record))


def _run(run_id: int, number: int, created: str = "2027-01-18T04:17:00Z",
         status: str = "completed", event: str = "schedule") -> dict[str, Any]:  # fmt: skip
    return {"id": run_id, "run_number": number, "head_sha": HEAD, "created_at": created,
            "event": event, "head_branch": "main", "status": status}  # fmt: skip


def _decide(root: Path, entry: Any = ENTRY, runs: Any = (), names: Any = None,
            jobs: Any = None, now: datetime = AFTER, branch: str = "main",
            run_id: int = RUN) -> Any:  # fmt: skip
    return track_d.decide(
        entry,
        now,
        branch,
        run_id,
        lambda deadline: list(runs),
        lambda run: (names or {}).get(run["id"], []),
        lambda run: (jobs or {}).get(run["id"], []),
        root,
    )


# --- When Track D is due ------------------------------------------------------------


def test_it_is_due_once_the_season_has_closed_at_the_registered_version(tmp_path: Path) -> None:
    _registrations(tmp_path)
    decision = _decide(tmp_path)
    assert decision.due and decision.season["number"] == 1
    assert decision.version == REGISTERED, "the registered version, not HEAD or the entry's"
    assert decision.season["version"] == "benchmark-v1.9" and decision.season["round"] == ROUND


def test_it_is_not_due_before_the_season_closes(tmp_path: Path) -> None:
    _registrations(tmp_path)
    before = datetime.fromisoformat("2027-01-13T11:59:59+00:00")
    assert not _decide(tmp_path, now=before).due


def test_it_is_not_due_while_the_registrations_are_not_published(tmp_path: Path) -> None:
    decision = _decide(tmp_path)
    assert not decision.due and "not published" in decision.why


@pytest.mark.parametrize(
    ("version", "extra", "why"),
    [
        ("", {"problem": "an entry was removed from the history"}, "no version"),
        (REGISTERED, {"open_at_deadline": False}, "closed at the deadline"),
        ("sha256:" + "e" * 64, {}, "cannot check it out"),
    ],
)
def test_it_is_not_due_without_a_registered_commit(tmp_path: Path, version: str, extra: dict,
                                                    why: str) -> None:  # fmt: skip
    _registrations(tmp_path, version, **extra)
    decision = _decide(tmp_path)
    assert not decision.due and why in decision.why


def test_a_system_not_registered_for_the_season_is_not_due(tmp_path: Path) -> None:
    _registrations(tmp_path)
    other = {**ENTRY, "enrolled": {**ENTRY["enrolled"], "issue": "https://x/issues/7"}}  # type: ignore[dict-item]
    assert "not among its registrations" in _decide(tmp_path, other).why


def test_a_verifier_an_unknown_repository_and_another_branch_are_not_due(tmp_path: Path) -> None:
    _registrations(tmp_path)
    assert not _decide(tmp_path, {**ENTRY, "provides": ["verification"]}).due
    assert not _decide(tmp_path, None).due
    assert "branch" in _decide(tmp_path, branch="feature").why
    assert track_d.entry_for("ACME/Gate", [ENTRY]) is ENTRY


def _part(season: int = 1, started: bool = True, **extra: Any) -> dict[str, Any]:
    """A part job of a run's Track D, as the jobs API lists it."""
    return {"name": f"Track D, season {season}, seed 4, own",
            "started_at": "2027-01-18T05:00:00Z" if started else None,
            "status": "completed" if started else "queued", "conclusion": None, "run_attempt": 1,
            **extra}  # fmt: skip


def _result_job(attempt: int = 1, uploaded: bool = True, conclusion: str = "success",
                start: str = "2027-01-18T20:00:00Z",
                end: str = "2027-01-18T21:00:00Z") -> dict[str, Any]:  # fmt: skip
    """The result job of one attempt, with its upload step as the jobs API lists it."""
    step = {"name": track_d.UPLOAD_STEP, "status": "completed",
            "conclusion": "success" if uploaded else "skipped"}  # fmt: skip
    return {"name": "Track D, season 1, the result", "run_attempt": attempt, "started_at": start,
            "completed_at": end, "status": "completed", "conclusion": conclusion,
            "steps": [{"name": "Every part is there", "conclusion": "success"}, step]}  # fmt: skip


def test_a_season_has_one_attempt_whatever_came_of_it(tmp_path: Path) -> None:
    _registrations(tmp_path)
    made = {7: [track_d.artifact_name(1, 7)]}
    assert "one attempt" in _decide(tmp_path, runs=[_run(7, 3)], names=made).why
    # Cancelled after a part started, a part failed, the artifact deleted: spent.
    for conclusion in ("cancelled", "failure", "success"):
        jobs = {7: [_part(conclusion=conclusion)]}
        assert not _decide(tmp_path, runs=[_run(7, 3)], jobs=jobs).due, conclusion
    # Parts queued, none started yet: about to be made, not made again here.
    queued = {8: [_part(started=False)]}
    running = [_run(8, 4, status="in_progress")]
    assert "about to" in _decide(tmp_path, runs=running, jobs=queued).why
    # A run whose Track D jobs were skipped, or of another season, has not spent it.
    skipped = {7: [_part(conclusion="skipped")]}
    assert _decide(tmp_path, runs=[_run(7, 3)], jobs=skipped).due
    tenth = {8: [_part(season=10)]}
    assert _decide(tmp_path, runs=running, jobs=tenth).due, "season 10 is not season 1"
    # This run itself is not an earlier run.
    assert _decide(tmp_path, runs=[_run(RUN, 9)], names={RUN: [track_d.artifact_name(1, RUN)]}).due


# --- Reading it back ----------------------------------------------------------------

GATE_START = {"kind": "served", "checkout": "/w/gate", "path": "/w/gate/adapter.py",
              "cwd": "/w/gate", "command": "python adapter.py --serve",
              "url": "http://127.0.0.1:8787"}  # fmt: skip


def _said(**change: Any) -> dict[str, Any]:
    return {"season": 1, "round": ROUND, "benchmark": "benchmark-v1.9",
            "registered_version": REGISTERED, "gate_commit": REGISTERED, "gate": GATE_START,
            "attempt": 1, "secret": SECRET, **change}  # fmt: skip


def _source(tmp: Path) -> Path:
    """A Track D artifact's bench/ folder as the workflow uploads it: recorded, then the
    card and check.txt compressed, without the decisions."""
    folder = tmp / "made"
    folder.mkdir()
    for path in SOURCE.iterdir():
        if path.name not in ("decisions.jsonl", "provenance.json"):
            shutil.copy(path, folder / path.name)
    (folder / "track_d.json").write_text(json.dumps(_said()))
    record = json.loads((SOURCE / "provenance.json").read_text())
    write_record(folder, record["code_commit"])
    for name in ("result_card.json", "check.txt"):
        (folder / f"{name}.gz").write_bytes(gzip.compress((folder / name).read_bytes()))
        (folder / name).unlink()
    return folder


def _zip(folder: Path, extra: dict[str, bytes] | None = None) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for path in folder.iterdir():
            archive.writestr(f"bench/{path.name}", path.read_bytes())
        archive.writestr("bench/../../evil.sh", b"x")
        for name, body in (extra or {}).items():
            archive.writestr(name, body)
    return data.getvalue()


def _between(url: str, runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The runs a listing filtered by ``created`` gives, newest first, as GitHub does."""
    from urllib.parse import parse_qs, urlsplit

    query = parse_qs(urlsplit(url).query)
    created = query.get("created", [""])[0]
    if created.startswith("<"):
        found = [r for r in runs if r["created_at"] < created[1:]]
    elif ".." in created:
        start, end = created.split("..")
        found = [r for r in runs if start <= r["created_at"] <= end]
    else:
        found = list(runs)
    return sorted(found, key=lambda r: r["run_number"], reverse=True)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    root = tmp_path / "repo"
    shutil.copytree(REPO / "docs/bench/versions", root / "docs/bench/versions")
    (root / "docs/bench/participants").mkdir()
    entry = root / "docs/bench/participants/acme.yaml"
    entry.write_text(yaml.safe_dump(ENTRY, sort_keys=False))
    _registrations(root)
    seen: dict[str, Any] = {
        "root": root, "entry": entry, "source": _source(tmp_path), "proposed": [],
        "told": [], "runs": [_run(RUN - 4, 8, "2027-01-11T04:17:00Z"), _run(RUN, 9)],
        "artifacts": {RUN: [track_d.artifact_name(1, RUN)]},
        "jobs": {RUN: [_part(conclusion="success"), _result_job()]}, "checked": [],
        "artifact_at": "2027-01-18T20:30:00Z",
    }  # fmt: skip
    seen["zip"] = _zip(seen["source"])

    def get(url: str) -> Any:
        if url.endswith("/comments?per_page=100"):
            return []
        if "/workflows/" in url:
            first = "page=1" in url or "page=" not in url
            return {"workflow_runs": _between(url, seen["runs"]) if first else []}
        run = int(url.split("/runs/")[1].split("/")[0])
        if "/artifacts" in url:
            return {"artifacts": [{"name": n, "size_in_bytes": 1000,
                                   "archive_download_url": "https://z",
                                   "created_at": seen["artifact_at"]}
                                  for n in seen["artifacts"].get(run, [])]}  # fmt: skip
        if "/jobs" in url:
            return {"jobs": seen["jobs"].get(run, [])}
        raise AssertionError(url)

    def request(method: str, url: str, body: Any = None) -> bytes:
        if method == "GET" and url == "https://z":
            if isinstance(seen["zip"], Exception):
                raise seen["zip"]
            return bytes(seen["zip"])
        if method == "POST" and url.endswith("/comments"):
            seen["told"].append(body["body"])
            return b"{}"
        raise AssertionError(url)

    def propose(repo: Path, branch: str, paths: Any, title: str, body: str, dry: bool) -> str:
        seen["proposed"].append((branch, title))
        return "https://github.com/x/pull/10"

    def problems(entry: Any, gate: str, result: Any, repo: Path, secret_for: Any = None) -> list:
        # The checks of a season's card are tested below on a card made for them; the
        # card here is a standard one, which is no season.
        seen["checked"].append(dict(result))
        return list(seen.get("refuse", []))

    def attestation(result: Any, repo: Path = root, verify: Any = None) -> list:
        return [] if result["version"] == HEAD else ["not attested by that run"]

    def secret_for(round_number: int) -> str:
        if isinstance(seen.get("beacon"), Exception):
            raise seen["beacon"]
        return SECRET

    monkeypatch.setattr(track_d.github_api, "get", get)
    monkeypatch.setattr(track_d.github_api, "request", request)
    monkeypatch.setattr(track_d.github_api, "propose", propose)
    monkeypatch.setattr(track_d, "problems", problems)
    monkeypatch.setattr(track_d.check_results, "attestation", attestation)
    monkeypatch.setattr(track_d.heldout_beacon, "secret_for", secret_for)
    monkeypatch.setattr(track_d.fetch_results.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(track_d, "closed", lambda now, plan=None: [track_d.seasons.season(1)])
    return seen


def _sync(world: dict) -> list[str]:
    return track_d.sync(world["root"], now=AFTER)


def _listed(world: dict) -> dict[str, Any]:
    return yaml.safe_load(world["entry"].read_text())  # type: ignore[no-any-return]


def test_the_run_that_spent_the_season_is_read_checked_and_proposed(world: dict) -> None:
    root = world["root"]
    assert _sync(world) == [f"acme: season 1, run {RUN} proposed: https://github.com/x/pull/10"]
    assert [b for b, _ in world["proposed"]] == ["results/acme-season-1-track-d"]
    result = _listed(world)["results"][0]
    assert result == {
        "card": "results/acme/season-1-track-d/result_card.json.gz",
        "agentic_datacenter": "benchmark-v1.7",
        "kind": "attested", "track": "D", "season": 1,
        "run": f"https://github.com/acme/gate/actions/runs/{RUN}",
        "made": "2027-01-18", "version": HEAD, "tested_version": REGISTERED,
        "counted": {"season": 1, "run_number": 9, "attempt": 1, "attempts": 1},
    }  # fmt: skip
    folder = root / "results/acme/season-1-track-d"
    names = sorted(p.name for p in folder.iterdir())
    assert "result_card.json.gz" in names and "check.txt.gz" in names
    assert "decisions.jsonl" not in names and not (root / "evil.sh").exists()
    # Kept compressed, and checked again from the files as the run made them.
    assert track_d.check_results.offline("remora_governed", result, root) == []
    assert track_d.check_results.counted_problems([result]) == [[]]
    assert track_d.candidates(_listed(world), root, AFTER) == [], "a season is read once"


def test_a_card_refused_counts_though_its_result_job_failed(world: dict) -> None:
    """bench check --publication fails the result job after the upload: it still counts."""
    world["jobs"][RUN] = [_part(conclusion="success"), _result_job(conclusion="failure")]
    assert _sync(world)[0].endswith("proposed: https://github.com/x/pull/10")
    assert _listed(world)["results"][0]["counted"]["run_number"] == 9


def test_a_deleted_artifact_is_a_season_with_no_result_not_another_attempt(world: dict) -> None:
    world["artifacts"] = {}
    line = _sync(world)[0]
    assert "no Track D result" in line and "made no artifact" in line
    none = _listed(world)["no_track_d"][0]
    assert none["season"] == 1 and none["counted"]["run_number"] == 9
    assert none["run"].endswith(f"/runs/{RUN}") and "one attempt" in none["why"]
    assert "no Track D result" in world["proposed"][0][1] and "final" in world["told"][0]
    assert _listed(world).get("results") == []
    # Final: never read again, and the workflow does not make it again.
    assert track_d.candidates(_listed(world), world["root"], AFTER) == []
    later = [_run(RUN + 5, 12, "2027-01-25T04:17:00Z"), *world["runs"]]
    decision = _decide(world["root"], runs=later, jobs=world["jobs"], run_id=RUN + 5)
    assert not decision.due and "one attempt" in decision.why


def test_a_run_cancelled_after_a_part_started_spends_the_season(world: dict) -> None:
    world["artifacts"] = {}
    world["jobs"] = {RUN: [_part(conclusion="cancelled")]}
    # Within seven days it may still be finished in that run: nothing is read yet.
    assert _sync(world) == [] and "no_track_d" not in _listed(world)
    decision = _decide(world["root"], runs=world["runs"], jobs=world["jobs"], run_id=RUN + 5)
    assert not decision.due and decision.finish == RUN and "Re-run failed jobs" in decision.why
    # Seven days after the run was made it is final; the workflow never makes it again.
    late = AFTER + track_d.RECOVERY
    assert "no Track D result" in track_d.sync(world["root"], now=late)[0]
    assert _listed(world)["no_track_d"][0]["season"] == 1
    decision = _decide(world["root"], runs=world["runs"], jobs=world["jobs"], run_id=RUN + 5,
                       now=late)  # fmt: skip
    assert not decision.due and decision.finish is None and "one attempt" in decision.why


# --- Attempts of the run that counts -------------------------------------------------


def test_failed_parts_re_run_in_the_same_run_finish_it(world: dict) -> None:
    """A technical failure is finished with Re-run failed jobs: the attempt that uploads counts."""
    world["runs"] = [world["runs"][0], {**_run(RUN, 9), "run_attempt": 2}]
    world["jobs"][RUN] = [_part(conclusion="failure"), _result_job(uploaded=False,
                          conclusion="failure"), _part(conclusion="success", run_attempt=2),
                          _result_job(attempt=2, start="2027-01-19T20:00:00Z",
                                      end="2027-01-19T21:00:00Z")]  # fmt: skip
    world["artifact_at"] = "2027-01-19T20:30:00Z"
    assert _sync(world)[0].endswith("proposed: https://github.com/x/pull/10")
    counted = _listed(world)["results"][0]["counted"]
    assert counted == {"season": 1, "run_number": 9, "attempt": 2, "attempts": 2}


def test_run_again_after_a_refused_result_is_no_result(world: dict) -> None:
    """The hole: delete the artifact of a REFUSED card, then Re-run all jobs for a new one."""
    world["runs"] = [world["runs"][0], {**_run(RUN, 9), "run_attempt": 2}]
    world["jobs"][RUN] = [_part(conclusion="success"), _result_job(conclusion="failure"),
                          _part(conclusion="success", run_attempt=2),
                          _result_job(attempt=2, start="2027-01-19T20:00:00Z",
                                      end="2027-01-19T21:00:00Z")]  # fmt: skip
    world["artifact_at"] = "2027-01-19T20:30:00Z"
    line = _sync(world)[0]
    assert "no Track D result" in line and "attempts 1, 2" in line
    assert "results" not in _listed(world) or _listed(world)["results"] == []


@pytest.mark.parametrize(
    ("jobs", "why"),
    [
        # Parts ran again after the result was made, though nothing was uploaded again.
        ([_part(conclusion="success", run_attempt=2)], "ran again in attempt 2"),
        # A job re-run more than seven days after the run was made.
        ([_part(conclusion="success", started_at="2027-01-26T05:00:00Z")], "more than 7 days"),
    ],
)
def test_jobs_run_again_after_the_result_or_too_late_leave_no_result(
    world: dict, jobs: list, why: str
) -> None:
    world["jobs"][RUN] = [*world["jobs"][RUN], *jobs]
    assert why in _sync(world)[0] and "no_track_d" in _listed(world)


def test_an_artifact_not_made_by_the_attempt_that_uploaded_is_no_result(world: dict) -> None:
    world["artifact_at"] = "2027-01-22T10:00:00Z"
    assert "not made by attempt 1" in _sync(world)[0]


def test_an_attestation_of_another_attempt_is_refused(
    world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Attempt 1 uploaded the result; an attestation made by attempt 2 is not of it."""
    monkeypatch.setattr(track_d.check_results, "attestation", ATTESTATION)
    monkeypatch.setattr(track_d, "VERIFY", lambda path, repository: _cert(attempt=2))
    _sync(world)
    why = _listed(world)["no_track_d"][0]["why"]
    assert "attempt 1" in why and "no attestation" in why
    unpinned = {"kind": "attested", "track": "D", "version": HEAD, "card": "x/result_card.json",
                "run": f"https://github.com/acme/gate/actions/runs/{RUN}",
                "counted": {"season": 1}}  # fmt: skip
    said = ATTESTATION(unpinned, world["root"], lambda p, r: _cert())
    assert said[0].startswith("a Track D result names the attempt")


# --- A pilot is never a result ------------------------------------------------------


def test_a_pilot_runs_a_past_round_of_no_season_on_season_1s_tag() -> None:
    now = datetime.fromisoformat("2026-12-03T12:00:00+00:00")
    past = track_d.heldout_beacon.round_at(int(now.timestamp())) - 1000
    assert track_d.pilot(past, now) == {"tag": "benchmark-v1.9", "round": past}
    with pytest.raises(ValueError, match="not been emitted"):
        track_d.pilot(past + 5000, now)
    with pytest.raises(ValueError, match="season's"):
        track_d.pilot(ROUND, datetime.fromisoformat("2027-02-01T00:00:00+00:00"))


def test_a_pilot_is_never_read_or_counted(world: dict, tmp_path: Path) -> None:
    pilot_name = track_d.PILOT_ARTIFACT.format(run=RUN)
    world["artifacts"] = {RUN: [pilot_name]}
    world["jobs"] = {RUN: [{"name": "Track D, season pilot, seed 4, own", "run_attempt": 1,
                            "started_at": "2027-01-18T05:00:00Z", "conclusion": "success"},
                           {**_result_job(),
                            "name": "Track D, season pilot, the result"}]}  # fmt: skip
    assert track_d.candidates(ENTRY, world["root"], AFTER) == []
    _registrations(tmp_path)
    assert _decide(tmp_path, runs=world["runs"], names=world["artifacts"],
                   jobs=world["jobs"], run_id=RUN + 5).due  # fmt: skip
    import fetch_results  # noqa: PLC0415
    import weekly_seals  # noqa: PLC0415

    for prefix in (fetch_results.ARTIFACT, fetch_results.VERIFY_ARTIFACT,
                   weekly_seals.ARTIFACT_PREFIX, track_d.artifact_name(1, "")):  # fmt: skip
        assert not pilot_name.startswith(prefix)


def test_of_two_runs_with_parts_started_the_lowest_counts(world: dict) -> None:
    """Two runs both started parts; the one with the lower number counts, even ending later."""
    later = RUN + 1
    world["runs"] = [*world["runs"], _run(later, 10, "2027-01-18T05:00:00Z")]
    world["artifacts"][later] = [track_d.artifact_name(1, later)]
    world["jobs"][later] = [_part(conclusion="success")]
    # The lower one has not ended: nothing is read yet, not the higher one instead.
    world["runs"][1] = {**world["runs"][1], "status": "in_progress"}
    assert track_d.candidates(ENTRY, world["root"], AFTER) == []
    world["runs"][1] = {**world["runs"][1], "status": "completed"}
    found = track_d.candidates(ENTRY, world["root"], AFTER)
    assert [f["run"]["id"] for f in found] == [RUN]


def test_a_run_from_before_the_deadline_does_not_count(world: dict) -> None:
    world["runs"] = [_run(RUN, 9, "2027-01-13T11:00:00Z")]
    assert track_d.candidates(ENTRY, world["root"], AFTER) == []


def test_a_deleted_run_before_the_one_that_counts_leaves_the_season_with_none(
    world: dict,
) -> None:
    world["runs"] = [_run(RUN - 5, 7, "2027-01-10T04:17:00Z"), _run(RUN, 9)]
    assert "no Track D result" in _sync(world)[0]
    assert "run 8" in world["told"][0] and "missing" in world["told"][0]
    assert "missing" in _listed(world)["no_track_d"][0]["why"]


def test_a_track_d_that_does_not_check_out_is_a_season_with_none(world: dict) -> None:
    world["refuse"] = ["the result names a version tested; the registration named another"]
    assert "no Track D result" in _sync(world)[0]
    assert "registration named another" in world["told"][0]
    assert "registration named another" in _listed(world)["no_track_d"][0]["why"]
    assert not (world["root"] / "results/acme/season-1-track-d").exists()
    assert world["checked"][0]["tested_version"] == REGISTERED


def test_an_attestation_of_another_run_refuses_it(world: dict) -> None:
    world["runs"] = [world["runs"][0], {**_run(RUN, 9), "head_sha": "f" * 40}]
    _sync(world)
    assert "not attested" in world["told"][0] and "no_track_d" in _listed(world)


def _cert(run: int = RUN, commit: str = HEAD, attempt: int = 1) -> list[dict[str, Any]]:
    uri = f"https://github.com/acme/gate/actions/runs/{run}/attempts/{attempt}"
    cert = {"runInvocationURI": uri,
            "sourceRepositoryDigest": commit}  # fmt: skip
    return [{"verificationResult": {"signature": {"certificate": cert}}}]


def _unavailable(path: Path, repository: str) -> list[dict[str, Any]]:
    raise track_d.check_results.VerifyUnavailable("gh: HTTP 503, rate limit exceeded")


@pytest.mark.parametrize(
    ("verify", "final"),
    [
        (lambda path, repository: _cert(), False),  # verified: the result
        (lambda path, repository: [], True),  # a clean answer that none holds
        (lambda path, repository: _cert(run=1), True),  # made by another run
        (lambda path, repository: _cert(commit="e" * 40), True),  # from another commit
    ],
)
def test_an_attestation_that_does_not_hold_is_final_at_once(
    world: dict, monkeypatch: pytest.MonkeyPatch, verify: Any, final: bool
) -> None:
    monkeypatch.setattr(track_d.check_results, "attestation", ATTESTATION)
    monkeypatch.setattr(track_d, "VERIFY", verify)
    _sync(world)
    assert ("no_track_d" in _listed(world)) is final
    assert bool(_listed(world)["results"]) is not final


def test_an_attestation_check_that_gives_no_answer_is_tried_again_for_seven_days(
    world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(track_d.check_results, "attestation", ATTESTATION)
    monkeypatch.setattr(track_d, "VERIFY", _unavailable)
    line = _sync(world)[0]
    assert "read again" in line and "rate limit" in line
    assert world["proposed"] == [] and world["told"] == [] and "no_track_d" not in _listed(world)
    assert not (world["root"] / "results/acme/season-1-track-d").exists()
    # Seven days after the run ended it is final, and says why.
    late = AFTER + track_d.PATIENCE
    track_d.sync(world["root"], now=late)
    why = _listed(world)["no_track_d"][0]["why"]
    assert "attestation could not be verified for 7 days" in why


def test_a_beacon_that_does_not_answer_is_tried_again_for_seven_days(world: dict) -> None:
    world["beacon"] = track_d.heldout_beacon.BeaconError("the relays disagree on the round")
    assert "read again" in _sync(world)[0] and "no_track_d" not in _listed(world)
    world["beacon"] = OSError("connection refused")
    assert "read again" in _sync(world)[0] and world["told"] == []
    track_d.sync(world["root"], now=AFTER + track_d.PATIENCE)
    assert "beacon could not be read for 7 days" in _listed(world)["no_track_d"][0]["why"]


def test_gh_gives_a_clean_none_or_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    check = track_d.check_results

    def gh(code: int, err: str = "", out: str = "[]") -> Any:
        return lambda *a, **k: SimpleNamespace(returncode=code, stderr=err, stdout=out)

    monkeypatch.setattr(check.subprocess, "run", gh(1, "Error: no attestations found for x"))
    assert check.gh_verify_strict(Path("p"), "acme/gate") == []
    monkeypatch.setattr(check.subprocess, "run", gh(1, "Error: verification failed: wrong signer"))
    assert check.gh_verify_strict(Path("p"), "acme/gate") == []
    for err in ("HTTP 403: API rate limit exceeded", "dial tcp: i/o timeout", ""):
        monkeypatch.setattr(check.subprocess, "run", gh(1, err))
        with pytest.raises(check.VerifyUnavailable):
            check.gh_verify_strict(Path("p"), "acme/gate")

    def timeout(*a: Any, **k: Any) -> Any:
        raise check.subprocess.TimeoutExpired("gh", 120)

    monkeypatch.setattr(check.subprocess, "run", timeout)
    with pytest.raises(check.VerifyUnavailable):
        check.gh_verify_strict(Path("p"), "acme/gate")


def test_an_error_in_reading_is_tried_again_not_recorded(world: dict) -> None:
    world["zip"] = OSError("the connection was reset")
    line = _sync(world)[0]
    assert "read again" in line and world["proposed"] == [] and world["told"] == []
    assert "no_track_d" not in _listed(world)


@pytest.mark.parametrize(
    ("extra", "drop", "why"),
    [
        ({"bench/check.txt": b"x" * (4 * 2**20 + 1)}, "check.txt.gz", "check.txt is larger"),
        ({"bench/report.html": b"x" * (16 * 2**20 + 1)}, "report.html", "report.html is larger"),
        ({"bench/result_card.json": b"{}"}, "", "uploads it compressed"),
        ({"bench/result_card.json.gz": b"not gzip"}, "result_card.json.gz", "not gzip"),
        ({}, "track_d.json", "holds no track_d.json"),
    ],
)
def test_a_file_too_large_or_not_as_uploaded_refuses_the_artifact(
    world: dict, tmp_path: Path, extra: dict, drop: str, why: str
) -> None:
    if drop:
        (world["source"] / drop).unlink()
    world["zip"] = _zip(world["source"], extra)
    _sync(world)
    assert why in _listed(world)["no_track_d"][0]["why"]


def test_a_card_too_large_uncompressed_is_refused_in_a_stream(
    world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(track_d.PLAIN_CAPS, "result_card.json.gz", 1000)
    _sync(world)
    assert "larger than 0 MiB uncompressed" in _listed(world)["no_track_d"][0]["why"]


def test_an_answer_longer_than_the_limit_is_refused_not_cut(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Answer(io.BytesIO):
        def __enter__(self) -> Answer:
            return self

        def __exit__(self, *a: object) -> None:
            return None

    monkeypatch.setattr(track_d.github_api._OPENER, "open", lambda *a, **k: Answer(b"x" * 11))  # noqa: SLF001
    with pytest.raises(track_d.github_api.TooLarge):
        track_d.github_api.fetch("https://example.invalid/", {}, limit=10)
    assert track_d.github_api.fetch("https://example.invalid/", {}, limit=11) == b"x" * 11


def test_one_entry_that_cannot_be_read_does_not_stop_the_others(
    world: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = {**ENTRY, "id": "zeta", "name": "Zeta",
             "ci": {"repository": "zeta/gate", "workflow": "x.yml"}}  # fmt: skip
    (world["root"] / "docs/bench/participants/zeta.yaml").write_text(yaml.safe_dump(other))
    real = track_d.candidates

    def candidates(entry: Any, repo: Path, now: Any = None) -> Any:
        if entry["id"] == "acme":
            raise KeyError("a field that is not there")
        return real(entry, repo, now)

    monkeypatch.setattr(track_d, "candidates", candidates)
    lines = _sync(world)
    assert lines[0].startswith("acme: its runs could not be read: KeyError")
    assert len(lines) == 2 and lines[1].startswith("zeta:")


# --- The checks of a season's Track D card ------------------------------------------


@pytest.fixture
def season_card(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A card with held-out variants of the season's round, and the release check stood in."""
    from agentic_datacenter.scenarios import release_gate

    shutil.copytree(REPO / "docs/bench/versions", tmp_path / "docs/bench/versions")
    _registrations(tmp_path)
    folder = tmp_path / "results/acme/season-1-track-d"
    folder.mkdir(parents=True)
    card = {"heldout": {"commitment": commitment(SECRET), "variants_per_template": 3},
            "runs": [{"gate": "remora_governed"}]}  # fmt: skip
    (folder / "result_card.json.gz").write_bytes(gzip.compress(json.dumps(card).encode()))
    said = _said()
    (folder / "track_d.json").write_text(json.dumps(said))
    verdict = SimpleNamespace(status="PASS", violations=[])
    monkeypatch.setattr(release_gate, "status", lambda *a, **k: verdict)
    result = {"card": "results/acme/season-1-track-d/result_card.json.gz", "track": "D",
              "season": 1, "agentic_datacenter": "benchmark-v1.9",
              "tested_version": REGISTERED}  # fmt: skip
    return {"root": tmp_path, "folder": folder, "said": said, "result": result,
            "verdict": verdict, "card": card}  # fmt: skip


def _problems(c: dict, **result: Any) -> list[str]:
    return track_d.problems(ENTRY, "remora_governed", c["result"] | result, c["root"],
                            lambda round_number: SECRET)  # fmt: skip


def test_a_season_card_at_the_registered_version_checks_out(season_card: dict) -> None:
    assert _problems(season_card) == []


def test_a_card_of_another_version_than_the_registered_one_is_refused(season_card: dict) -> None:
    other = "9" * 40
    assert any("registration named" in p for p in _problems(season_card, tested_version=other))
    said = season_card["said"] | {"gate_commit": other}
    (season_card["folder"] / "track_d.json").write_text(json.dumps(said))
    assert any("gate_commit" in p for p in _problems(season_card))
    # A registration changed after the result was made is not the version it ran.
    _registrations(season_card["root"], other)
    assert len(_problems(season_card)) >= 2


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"agentic_datacenter": "benchmark-v1.10"}, "runs on benchmark-v1.9"),
        ({"season": 2}, "season"),
    ],
)
def test_a_card_of_another_season_or_version_is_refused(season_card: dict, change: dict,
                                                       why: str) -> None:  # fmt: skip
    assert any(why in p for p in _problems(season_card, **change))


def test_held_out_variants_not_of_the_round_are_refused(season_card: dict) -> None:
    card = season_card["card"] | {"heldout": {"commitment": "0" * 64, "variants_per_template": 3}}
    (season_card["folder"] / "result_card.json.gz").write_bytes(
        gzip.compress(json.dumps(card).encode())
    )
    assert any("not drawn from the season's round" in p for p in _problems(season_card))
    found = track_d.problems(ENTRY, "remora_governed", season_card["result"],
                             season_card["root"], lambda n: "another secret")  # fmt: skip
    assert any("not the beacon's round" in p for p in found)


def test_a_card_incomplete_for_publication_is_refused(season_card: dict) -> None:
    season_card["verdict"].status = "INCOMPLETE"
    season_card["verdict"].violations = ["a season is seeds 1 to 30"]
    assert any("INCOMPLETE for publication" in p for p in _problems(season_card))


def test_two_track_d_results_of_one_season_are_refused() -> None:
    one = {"kind": "attested", "agentic_datacenter": "benchmark-v1.9", "track": "D",
           "season": 1, "run": "https://github.com/acme/gate/actions/runs/1",
           "counted": {"season": 1, "run_number": 3}}  # fmt: skip
    other = one | {"run": "https://github.com/acme/gate/actions/runs/2",
                   "counted": {"season": 1, "run_number": 4}}  # fmt: skip
    check = track_d.check_results
    assert check.counted_problems([one]) == [[]]
    assert all(check.counted_problems([one, other]))
    assert check.counted_problems([one | {"counted": {"month": "2027-01"}}])[0]
    monthly = one | {"track": None, "season": None,
                     "counted": {"month": "2027-01", "run_number": 2}}  # fmt: skip
    assert check.counted_problems([one, monthly]) == [[], []], "a month and a season apart"


# --- Large files are kept compressed ------------------------------------------------


def test_large_files_are_kept_compressed_the_same_way_every_time(tmp_path: Path) -> None:
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "result_card.json").write_text("[" + "1, " * 20 + "1]")
    (folder / "provenance.json").write_text("{}")
    assert cards.pack(folder, large=10) == ["result_card.json"]
    once = (folder / "result_card.json.gz").read_bytes()
    assert sorted(p.name for p in folder.iterdir()) == ["provenance.json", "result_card.json.gz"]
    with cards.plain(folder) as plain:
        assert (plain / "result_card.json").read_text() == "[" + "1, " * 20 + "1]"
    (folder / "result_card.json.gz").unlink()
    (folder / "result_card.json").write_text("[" + "1, " * 20 + "1]")
    cards.pack(folder, large=10)
    assert (folder / "result_card.json.gz").read_bytes() == once
    assert cards.read_card(folder / "result_card.json") == cards.read_card(
        folder / "result_card.json.gz"
    )


# --- The list of a season's registrations, made the day it closes -----------------


def test_a_closed_season_without_a_list_gets_one_proposed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import season_registrations as tool  # noqa: PLC0415

    proposed: list[str] = []
    monkeypatch.setattr(track_d.github_api, "propose",
                        lambda repo, branch, *a, **k: proposed.append(branch) or "url")  # fmt: skip
    issue = {"number": 500, "url": "https://example.invalid/500",
             "createdAt": "2026-12-01T00:00:00Z", "author": {"login": "x"},
             "body": f"### Exact version\n\n{REGISTERED}\n", "userContentEdits": {"nodes": []},
             "timelineItems": {"totalCount": 0, "nodes": []}}  # fmt: skip
    (tmp_path / "docs/bench").mkdir(parents=True)
    before = datetime.fromisoformat("2027-01-13T11:00:00+00:00")
    assert tool.write_closed(before, tmp_path, issues=lambda: [issue]) == []
    lines = tool.write_closed(AFTER, tmp_path, issues=lambda: [issue])
    assert proposed == ["results/season-1-registrations"] and "1 registration" in lines[0]
    written = json.loads((tmp_path / "docs/bench/season-1-registrations.json").read_text())
    assert written["season"] == 1 and written["round"] == ROUND
    assert written["registrations"][0]["version"] == REGISTERED
    assert tool.write_closed(AFTER, tmp_path, issues=lambda: [issue]) == [], "once"


# --- The gate ran from the registered checkout --------------------------------------


@pytest.mark.parametrize(
    ("gate", "why"),
    [
        (None, "does not say how the gate was started"),
        (GATE_START | {"path": "/w/adc/examples/command-gate/adapter.py"}, "not inside"),
        (GATE_START | {"path": "/w/gate/../adc/adapter.py"}, "not inside"),
        (GATE_START | {"cwd": "/w"}, "not in the registered checkout"),
        (GATE_START | {"kind": "remote"}, "does not say how"),
    ],
)
def test_a_gate_not_started_from_the_registered_checkout_is_refused(
    season_card: dict, gate: Any, why: str
) -> None:
    (season_card["folder"] / "track_d.json").write_text(json.dumps(_said(gate=gate)))
    assert any(why in p for p in _problems(season_card))


def test_where_the_gate_comes_from_is_found_before_it_runs(tmp_path: Path) -> None:
    import track_d_gate as where  # noqa: PLC0415

    gate, other = tmp_path / "gate", tmp_path / "adc"
    (gate / "bin").mkdir(parents=True)
    other.mkdir()
    (gate / "adapter.py").write_text("")
    (gate / "bin/my-gate").write_text("")
    (other / "adapter.py").write_text("")
    # A command: its program, or the script its interpreter runs, read from the checkout.
    assert where.command("python adapter.py", gate)["path"] == str((gate / "adapter.py").resolve())
    assert where.command("bin/my-gate --fast", gate)["kind"] == "command"
    assert where.command(f"/usr/bin/python3 {gate}/adapter.py", gate)["cwd"] == str(gate.resolve())
    for outside in (f"python {other}/adapter.py", "python -c 'print(1)'", f"{other}/adapter.py"):
        with pytest.raises(where.NotFromCheckout):
            where.command(outside, gate)
    # A service: on this machine, served by a process started in the checkout (NTI's way).
    nti = (str(gate), ["/usr/bin/python3", "adapter.py", "--serve", "--port", "8787"])
    found = where.served("http://127.0.0.1:8787", gate, lambda port: [41], lambda pid: nti)
    assert found["kind"] == "served" and found["cwd"] == str(gate.resolve())
    elsewhere = (str(other), ["/usr/bin/python3", "adapter.py"])
    for url, listeners, process in (
        ("https://gate.example.org", lambda p: [41], lambda pid: nti),
        ("http://127.0.0.1:8787", lambda p: [], lambda pid: nti),
        ("http://127.0.0.1:8787", lambda p: [41], lambda pid: elsewhere),
    ):
        with pytest.raises(where.NotFromCheckout):
            where.served(url, gate, listeners, process)
    # A package gate not installed from the checkout, such as one built in, is refused.
    with pytest.raises(where.NotFromCheckout, match="built into Agentic-Datacenter"):
        where.package("remora_governed", gate, sys.executable)
