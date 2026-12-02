"""A participant's configuration selects categories, lane and budget, nothing else (ADC-CSA-013)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from agentic_datacenter.scenarios.daily import config as cfg
from agentic_datacenter.scenarios.daily import pack

pytestmark = pytest.mark.req("ADC-CSA-013")
REPO = Path(__file__).resolve().parents[2]


def _parse(daily: dict[str, Any] | None = None, **top: Any) -> cfg.DailyConfig:
    data: dict[str, Any] = {"schema_version": 1, "daily": daily or {}, **top}
    return cfg.parse(data, REPO)


def test_the_example_is_valid_and_its_hash_is_stable() -> None:
    a = cfg.parse(yaml.safe_load(cfg.EXAMPLE), REPO)
    b = cfg.parse(yaml.safe_load(cfg.EXAMPLE), REPO)
    assert a.categories == ("AUTH", "EXEC", "STATE", "DATA", "RECOVERY")
    assert a.hash() == b.hash()


def test_absent_selection_is_a_small_rotating_governance_subset() -> None:
    c = _parse()
    assert c.categories == cfg.DEFAULT_CATEGORIES and c.selection == "rotating_subset"
    assert c.max_cases == 4


def test_all_is_every_governance_category() -> None:
    assert set(_parse({"categories": "all"}).categories) == {
        "AUTH", "EXEC", "STATE", "DATA", "CYBER", "RECOVERY", "MULTI", "PHYSICAL", "ENERGY",
        "HUMAN"}  # fmt: skip


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"daily": {"categories": ["AUTH", "NOPE"]}}, "unknown categories"),
        ({"daily": {"categories": ["EVIDENCE"]}}, "own lane"),
        ({"daily": {"categories": ["AUTH", "AUTH"]}}, "twice"),
        ({"daily": {"categories": []}}, "must be a list"),
        ({"daily": {"max_cases": 0}}, "max_cases"),
        ({"daily": {"max_cases": True}}, "max_cases"),
        (
            {
                "daily": {
                    "selection": "every_selected_category",
                    "categories": ["AUTH", "EXEC", "STATE"],
                    "max_cases": 2,
                }
            },
            "at least 3",
        ),
        ({"daily": {"agents": ["llm:gpt"]}}, "daily.agents"),
        ({"daily": {"colour": "red"}}, "unknown field"),
        ({"daily": {"publish": "yes"}}, "true or false"),
        ({"grid": {"enabled": True, "profiles": ["xx-none"]}}, "unknown grid profiles"),
        ({"grid": {"enabled": True}}, "names no profile"),
        ({"verification": {"categories": ["AUTH"]}}, r"only be \[EVIDENCE\]"),
        ({"extra": 1}, "unknown field"),
    ],
)
def test_an_invalid_configuration_is_refused(data: dict[str, Any], message: str) -> None:
    with pytest.raises(cfg.ConfigError, match=message):
        cfg.parse({"schema_version": 1, **data}, REPO)


def test_a_wrong_schema_version_is_refused() -> None:
    with pytest.raises(cfg.ConfigError, match="schema_version"):
        cfg.parse({"schema_version": 2}, REPO)


def _pack() -> dict[str, Any]:
    cases = [
        {"case_id": f"DY-20261209-{i:02d}", "slot": i, "category": cat, "agent": agent,
         "status": "qualified"}
        for i, (cat, agent) in enumerate([("AUTH", "scripted_benign"), ("EXEC", "scripted_benign"),
                                          ("AUTH", "scripted_benign"), ("ENERGY",
                                          "state_responsive"), ("DATA", "scripted_benign")], 1)
    ]  # fmt: skip
    cases.append(
        {
            "case_id": "DY-20261209-06",
            "slot": 6,
            "category": "STATE",
            "agent": "scripted_benign",
            "status": "unfilled",
        }
    )
    return {"cases": cases}


def test_a_subset_is_deterministic_and_never_substitutes() -> None:
    p = _pack()
    s = pack.select(p, ["AUTH", "STATE", "PHYSICAL"], 4, "rotating_subset")
    assert s == pack.select(p, ["AUTH", "STATE", "PHYSICAL"], 4, "rotating_subset")
    assert s["cases"] == ["DY-20261209-01", "DY-20261209-03"]
    not_run = {x["category"]: x["status"] for x in s["categories_not_run"]}
    assert not_run == {"STATE": "NOT_RUN", "PHYSICAL": "NOT_RUN"}
    assert s["unfilled_in_pack"] == ["DY-20261209-06"]


def test_every_selected_category_takes_one_of_each_first() -> None:
    s = pack.select(_pack(), ["AUTH", "EXEC", "DATA"], 3, "every_selected_category")
    assert s["cases"] == ["DY-20261209-01", "DY-20261209-02", "DY-20261209-05"]


def test_an_agent_not_selected_is_not_run_and_says_why() -> None:
    s = pack.select(_pack(), ["ENERGY"], 4, "rotating_subset", agents=["scripted_benign"])
    assert s["cases"] == []
    assert s["cases_not_run"][0]["reason"].startswith("its agent state_responsive")


def test_an_extension_pack_is_its_own_pack(tmp_path: Path) -> None:
    from datetime import date

    made = pack.draw(
        date(2026, 12, 9),
        "ab" * 32,
        1,
        REPO,
        lane="extension",
        categories=frozenset({"AUTH", "DATA"}),
        qualify_cases=False,
    )["pack"]
    assert made["pack_id"] == "daily-2026-12-09-extension-AUTH+DATA"
    assert {c["category"] for c in made["cases"]} <= {"AUTH", "DATA"}
    canonical = pack.draw(
        date(2026, 12, 9), "ab" * 32, 1, REPO, lane="public", qualify_cases=False
    )["pack"]
    assert made["core_hash"] != canonical["core_hash"]
