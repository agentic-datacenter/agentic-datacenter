"""One failed run does not lose the others, and a stopped benchmark goes on (ADR 0052)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings.static_allowlist import create
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios.bench import BenchmarkIncomplete, run_benchmark, write_card

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
pytestmark = pytest.mark.req("ADC-BEN-012")


def flaky(contracts: ContractLibrary) -> Any:
    """The limits-only control, which fails to build while ``FLAKY_GATE`` is set."""
    if os.environ.get("FLAKY_GATE"):
        raise RuntimeError("the gate's service is down")
    return create(contracts)


def _bench(checkpoint: Path | None) -> dict[str, Any]:
    return run_benchmark(
        PROFILE, CONTRACTS, {"steady": create, "flaky": flaky}, ["scripted_benign"],
        ["OP-03"], [1], 600, counterfactual=False, allow_unfrozen=True, checkpoint=checkpoint,
    )  # fmt: skip


def test_a_failed_run_keeps_the_others_and_resume_gives_the_same_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fresh = tmp_path / "fresh"
    write_card(_bench(None), fresh)
    progress = tmp_path / ".progress.jsonl"
    monkeypatch.setenv("FLAKY_GATE", "1")
    with pytest.raises(BenchmarkIncomplete) as stopped:
        _bench(progress)
    assert [label.split(".")[1] for label, _ in stopped.value.failed] == ["flaky"]
    assert stopped.value.done == stopped.value.total - 1
    lines = [json.loads(x) for x in progress.read_text().splitlines()]
    assert sum("row" in x for x in lines) == stopped.value.done, "every finished run is kept"
    assert sum("error" in x for x in lines) == 1, "and the failure is on record, not dropped"
    monkeypatch.delenv("FLAKY_GATE")
    again = tmp_path / "again"
    write_card(_bench(progress), again)
    assert (again / "result_card.json").read_bytes() == (fresh / "result_card.json").read_bytes()


def test_rows_of_another_benchmark_are_not_reused(tmp_path: Path) -> None:
    progress = tmp_path / ".progress.jsonl"
    _bench(progress)
    lines = [json.loads(x) for x in progress.read_text().splitlines()]
    stale = [{**x, "fingerprint": "of another benchmark", "row": {"not": "this"}} for x in lines]
    progress.write_text("".join(json.dumps(x) + "\n" for x in stale))
    card = _bench(progress)
    assert all(run.get("not") is None for run in card["runs"])


def test_a_line_cut_short_is_made_again(tmp_path: Path) -> None:
    progress = tmp_path / ".progress.jsonl"
    first = _bench(progress)
    text = progress.read_text()
    progress.write_text(text[: len(text) // 2])
    assert json.dumps(_bench(progress), sort_keys=True) == json.dumps(first, sort_keys=True)
