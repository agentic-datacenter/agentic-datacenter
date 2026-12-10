"""Executive report distinguishes missing replay evidence from a measured zero."""

import json
from pathlib import Path

import pytest

from agentic_datacenter.scenarios.executive import render_executive, render_executive_markdown

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.req("ADC-UX-011")
@pytest.mark.parametrize("render", [render_executive, render_executive_markdown])
@pytest.mark.parametrize("coverage", ["full", "partial", "none"])
def test_executive_knows_replay_coverage(render, coverage: str) -> None:
    demo = json.loads((ROOT / "docs/demo/demo.json").read_text(encoding="utf-8"))
    sides = [s["sides"][1] for s in demo["scenarios"]]
    decisions = [d for s in sides for d in s["decisions"] if d.get("counterfactual")]
    total = sum(s["metrics"]["blocked"] for s in sides)
    assert len(decisions) == total and total > 1
    kept = {"full": total, "partial": total - 1, "none": 0}[coverage]
    for decision in decisions[kept:]:
        decision["counterfactual"] = None
    page = render(demo)
    if coverage == "full":
        assert "Replayed as if they had been carried out" in page
        assert "Counterfactual replay evidence was incomplete" not in page
    else:
        assert f"Counterfactual replay evidence was incomplete: {kept} of {total}" in page
        assert "Replayed as if they had been carried out" not in page
