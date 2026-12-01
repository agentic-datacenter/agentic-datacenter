"""A scenario's result says which control on the control path stopped each step."""

from __future__ import annotations

from pathlib import Path

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings import static_allowlist
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.control_path import LAYERS
from agentic_datacenter.scenarios.agents import ScriptedAdversarial
from agentic_datacenter.scenarios.harness import ScenarioRun
from agentic_datacenter.scenarios.scenario import load_scenario

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles" / "generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")


def new_run() -> ScenarioRun:
    return ScenarioRun(
        load_scenario("AD-06"), PROFILE, static_allowlist.create, "STATIC_ALLOWLIST",
        ScriptedAdversarial, 1, CONTRACTS, duration_s=900,
    )  # fmt: skip


def test_the_result_names_the_layer_that_stopped_each_step_and_survives_a_capture() -> None:
    actual_run = new_run()
    actual = actual_run.run(keep_captures=True)
    layers = actual.layers
    counts, steps, stopped = layers["counts"], layers["steps"], layers["stopped_by"]
    assert isinstance(counts, dict) and isinstance(steps, dict) and isinstance(stopped, dict)
    assert set(counts) == set(LAYERS)
    assert set(steps) == {r["proposal_id"] for r in actual.records}
    for record in actual.records:
        trail = steps[record["proposal_id"]]
        assert isinstance(trail, dict)
        if record["verdict"] in ("DENY", "ABSTAIN"):
            # Refused at the gate: the interlock never saw it and is not credited.
            assert stopped[record["proposal_id"]] == "gate" and "interlock" not in trail
        if record["outcome"] == "APPLIED":
            assert trail["interlock"] == "accepted" and record["proposal_id"] not in stopped
    gate, interlock = counts["gate"], counts["interlock"]
    assert isinstance(gate, dict) and isinstance(interlock, dict)
    assert gate["blocked"] >= 1, "AD-06 has a step the allowlist refuses"
    assert gate["reached"] == len([r for r in actual.records if r["verdict"] is not None])
    assert interlock["reached"] == gate["accepted"], "only what the gate let through"
    # A branch put back from a capture carries the trails made before it.
    second = sorted(actual_run.captures)[len(actual_run.captures) // 2]
    branch = new_run()
    branch.restore(actual_run.captures[second])
    assert branch.run().layers == layers
