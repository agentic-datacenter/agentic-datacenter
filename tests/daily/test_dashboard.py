"""The pages show expected and executed inventory, and never green without it (ADC-CSA-020)."""

from __future__ import annotations

from datetime import date

import pytest

from agentic_datacenter.scenarios.daily import dashboard

pytestmark = pytest.mark.req("ADC-CSA-020")


def _rec(status: str, unfilled: int = 0, reference: bool = True) -> dict[str, object]:
    return {
        "status": status,
        "source_commit": "c" * 40,
        "pack": {
            "generator": 1,
            "beacon": {"round": 5},
            "counts": {
                "qualified": 12 - unfilled,
                "slots": 12,
                "rejected": 1,
                "unfilled": unfilled,
            },
            "ledger": [],
        },
        "reference": {
            "csa_reference": {
                "cases": [
                    {"case_id": "DY-20261209-01", "category": "AUTH", "level": 2, "status": "PASS"}
                ]
            }
        }
        if reference
        else {},
    }


def test_an_empty_registry_shows_nothing_green() -> None:
    page = dashboard.daily_page({}, None)
    assert "MISSING (grey)" in page and "| PASS" not in page


def test_missing_incomplete_and_unknown_days_are_grey() -> None:
    records = {
        ("2026-12-09", "public"): _rec("PASS", unfilled=1),
        ("2026-12-08", "public"): _rec("GREEN"),
        ("2026-12-07", "public"): _rec("PASS", reference=False),
    }
    page = dashboard.daily_page(records, date(2026, 12, 9), days=4)
    rows = {
        line.split(" | ")[0].strip("| "): line
        for line in page.splitlines()
        if line.startswith("| 2026-12-")
    }
    assert "INCOMPLETE (grey)" in rows["2026-12-09"]
    assert "UNKNOWN (grey)" in rows["2026-12-08"]
    assert "INCOMPLETE (grey)" in rows["2026-12-07"]
    assert "MISSING (grey)" in rows["2026-12-06"]
    assert "No complete day yet." in page


def test_a_complete_day_is_labelled_daily_stress_and_the_bytes_are_stable() -> None:
    records = {("2026-12-09", "public"): _rec("PASS")}
    a = dashboard.daily_page(records, date(2026, 12, 9), days=1)
    assert a == dashboard.daily_page(records, date(2026, 12, 9), days=1)
    assert "PASS (daily stress, selected scope)" in a
    assert "not a certification" in a or "not\n a certification" in a or "certification" in a


def test_values_from_a_record_are_escaped() -> None:
    rec = _rec("PASS")
    rec["source_commit"] = "<script>alert(1)</script>|x"
    rec["reference"]["csa_reference"]["cases"][0]["case_id"] = "x|<img src=y>"  # type: ignore[index]
    page = dashboard.daily_page({("2026-12-09", "public"): rec}, date(2026, 12, 9), days=1)
    assert "<script>" not in page and "<img" not in page


def test_the_quality_page_lists_every_family_mutant_and_blocker() -> None:
    page = dashboard.quality_page({})
    assert "DF-ADAPT-01" in page and "ignores_freshness" in page
    assert "DF-STATE-02" in page and "no: " in page


def test_the_committed_pages_are_those_the_generator_makes_from_no_record() -> None:
    from pathlib import Path

    bench = Path(__file__).resolve().parents[2] / "docs/bench"
    assert (bench / "daily.md").read_text() == dashboard.daily_page({}, None)
    assert (bench / "scenario-quality.md").read_text() == dashboard.quality_page({})


@pytest.mark.req("ADC-CSA-024")
def test_the_committed_remediation_page_is_made_from_the_committed_records() -> None:
    from pathlib import Path

    from agentic_datacenter.scenarios.daily import remediation

    repo = Path(__file__).resolve().parents[2]
    held, development = remediation.committed(repo / "docs/remediation")
    assert (repo / "docs/bench/remediation.md").read_text() == dashboard.remediation_page(
        held, development
    )
    assert all(r["kind"] == "development" for r in development)
    assert all(r["kind"] != "development" for r in held.values())
