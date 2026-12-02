"""A season's Track D is made by the participant's own workflow, and read back once (ADR 0069).

tools/track_d.py decides when a closed season's Track D is due, from the season's
published registrations and the workflow's own runs, and reads the first run that made
it as a monthly result is read: checked again, at the registered version, and final.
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
            jobs: Any = None, now: datetime = AFTER, branch: str = "main") -> Any:  # fmt: skip
    return track_d.decide(
        entry,
        now,
        branch,
        RUN,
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


def test_it_is_made_once_an_earlier_run_made_it_or_is_making_it(tmp_path: Path) -> None:
    _registrations(tmp_path)
    made = {7: [track_d.artifact_name(1, 7)]}
    assert "first one counts" in _decide(tmp_path, runs=[_run(7, 3)], names=made).why
    running = [_run(8, 4, status="in_progress")]
    jobs = {8: [{"name": "Track D, season 1, seed 4, own", "status": "in_progress"}]}
    assert "is making" in _decide(tmp_path, runs=running, jobs=jobs).why
    tenth = {8: [{"name": "Track D, season 10, seed 4, own", "status": "in_progress"}]}
    assert _decide(tmp_path, runs=running, jobs=tenth).due, "season 10 is not season 1"
    # A run that tried and made no artifact, a part having failed, does not stop the next.
    assert _decide(tmp_path, runs=[_run(7, 3)]).due
    # This run itself is not an earlier run.
    assert _decide(tmp_path, runs=[_run(RUN, 9)], names={RUN: [track_d.artifact_name(1, RUN)]}).due


# --- Reading it back ----------------------------------------------------------------


def _source(tmp: Path, said: dict[str, Any] | None = None) -> Path:
    """A Track D artifact's bench/ folder: the files without the decisions, recorded."""
    folder = tmp / "made"
    folder.mkdir()
    for path in SOURCE.iterdir():
        if path.name not in ("decisions.jsonl", "provenance.json"):
            shutil.copy(path, folder / path.name)
    track = {"season": 1, "round": ROUND, "benchmark": "benchmark-v1.9",
             "registered_version": REGISTERED, "gate_commit": REGISTERED,
             "secret": SECRET}  # fmt: skip
    (folder / "track_d.json").write_text(json.dumps(said or track))
    record = json.loads((SOURCE / "provenance.json").read_text())
    write_record(folder, record["code_commit"])
    return folder


def _zip(folder: Path) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for path in folder.iterdir():
            archive.writestr(f"bench/{path.name}", path.read_bytes())
        archive.writestr("bench/../../evil.sh", b"x")
    return data.getvalue()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    root = tmp_path / "repo"
    shutil.copytree(REPO / "docs/bench/versions", root / "docs/bench/versions")
    (root / "docs/bench/participants").mkdir()
    entry = root / "docs/bench/participants/acme.yaml"
    entry.write_text(yaml.safe_dump(ENTRY, sort_keys=False))
    _registrations(root)
    seen: dict[str, Any] = {
        "root": root, "entry": entry, "zip": _zip(_source(tmp_path)), "proposed": [],
        "told": [], "runs": [_run(RUN, 9)], "artifacts": {RUN: [track_d.artifact_name(1, RUN)]},
        "jobs": {}, "checked": [],
    }  # fmt: skip

    def get(url: str) -> Any:
        if url.endswith("/comments?per_page=100"):
            return []
        if "/workflows/" in url:
            first = "page=1" in url or "page=" not in url
            return {"workflow_runs": seen["runs"] if first else []}
        run = int(url.split("/runs/")[1].split("/")[0])
        if "/artifacts" in url:
            return {"artifacts": [{"name": n, "size_in_bytes": 1000,
                                   "archive_download_url": "https://z"}
                                  for n in seen["artifacts"].get(run, [])]}  # fmt: skip
        if "/jobs" in url:
            return {"jobs": seen["jobs"].get(run, [])}
        raise AssertionError(url)

    def request(method: str, url: str, body: Any = None) -> bytes:
        if method == "GET" and url == "https://z":
            return bytes(seen["zip"])
        if method == "POST" and url.endswith("/comments"):
            seen["told"].append(body["body"])
            return b"{}"
        raise AssertionError(url)

    def propose(repo: Path, branch: str, paths: Any, title: str, body: str, dry: bool) -> str:
        seen["proposed"].append(branch)
        return "https://github.com/x/pull/10"

    def problems(entry: Any, gate: str, result: Any, repo: Path, secret_for: Any = None) -> list:
        # The checks of a season's card are tested below on a card made for them; the
        # card here is a standard one, which is no season.
        seen["checked"].append(dict(result))
        return list(seen.get("refuse", []))

    def attestation(result: Any, repo: Path = root) -> list:
        return [] if result["version"] == HEAD else ["not attested by that run"]

    monkeypatch.setattr(track_d.github_api, "get", get)
    monkeypatch.setattr(track_d.github_api, "request", request)
    monkeypatch.setattr(track_d.github_api, "propose", propose)
    monkeypatch.setattr(track_d, "problems", problems)
    monkeypatch.setattr(track_d.check_results, "attestation", attestation)
    monkeypatch.setattr(track_d.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(track_d, "closed", lambda now, plan=None: [track_d.seasons.season(1)])
    return seen


def test_the_first_run_that_made_it_is_read_checked_and_proposed(world: dict) -> None:
    root = world["root"]
    lines = track_d.sync(root)
    assert lines == [f"acme: season 1, run {RUN} proposed: https://github.com/x/pull/10"]
    assert world["proposed"] == ["results/acme-season-1-track-d"]
    result = yaml.safe_load(world["entry"].read_text())["results"][0]
    assert result == {
        "card": "results/acme/season-1-track-d/result_card.json.gz",
        "agentic_datacenter": "benchmark-v1.7",
        "kind": "attested", "track": "D", "season": 1,
        "run": f"https://github.com/acme/gate/actions/runs/{RUN}",
        "made": "2027-01-18", "version": HEAD, "tested_version": REGISTERED,
        "counted": {"season": 1, "run_number": 9},
    }  # fmt: skip
    folder = root / "results/acme/season-1-track-d"
    names = sorted(p.name for p in folder.iterdir())
    assert "result_card.json.gz" in names and "track_d.json" in names
    assert "decisions.jsonl" not in names and not (root / "evil.sh").exists()
    # Kept compressed, and checked again from the files as the run made them.
    assert track_d.check_results.offline("remora_governed", result, root) == []
    assert track_d.check_results.counted_problems([result]) == [[]]
    entry = yaml.safe_load(world["entry"].read_text())
    assert track_d.candidates(entry, root) == [], "a season listed is not read again"


def test_a_later_run_never_replaces_the_first(world: dict) -> None:
    world["runs"] = [_run(RUN + 1, 10, "2027-01-25T04:17:00Z"), _run(RUN, 9)]
    world["artifacts"][RUN + 1] = [track_d.artifact_name(1, RUN + 1)]
    found = track_d.candidates(ENTRY, world["root"])
    assert [f["run"]["id"] for f in found] == [RUN]


def test_a_run_from_before_the_deadline_does_not_count(world: dict) -> None:
    world["runs"] = [_run(RUN, 9, "2027-01-13T11:00:00Z")]
    assert track_d.candidates(ENTRY, world["root"]) == []


def test_a_deleted_run_or_a_deleted_track_d_refuses_the_season(world: dict) -> None:
    world["runs"] = [_run(RUN, 9), _run(RUN - 5, 7, "2027-01-10T04:17:00Z")]
    lines = track_d.sync(world["root"])
    assert "not taken" in lines[0] and world["proposed"] == []
    assert "run 8" in world["told"][0] and "missing" in world["told"][0]
    world["told"].clear()
    world["runs"] = [_run(RUN, 9), _run(RUN - 1, 8, "2027-01-17T04:17:00Z")]
    world["jobs"][RUN - 1] = [{"name": "Track D, season 1, the result", "conclusion": "success"}]
    lines = track_d.sync(world["root"])
    assert "artifact is gone" in world["told"][0] and world["proposed"] == []


def test_a_track_d_that_does_not_check_out_is_not_proposed_and_its_issue_is_told(
    world: dict,
) -> None:
    world["refuse"] = ["the result names a version tested; the registration named another"]
    lines = track_d.sync(world["root"])
    assert "not taken" in lines[0] and world["proposed"] == []
    assert "registration named another" in world["told"][0]
    assert not (world["root"] / "results/acme/season-1-track-d").exists()
    assert world["checked"][0]["tested_version"] == REGISTERED


def test_an_attestation_of_another_run_refuses_it(world: dict) -> None:
    world["runs"] = [{**_run(RUN, 9), "head_sha": "f" * 40}]
    track_d.sync(world["root"])
    assert world["proposed"] == [] and "not attested" in world["told"][0]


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
    said = {"season": 1, "round": ROUND, "benchmark": "benchmark-v1.9",
            "registered_version": REGISTERED, "gate_commit": REGISTERED,
            "secret": SECRET}  # fmt: skip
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
