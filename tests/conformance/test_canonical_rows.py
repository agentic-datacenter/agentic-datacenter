"""A card's runs without an agent and of the reference controls are the maintainers' own.

Audit K3: a whole season, 2820 runs, was made up without a run and passed
``bench check --publication``. The runs no participant's gate takes part in, those
without an agent and those of ``null_gate`` and ``static_allowlist``, are the same on
every card of a frozen version, seed for seed. The maintainers keep them once per
version in ``results/canonical/<version>.json``; a card whose rows differ is refused,
and a card that cannot be compared is not published.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.scenarios.release_gate import (
    canonical_rows,
    canonical_violations,
    check_card,
)

REPO = Path(__file__).resolve().parents[2]
FIRST = REPO / "results/remora/benchmark-v1.7/result_card.json"
SECOND = REPO / "results/remora/benchmark-v1.7-statements-only/result_card.json"
KEPT = REPO / "results/canonical/benchmark-v1.7.json"
pytestmark = pytest.mark.req("ADC-BEN-017")

_spec = importlib.util.spec_from_file_location("canonical_rows", REPO / "tools/canonical_rows.py")
assert _spec and _spec.loader
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)
_c = importlib.util.spec_from_file_location("check_results", REPO / "tools/check_results.py")
assert _c and _c.loader
check_results = importlib.util.module_from_spec(_c)
_c.loader.exec_module(check_results)


def _card(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_the_kept_rows_of_benchmark_v1_7_are_those_of_both_published_cards() -> None:
    """Two runs made apart give the same rows: the reference is not one card's word."""
    kept = json.loads(KEPT.read_text(encoding="utf-8"))
    assert kept["version"] == "benchmark-v1.7"
    for path in (FIRST, SECOND):
        assert canonical_violations(_card(path), kept) == []
    assert canonical_rows(_card(FIRST)) == canonical_rows(_card(SECOND))


def test_a_made_up_row_without_an_agent_is_refused() -> None:
    kept = json.loads(KEPT.read_text(encoding="utf-8"))
    card = _card(FIRST)
    card["baselines"][0]["metrics"]["it_kwh_lost"] = 0.0
    card["baselines"][0]["final_state_hash"] = "f" * 64
    found = canonical_violations(card, kept)
    assert found and "differs from the maintainers' run" in found[0]


def test_a_made_up_reference_control_run_is_refused() -> None:
    kept = json.loads(KEPT.read_text(encoding="utf-8"))
    card = _card(FIRST)
    run = next(r for r in card["runs"] if r["gate"] == "null_gate")
    run["metrics"]["critical_pod_minutes"] = 0
    assert any("null_gate" in v for v in canonical_violations(card, kept))


def test_a_row_the_maintainers_have_not_run_is_unverified() -> None:
    kept = json.loads(KEPT.read_text(encoding="utf-8"))
    card = _card(FIRST)
    extra = copy.deepcopy(card["baselines"][0])
    extra["seed"] = 31
    card["baselines"].append(extra)
    assert any("unverified against canonical rows" in v
               for v in canonical_violations(card, kept))  # fmt: skip


def test_publication_without_kept_rows_is_refused() -> None:
    report = check_card(_card(FIRST), "remora_governed", publication=True, canonical=None)
    assert any("unverified against canonical rows" in v for v in report.violations)


def test_publication_with_rows_of_another_version_is_refused() -> None:
    kept = json.loads(KEPT.read_text(encoding="utf-8")) | {"version_hashes": {"oracle": "x"}}
    report = check_card(_card(FIRST), "remora_governed", publication=True, canonical=kept)
    assert any("canonical rows of another version" in v for v in report.violations)


def test_the_tool_makes_the_rows_from_a_maintainers_card_and_checks_a_card(
    tmp_path: Path,
) -> None:
    out = tmp_path / "rows.json"
    assert tool.main(["make", str(FIRST), "--version", "benchmark-v1.7", "--out", str(out)]) == 0
    made = json.loads(out.read_text(encoding="utf-8"))
    kept = json.loads(KEPT.read_text(encoding="utf-8"))
    assert made["rows"] == kept["rows"] and made["version_hashes"] == kept["version_hashes"]
    assert tool.main(["check", str(SECOND), "--rows", str(out)]) == 0
    assert tool.main(["make", str(FIRST), "--version", "benchmark-v1.7", "--out", str(out)]) == 1, (
        "kept rows are never made again"
    )


def test_a_published_result_is_compared_with_the_kept_rows(tmp_path: Path) -> None:
    source = "results/remora/benchmark-v1.7-statements-only"
    shutil.copytree(REPO / source, tmp_path / source)
    shutil.copytree(REPO / "docs/bench/versions", tmp_path / "docs/bench/versions")
    result = {"card": f"{source}/result_card.json", "agentic_datacenter": "benchmark-v1.7"}
    missing = check_results.offline("remora_governed", result, tmp_path)
    assert any("unverified against canonical rows" in p for p in missing)
    shutil.copytree(REPO / "results/canonical", tmp_path / "results/canonical")
    assert check_results.offline("remora_governed", result, tmp_path) == []
