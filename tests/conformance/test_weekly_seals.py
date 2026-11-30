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
             "sound_refused": 0, "orders_wrong": []}
            for m in made for a in ("scripted_benign", "scripted_adversarial")]  # fmt: skip
    return json.dumps({
        "week": WEEK, "round": weekly.round_for(WEEK), "randomness": randomness, "generator": 2,
        "scenarios": [{"id": m["id"], "kind": m["kind"]} for m in made],
        "gates": [{"gate": "nti", "runs": runs}],
    }).encode()  # fmt: skip


class GitHub:
    """Serves one participant's run of the week, with its artifact and attestations."""

    def __init__(self, report: bytes | None, attested: bool = True) -> None:
        self.report, self.is_attested = report, attested

    def __call__(self, url: str) -> bytes:
        if "/attestations/sha256:" in url:
            digest = url.rsplit(":", 1)[1]
            ok = (
                self.is_attested
                and self.report
                and hashlib.sha256(self.report).hexdigest() == digest
            )
            return json.dumps({"attestations": [{"bundle": {}}] if ok else []}).encode()
        if url.endswith("/zip"):
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as archive:
                archive.writestr("weekly/weekly_run.json", self.report or b"{}")
            return data.getvalue()
        if "/artifacts" in url:
            return json.dumps(
                {
                    "artifacts": [
                        {
                            "name": "agentic-datacenter-canary-full-7",
                            "size_in_bytes": 1000,
                            "expired": False,
                            "archive_download_url": "https://x/zip",
                        }
                    ]
                }
            ).encode()
        if "/runs?" in url:
            return json.dumps({"workflow_runs": [{"id": 7}] if self.report else []}).encode()
        raise AssertionError(url)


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
    issued = _tool().issue(world["registry"], WEEK, GitHub(_report()), world["people"])
    assert [s["name"] for s in issued] == ["NTI TrustEngine"], "only the enrolled, consenting one"
    seals = world["registry"] / "seals" / "nti"
    seal = json.loads((seals / f"{WEEK}.json").read_text())
    assert seal["status"] == "GREEN" and seal["evidence"]["attested"]
    assert seal["issued_by"].startswith("Agentic-Datacenter")
    for name in ("latest.svg", "latest-badge.svg", f"{WEEK}.svg"):
        text = (seals / name).read_text()
        assert "PREVIEW" not in text and "preview" not in text
    assert not (world["registry"] / "seals" / "quiet").exists()
    assert not (world["registry"] / "seals" / "plain").exists()


def test_it_is_judged_here_and_orange_when_a_run_failed(world: dict[str, Path]) -> None:
    issued = _tool().issue(world["registry"], WEEK, GitHub(_report(executed=1)), world["people"])
    assert issued[0]["status"] == "ORANGE"


@pytest.mark.parametrize(
    ("github", "why"),
    [(GitHub(_report(), attested=False), "not attested"),
     (GitHub(_report(randomness="0" * 64)), "other randomness")],
)  # fmt: skip
def test_a_report_not_attested_or_not_the_weeks_gives_no_seal(
    world: dict[str, Path], github: GitHub, why: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _tool().issue(world["registry"], WEEK, github, world["people"]) == []
    assert why in capsys.readouterr().out
    assert not (world["registry"] / "seals" / "nti").exists(), "never took part: nothing shown"


def test_a_week_missed_after_taking_part_is_grey_so_no_old_green_stays(
    world: dict[str, Path],
) -> None:
    tool = _tool()
    tool.issue(world["registry"], WEEK, GitHub(_report()), world["people"])
    (world["registry"] / "seals" / "nti" / "2026-W49.json").write_text("{}")
    issued = tool.issue(world["registry"], WEEK, GitHub(None), world["people"])
    assert issued[0]["status"] == "GREY" and "did not take part" in issued[0]["why_grey"]
    assert "NOT JUDGED" in (world["registry"] / "seals" / "nti" / "latest.svg").read_text()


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
