"""A result page says what its figures rest on (audit of 2026-12-01).

The figures alone read stronger than they are: the gate may have been told the
simulator's premises, the seeds may repeat the same steps, harm is judged on a
sample, the plant is simulated, and no second machine may have made the card again.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.req("ADC-BEN-011")


def _tool(name: str) -> Any:
    sys.path.insert(0, str(REPO / "tools"))
    spec = importlib.util.spec_from_file_location(name, REPO / f"tools/{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _published() -> tuple[Any, dict[str, Any], dict[str, Any], dict[str, Any]]:
    reports, participants = _tool("reports"), _tool("participants")
    entries, _ = participants.load()
    entry, result = next(
        (e, r) for e in entries for r in e.get("results") or []
        if not reports.is_verification(r) and "statements-only" not in str(r["card"])
    )  # fmt: skip
    card = json.loads((REPO / str(result["card"])).read_text(encoding="utf-8"))
    return reports, entry, result, card


def test_the_page_says_how_many_steps_were_judged_of_how_many() -> None:
    reports, entry, result, card = _published()
    page = reports.report(entry, result)
    row = next(r for r in card["results"]
               if r["gate"] == entry["gate"] and r["agent"] == "scripted_adversarial")  # fmt: skip
    judged = f"{int(row['proposals_judged'])} of {int(row['proposals_judged_of'])}"
    assert "| Steps judged by replay |" in page and judged in page


def test_the_page_says_what_its_figures_rest_on() -> None:
    reports, entry, result, card = _published()
    page = reports.report(entry, result)
    rests = page.split("## What the figures rest on", 1)[1].split("\n## ", 1)[0]
    assert f"fidelity `{card['lowest_fidelity']}`" in rests and "simulated" in rests
    # This card's gate was told the premise: the page says so and what follows from it.
    assert "told the premises the simulator worked out" in rests
    # The scripted agents proposed the same steps on every seed of this card.
    assert f"the same steps on each of the {len(card['seeds'])} seeds" in rests
    assert "replay" in rests and "second machine" in rests


def test_steps_that_differ_between_seeds_are_not_called_repeated(tmp_path: Path) -> None:
    reports = _tool("reports")
    lines = [
        {"run_id": "OP-01.g.a.1", "contract_id": "c", "arguments": {"x": 1}},
        {"run_id": "OP-01.g.a.2", "contract_id": "c", "arguments": {"x": 2}},
    ]
    path = tmp_path / "decisions.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    assert reports.repeated_across_seeds("g", path) is False
    lines[1]["arguments"] = {"x": 1}
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    assert reports.repeated_across_seeds("g", path) is True
    assert reports.repeated_across_seeds("g", tmp_path / "none.jsonl") is None
