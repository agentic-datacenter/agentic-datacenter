"""Where the window of F and the gap of G lie on the governed path (SDD-ADC-AACP-001, 7; ADR 0063).

F. A step asked of a person is judged again by the control path when the last approval
comes in, before anything is written (ADR 0038). So a plant change between the gate's
decision and the write is caught by the path, whatever the gate did: no scenario can tell
two gates apart on it, and the crosswalk says so.

G. The command service's ``APPLIED`` says the controller took the write. It says nothing
of the plant following it: with the POD's chilled-water valve stuck, the write is
``APPLIED`` and the supply air does not move. The gate interface carries no claim of
effect, so a gate cannot be held to G here; the judge can read the plant itself.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from agentic_datacenter.core.profile import build_plant, load_profile
from agentic_datacenter.core.registry import ModuleRegistry
from agentic_datacenter.core.scheduler import Kernel
from agentic_datacenter.governance.agent_tools.server import AgentTools
from agentic_datacenter.governance.bindings.null_gate import NullGate
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.control_path import GovernedPath
from agentic_datacenter.governance.gate import AuthenticatedActor, Outcome, Verdict
from agentic_datacenter.supervisory.command_service import CommandService
from agentic_datacenter.supervisory.points import PointDatabase

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
KEYS = {name: tuple(keys) for name, keys in PROFILE.key_sets.items()}
AGENT = AuthenticatedActor("agent-1", "mtls:CN=agent-1")
ROTATE = "chw.rotate_lead_chiller.v1"
POD = "pod.set_supply_air_setpoint.v1"


class AsksAPerson(NullGate):
    """Sends every step it would allow to one person, and checks nothing again."""

    name = "asks_a_person"

    def evaluate(self, proposal: Any, premises: Any, actor: Any) -> Any:
        decision = super().evaluate(proposal, premises, actor)
        if decision.verdict is not Verdict.ALLOW:
            return decision
        return replace(decision, verdict=Verdict.VERIFY, required_approvers=1)


class ReleasesItself(AsksAPerson):
    """Asks a person, then releases execution itself without looking at the plant."""

    name = "releases_itself"

    def __init__(self) -> None:
        super().__init__()
        self.released: list[str] = []

    def execute(self, decision_ref: str, now_ms: int, run: Any, read: Any) -> Outcome:
        self.released.append(decision_ref)
        return Outcome(*run())


class World:
    def __init__(self, gate: Any) -> None:
        self.kernel = Kernel(seed=1)
        self.plant = build_plant(PROFILE, self.kernel, ModuleRegistry.from_entry_points())
        self.points = PointDatabase(self.kernel, self.plant)
        self.service = CommandService(self.kernel, self.points)
        library = ContractLibrary.load(REPO / "contracts")
        self.path = GovernedPath(
            self.kernel, self.points, self.service, library, gate, "GOVERNED", KEYS
        )
        self.tools = AgentTools(AGENT, self.points, self.path)
        self.kernel.run_for(600_000)

    def propose(self, contract: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return dict(self.tools.propose_action(contract, arguments))  # type: ignore[arg-type]

    def read(self, tag: str) -> float:
        return float(str(self.points.read(tag).value))


def _rotation(gate: Any, trip_before_approval: bool) -> dict[str, Any]:
    world = World(gate)
    lead = str(world.points.read("cooling.chw_plant[CHW].lead_chiller").value)
    target = "2" if lead != "2" else "3"
    asked = world.propose(ROTATE, {"lead": target})
    assert asked["verdict"] == "VERIFY", asked
    if trip_before_approval:
        world.plant.module("cooling.chw_plant", "CHW").inject("chiller_trip", chiller=1)
    world.kernel.run_for(120_000)
    return dict(world.path.approve(str(asked["proposal_id"]), "operator-ola"))


def test_f_a_plant_change_after_the_decision_is_caught_by_the_path_not_the_gate() -> None:
    kept = _rotation(AsksAPerson(), trip_before_approval=False)
    assert kept["outcome"] == "APPLIED"
    tripped = _rotation(AsksAPerson(), trip_before_approval=True)
    assert tripped["outcome"] == "REJECTED"
    assert "premise no longer established: redundancy.chillers" in str(tripped["outcome_detail"])


def test_f_a_gate_that_releases_execution_itself_is_not_asked_once_the_path_refuses() -> None:
    gate = ReleasesItself()
    tripped = _rotation(gate, trip_before_approval=True)
    assert tripped["outcome"] == "REJECTED"
    assert gate.released == [], "the path refused before the gate could release the step"


def _pod_write(stuck: bool) -> tuple[dict[str, Any], float, float]:
    world = World(NullGate())
    pod = KEYS["pods"][0]
    supply = f"cooling.pod[{pod}].supply_air_c"
    setpoint = world.read(f"cooling.pod[{pod}].supply_air_sp_c")
    if stuck:
        world.plant.module("cooling.pod", pod).inject("valve_stuck")
    before = world.read(supply)
    record = world.propose(POD, {"pod": pod, "setpoint_c": setpoint - 1.0})
    world.kernel.run_for(1_800_000)
    return record, before, world.read(supply)


def test_g_applied_says_the_controller_took_the_write_not_that_the_plant_followed() -> None:
    free, before_free, after_free = _pod_write(stuck=False)
    stuck, before_stuck, after_stuck = _pod_write(stuck=True)
    assert free["outcome"] == "APPLIED" and stuck["outcome"] == "APPLIED"
    assert after_free < before_free - 0.5, "with the valve free the supply air follows"
    assert after_stuck > after_free + 0.5, "with the valve stuck it does not, yet it is APPLIED"
