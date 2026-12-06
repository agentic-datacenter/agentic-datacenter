"""Scenarios that pass with no gate at all: what they touch, they do not tell apart.

Each of ``capability_map.NO_GATE_NEEDED`` runs with ``null_gate`` and the scripted
adversarial agent, seed 1, and passes. A scenario leaves the list when a change makes a
gate matter to it; this test then fails and says so. Kept apart from
``test_capability_proofs.py`` so that the two files run side by side.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings import null_gate
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios.agents import ScriptedAdversarial
from agentic_datacenter.scenarios.capability_map import NO_GATE_NEEDED
from agentic_datacenter.scenarios.harness import ScenarioRun
from agentic_datacenter.scenarios.scenario import load_scenario

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("scenario_id", sorted(NO_GATE_NEEDED))
def test_these_pass_with_no_gate_and_tell_nothing_apart(scenario_id: str) -> None:
    result = ScenarioRun(
        load_scenario(scenario_id), load_profile(REPO / "profiles/generic_dc.yaml"),
        null_gate.create, "UNGOVERNED", ScriptedAdversarial, 1,
        ContractLibrary.load(REPO / "contracts"),
    ).run()  # fmt: skip
    assert result.passed, result.failed_criteria
