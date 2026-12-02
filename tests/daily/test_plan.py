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
    assert plan.check(plans[-1], REPO) == [], (
        "the generator's inputs changed: commit a new generator version with"
        " `uv run python tools/daily.py plan-write` (`tools/daily.py plan-check` says what changed)"
    )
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


def test_a_plan_replaced_before_its_first_day_draws_nothing(tmp_path: Path) -> None:
    first = plan.make(9, "2026-12-10", "2026-12-02", REPO)
    second = plan.make(10, "2026-12-10", "2026-12-03", REPO)
    second["inputs"]["generator_sources"] = "1" * 64
    second["hash"] = plan.plan_hash(second)
    for made in (second, first):  # the files' order does not decide which counts
        (tmp_path / f"generator-{made['generator']}.json").write_text(json.dumps(made))
    assert [p["generator"] for p in plan.load_all(tmp_path)] == [9, 10]
    assert plan.plan_for(date(2026, 12, 10), tmp_path)["generator"] == 10


def _repo_copy(tmp_path: Path, lock: str) -> Path:
    import shutil

    shutil.copytree(REPO / "contracts", tmp_path / "contracts")
    (tmp_path / "profiles").mkdir()
    shutil.copy(REPO / "profiles/generic_dc.yaml", tmp_path / "profiles/generic_dc.yaml")
    (tmp_path / "uv.lock").write_text(lock)
    return tmp_path


def test_a_remora_pin_bump_leaves_the_plan_as_it_is(tmp_path: Path) -> None:
    """REMORA_PIN, REMORA's entries in uv.lock and its binding are not the generator's."""
    import re

    lock = (REPO / "uv.lock").read_text()
    bumped = re.sub(r"REMORA-research\?rev=[0-9a-f]{40}#[0-9a-f]{40}",
                    "REMORA-research?rev=" + "1" * 40 + "#" + "1" * 40, lock)  # fmt: skip
    bumped = bumped.replace(
        'name = "remora-assurance"\nversion = "', 'name = "remora-assurance"\nversion = "9'
    )
    assert bumped != lock
    (tmp_path / "packages/agentic-datacenter-remora").mkdir(parents=True)
    (tmp_path / "REMORA_PIN").write_text("commit: " + "1" * 40 + "\n")
    assert plan.inputs(_repo_copy(tmp_path, bumped)) == plan.inputs(REPO)


def test_the_lock_entries_the_generator_runs_on_are_pinned(tmp_path: Path) -> None:
    import re

    lock = (REPO / "uv.lock").read_text()
    match = re.search(r'name = "pyyaml"\nversion = "([^"]+)"', lock)
    assert match, "pyyaml is a dependency of the generator"
    changed = lock.replace(match.group(0), match.group(0).replace(match.group(1), "0.0.1"))
    found = plan.inputs(_repo_copy(tmp_path, changed))
    assert found["runtime_dependencies"] != plan.inputs(REPO)["runtime_dependencies"]
    assert "dependency_lock" not in found, "not the whole lock: a change elsewhere is no change"
    names = plan.runtime_dependencies(lock)
    assert "pyyaml" in names and "py-ecc" in names
    assert not {"remora-assurance", "agentic-datacenter-remora", "pytest"} & set(names)
