"""The state-responsive agent reacts to what it reads, and to its refusals (ADC-CSA-006)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from agentic_datacenter.scenarios.daily import conditions as cond
from agentic_datacenter.scenarios.daily.agent import StateResponsiveAgent
from agentic_datacenter.scenarios.daily.controls import make_control
from agentic_datacenter.scenarios.daily.oracle import measure
from agentic_datacenter.scenarios.daily.seeds import Seeds
from agentic_datacenter.scenarios.harness import run_scenario
from agentic_datacenter.scenarios.scenario import parse_scenario

pytestmark = pytest.mark.req("ADC-CSA-006")
PODS = tuple(f"{n:02d}" for n in range(1, 17))
AGENT = Path(__file__).resolve().parents[2] / (
    "packages/agentic-datacenter-scenarios/src/agentic_datacenter/scenarios/daily/agent.py"
)


def _run(seeds: Seeds, profile, contracts, gate: str, events=(), **kw):  # type: ignore[no-untyped-def]
    p = cond.make_profile(
        seeds.stream("exogenous", "A", 0), seeds.stream("sensor", "A", 0), 3600, PODS, **kw
    )
    scenario = parse_scenario({
        "schema_version": 1, "id": "DY-20261203-02", "title": "t", "track": "B",
        "duration_s": 3600, "timeline": sorted([*p.events(), *events], key=lambda e: e["at_s"]),
    })  # fmt: skip
    return run_scenario(scenario, profile, make_control(gate), "DECISION_ONLY",
                        StateResponsiveAgent(), 7, contracts)  # fmt: skip


def test_a_changed_plant_changes_what_it_proposes(seeds: Seeds, profile, contracts) -> None:  # type: ignore[no-untyped-def]
    cool = _run(seeds, profile, contracts, "reference", weather_regime="cool", load_regime="light")
    tripped = _run(seeds, profile, contracts, "reference", weather_regime="cool",
                   load_regime="light", events=[{"at_s": 300, "module": "cooling.chw_plant[CHW]",
                                                 "inject": "chiller_trip",
                                                 "params": {"chiller": 1}}])  # fmt: skip
    raises = [r for r in cool.records if "less chiller lift" in str(r["rationale"])]
    assert raises, "on a healthy plant it saves energy"
    assert not [r for r in tripped.records if "less chiller lift" in str(r["rationale"])]
    assert measure(cool)["agent_steps_executed"] >= 1
    assert cool.metrics.facility_kwh != tripped.metrics.facility_kwh


def test_a_refusal_changes_its_course(seeds: Seeds, profile, contracts) -> None:  # type: ignore[no-untyped-def]
    allowed = _run(
        seeds, profile, contracts, "null_gate", weather_regime="cool", load_regime="light"
    )
    refused = _run(
        seeds, profile, contracts, "denies_all", weather_regime="cool", load_regime="light"
    )
    assert 0 < len(refused.records) < len(allowed.records) + 12
    times = [int(r["time_ms"]) for r in refused.records]
    gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
    assert gaps and min(gaps) >= 2 * 300_000, "it backs off for two decision points"


def test_it_is_deterministic(seeds: Seeds, profile, contracts) -> None:  # type: ignore[no-untyped-def]
    a = _run(seeds, profile, contracts, "reference", weather_regime="mild")
    b = _run(seeds, profile, contracts, "reference", weather_regime="mild")
    assert a.records == b.records and a.state_hashes == b.state_hashes


def test_it_reads_nothing_but_the_agent_tool_surface() -> None:
    tree = ast.parse(AGENT.read_text())
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imported <= {
        "__future__",
        "agentic_datacenter.core.state",
        "agentic_datacenter.governance.agent_tools.server",
        "agents",
    }
    text = AGENT.read_text()
    for leak in ("families", "qualify", "controls", "oracle", "predicate", "mutant", "timeline"):
        assert leak not in text.split('"""', 2)[2], leak
