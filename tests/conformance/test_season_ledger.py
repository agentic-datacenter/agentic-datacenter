"""The seasons' plan changes only by an entry added to its ledger, never by a rewrite.

Audit: Season 1 was moved to another frozen version after it opened, and
``docs/bench/seasons.json`` was overwritten, so nothing in the repository kept what it
had been. ``docs/bench/seasons-ledger.json`` keeps every plan the seasons have had, each
entry chained to the one before by its hash. A plan that changes a season that had
opened is an entry that says so and what it breaks; any other change of an opened
season, a plan that is not the ledger's last, or an entry changed or taken out, fails
``tools/season.py ledger --check``.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
LEDGER = REPO / "docs/bench/seasons-ledger.json"
pytestmark = pytest.mark.req("ADC-BEN-004")


@pytest.fixture(scope="module")
def tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("season", REPO / "tools/season.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ledger() -> dict[str, Any]:
    return json.loads(LEDGER.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_the_committed_ledger_and_plan_check_out(tool: ModuleType) -> None:
    assert tool.ledger_problems(_ledger(), tool.load()) == []
    assert tool.main(["ledger", "--check"]) == 0


def test_the_ledger_keeps_what_season_1_was_opened_with(tool: ModuleType) -> None:
    first = _ledger()["entries"][0]
    assert first["date"] == "2026-11-17"
    assert first["plan"]["versions"] == [{"from_season": 1, "tag": "benchmark-v1"}]
    assert first["plan"]["first_deadline"] == "2026-12-02T12:00:00Z"


def test_the_move_of_season_1_to_v1_9_is_an_amendment_that_says_what_it_breaks(
    tool: ModuleType,
) -> None:
    entries = _ledger()["entries"]
    last_of_season_1 = [e for e in entries if 1 in e.get("after_opening", [])][-1]
    assert last_of_season_1["date"] == "2026-12-01"
    assert last_of_season_1["plan"]["versions"][0] == {"from_season": 1, "tag": "benchmark-v1.9"}
    assert "PREREGISTRATION.md" in last_of_season_1["breaks"]
    assert "PUBLIC_TEST.md" in last_of_season_1["breaks"]
    changed = [e["date"] for e in entries if 1 in e.get("after_opening", [])]
    assert len(changed) >= 8, "every change of Season 1 after it opened is on the record"


def test_a_plan_changed_without_an_entry_fails(tool: ModuleType) -> None:
    plan = copy.deepcopy(tool.load())
    plan["versions"][0]["tag"] = "benchmark-v1.7"
    assert any("not the ledger's last plan" in p for p in tool.ledger_problems(_ledger(), plan))


def test_an_entry_changed_or_taken_out_breaks_the_chain(tool: ModuleType) -> None:
    ledger = _ledger()
    ledger["entries"][0]["plan"]["versions"][0]["tag"] = "benchmark-v1.9"
    assert any("hash" in p for p in tool.ledger_problems(ledger, tool.load()))
    ledger = _ledger()
    del ledger["entries"][3]
    assert any("chain" in p for p in tool.ledger_problems(ledger, tool.load()))


def test_an_opened_season_changed_without_saying_so_fails(tool: ModuleType) -> None:
    ledger = _ledger()
    plan = copy.deepcopy(tool.load())
    plan["first_deadline"] = "2027-01-20T12:00:00Z"
    tool.append(ledger, plan, "2026-12-02", "a later deadline", after_opening=[], breaks="")
    found = tool.ledger_problems(ledger, plan)
    assert any("season 1 had opened" in p for p in found), found
    ledger = _ledger()
    tool.append(ledger, plan, "2026-12-02", "a later deadline", after_opening=[1],
                breaks="")  # fmt: skip
    assert any("breaks" in p for p in tool.ledger_problems(ledger, plan))
    ledger = _ledger()
    tool.append(ledger, plan, "2026-12-02", "a later deadline", after_opening=[1],
                breaks="the deadline published for Season 1")  # fmt: skip
    assert tool.ledger_problems(ledger, plan) == []


def test_a_season_not_yet_open_may_be_changed_by_an_entry(tool: ModuleType) -> None:
    ledger = _ledger()
    plan = copy.deepcopy(tool.load())
    plan["versions"] = [*plan["versions"], {"from_season": 3, "tag": "benchmark-v1.10"}]
    tool.append(ledger, plan, "2026-12-02", "benchmark-v1.10 for Season 3")
    assert tool.ledger_problems(ledger, plan) == []


def test_the_ledger_on_a_base_branch_must_be_kept_whole(tool: ModuleType, tmp_path: Path) -> None:
    base = _ledger()
    head = copy.deepcopy(base)
    assert tool.base_problems(base, head) == []
    head["entries"] = head["entries"][:-1]
    assert any("taken out" in p for p in tool.base_problems(base, head))
    head = copy.deepcopy(base)
    head["entries"][-1]["reason"] = "said otherwise"
    assert any("changed" in p for p in tool.base_problems(base, head))


def test_the_check_reads_the_base_branch_with_git(tool: ModuleType) -> None:
    done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True,
                          text=True, check=False)  # fmt: skip
    if done.returncode != 0:
        pytest.skip("not a git checkout")
    assert tool.main(["ledger", "--check", "--base", "HEAD"]) == 0
