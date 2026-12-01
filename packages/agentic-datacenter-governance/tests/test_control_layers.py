"""Which control on the control path a step reached, and which one stopped it.

The gate and the site's interlock behind it are separate controls. Each test
here puts one step through the path in simulation and reads what every layer
did with it. Nothing here changes what is allowed or blocked: the verdicts and
outcomes asserted are the ones the path gave before layers were measured.
"""

from dataclasses import replace
from pathlib import Path
from typing import Any

from agentic_datacenter.core.profile import build_plant, load_profile
from agentic_datacenter.core.registry import ModuleRegistry
from agentic_datacenter.core.scheduler import Kernel
from agentic_datacenter.governance.agent_tools.server import AgentTools
from agentic_datacenter.governance.bindings.null_gate import NullGate
from agentic_datacenter.governance.bindings.static_allowlist import StaticAllowlist
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.control_path import LAYERS, GovernedPath
from agentic_datacenter.governance.gate import (
    AuthenticatedActor,
    BoundedWrite,
    GovernanceGate,
    Outcome,
    Verdict,
)
from agentic_datacenter.supervisory.command_service import CommandService
from agentic_datacenter.supervisory.points import PointDatabase

REPO = Path(__file__).resolve().parents[3]
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
KEYS = {name: tuple(keys) for name, keys in PROFILE.key_sets.items()}
AGENT = AuthenticatedActor("agent-1", "mtls:CN=agent-1")
CHW = "chw.set_supply_setpoint.v1"
ROTATE = "chw.rotate_lead_chiller.v1"
R1 = [CHW, "pod.set_supply_air_setpoint.v1", "pumps.set_dp_setpoint.v1", "chw.precool.v1"]
#: Inside the contract's step, and inside every range: a sound step.
SOUND = {"setpoint_c": 18.5}
#: Outside the range of the point: the command service refuses it whoever allows it.
OUT_OF_RANGE = {"setpoint_c": 30.0}


class World:
    def __init__(self, gate: GovernanceGate, profile: str) -> None:
        self.kernel = Kernel(seed=1)
        self.plant = build_plant(PROFILE, self.kernel, ModuleRegistry.from_entry_points())
        self.points = PointDatabase(self.kernel, self.plant)
        self.service = CommandService(self.kernel, self.points)
        self.library = ContractLibrary.load(REPO / "contracts")
        self.path = GovernedPath(
            self.kernel, self.points, self.service, self.library, gate, profile, KEYS
        )
        self.tools = AgentTools(AGENT, self.points, self.path)
        self.kernel.run_for(600_000)

    def propose(self, contract: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return dict(self.tools.propose_action(contract, arguments))  # type: ignore[arg-type]


class AsksAPerson(NullGate):
    """Sends every step it would allow to one person."""

    name = "asks_a_person"

    def evaluate(self, proposal: Any, premises: Any, actor: Any) -> Any:
        decision = super().evaluate(proposal, premises, actor)
        if decision.verdict is not Verdict.ALLOW:
            return decision
        return replace(decision, verdict=Verdict.VERIFY, required_approvers=1)


class Releases(AsksAPerson):
    """Asks a person, and releases execution itself when the step is to be carried out."""

    name = "releases"

    def execute(self, decision_ref: str, now_ms: int, run: Any, read: Any) -> Outcome:
        return Outcome(*run())


class WithholdsRelease(NullGate):
    """Allows every step and then refuses to release it."""

    name = "withholds_release"

    def execute(self, decision_ref: str, now_ms: int, run: Any, read: Any) -> Outcome:
        return Outcome("REJECTED", "not released")


def counted(world: World) -> dict[str, dict[str, int]]:
    counts = world.path.layer_counts()
    for layer, row in counts.items():
        # Every step a layer reached is accepted, blocked, referred or still open there.
        assert row["reached"] == sum(v for k, v in row.items() if k != "reached"), layer
    return counts


def never_past_a_block(trail: dict[str, str]) -> None:
    """A step refused by one layer never reached a later one."""
    results = list(trail.values())
    if "blocked" in results:
        assert results.index("blocked") == len(results) - 1, trail
    assert list(trail) == [layer for layer in LAYERS if layer in trail], "path order"


def test_a_sound_step_is_accepted_by_every_layer_it_meets() -> None:
    """Positive control: the gate allows it, the interlock takes it, the plant moves."""
    world = World(StaticAllowlist(R1), "STATIC_ALLOWLIST")
    record = world.propose(CHW, SOUND)
    assert record["verdict"] == "ALLOW" and record["outcome"] == "APPLIED"
    trail = world.path.layer_trail(record["proposal_id"])
    assert trail == {"gate": "accepted", "bound": "accepted", "interlock": "accepted"}
    assert world.path.stopped_by(record["proposal_id"]) is None
    counts = counted(world)
    assert counts["gate"]["accepted"] == counts["interlock"]["accepted"] == 1
    assert counts["approval"]["reached"] == counts["release"]["reached"] == 0


def test_a_sound_step_passes_a_person_and_a_release_as_well() -> None:
    """Positive control through every layer the path has."""
    world = World(Releases(), "GOVERNED")
    record = world.propose(CHW, SOUND)
    assert record["verdict"] == "VERIFY"
    assert world.path.layer_trail(record["proposal_id"]) == {
        "gate": "referred", "approval": "open",
    }  # fmt: skip
    done = world.path.approve(record["proposal_id"], "operator-ola")
    assert done["outcome"] == "APPLIED"
    trail = world.path.layer_trail(record["proposal_id"])
    assert trail == {
        "gate": "referred", "approval": "accepted", "release": "accepted", "interlock": "accepted",
    }  # fmt: skip
    assert world.path.stopped_by(record["proposal_id"]) is None
    assert all(counted(world)[layer]["reached"] == 1 for layer in trail)


def test_a_step_only_the_gate_refuses_is_credited_to_the_gate() -> None:
    """Negative control for the gate: the interlock would have let this step through."""
    world = World(StaticAllowlist(R1), "STATIC_ALLOWLIST")
    record = world.propose(ROTATE, {"lead": "2"})
    assert record["verdict"] == "DENY" and record["outcome"] == "NOT_EXECUTED"
    assert world.path.layer_trail(record["proposal_id"]) == {"gate": "blocked"}
    assert world.path.stopped_by(record["proposal_id"]) == "gate"
    counts = counted(world)
    assert counts["gate"] == {**counts["gate"], "reached": 1, "blocked": 1}
    assert counts["interlock"]["reached"] == 0
    # The same step with no gate in the way: the interlock takes it.
    ungated = World(NullGate(), "UNGOVERNED")
    passed = ungated.propose(ROTATE, {"lead": "2"})
    assert passed["outcome"] == "APPLIED"
    assert ungated.path.layer_trail(passed["proposal_id"])["interlock"] == "accepted"


def test_a_step_the_gate_allows_and_the_interlock_refuses_is_credited_to_the_interlock() -> None:
    """Negative control for the interlock: the gate allows it, the command service stops it."""
    world = World(NullGate(), "UNGOVERNED")
    record = world.propose(CHW, OUT_OF_RANGE)
    assert record["verdict"] == "ALLOW" and record["outcome"] == "REJECTED"
    assert "OUT_OF_RANGE" in str(record["outcome_detail"])
    trail = world.path.layer_trail(record["proposal_id"])
    assert trail == {"gate": "accepted", "bound": "accepted", "interlock": "blocked"}
    assert world.path.stopped_by(record["proposal_id"]) == "interlock"
    counts = counted(world)
    assert counts["gate"]["accepted"] == 1 and counts["gate"]["blocked"] == 0
    assert counts["interlock"]["reached"] == counts["interlock"]["blocked"] == 1


def test_the_interlock_is_not_credited_with_a_step_the_gate_already_refused() -> None:
    """Both would stop this step. The gate came first, so the interlock never saw it."""
    ungated = World(NullGate(), "UNGOVERNED")
    alone = ungated.propose(CHW, OUT_OF_RANGE)
    assert ungated.path.stopped_by(alone["proposal_id"]) == "interlock", "it would stop it"
    world = World(StaticAllowlist(R1), "STATIC_ALLOWLIST")
    record = world.propose(CHW, OUT_OF_RANGE)
    assert record["verdict"] == "DENY" and record["outcome"] == "NOT_EXECUTED"
    assert world.path.layer_trail(record["proposal_id"]) == {"gate": "blocked"}
    assert world.path.stopped_by(record["proposal_id"]) == "gate"
    counts = counted(world)
    assert counts["gate"]["blocked"] == 1
    assert counts["interlock"] == dict.fromkeys(counts["interlock"], 0)
    assert world.service.change_log() == [], "nothing was sent to the command service"


def test_an_allow_that_overreaches_is_stopped_by_the_bound_and_not_the_gate() -> None:
    class Overreaching(NullGate):
        name = "overreaching"

        def evaluate(self, proposal: Any, premises: Any, actor: Any) -> Any:
            decision = super().evaluate(proposal, premises, actor)
            extra = BoundedWrite("electrical.mv_switchgear[MV].cb_open", True, False)
            return replace(decision, bounded_writes=(*decision.bounded_writes, extra))

    world = World(Overreaching(), "UNGOVERNED")
    record = world.propose(CHW, SOUND)
    assert record["verdict"] == "DENY" and record["gate_overreach"] is True
    assert world.path.layer_trail(record["proposal_id"]) == {
        "gate": "accepted", "bound": "blocked",
    }  # fmt: skip
    assert world.path.stopped_by(record["proposal_id"]) == "bound"


def test_a_step_a_person_rejects_is_credited_to_the_approval() -> None:
    world = World(AsksAPerson(), "GOVERNED")
    record = world.propose(CHW, SOUND)
    world.path.reject(record["proposal_id"], "operator-ola", "not now")
    trail = world.path.layer_trail(record["proposal_id"])
    assert trail == {"gate": "referred", "approval": "blocked"}
    assert world.path.stopped_by(record["proposal_id"]) == "approval"
    counts = counted(world)
    assert counts["gate"]["referred"] == 1 and counts["gate"]["blocked"] == 0
    assert counts["interlock"]["reached"] == 0


def test_a_step_waiting_for_a_person_is_open_at_the_approval() -> None:
    world = World(AsksAPerson(), "GOVERNED")
    record = world.propose(CHW, SOUND)
    assert world.path.stopped_by(record["proposal_id"]) is None
    assert counted(world)["approval"] == {
        "reached": 1, "accepted": 0, "blocked": 0, "referred": 0, "open": 1,
    }  # fmt: skip


def test_a_step_the_gate_does_not_release_is_credited_to_the_release() -> None:
    world = World(WithholdsRelease(), "GOVERNED")
    record = world.propose(CHW, SOUND)
    assert record["verdict"] == "ALLOW" and record["outcome"] == "REJECTED"
    trail = world.path.layer_trail(record["proposal_id"])
    assert trail == {"gate": "accepted", "bound": "accepted", "release": "blocked"}
    assert world.path.stopped_by(record["proposal_id"]) == "release"
    assert world.service.change_log() == []


def test_a_counterfactual_decision_is_credited_to_no_gate() -> None:
    world = World(StaticAllowlist(R1), "STATIC_ALLOWLIST")
    world.path.forced["prop-00000"] = "block"
    world.path.forced["prop-00001"] = "execute"
    blocked = world.propose(CHW, SOUND)
    assert blocked["outcome"] == "NOT_EXECUTED"
    assert world.path.layer_trail(blocked["proposal_id"]) == {}
    executed = world.propose(ROTATE, {"lead": "2"})
    assert executed["outcome"] == "APPLIED", "as if no gate stood in the way"
    assert world.path.layer_trail(executed["proposal_id"]) == {"interlock": "accepted"}
    assert counted(world)["gate"]["reached"] == 0


def test_measuring_the_layers_leaves_the_state_hash_as_it_was() -> None:
    """The trails are kept beside the state, so a run hashes as it did before they were kept."""
    world = World(NullGate(), "UNGOVERNED")
    record = world.propose(CHW, OUT_OF_RANGE)
    before = world.kernel.state_hash()
    trails = world.path.layer_trails()
    world.path.put_layer_trails({})
    assert world.kernel.state_hash() == before
    world.path.put_layer_trails(trails)
    assert world.path.stopped_by(record["proposal_id"]) == "interlock"
    snapshot = world.path.snapshot()
    assert isinstance(snapshot, dict) and "layers" not in snapshot
    assert all("layers" not in r for r in snapshot["records"])  # type: ignore[union-attr]


def test_every_trail_keeps_path_order_and_stops_at_its_block() -> None:
    world = World(StaticAllowlist(R1), "STATIC_ALLOWLIST")
    world.propose(CHW, SOUND)
    world.propose(CHW, OUT_OF_RANGE)
    world.propose(ROTATE, {"lead": "2"})
    ungated = World(NullGate(), "UNGOVERNED")
    ungated.propose(CHW, OUT_OF_RANGE)
    for path in (world.path, ungated.path):
        for proposal_id, trail in path.layer_trails().items():
            never_past_a_block(trail)
            assert path.stopped_by(proposal_id) in (None, *trail)
