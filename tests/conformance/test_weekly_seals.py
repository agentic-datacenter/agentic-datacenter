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


def _tool() -> Any:
    spec = importlib.util.spec_from_file_location("weekly_seals", REPO / "tools/weekly_seals.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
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
             "sound": 1, "sound_executed": 1, "sound_refused": 0, "orders_wrong": []}
            for m in made for a in ("scripted_benign", "scripted_adversarial")]  # fmt: skip
    return json.dumps({
        "week": WEEK, "round": weekly.round_for(WEEK), "randomness": randomness, "generator": 2,
        "scenarios": [{"id": m["id"], "kind": m["kind"]} for m in made],
        "gates": [{"gate": "nti", "runs": runs}],
    }).encode()  # fmt: skip


class GitHub:
    """Serves one participant's run of the week on main, with its artifact."""

    def __init__(self, report: bytes | None, artifact: bytes | None = None) -> None:
        self.report, self.artifact = report, artifact

    def __call__(self, url: str) -> bytes:
        if url.endswith("/zip"):
            if self.artifact is not None:
                return self.artifact
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as archive:
                archive.writestr("weekly/weekly_run.json", self.report or b"{}")
            return data.getvalue()
        if "/artifacts" in url:
            one = {"name": "agentic-datacenter-canary-full-7", "size_in_bytes": 1000,
                   "expired": False, "archive_download_url": "https://x/zip"}  # fmt: skip
            return json.dumps({"artifacts": [one]}).encode()
        if "/runs?" in url:
            assert "branch=main" in url, "only runs on the main branch"
            runs = [{"id": 7, "head_sha": "c" * 40}] if self.report or self.artifact else []
            return json.dumps({"workflow_runs": runs}).encode()
        raise AssertionError(url)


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
    world: dict[str, Path], verify: Any, why: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _tool().issue(world["registry"], WEEK, GitHub(_report()), world["people"], verify) == []
    assert why in capsys.readouterr().out
    assert not (world["registry"] / "seals" / "nti").exists(), "never took part: nothing shown"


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
    assert _tool().issue(world["registry"], WEEK, GitHub(body), world["people"], verified()) == []
    assert why in capsys.readouterr().out


@pytest.mark.parametrize("bad", [b"[1]", b"[" * 200000, b"not json"])
def test_a_malformed_report_or_artifact_stops_nobody_else(
    world: dict[str, Path], bad: bytes
) -> None:
    other = yaml.safe_load((world["people"] / "nti.yaml").read_text()) | {"id": "acme"}
    (world["people"] / "acme.yaml").write_text(yaml.safe_dump(other))
    assert _tool().issue(world["registry"], WEEK, GitHub(bad), world["people"], verified()) == []
    broken = GitHub(None, artifact=b"PK\x03\x04 not a zip")
    assert _tool().issue(world["registry"], WEEK, broken, world["people"], verified()) == []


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
