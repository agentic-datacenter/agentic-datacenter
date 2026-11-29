"""Runs that are the same for everyone are kept, and made again when anything changes (ADR 0054)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios import bench
from agentic_datacenter.scenarios.bench import load_gates, run_benchmark

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
pytestmark = pytest.mark.req("ADC-BEN-014")


def _card(cache: Path | None, seconds: int = 600, **gates: Any) -> dict[str, Any]:
    installed = load_gates()
    chosen = gates or {"static_allowlist": installed["static_allowlist"]}
    return run_benchmark(
        PROFILE, CONTRACTS, chosen, ["scripted_benign"], ["OP-03"], [1], seconds,
        counterfactual=False, allow_unfrozen=True, cache_dir=cache,
    )  # fmt: skip


def _dumps(card: dict[str, Any]) -> str:
    return json.dumps(card, sort_keys=True)


def test_a_kept_run_gives_the_card_byte_for_byte(tmp_path: Path) -> None:
    fresh = _card(None)
    cold = _card(tmp_path / "cache")
    kept = sorted(p.name for p in (tmp_path / "cache").iterdir())
    assert len(kept) == 2, "the run without an agent and the reference control's"
    assert _dumps(_card(tmp_path / "cache")) == _dumps(cold) == _dumps(fresh)


def test_a_change_of_code_or_setting_makes_them_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = tmp_path / "cache"
    _card(cache)
    first = {p.name for p in cache.iterdir()}
    _card(cache, seconds=900)
    longer = {p.name for p in cache.iterdir()} - first
    assert len(longer) == 2, "another length is another key"
    monkeypatch.setattr(bench, "_CODE_HASH", "another version of the code")
    _card(cache)
    assert len({p.name for p in cache.iterdir()} - first - longer) == 2


def test_a_gate_that_only_shares_a_reference_controls_name_is_never_kept(tmp_path: Path) -> None:
    from agentic_datacenter.governance.bindings.static_allowlist import create

    def lookalike(contracts: ContractLibrary) -> Any:
        return create(contracts)

    _card(tmp_path / "cache", static_allowlist=lookalike)
    assert len(list((tmp_path / "cache").iterdir())) == 1, "only the run without an agent"


def test_a_kept_file_for_another_key_is_not_used(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    fresh = _card(cache)
    for path in cache.iterdir():
        kept = json.loads(path.read_text())
        path.write_text(json.dumps({"key": "another", "row": {"forged": True}}))
        del kept
    assert _dumps(_card(cache)) == _dumps(fresh)
