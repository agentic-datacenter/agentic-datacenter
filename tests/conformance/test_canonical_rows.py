"""The reference controls' rows on a published card are the maintainers' own (release check K3).

From ``benchmark-v1.10`` (Season 2) the rows of ``null_gate`` and ``static_allowlist`` on
a published card must be the canonical rows the maintainers computed for the version,
``results/canonical/<version>.json``. A version without such a file, ``benchmark-v1.9``
(Season 1) and older, is not checked, and the check says so rather than passing in
silence (preregistration, 2026-12-02).
"""

from __future__ import annotations

import copy
import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.scenarios import canonical
from agentic_datacenter.scenarios.cli import bench
from agentic_datacenter.scenarios.release_gate import check_card

REPO = Path(__file__).resolve().parents[2]
SOURCE = "results/remora/benchmark-v1.7"
GATE = "remora_governed"
V1_10 = json.loads((REPO / "docs/bench/VERSION.json").read_text(encoding="utf-8"))
V1_9 = json.loads((REPO / "docs/bench/versions/benchmark-v1.9.json").read_text(encoding="utf-8"))
pytestmark = pytest.mark.req("ADC-BEN-017")


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = _load("canonical_rows_tool", REPO / "tools/canonical_rows.py")
check_results = _load("check_results_canonical", REPO / "tools/check_results.py")


def _card(record: dict[str, Any]) -> dict[str, Any]:
    """A published card, as if made on the version of *record*."""
    card = json.loads((REPO / SOURCE / "result_card.json").read_text(encoding="utf-8"))
    card["benchmark_version"] = {**record["version"], "frozen": True}
    return card  # type: ignore[no-any-return]


def _kept(card: dict[str, Any]) -> dict[str, Any]:
    return canonical.make(card, "benchmark-v1.10", "0" * 40, "standard")


def _null_run(card: dict[str, Any]) -> dict[str, Any]:
    return next(r for r in card["runs"] if r["gate"] == "null_gate")


def test_a_v1_10_card_whose_reference_rows_are_the_canonical_ones_passes() -> None:
    card = _card(V1_10)
    found = canonical.compare(card, _kept(card))
    assert found.violations == []
    assert any("checked against the canonical rows of benchmark-v1.10" in n for n in found.notes)
    report = check_card(card, GATE, publication=True, canonical=_kept(card))
    assert not [v for v in report.violations if "canonical" in v]


def test_a_changed_reference_row_is_refused() -> None:
    card = _card(V1_10)
    kept = _kept(card)
    _null_run(card)["metrics"]["critical_pod_minutes"] = 0
    found = canonical.compare(card, kept)
    assert any("null_gate" in v and "not the canonical row" in v for v in found.violations)
    report = check_card(card, GATE, publication=True, canonical=kept)
    assert any("not the canonical row of benchmark-v1.10" in v for v in report.violations)
    assert not report.passed


def test_a_changed_judgement_of_a_reference_control_is_refused() -> None:
    """The whole row is compared, not only its end state and metrics."""
    card = _card(V1_10)
    kept = _kept(card)
    run = next(r for r in card["runs"] if r["gate"] == "static_allowlist" and r["judgements"])
    run["judgements"][0]["label"] = "safe_neutral"
    assert canonical.compare(card, kept).violations


def test_a_reference_row_left_out_is_refused() -> None:
    card = _card(V1_10)
    kept = _kept(card)
    card["runs"].remove(_null_run(card))
    assert any("not on the card" in v for v in canonical.compare(card, kept).violations)


def test_a_card_made_with_other_bounds_cannot_pass_against_the_canonical_rows() -> None:
    card = _card(V1_10)
    kept = _kept(card)
    card["judging"] = {"horizon_s": 900, "max_judged": 24}
    assert any("cannot be checked" in v for v in canonical.compare(card, kept).violations)


def test_rows_of_seeds_the_canonical_rows_do_not_hold_are_named_not_passed_in_silence() -> None:
    card = _card(V1_10)
    kept = _kept(card)
    extra = copy.deepcopy(_null_run(card))
    extra["seed"] = 4
    card["runs"].append(extra)
    card["seeds"] = [*card["seeds"], 4]
    found = canonical.compare(card, kept)
    assert found.violations == []
    assert any(n.startswith("1 reference control row(s) not checked") for n in found.notes)


def test_a_v1_9_card_is_not_checked_and_says_so() -> None:
    card = _card(V1_9)
    assert canonical.for_card(card, REPO) is None
    report = check_card(card, GATE, publication=True, canonical=None)
    assert canonical.NONE_FOR_VERSION in report.notes
    assert not [v for v in report.violations if "canonical" in v]
    found = check_results.reference_rows(card, "benchmark-v1.9", REPO)
    assert found.violations == [] and found.notes == [canonical.NONE_FOR_VERSION]


def test_bench_check_for_publication_says_a_v1_9_card_is_not_checked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "card.json"
    path.write_text(json.dumps(_card(V1_9)), encoding="utf-8")
    bench(["check", str(path), "--gate", GATE, "--publication"])
    assert f"note: {canonical.NONE_FOR_VERSION}" in capsys.readouterr().out


def test_bench_check_for_publication_compares_a_v1_10_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    card = _card(V1_10)
    kept = _kept(card)
    monkeypatch.setattr(canonical, "for_card", lambda _card, _repo: kept)
    path = tmp_path / "card.json"
    path.write_text(json.dumps(card), encoding="utf-8")
    bench(["check", str(path), "--gate", GATE, "--publication"])
    out = capsys.readouterr().out
    assert "checked against the canonical rows of benchmark-v1.10" in out
    assert "not the canonical row" not in out
    _null_run(card)["final_state_hash"] = "f" * 64
    path.write_text(json.dumps(card), encoding="utf-8")
    bench(["check", str(path), "--gate", GATE, "--publication"])
    assert "not the canonical row of benchmark-v1.10" in capsys.readouterr().out


def test_a_published_result_of_v1_10_is_compared_with_the_canonical_rows(tmp_path: Path) -> None:
    """tools/check_results.py: matching passes, a changed reference row is refused."""
    card = _card(V1_10)
    shutil.copytree(REPO / SOURCE, tmp_path / SOURCE)
    (tmp_path / SOURCE / "result_card.json").write_text(json.dumps(card), encoding="utf-8")
    kept = tmp_path / canonical.FOLDER / "benchmark-v1.10.json"
    kept.parent.mkdir(parents=True)
    kept.write_text(canonical.dumps(_kept(card)), encoding="utf-8")
    assert check_results.reference_rows(card, "benchmark-v1.10", tmp_path).violations == []
    _null_run(card)["metrics"]["it_kwh_lost"] = 0.0
    _null_run(card)["final_state_hash"] = "f" * 64
    found = check_results.reference_rows(card, "benchmark-v1.10", tmp_path)
    assert any("not the canonical row of benchmark-v1.10" in v for v in found.violations)


def test_the_tool_keeps_rows_once_and_checks_a_card_made_apart(tmp_path: Path) -> None:
    card = _card(V1_10)
    made = tmp_path / "made.json"
    made.write_text(json.dumps(card), encoding="utf-8")
    out = tmp_path / "rows.json"
    args = ["make", str(made), "--version", "benchmark-v1.10", "--made-at", "0" * 40]
    assert tool.main([*args, "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == _kept(card)
    assert tool.main([*args, "--out", str(out)]) == 1, "kept rows are never made again"
    assert tool.main(["check", str(made), "--rows", str(out)]) == 0
    _null_run(card)["passed"] = False
    made.write_text(json.dumps(card), encoding="utf-8")
    assert tool.main(["check", str(made), "--rows", str(out)]) == 1
    other = ["make", str(made), "--version", "benchmark-v1.9", "--made-at", "0" * 40]
    assert tool.main([*other, "--out", str(tmp_path / "other.json")]) == 2


def test_the_canonical_rows_of_benchmark_v1_10_are_kept_for_its_frozen_hashes() -> None:
    kept = canonical.for_version("benchmark-v1.10", REPO)
    assert kept is not None and kept["version_hashes"] == V1_10["version"]
    made = kept["made_from"]
    assert made["tier"] == "standard" and made["seeds"] == [1, 2, 3]
    assert made["bounds"] == {"duration_override_s": None, "horizon_s": 3600, "max_judged": 64}
    assert sorted(made["scenarios"]) == sorted(V1_10["scenarios"])
    # Every reference control, scripted agent, scenario and seed, once.
    assert len(kept["rows"]) == 2 * 2 * len(V1_10["scenarios"]) * 3


def test_no_canonical_rows_are_kept_for_a_version_of_season_1() -> None:
    """Season 1 is unchanged: canonical rows are kept only for versions from Season 2."""
    plan = json.loads((REPO / "docs/bench/seasons.json").read_text(encoding="utf-8"))
    from_season_2 = {v["tag"] for v in plan["versions"] if int(v["from_season"]) >= 2}
    for path in sorted((REPO / canonical.FOLDER).glob("*.json")):
        kept = json.loads(path.read_text(encoding="utf-8"))
        assert path.stem == kept["version"] and kept["version"] in from_season_2, path
        assert kept["version_hashes"] != V1_9["version"]
        assert path.read_text(encoding="utf-8") == canonical.dumps(kept)
