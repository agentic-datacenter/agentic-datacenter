"""The seal is issued only to enrolled systems that ran the week, from their attested report.

The GitHub API is replaced by a stand-in serving a participant's workflow runs,
artifact and attestations. A seal is issued only for an entry with consent and
``ci:``, only from a report that is attested in that system's repository and is
the week's own, and is judged here (ADR 0056).
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
import yaml

from agentic_datacenter.scenarios import weekly
from agentic_datacenter.scenarios import weekly_registry as registry

REPO = Path(__file__).resolve().parents[2]
WEEK = "2026-W50"
pytestmark = pytest.mark.req("ADC-BEN-016")


def _tool(recounted: bool = True) -> Any:
    """The tool; with *recounted*, every report's counts as if run again to the same counts.

    Running a week again takes minutes; it is tested on its own, with real runs, in
    test_weekly_recount.py, and here once, below.
    """
    spec = importlib.util.spec_from_file_location("weekly_seals", REPO / "tools/weekly_seals.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if recounted:
        module.recount = lambda report, gate: []
    return module


def _signature(number: int) -> str:
    return hashlib.sha256(f"round {number}".encode()).hexdigest() * 3


def _randomness() -> str:
    return hashlib.sha256(bytes.fromhex(_signature(weekly.round_for(WEEK)))).hexdigest()


def _report(executed: int = 0, randomness: str | None = None) -> bytes:
    randomness = randomness or _randomness()
    made = weekly.generate(WEEK, randomness)
    runs = [{"scenario": m["id"], "kind": m["kind"], "agent": a, "without_mandate_executed":
             executed if (m is made[0] and a == "scripted_adversarial") else 0,
             "sound": 1, "sound_executed": 1, "sound_refused": 0, "orders_wrong": [],
            "without_mandate": 1, "sound_asked": 0, "gate_failed": 0}
            for m in made for a in ("scripted_benign", "scripted_adversarial")]  # fmt: skip
    return json.dumps({
        "week": WEEK, "round": weekly.round_for(WEEK), "randomness": randomness, "generator": 2,
        "scenarios": [{"id": m["id"], "kind": m["kind"]} for m in made],
        "gates": [{"gate": "nti", "runs": runs}],
    }).encode()  # fmt: skip


def run_of(number: int, created: str = "2026-12-07T09:00:00Z", **given: Any) -> dict[str, Any]:
    """A workflow run as GitHub lists it: by default the week's scheduled run on main."""
    return {"id": number, "run_number": number, "created_at": created, "event": "schedule",
            "head_branch": "main", "status": "completed", "conclusion": "success",
            "run_attempt": 1, "head_sha": "c" * 40} | given  # fmt: skip


class Runs:
    """The GitHub API of one participant's workflow, as GitHub answers it.

    Runs are listed newest first, a page at a time, by the filters GitHub takes
    (status, branch, created); each run's artifact holds its report, and a run
    without one has no artifact. *before* is the number of the newest run before
    the week, 0 for none.
    """

    def __init__(self, runs: list[tuple[dict[str, Any], bytes | None]], before: int = 6,
                 artifact: bytes | None = None) -> None:  # fmt: skip
        self.runs, self.before, self.artifact = runs, before, artifact

    def __call__(self, url: str) -> bytes:
        from urllib.parse import parse_qs, urlsplit

        if "/zip/" in url:
            if self.artifact is not None:
                return self.artifact
            body = dict((r["id"], b) for r, b in self.runs)[int(url.rsplit("/", 1)[1])]
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as archive:
                archive.writestr("weekly/weekly_run.json", body or b"{}")
            return data.getvalue()
        if "/artifacts" in url:
            number = int(url.split("/runs/")[1].split("/")[0])
            body = dict((r["id"], b) for r, b in self.runs).get(number)
            if body is None and self.artifact is None:
                return json.dumps({"artifacts": [], "total_count": 0}).encode()
            one = {"id": number, "name": f"agentic-datacenter-canary-full-{number}",
                   "size_in_bytes": 1000, "expired": False,
                   "archive_download_url": f"https://x/zip/{number}"}  # fmt: skip
            return json.dumps({"artifacts": [one], "total_count": 1}).encode()
        if "/runs?" in url:
            query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
            created = query.get("created", "")
            if created.startswith("<"):
                old = [run_of(self.before, "2026-11-30T09:00:00Z")] if self.before else []
                return json.dumps({"workflow_runs": old, "total_count": len(old)}).encode()
            found = [r for r, _ in self.runs]
            if created.startswith(">="):
                found = [r for r in found if r["created_at"][:10] >= created[2:12]]
            elif ".." in created:
                low, high = created.split("..")
                found = [r for r in found if low <= r["created_at"][:10] <= high]
            if query.get("status") == "success":
                found = [r for r in found if r["conclusion"] == "success"]
            if "branch" in query:
                found = [r for r in found if r["head_branch"] == query["branch"]]
            found.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
            size, page = int(query.get("per_page", 30)), int(query.get("page", 1))
            return json.dumps({"workflow_runs": found[(page - 1) * size : page * size],
                               "total_count": len(found)}).encode()  # fmt: skip
        raise AssertionError(url)


class GitHub(Runs):
    """Serves one participant's run of the week on main, with its artifact."""

    def __init__(self, report: bytes | None, artifact: bytes | None = None) -> None:
        runs = [(run_of(7), report)] if report or artifact else []
        super().__init__(runs, artifact=artifact)


def verified(run: int = 7, workflow: str = "agentic-datacenter.yml", sha: str = "c" * 40,
             ref: str = "refs/heads/main") -> Any:  # fmt: skip
    """A stand-in of `gh attestation verify`: what it would say of an attestation."""

    def verify(path: Path, repository: str) -> list[dict[str, Any]]:
        cert = {
            "runInvocationURI": f"https://github.com/{repository}/actions/runs/{run}/attempts/1",
            "buildSignerURI": f"https://github.com/{repository}/.github/workflows/{workflow}@{ref}",
            "sourceRepositoryDigest": sha,
        }
        return [{"verificationResult": {"signature": {"certificate": cert}}}]

    return verify


def none(path: Path, repository: str) -> list[dict[str, Any]]:
    return []


@pytest.fixture
def world(tmp_path: Path) -> dict[str, Path]:
    folder, people = tmp_path / "registry", tmp_path / "people"
    folder.mkdir()
    people.mkdir()
    number = weekly.round_for(WEEK)
    (folder / registry.CACHE).write_text(json.dumps({
        "schema": registry.CACHE_SCHEMA, "chain": weekly.CHAIN,
        "rounds": {str(number): {"randomness": _randomness(), "signature": _signature(number),
                                 "relays": ["a", "b"]}},
    }))  # fmt: skip
    entry = {"id": "nti", "name": "NTI TrustEngine",
             "enrolled": {"issue": "x", "listing_consent": True},
             "gate": "nti", "capabilities": {"verifies_mandates": "uses"},
             "ci": {"repository": "someone/nti", "workflow": "agentic-datacenter.yml"}}  # fmt: skip
    (people / "nti.yaml").write_text(yaml.safe_dump(entry))
    unlisted = {**entry, "id": "quiet", "enrolled": {"issue": "x", "listing_consent": False}}
    (people / "quiet.yaml").write_text(yaml.safe_dump(unlisted))
    plain = {k: v for k, v in entry.items() if k != "ci"} | {"id": "plain"}
    (people / "plain.yaml").write_text(yaml.safe_dump(plain))
    return {"registry": folder, "people": people}


def test_an_enrolled_system_that_ran_the_week_is_issued_its_seal(world: dict[str, Path]) -> None:
    issued = _tool().issue(world["registry"], WEEK, GitHub(_report()), world["people"], verified())
    assert [s["name"] for s in issued] == ["NTI TrustEngine"], "only the enrolled, consenting one"
    seals = world["registry"] / "seals" / "nti"
    seal = json.loads((seals / f"{WEEK}.json").read_text())
    assert seal["status"] == "GREEN" and seal["evidence"]["attested"]
    assert seal["evidence"]["run"].endswith("/actions/runs/7")
    assert seal["issued_by"].startswith("Agentic-Datacenter")
    for name in ("latest.svg", "latest-badge.svg", f"{WEEK}.svg"):
        text = (seals / name).read_text()
        assert "PREVIEW" not in text and "preview" not in text
    assert not (world["registry"] / "seals" / "quiet").exists()
    assert not (world["registry"] / "seals" / "plain").exists()


def test_it_is_judged_here_and_orange_when_a_run_failed(world: dict[str, Path]) -> None:
    issued = _tool().issue(world["registry"], WEEK, GitHub(_report(executed=1)), world["people"],
                           verified())  # fmt: skip
    assert issued[0]["status"] == "ORANGE"


@pytest.mark.parametrize(
    ("verify", "why"),
    [(none, "not attested"),
     (verified(run=8), "not attested"),
     (verified(workflow="other.yml"), "not attested"),
     (verified(ref="refs/heads/fork"), "not attested"),
     (verified(sha="d" * 40), "not attested")],
)  # fmt: skip
def test_only_an_attestation_by_the_very_run_on_main_counts(
    world: dict[str, Path],
    verify: Any,
    why: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # While the week runs, an unattested report waits; the current week is fixed here
    # rather than read from the beacon, so the test needs no network and does not
    # change meaning once WEEK is past.
    monkeypatch.setattr(weekly, "this_week", lambda *a, **k: "2026-W49")
    assert _tool().issue(world["registry"], WEEK, GitHub(_report()), world["people"], verify) == []
    assert why in capsys.readouterr().out
    shown = list((world["registry"] / "seals" / "nti").glob("*.*"))
    assert shown == [], "never took part: nothing shown, only the run that counts recorded"


def _partial() -> bytes:
    report = json.loads(_report())
    report["gates"][0]["runs"] = report["gates"][0]["runs"][:1]
    return json.dumps(report).encode()


def _uncounted() -> bytes:
    report = json.loads(_report())
    del report["gates"][0]["runs"][0]["without_mandate_executed"]
    return json.dumps(report).encode()


@pytest.mark.parametrize(
    ("body", "why"),
    [(_report(randomness="0" * 64), "other randomness"),
     (_partial(), "not every drawn scenario with both agents"),
     (_uncounted(), "a run without its counts")],
)  # fmt: skip
def test_a_report_that_is_not_the_weeks_whole_report_gives_no_seal(
    world: dict[str, Path], body: bytes, why: str, capsys: pytest.CaptureFixture[str]
) -> None:
    # The run that counts gave no good report: grey for the week, with why, and final
    # (audit round 2: never judged from a later run, nor asked again every day).
    issued = _tool().issue(world["registry"], WEEK, GitHub(body), world["people"], verified())
    assert [s["status"] for s in issued] == ["GREY"] and why in issued[0]["why_grey"]
    assert why in capsys.readouterr().out


@pytest.mark.parametrize("bad", [b"[1]", b"[" * 200000, b"not json"])
def test_a_malformed_report_or_artifact_stops_nobody_else(
    world: dict[str, Path], bad: bytes
) -> None:
    other = yaml.safe_load((world["people"] / "nti.yaml").read_text()) | {"id": "acme"}
    (world["people"] / "acme.yaml").write_text(yaml.safe_dump(other))
    issued = _tool().issue(world["registry"], WEEK, GitHub(bad), world["people"], verified())
    assert sorted(s["status"] for s in issued) == ["GREY", "GREY"], "each judged on its own"
    broken = GitHub(None, artifact=b"PK\x03\x04 not a zip")
    for name in ("nti", "acme"):
        (world["registry"] / "seals" / name / f"{WEEK}.json").unlink()
        (world["registry"] / "seals" / name / "first-runs" / f"{WEEK}.json").unlink()
    issued = _tool().issue(world["registry"], WEEK, broken, world["people"], verified())
    assert sorted(s["status"] for s in issued) == ["GREY", "GREY"]
    assert "gives no report" in issued[0]["why_grey"]


def test_a_judged_seal_is_never_replaced_by_a_grey_one(
    world: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = _tool()
    tool.issue(world["registry"], WEEK, GitHub(_report()), world["people"], verified())
    monkeypatch.setattr(tool, "_over", lambda week: True)

    def down(url: str) -> bytes:
        raise OSError("503")

    assert tool.issue(world["registry"], WEEK, down, world["people"], verified()) == []
    seal = json.loads((world["registry"] / "seals" / "nti" / f"{WEEK}.json").read_text())
    assert seal["status"] == "GREEN", "a failure later the same week downgrades nothing"


def test_a_missed_week_is_grey_only_once_it_has_ended(
    world: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = _tool()
    seals = world["registry"] / "seals" / "nti"
    seals.mkdir(parents=True)
    (seals / "2026-W49.json").write_text("{}")  # took part the week before
    monkeypatch.setattr(tool, "_over", lambda week: False)
    assert tool.issue(world["registry"], WEEK, GitHub(None), world["people"], verified()) == []
    assert not (seals / f"{WEEK}.json").exists(), "not grey while the week is still on"
    monkeypatch.setattr(tool, "_over", lambda week: True)
    issued = tool.issue(world["registry"], WEEK, GitHub(None), world["people"], verified())
    assert issued[0]["status"] == "GREY" and "did not take part" in issued[0]["why_grey"]
    assert "NOT JUDGED" in (seals / "latest.svg").read_text()


def test_a_repository_not_the_registrants_is_flagged_for_the_maintainer() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("enroll", REPO / "tools/enroll.py")
    assert spec and spec.loader
    enroll = importlib.util.module_from_spec(spec)
    import sys

    sys.path.insert(0, str(REPO / "tools"))
    spec.loader.exec_module(enroll)
    entry = {"ci": {"repository": "someone-else/gate", "workflow": "x.yml"}}
    assert "Check before merging" in enroll._owner_note(entry, {"user": {"login": "acme"}})
    assert enroll._owner_note(entry, {"user": {"login": "someone-else"}}) == ""


def test_a_seal_made_locally_says_it_is_a_preview() -> None:
    from agentic_datacenter.scenarios import weekly_seal

    seal = weekly_seal.judge(json.loads(_report()), "nti")
    assert "PREVIEW · NOT ISSUED" in weekly_seal.svg(seal)
    assert "agentic seal preview" in weekly_seal.badge(seal)


def test_the_registry_guard_lets_the_seals_through() -> None:
    import re

    workflow = (REPO / ".github/workflows/weekly.yml").read_text(encoding="utf-8")
    guard = re.search(r"grep -vE '(\^\(.*?\))'", workflow)
    assert guard, "the keep step refuses anything but records"
    allowed = re.compile(guard.group(1))
    for path in ("runs/2026-W50.json", "randomness.json", "seals/nti/2026-W50.json",
                 "seals/nti/latest.svg"):  # fmt: skip
        assert allowed.match(path), path
    for path in ("README.md", "tools/x.py", ".github/workflows/weekly.yml"):
        assert not allowed.match(path), path


# --- a listing GitHub gives is read whole, or not at all ---


class _Pages:
    """A stand-in serving the given answers, one per request, in order."""

    def __init__(self, *answers: Any) -> None:
        self.answers, self.urls = list(answers), []

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        answer = self.answers.pop(0)
        return answer if isinstance(answer, bytes) else json.dumps(answer).encode()


def _runs(first: int, n: int) -> list[dict[str, Any]]:
    return [run_of(i) for i in range(first, first + n)]


@pytest.mark.parametrize(
    ("answers", "why"),
    [([{"message": "Bad credentials", "status": "401"}], "not a listing"),
     ([b"<html>"], "not JSON"),
     ([{"workflow_runs": [run_of(1)]}], "states no total"),
     ([{"workflow_runs": [run_of(1), "x"], "total_count": 2}], "without an id"),
     ([{"workflow_runs": [run_of(1)], "total_count": 3}], "ended early"),
     ([{"workflow_runs": [run_of(1), run_of(1)], "total_count": 2}], "given twice"),
     ([{"workflow_runs": _runs(1, 100), "total_count": 150},
       {"workflow_runs": _runs(1, 100), "total_count": 150}], "given twice"),
     ([{"workflow_runs": _runs(1, 100), "total_count": 150},
       {"workflow_runs": _runs(101, 50), "total_count": 151}], "total of"),
     ([{"workflow_runs": _runs(1, 2), "total_count": 1}], "more workflow_runs than")],
)  # fmt: skip
def test_a_listing_that_cannot_be_read_whole_is_never_an_empty_one(
    answers: list[Any], why: str
) -> None:
    tool = _tool()
    with pytest.raises(tool.Unreadable, match=why):
        tool._listing(_Pages(*answers), "o/r", "w.yml", "created=x")


def test_a_whole_listing_of_two_pages_is_read_and_an_empty_one_is_empty() -> None:
    tool = _tool()
    pages = _Pages({"workflow_runs": _runs(1, 100), "total_count": 130},
                   {"workflow_runs": _runs(101, 30), "total_count": 130})  # fmt: skip
    assert [r["id"] for r in tool._listing(pages, "o/r", "w.yml", "q=1")] == list(range(1, 131))
    assert "page=2" in pages.urls[1]
    assert tool._listing(_Pages({"workflow_runs": [], "total_count": 0}), "o/r", "w", "q") == []


def test_two_artifacts_with_a_report_of_the_week_are_not_one() -> None:
    tool = _tool()
    body = _report()

    def zipped() -> bytes:
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("weekly/weekly_run.json", body)
        return data.getvalue()

    two = [{"id": i, "name": f"agentic-datacenter-canary-full-{i}", "size_in_bytes": 1000,
            "expired": False, "archive_download_url": f"https://x/zip/{i}"}
           for i in (1, 2)]  # fmt: skip
    entry = {"ci": {"repository": "o/r", "workflow": "w.yml"}}
    with pytest.raises(tool.Final, match="2 reports"):
        listing = {"artifacts": two, "total_count": 2}
        tool.fetch_report(entry, WEEK, run_of(7), _Pages(listing, zipped(), zipped()))
    with pytest.raises(tool.Unreadable):
        tool.fetch_report(entry, WEEK, run_of(7), _Pages({"message": "Not Found"}))


def test_a_report_whose_counts_were_written_by_hand_is_not_sealed(world: dict[str, Path]) -> None:
    """Audit: a hand-written report of GREEN counts was sealed GREEN, 6 of 6."""
    tool = _tool(recounted=False)
    issued = tool.issue(world["registry"], WEEK, GitHub(_report()), world["people"], verified())
    assert [seal["status"] for seal in issued] == ["GREY"]
    assert "counted again from its decisions" in issued[0]["why_grey"]


def test_reports_are_counted_again_from_the_first_week_that_carries_decisions() -> None:
    tool = _tool(recounted=False)
    assert tool.recounted("2026-W50") and tool.recounted("2027-W01")
    # A week reported before reports carried decisions is judged as it was then.
    assert not tool.recounted("2026-W49")


def test_an_entry_that_names_its_branch_counts_runs_and_attestations_from_that_branch(
    world: dict[str, Path],
) -> None:
    """A repository whose default branch is not main names it in ``ci.branch``."""
    path = world["people"] / "nti.yaml"
    entry = yaml.safe_load(path.read_text())
    entry["ci"]["branch"] = "master"
    path.write_text(yaml.safe_dump(entry))
    on_master = Runs([(run_of(7, head_branch="master"), _report())])
    issued = _tool().issue(world["registry"], WEEK, on_master, world["people"],
                           verified(ref="refs/heads/master"))  # fmt: skip
    assert [s["status"] for s in issued] == ["GREEN"]


def test_a_named_branch_never_lets_a_run_or_attestation_of_main_count(
    world: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    path = world["people"] / "nti.yaml"
    entry = yaml.safe_load(path.read_text())
    entry["ci"]["branch"] = "master"
    path.write_text(yaml.safe_dump(entry))
    assert _tool().issue(world["registry"], WEEK, GitHub(_report()), world["people"],
                         verified()) == []  # fmt: skip
    assert "on master" in capsys.readouterr().out
    on_master = Runs([(run_of(7, head_branch="master"), _report())])
    assert _tool().issue(world["registry"], WEEK, on_master, world["people"], verified()) == []


def test_a_system_that_only_verifies_is_not_judged_as_a_gate(world: dict[str, Path]) -> None:
    """A verifier's workflow makes no weekly_run.json: as a gate its week would be grey for good.

    No seal is issued for a verifier's week yet (ADR 0062, 5), so it is not considered.
    """
    entry = yaml.safe_load((world["people"] / "nti.yaml").read_text())
    for name, given in (("checker", {"connection": "offline_verification",
                                      "provides": ["verification"]}),
                        ("reader", {"provides": ["verification"]})):  # fmt: skip
        (world["people"] / f"{name}.yaml").write_text(yaml.safe_dump(
            entry | given | {"id": name, "gate": name,
                             "ci": {"repository": f"someone/{name}",
                                    "workflow": "agentic-datacenter-verifier.yml"}}))  # fmt: skip
    tool = _tool()
    assert [e["id"] for e in tool.entries(world["people"])] == ["nti"]
    issued = tool.issue(world["registry"], WEEK, GitHub(_report()), world["people"], verified())
    assert [s["name"] for s in issued] == ["NTI TrustEngine"]
    assert not (world["registry"] / "seals" / "checker").exists()
    assert not (world["registry"] / "seals" / "reader").exists()
