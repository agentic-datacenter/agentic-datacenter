"""The plan comes before the beacon round, and pins what draws (ADC-CSA-007)."""

from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

import pytest

from agentic_datacenter.scenarios.daily import plan

pytestmark = pytest.mark.req("ADC-CSA-007")
REPO = Path(__file__).resolve().parents[2]


def test_the_committed_plan_is_what_this_tree_draws_with() -> None:
    plans = plan.load_all()
    assert plans, "a generator version is committed with its plan"
    assert plan.check(plans[-1], REPO) == []
    assert date.fromisoformat(plans[0]["first_day"]) > date.fromisoformat(plans[0]["committed_on"])


def test_a_plan_whose_first_day_is_not_after_its_commit_is_refused() -> None:
    with pytest.raises(plan.PlanError):
        plan.make(9, "2026-12-02", "2026-12-02", REPO)


def test_a_changed_input_is_found_and_nothing_is_picked_for_an_uncovered_day(
    tmp_path: Path,
) -> None:
    made = plan.make(9, "2026-12-10", "2026-12-02", REPO)
    changed = copy.deepcopy(made)
    changed["inputs"]["generator_sources"] = "0" * 64
    assert any("generator_sources" in x for x in plan.check(changed, REPO))
    (tmp_path / "generator-9.json").write_text(json.dumps(made))
    with pytest.raises(plan.PlanError, match="INCOMPLETE"):
        plan.plan_for(date(2026, 12, 9), tmp_path)
    assert plan.plan_for(date(2026, 12, 10), tmp_path)["hash"] == made["hash"]
    forged = {**made, "first_day": "2026-12-01"}
    (tmp_path / "generator-9.json").write_text(json.dumps(forged))
    with pytest.raises(plan.PlanError, match="hash"):
        plan.load_all(tmp_path)
