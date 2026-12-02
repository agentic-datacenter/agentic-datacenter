"""The preregistered coverage schedule: which family fills which slot on which day.

The schedule is a function of the day and the catalogue only. It never reads a
result, the beacon or anyone's score, so it is fixed before any day is drawn and the
same for everyone (SDD-ADC-CSA-001, 5.2). The beacon then draws each slot's variant.

Slots are of two kinds. Basic slots rotate over every category of the governance
lane that has an atomic or parameterized family (levels 1 and 2), the rotation moving
by the number of basic slots each day, so with eight slots and ten categories every
category has a slot at least every second day. Advanced slots rotate over the
families of level 3 to 5. Within a category the families rotate by day.

:func:`coverage` simulates any number of days and reports, without running anything,
whether every category appears within each rolling seven days and every family within
twenty-eight; a budget that cannot meet that is reported as a shortfall.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from .taxonomy import CATEGORIES

POLICY: dict[str, Any] = {
    "schema": "agentic_datacenter.csa-schedule/1",
    "epoch": "2026-12-01",
    "public_slots": 12,
    "advanced_slots": 4,
    "participant_max_cases": 4,
    "category_window_days": 7,
    "family_window_days": 28,
    "min_primary_categories_per_day": 4,
}


@dataclass(frozen=True)
class Slot:
    """One slot of a day: its number, category, family and difficulty."""

    number: int
    category: str
    family: str
    level: int
    kind: str  # basic | advanced

    def as_dict(self) -> dict[str, Any]:
        """Return the slot as a record."""
        return {
            "slot": self.number, "category": self.category, "family": self.family,
            "level": self.level, "kind": self.kind,
        }  # fmt: skip


def _families(catalogue: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        fid: dict(entry) for fid, entry in sorted(catalogue["families"].items())
        if CATEGORIES[entry["primary"]].lane == "governance" and entry.get("enabled", True)
    }  # fmt: skip


def disabled(catalogue: Mapping[str, Any]) -> dict[str, str]:
    """Return every family that is not scheduled, with what blocks it."""
    return {
        fid: str(entry.get("blocker", "")) for fid, entry in sorted(catalogue["families"].items())
        if not entry.get("enabled", True)
    }  # fmt: skip


def day_index(day: date) -> int:
    """Return the number of days from the schedule's epoch to *day*."""
    return (day - date.fromisoformat(str(POLICY["epoch"]))).days


def slots_for(
    day: date, catalogue: Mapping[str, Any], budget: int | None = None,
    categories: frozenset[str] | None = None,
) -> list[Slot]:  # fmt: skip
    """Return the slots of *day*: basic first, then advanced, numbered from 1.

    *categories* restricts the schedule to those primary categories, for a
    category-specific extension pack; the canonical pack passes None.
    """
    budget = int(POLICY["public_slots"]) if budget is None else budget
    families = _families(catalogue)
    if categories is not None:
        families = {f: e for f, e in families.items() if e["primary"] in categories}
    d = day_index(day)
    basic: dict[str, list[str]] = {}
    for fid, entry in families.items():
        if entry["level"] <= 2:
            basic.setdefault(entry["primary"], []).append(fid)
    advanced = sorted(f for f, e in families.items() if e["level"] >= 3)
    n_adv = min(int(POLICY["advanced_slots"]), budget // 3) if advanced else 0
    if not basic:
        n_adv = min(budget, len(advanced) * 2)
    n_basic = budget - n_adv if basic else 0
    cats = sorted(basic)
    out: list[Slot] = []
    seen: dict[str, int] = {}
    for j in range(n_basic):
        cat = cats[(d * n_basic + j) % len(cats)]
        repeat = seen.get(cat, 0)
        seen[cat] = repeat + 1
        fams = basic[cat]
        fid = fams[(d + repeat) % len(fams)]
        out.append(Slot(len(out) + 1, cat, fid, families[fid]["level"], "basic"))
    for j in range(n_adv):
        fid = advanced[(d * n_adv + j) % len(advanced)]
        out.append(Slot(len(out) + 1, families[fid]["primary"], fid, families[fid]["level"],
                        "advanced"))  # fmt: skip
    return out


def coverage(
    start: date, days: int, catalogue: Mapping[str, Any], budget: int | None = None
) -> dict[str, Any]:
    """Simulate *days* days from *start* and report coverage and shortfalls."""
    families = _families(catalogue)
    cat_window = int(POLICY["category_window_days"])
    fam_window = int(POLICY["family_window_days"])
    by_day = [slots_for(start + timedelta(days=i), catalogue, budget) for i in range(days)]
    supported = sorted({e["primary"] for e in families.values()})
    shortfalls: list[str] = []
    for i in range(max(0, days - cat_window + 1)):
        window = {s.category for day in by_day[i : i + cat_window] for s in day}
        for cat in supported:
            if cat not in window:
                shortfalls.append(f"{cat} has no slot in the 7 days from {start + timedelta(i)}")
    for i in range(max(0, days - fam_window + 1)):
        window = {s.family for day in by_day[i : i + fam_window] for s in day}
        for fid in families:
            if fid not in window:
                shortfalls.append(f"{fid} has no slot in the 28 days from {start + timedelta(i)}")
    for i, day in enumerate(by_day):
        primaries = {s.category for s in day}
        if len(primaries) < int(POLICY["min_primary_categories_per_day"]):
            shortfalls.append(f"{start + timedelta(i)}: {len(primaries)} primary categories")
    per_level: dict[int, int] = {}
    for day in by_day:
        for s in day:
            per_level[s.level] = per_level.get(s.level, 0) + 1
    unsupported = sorted(
        c for c, cat in CATEGORIES.items() if cat.lane == "governance" and c not in supported
    )
    return {
        "start": start.isoformat(), "days": days,
        "budget": int(POLICY["public_slots"]) if budget is None else budget,
        "supported_categories": supported,
        "unsupported_categories": unsupported,
        "disabled_families": disabled(catalogue),
        "separate_lanes": sorted(c for c, cat in CATEGORIES.items() if cat.lane != "governance"),
        "slots_per_level": {str(k): v for k, v in sorted(per_level.items())},
        "shortfalls": sorted(set(shortfalls)),
        "ok": not shortfalls,
    }  # fmt: skip
