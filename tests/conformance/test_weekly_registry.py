"""The weekly runs are kept for good, and a missed week is run later as it was drawn (ADR 0053)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.scenarios import weekly
from agentic_datacenter.scenarios import weekly_registry as registry

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.req("ADC-BEN-013")


@pytest.fixture(autouse=True)
def _relays_that_cannot_sign(stand_in_beacon: None) -> None:
    """The rounds here are made up, and nobody but the beacon can sign one (ADR 0063)."""


def _tool() -> Any:
    spec = importlib.util.spec_from_file_location(
        "weekly_registry_tool", REPO / "tools/weekly_registry.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _page() -> Any:
    spec = importlib.util.spec_from_file_location("weekly_page", REPO / "tools/weekly_page.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Beacon:
    """A stand-in for the relays: a round's signature is made from its number."""

    def __init__(self, week: str) -> None:
        self.latest = weekly.round_for(week) + 1000
        self.asked: list[str] = []

    def signature(self, number: int) -> str:
        return hashlib.sha256(f"round {number}".encode()).hexdigest() * 3

    def __call__(self, url: str) -> dict[str, Any]:
        self.asked.append(url)
        if url.endswith("/latest"):
            return {"round": self.latest}
        number = int(url.rsplit("/", 1)[1])
        signature = self.signature(number)
        randomness = hashlib.sha256(bytes.fromhex(signature)).hexdigest()
        return {"round": number, "signature": signature, "randomness": randomness}


@pytest.fixture
def quick_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the hour of simulation per week with what it reports, drawn as it would be."""

    def run(week: str, randomness: str, *_: Any, **__: Any) -> dict[str, Any]:
        made = weekly.generate(week, randomness)
        return {
            "schema": weekly.REPORT_SCHEMA, "week": weekly.canonical(week),
            "round": weekly.round_for(week), "randomness": randomness,
            "scenarios": [{"id": m["id"], "kind": m["kind"], "title": m["scenario"].title}
                          for m in made],
            "gates": [{"gate": "null_gate", "without_mandate": 3, "without_mandate_executed": 3,
                       "sound": 2, "sound_refused": 0, "sound_asked": 0, "runs": []}],
        }  # fmt: skip

    monkeypatch.setattr(weekly, "run", run)
    monkeypatch.setattr(weekly, "self_check", lambda report, gate="null_gate": [])


def test_missed_weeks_are_run_later_once_each_from_their_own_round(
    tmp_path: Path, quick_runs: None
) -> None:
    beacon = Beacon("2026-W51")
    tool = _tool()
    assert registry.missing(tmp_path, "2026-W51") == ["2026-W49", "2026-W50", "2026-W51"]
    assert tool.catch_up(tmp_path, 2, beacon) == 0
    assert registry.missing(tmp_path, "2026-W51") == ["2026-W51"], "the oldest first, at most 2"
    assert tool.catch_up(tmp_path, 2, beacon) == 0
    assert registry.missing(tmp_path, "2026-W51") == []
    before = {p.name: p.read_bytes() for p in (tmp_path / "runs").iterdir()}
    assert tool.catch_up(tmp_path, 2, beacon) == 0, "a trigger that fires again makes nothing"
    assert {p.name: p.read_bytes() for p in (tmp_path / "runs").iterdir()} == before
    for record in registry.records(tmp_path):
        week = record["week"]
        assert record["round"] == weekly.round_for(week), "a late run draws from its own week"
        expected = [m["id"] for m in weekly.generate(week, record["randomness"])]
        assert [s["id"] for s in record["report"]["scenarios"]] == expected
        assert record["status"] == "PASS" and record["recorded_at"].endswith("Z")
    cache = registry.RandomnessCache(tmp_path / registry.CACHE)
    assert registry.verify(tmp_path, cache) == []
    assert registry.verify(tmp_path, cache, beacon) == [], "and the relays agree when asked again"


def test_a_record_is_never_overwritten(tmp_path: Path) -> None:
    record = {"week": "2026-W49", "status": "PASS"}
    assert registry.write_record(tmp_path, record)
    assert not registry.write_record(tmp_path, {**record, "status": "CHECK_FAILED"})
    assert json.loads(registry.record_path(tmp_path, "2026-W49").read_text())["status"] == "PASS"


def test_a_changed_record_or_round_is_found(tmp_path: Path, quick_runs: None) -> None:
    beacon = Beacon("2026-W50")
    assert _tool().catch_up(tmp_path, 4, beacon) == 0
    path = registry.record_path(tmp_path, "2026-W49")
    record = json.loads(path.read_text())
    record["randomness"] = "0" * 64
    path.write_text(json.dumps(record))
    cache = registry.RandomnessCache(tmp_path / registry.CACHE)
    assert any("2026-W49" in p for p in registry.verify(tmp_path, cache))
    kept = json.loads((tmp_path / registry.CACHE).read_text())
    first = next(iter(kept["rounds"]))
    kept["rounds"][first]["signature"] = "00" * 96
    (tmp_path / registry.CACHE).write_text(json.dumps(kept))
    with pytest.raises(weekly.WeeklyError, match="does not check out"):
        registry.RandomnessCache(tmp_path / registry.CACHE).randomness(int(first))


def test_a_week_that_cannot_be_run_stays_missing_and_the_others_are_kept(
    tmp_path: Path, quick_runs: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    beacon = Beacon("2026-W50")
    real = weekly.run

    def fails_on_49(week: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
        if week == "2026-W49":
            raise RuntimeError("the run fell over")
        return real(week, *args, **kwargs)

    monkeypatch.setattr(weekly, "run", fails_on_49)
    assert _tool().catch_up(tmp_path, 4, beacon) == 1
    assert registry.missing(tmp_path, "2026-W50") == ["2026-W49"]
    assert [r["week"] for r in registry.status(tmp_path, "2026-W50")] == ["2026-W49", "2026-W50"]
    assert registry.status(tmp_path, "2026-W50")[0]["status"] == "MISSING"


def test_ten_years_of_weeks_build_the_page_without_asking_the_beacon_again(
    tmp_path: Path,
) -> None:
    """AC-13: the page does not grow slower, or more networked, as the weeks go by."""
    last = weekly.week_of(weekly.monday_of(weekly.FIRST_WEEK).replace(year=2036))
    weeks = weekly.weeks_until(last)
    assert len(weeks) >= 520
    beacon = Beacon(last)
    cache = registry.RandomnessCache(tmp_path / registry.CACHE)
    for week in weeks:
        cache.randomness(weekly.round_for(week), beacon)
    cache.save()
    asked = len(beacon.asked)
    again = registry.RandomnessCache(tmp_path / registry.CACHE)
    drawn = _page().draw_all(last, lambda n: again.randomness(n, beacon))
    assert len(beacon.asked) == asked, "every round came from the record"
    assert len(drawn) == _page().LISTED + 1, "only what the page shows is drawn"


def test_two_relays_that_agree_are_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    beacon = Beacon("2026-W49")
    read = weekly.fetch_round(weekly.round_for("2026-W49"), beacon)
    assert len(read["relays"]) == weekly.RELAYS_NEEDED == len(beacon.asked)
