"""The registry is append-only, idempotent and backfills a bounded number of days (ADC-CSA-016)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from agentic_datacenter.scenarios.daily import registry as reg

pytestmark = pytest.mark.req("ADC-CSA-016")


def _manifest(day: str, status: str, n: int = 0) -> dict[str, object]:
    return {"schema": "x", "date_utc": day, "lane": "public", "status": status, "n": n}


def test_the_same_delivery_twice_changes_nothing(tmp_path: Path) -> None:
    m = _manifest("2026-12-05", "PASS")
    assert reg.record(tmp_path, m, "run1") == "recorded"
    before = (tmp_path / "attempts.jsonl").read_text()
    assert reg.record(tmp_path, m, "run1") == "duplicate"
    assert (tmp_path / "attempts.jsonl").read_text() == before
    assert reg.check(tmp_path) == []


def test_a_failure_never_replaces_a_completion_and_stays_in_the_ledger(tmp_path: Path) -> None:
    reg.record(tmp_path, _manifest("2026-12-05", "PASS"), "run1")
    assert reg.record(tmp_path, _manifest("2026-12-05", "ERROR"), "run2") == "kept"
    assert reg.visible(tmp_path)[("2026-12-05", "public")]["status"] == "PASS"
    lines = (tmp_path / "attempts.jsonl").read_text().splitlines()
    assert [json.loads(x)["status"] for x in lines] == ["PASS", "ERROR"]


def test_a_later_completion_supersedes_a_failure_which_stays_visible_in_history(
    tmp_path: Path,
) -> None:
    reg.record(tmp_path, _manifest("2026-12-05", "INCOMPLETE"), "run1", "beacon not reached")
    reg.record(tmp_path, _manifest("2026-12-05", "REFUSED"), "run2")
    assert reg.visible(tmp_path)[("2026-12-05", "public")]["status"] == "REFUSED"
    first = json.loads((tmp_path / "attempts.jsonl").read_text().splitlines()[0])
    assert first["status"] == "INCOMPLETE" and first["reason"] == "beacon not reached"


def test_missing_days_oldest_first_and_bounded(tmp_path: Path) -> None:
    reg.record(tmp_path, _manifest("2026-12-06", "PASS"), "a")
    reg.record(tmp_path, _manifest("2026-12-07", "ERROR"), "b")
    days = reg.missing(tmp_path, date(2026, 12, 5), date(2026, 12, 10), most=3)
    assert days == [date(2026, 12, 5), date(2026, 12, 7), date(2026, 12, 8)]


def test_a_tampered_or_duplicated_ledger_is_found(tmp_path: Path) -> None:
    reg.record(tmp_path, _manifest("2026-12-05", "PASS"), "run1")
    path = tmp_path / "days/2026-12-05/public.json"
    data = json.loads(path.read_text())
    data["status"] = "PASS"
    data["n"] = 7
    path.write_text(json.dumps(data))
    with (tmp_path / "attempts.jsonl").open("a") as out:
        out.write((tmp_path / "attempts.jsonl").read_text())
    problems = reg.check(tmp_path)
    assert any("recorded twice" in p for p in problems)
    assert any("no recorded attempt" in p for p in problems)


def test_a_day_settled_as_incomplete_is_not_missing_and_a_completion_still_supersedes_it(
    tmp_path: Path,
) -> None:
    settled = {**_manifest("2026-12-05", "INCOMPLETE"), "retry": False, "reason": "plan"}
    reg.record(tmp_path, settled, "run1", "plan")
    reg.record(tmp_path, _manifest("2026-12-06", "INCOMPLETE"), "run1", "beacon")
    assert reg.missing(tmp_path, date(2026, 12, 5), date(2026, 12, 6)) == [date(2026, 12, 6)]
    reg.record(tmp_path, _manifest("2026-12-05", "PASS"), "run2")
    assert reg.visible(tmp_path)[("2026-12-05", "public")]["status"] == "PASS"
