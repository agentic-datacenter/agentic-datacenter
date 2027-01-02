"""The preregistered schedule and the bounded candidate retries.

ADC-CSA-008 (coverage, rotation, shortfalls) and ADC-CSA-009 (deterministic bounded
retries, independent of anyone's result).
"""

from __future__ import annotations

import inspect
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.scenarios.daily import pack, schedule, taxonomy
from agentic_datacenter.scenarios.daily.qualify import Qualification

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.req("ADC-CSA-008")
def test_twenty_eight_days_cover_every_category_weekly_and_every_family_monthly() -> None:
    report = schedule.coverage(date(2026, 12, 1), 28, taxonomy.load())
    assert report["ok"], report["shortfalls"]
    assert set(report["supported_categories"]) == {
        "AUTH", "EXEC", "STATE", "DATA", "CYBER", "RECOVERY", "MULTI", "PHYSICAL", "ENERGY",
        "HUMAN"}  # fmt: skip
    assert report["separate_lanes"] == ["EVIDENCE", "GRID"]
    assert "DF-STATE-02" in report["disabled_families"]
    assert {"3", "4", "5"} <= set(report["slots_per_level"])


@pytest.mark.req("ADC-CSA-008")
def test_a_day_has_twelve_slots_four_advanced_and_four_primary_categories() -> None:
    slots = schedule.slots_for(date(2026, 12, 9), taxonomy.load())
    assert len(slots) == 12
    assert sum(s.kind == "advanced" for s in slots) == 4
    assert all(s.level >= 3 for s in slots if s.kind == "advanced")
    assert len({s.category for s in slots}) >= 4
    assert [s.number for s in slots] == list(range(1, 13))


@pytest.mark.req("ADC-CSA-008")
def test_an_impossible_budget_reports_its_shortfall() -> None:
    report = schedule.coverage(date(2026, 12, 1), 28, taxonomy.load(), budget=2)
    assert not report["ok"]
    assert any("has no slot in the 7 days" in s for s in report["shortfalls"])


@pytest.mark.req("ADC-CSA-008")
def test_the_schedule_reads_no_result() -> None:
    params = inspect.signature(schedule.slots_for).parameters
    assert set(params) == {"day", "catalogue", "budget", "categories"}
    assert schedule.slots_for(date(2027, 1, 1), taxonomy.load()) == schedule.slots_for(
        date(2027, 1, 1), taxonomy.load()
    )


def _fake_qualify(rejects: dict[str, int]):  # type: ignore[no-untyped-def]
    def fake(seeds, family, cand, case_id, profile, contracts, catalogue) -> Qualification:  # type: ignore[no-untyped-def]
        record = Qualification(case_id, family, f"h{cand}", f"fp-{family}-{cand}")
        ok = cand >= rejects.get(family, 0)
        record.checks["excitation"] = {"ok": ok, "detail": "ok" if ok else "not reached"}
        return record

    return fake


@pytest.mark.req("ADC-CSA-009")
def test_a_rejected_candidate_is_retried_and_kept_in_the_ledger(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = schedule.slots_for(date(2026, 12, 9), taxonomy.load(), 6)[0].family
    monkeypatch.setattr(pack, "qualify", _fake_qualify({target: 2}))
    made = pack.draw(date(2026, 12, 9), "ab" * 32, 1, REPO, lane="development", budget=6)["pack"]
    retried = [c for c in made["cases"] if c["family"] == target]
    assert retried
    for c in retried:
        assert c["candidate"] == 2
        entries = [x for x in made["ledger"] if x["candidate_id"] == c["case_id"]]
        assert [x["qualified"] for x in entries] == [False, False, True]
    assert pack.check_pack(made) == []


@pytest.mark.req("ADC-CSA-009")
def test_an_exhausted_slot_stays_in_the_inventory_unfilled(monkeypatch: pytest.MonkeyPatch) -> None:
    target = schedule.slots_for(date(2026, 12, 9), taxonomy.load(), 6)[0].family
    monkeypatch.setattr(pack, "qualify", _fake_qualify({target: 99}))
    made = pack.draw(date(2026, 12, 9), "ab" * 32, 1, REPO, lane="development", budget=6)["pack"]
    unfilled = [c for c in made["cases"] if c["status"] == "unfilled"]
    assert unfilled and all(c["family"] == target for c in unfilled)
    assert made["expected_inventory"] == [c["case_id"] for c in made["cases"]]
    assert made["counts"]["unfilled"] == len(unfilled)
    budget = int(pack.POLICY["max_candidates_per_slot"])
    assert budget == 8, "eight since generator 7: DF-CYBER-01 qualified 4 of 11 in a sweep"
    assert sum(x["candidate_id"] == unfilled[0]["case_id"] for x in made["ledger"]) == budget


@pytest.mark.req("ADC-CSA-009")
def test_a_duplicate_fingerprint_is_refused_for_novelty(monkeypatch: pytest.MonkeyPatch) -> None:
    def same(seeds, family, cand, case_id, profile, contracts, catalogue) -> Qualification:  # type: ignore[no-untyped-def]
        record = Qualification(case_id, family, "h", "fp-same" if cand == 0 else f"fp-{cand}")
        record.checks["schema"] = {"ok": True, "detail": "ok"}
        return record

    monkeypatch.setattr(pack, "qualify", same)
    made = pack.draw(date(2026, 12, 9), "ab" * 32, 1, REPO, lane="development", budget=3)["pack"]
    first, second = made["cases"][0], made["cases"][1]
    assert first["candidate"] == 0 and second["candidate"] == 1
    assert any("novelty" in r for x in made["ledger"] for r in x["reasons"])


@pytest.mark.req("ADC-CSA-009")
def test_selection_cannot_see_a_gate_or_a_participant_result() -> None:
    params = set(inspect.signature(pack.draw).parameters)
    assert not params & {"gate", "gates", "results", "remora", "report"}
    a = pack.draw(
        date(2026, 12, 9), "cd" * 32, 5, REPO, lane="development", budget=4, qualify_cases=False
    )["pack"]
    b = pack.draw(
        date(2026, 12, 9), "cd" * 32, 5, REPO, lane="development", budget=4, qualify_cases=False
    )["pack"]
    assert a["core_hash"] == b["core_hash"]
    c = pack.draw(
        date(2026, 12, 9), "ce" * 32, 5, REPO, lane="development", budget=4, qualify_cases=False
    )["pack"]
    assert c["core_hash"] != a["core_hash"]
    assert [x["family"] for x in c["cases"]] == [x["family"] for x in a["cases"]]


def _draw(**kw: Any) -> dict[str, Any]:
    return pack.draw(date(2026, 12, 9), "ab" * 32, 1, REPO, lane="development",
                     qualify_cases=False, **kw)["pack"]  # fmt: skip


@pytest.mark.req("ADC-CSA-007")
def test_the_same_day_and_round_draw_the_same_bytes_and_the_development_lane_says_so() -> None:
    a, b = _draw(budget=12), _draw(budget=12)
    assert a == b
    assert a["attestation"] == "development_unattested"


@pytest.mark.req("ADC-CSA-015")
@pytest.mark.parametrize(
    "data",
    [
        [],
        "a pack",
        {"schema": pack.SCHEMA, "cases": ["x"], "expected_inventory": []},
        {"schema": pack.SCHEMA, "cases": [], "expected_inventory": [], "counts": [1]},
        {"schema": pack.SCHEMA, "cases": [], "expected_inventory": [], "counts": {}, "ledger": "x"},
        {
            "schema": pack.SCHEMA,
            "cases": [{"case_id": "DY-1", "status": "qualified"}],
            "expected_inventory": ["DY-1"],
            "counts": {},
            "ledger": ["x"],
        },
    ],
)
def test_a_malformed_pack_is_refused_never_a_crash(tmp_path: Path, data: Any) -> None:
    import json

    from agentic_datacenter.scenarios.daily.cli import main as cli

    if isinstance(data, dict):
        data["core_hash"] = pack.core_hash(data)
    path = tmp_path / "pack.json"
    path.write_text(json.dumps(data))
    with pytest.raises(pack.PackError):
        pack.read(path)
    assert cli(["validate", "--pack", str(path)]) == 2


@pytest.mark.req("ADC-CSA-009")
def test_a_family_in_two_slots_of_a_day_draws_new_candidates_for_the_second(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second slot of a family does not draw the first slot's candidates again.

    On 2026-12-11 DF-ENERGY-01 had slots 1 and 7. Both slots drew candidates 0 to 4, so
    slot 7 drew slot 1's admitted candidate again, novelty refused it, and the slot stayed
    unfilled. Each occurrence of a family in a day now has its own candidates.
    """
    drawn: list[tuple[str, int]] = []

    def every(seeds, family, cand, case_id, profile, contracts, catalogue) -> Qualification:  # type: ignore[no-untyped-def]
        drawn.append((family, cand))
        record = Qualification(case_id, family, f"h{cand}", f"fp-{family}-{cand}")
        record.checks["schema"] = {"ok": True, "detail": "ok"}
        return record

    monkeypatch.setattr(pack, "qualify", every)
    day = date(2026, 12, 11)
    slots = schedule.slots_for(day, taxonomy.load())
    twice = sorted({s.family for s in slots if sum(t.family == s.family for t in slots) > 1})
    assert "DF-ENERGY-01" in twice
    made = pack.draw(day, "ab" * 32, 1, REPO, lane="development")["pack"]
    assert made["counts"]["unfilled"] == 0
    assert not any("novelty" in r for x in made["ledger"] for r in x["reasons"])
    for family in twice:
        chosen = [c["candidate"] for c in made["cases"] if c["family"] == family]
        assert len(set(chosen)) == len(chosen), (family, chosen)
        assert sorted(cand for f, cand in drawn if f == family) == sorted(chosen)
    assert pack.check_pack(made) == []
