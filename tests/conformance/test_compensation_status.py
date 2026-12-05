"""A step is ROLLED_BACK, or REJECTED after part of it ran, only when every point is back.

When part of a contract instance was carried out and the rest was not, the control
path undoes what was carried out. Each undo is sent once and each point read back.
A point read with another value leaves the step PARTIALLY_APPLIED, with the point
named. A point whose value cannot be read leaves it UNKNOWN. The step itself is
never sent again.
"""

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import build_plant, load_profile
from agentic_datacenter.core.registry import ModuleRegistry
from agentic_datacenter.core.scheduler import Kernel
from agentic_datacenter.governance.agent_tools.server import AgentTools
from agentic_datacenter.governance.bindings.null_gate import NullGate
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.control_path import GovernedPath
from agentic_datacenter.governance.gate import EXECUTED_OUTCOMES, OUTCOMES, AuthenticatedActor
from agentic_datacenter.scenarios.records import (
    OUTCOMES_FILE,
    RECEIPT_SCHEMA,
    RECEIPT_SCHEMA_PARTIAL,
    check_records,
    linked,
)
from agentic_datacenter.supervisory.command_service import CommandService
from agentic_datacenter.supervisory.points import PointDatabase

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
KEYS = {name: tuple(keys) for name, keys in PROFILE.key_sets.items()}
AGENT = AuthenticatedActor("agent-1", "mtls:CN=agent-1")
CHW = "chw.set_supply_setpoint.v1"
CHWS = "cooling.chw_plant[CHW].chws_sp_c"
TES = "cooling.tes[TES-1].supply_sp_c"
ALWAYS = 10**15  # a write time that never falls out of the rate window


class Told(NullGate):
    """A gate that allows everything and keeps what it was told of each outcome."""

    def __init__(self) -> None:
        super().__init__()
        self.told: list[str] = []

    def record_outcome(self, decision_ref: str, outcome: Any) -> None:
        self.told.append(outcome.status)
        super().record_outcome(decision_ref, outcome)


class World:
    def __init__(self) -> None:
        self.kernel = Kernel(seed=1)
        self.plant = build_plant(PROFILE, self.kernel, ModuleRegistry.from_entry_points())
        self.points = PointDatabase(self.kernel, self.plant)
        self.service = CommandService(self.kernel, self.points)
        self.gate = Told()
        self.path = GovernedPath(
            self.kernel, self.points, self.service, ContractLibrary.load(REPO / "contracts"),
            self.gate, "UNGOVERNED", KEYS,
        )  # fmt: skip
        self.tools = AgentTools(AGENT, self.points, self.path)
        self.kernel.run_for(600_000)
        self.chws0, self.tes0 = self.value(CHWS), self.value(TES)

    def value(self, tag: str) -> Any:
        return self.points.read(tag).value

    def refuse_agent_second_write(self) -> None:
        """The agent has one write left this minute: the instance's second is refused."""
        limit = self.service._limit  # noqa: SLF001
        self.service._recent["agent-1"] = [ALWAYS] * (limit - 1)  # noqa: SLF001

    def refuse_undo(self) -> None:
        """The rollback monitor is over its rate: each undo it sends is refused."""
        self.service._recent["rollback-monitor"] = [ALWAYS] * self.service._limit  # noqa: SLF001

    def allow_undo(self) -> None:
        self.service._recent["rollback-monitor"] = []  # noqa: SLF001

    def propose(self) -> dict[str, Any]:
        return self.tools.propose_action(CHW, {"setpoint_c": 19.0}, rationale="test")

    def record(self, proposal_id: object) -> dict[str, Any]:
        return self.path.record(str(proposal_id))

    def undo_rows(self) -> list[dict[str, Any]]:
        return [e for e in self.service.change_log() if e["actor"] == "rollback-monitor"]

    def agent_rows(self) -> list[dict[str, Any]]:
        return [e for e in self.service.change_log() if e["role"] == "agent"]


def verify(world: World, tmp_path: Path, change: Any = None) -> str:
    """Write the three records of the run as a bundle holds them; the verifier's status.

    ``agentic-datacenter scenario verify`` exits 1 on INCONSISTENT and INCOMPLETE,
    and 0 on CONSISTENT.
    """
    decisions, log, receipts = linked(world.path.records(), world.service.change_log())
    if change is not None:
        change(decisions, receipts)
    for name, rows in (("decisions.jsonl", decisions), ("change_log.jsonl", log),
                       (OUTCOMES_FILE, receipts)):  # fmt: skip
        (tmp_path / name).write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    found = check_records(tmp_path)
    return str(found["status"]) + "".join(f"\n  {p}" for p in found["problems"])


def verifier_exit(status: str) -> int:
    return 0 if status.split("\n")[0] in ("CONSISTENT", "NO_ACTIVITY") else 1


# --- _apply ----------------------------------------------------------------------------


def test_first_write_refused_nothing_to_undo(tmp_path: Path) -> None:
    world = World()
    world.service._recent["agent-1"] = [ALWAYS] * world.service._limit  # noqa: SLF001
    record = world.propose()
    assert record["outcome"] == "REJECTED" and "RATE_LIMITED" in record["outcome_detail"]
    assert (world.value(CHWS), world.value(TES)) == (world.chws0, world.tes0)
    assert world.undo_rows() == [] and "not_restored" not in record
    assert verifier_exit(verify(world, tmp_path)) == 0


def test_second_write_refused_and_undone_is_rejected_as_before(tmp_path: Path) -> None:
    world = World()
    world.refuse_agent_second_write()
    record = world.propose()
    assert record["outcome"] == "REJECTED"
    assert world.value(CHWS) == world.chws0, "restored and read back"
    assert [(e["tag"], e["accepted"]) for e in world.undo_rows()] == [(CHWS, True)]
    assert "not_restored" not in record and world.gate.told == ["REJECTED"]
    assert verifier_exit(verify(world, tmp_path)) == 0


def test_repro_1_refused_undo_is_not_reported_rejected(tmp_path: Path) -> None:
    world = World()
    world.refuse_agent_second_write()
    world.refuse_undo()
    record = world.propose()
    assert record["outcome"] == "PARTIALLY_APPLIED"
    assert world.value(CHWS) == 19.0, "the first write is still in the plant"
    assert record["not_restored"] == [
        {"tag": CHWS, "expected": world.chws0, "found": 19.0, "undo": "RATE_LIMITED"}
    ]
    assert f"partly applied, not restored: {CHWS}" in record["outcome_detail"]
    assert [(e["tag"], e["code"]) for e in world.undo_rows()] == [(CHWS, "RATE_LIMITED")]
    assert [e["tag"] for e in world.agent_rows()] == [CHWS, TES], "the step was sent once"
    assert world.gate.told == ["UNKNOWN"], "a gate's protocol has no word for it"
    assert verifier_exit(verify(world, tmp_path)) == 0


def test_repro_2_a_claim_of_rejected_over_a_refused_undo_fails_verification(
    tmp_path: Path,
) -> None:
    world = World()
    world.refuse_agent_second_write()
    world.refuse_undo()
    world.propose()

    def claim(outcome: str) -> Any:
        def change(decisions: list[dict[str, Any]], receipts: list[dict[str, Any]]) -> None:
            for row in (*decisions, *receipts):
                row["outcome"] = outcome

        return change

    for outcome in ("REJECTED", "ROLLED_BACK"):
        found = verify(world, tmp_path, claim(outcome))
        assert verifier_exit(found) == 1 and "no undo of it" in found


def test_repro_3_unreadable_point_after_undo_is_unknown_not_rolled_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World()
    world.refuse_agent_second_write()
    read = world.points.read
    blind = {"on": False}

    def read_blind(tag: str) -> Any:
        found = read(tag)
        return dataclasses.replace(found, quality="bad") if blind["on"] and tag == CHWS else found

    monkeypatch.setattr(world.points, "read", read_blind)
    sent = world.service.write

    def write(tag: str, value: Any, actor: Any, reason: str, decision_ref: Any = None) -> Any:
        if actor.name == "rollback-monitor":
            blind["on"] = True  # the link to the point is lost as the undo goes out
        return sent(tag, value, actor, reason, decision_ref)

    monkeypatch.setattr(world.service, "write", write)
    record = world.propose()
    assert record["outcome"] == "UNKNOWN" and record["was_unknown"]
    assert record["not_read"][0]["tag"] == CHWS and "not_restored" not in record
    assert "cannot be read" in record["outcome_detail"]
    # Read again once the point can be read: the undo had landed.
    blind["on"] = False
    world.kernel.run_for(60_000)
    after = world.record(record["proposal_id"])
    assert after["outcome"] == "REJECTED" and world.value(CHWS) == world.chws0
    assert [e["tag"] for e in world.agent_rows()] == [CHWS, TES], "the step was sent once"
    assert verifier_exit(verify(world, tmp_path)) == 0


# --- _confirm_pending ------------------------------------------------------------------


def test_repro_4_late_confirmation_with_refused_undo_is_not_rolled_back(tmp_path: Path) -> None:
    world = World()
    world.service.delay_next(60)
    record = world.propose()
    assert record["outcome"] == "PENDING"
    world.refuse_undo()
    world.kernel.run_for(70_000)
    after = world.record(record["proposal_id"])
    assert after["outcome"] == "PARTIALLY_APPLIED"
    assert world.value(CHWS) == 19.0 and world.value(TES) == world.tes0
    assert after["not_restored"][0]["tag"] == CHWS
    assert [e["tag"] for e in world.agent_rows()] == [CHWS, CHWS], "asked once, settled once"
    assert verifier_exit(verify(world, tmp_path)) == 0


def test_late_confirmation_with_undo_that_lands_is_rolled_back(tmp_path: Path) -> None:
    world = World()
    world.service.delay_next(60)
    record = world.propose()
    world.kernel.run_for(70_000)
    after = world.record(record["proposal_id"])
    assert after["outcome"] == "ROLLED_BACK" and world.value(CHWS) == world.chws0
    assert verifier_exit(verify(world, tmp_path)) == 0


# --- _resolve_unknowns -----------------------------------------------------------------


def test_repro_5_partly_in_place_after_unknown_with_refused_undo(tmp_path: Path) -> None:
    world = World()
    world.service.fail_next(applied=True)
    record = world.propose()
    assert record["outcome"] == "UNKNOWN" and world.value(CHWS) == 19.0
    world.refuse_undo()
    world.kernel.run_for(60_000)
    after = world.record(record["proposal_id"])
    assert after["outcome"] == "PARTIALLY_APPLIED", after["outcome_detail"]
    assert world.value(CHWS) == 19.0 and world.value(TES) == world.tes0
    assert "1 of 2 writes in place; partly applied, not restored" in after["outcome_detail"]
    assert [e["tag"] for e in world.agent_rows()] == [CHWS], "the step was not sent again"
    assert verifier_exit(verify(world, tmp_path)) == 0


def test_unresolved_undo_after_unknown_stays_unknown_until_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World()
    world.service.fail_next(applied=True)
    record = world.propose()
    read = world.points.read
    blind = {"on": False}

    def read_blind(tag: str) -> Any:
        found = read(tag)
        return dataclasses.replace(found, quality="bad") if blind["on"] and tag == CHWS else found

    monkeypatch.setattr(world.points, "read", read_blind)
    world.refuse_undo()
    world.kernel.run_for(29_000)
    blind["on"] = True
    world.kernel.run_for(5_000)
    assert world.record(record["proposal_id"])["outcome"] == "UNKNOWN", "not decided blind"
    blind["on"] = False
    world.allow_undo()
    world.kernel.run_for(60_000)
    after = world.record(record["proposal_id"])
    assert after["outcome"] == "ROLLED_BACK" and world.value(CHWS) == world.chws0
    assert [e["tag"] for e in world.agent_rows()] == [CHWS], "the step was not sent again"
    assert verifier_exit(verify(world, tmp_path)) == 0


# --- consumers -------------------------------------------------------------------------


def test_the_gate_protocol_is_unchanged_and_a_partial_step_counts_as_executed() -> None:
    assert OUTCOMES == ("APPLIED", "REJECTED", "ROLLED_BACK", "UNKNOWN", "NOT_EXECUTED")
    assert "PARTIALLY_APPLIED" in EXECUTED_OUTCOMES


def test_only_a_partial_step_gets_the_second_receipt_version(tmp_path: Path) -> None:
    world = World()
    world.refuse_agent_second_write()
    world.refuse_undo()
    world.propose()
    _, _, receipts = linked(world.path.records(), world.service.change_log())
    (receipt,) = receipts
    assert receipt["schema"] == RECEIPT_SCHEMA_PARTIAL and receipt["not_restored"]
    plain = World()
    plain.propose()
    _, _, receipts = linked(plain.path.records(), plain.service.change_log())
    assert {r["schema"] for r in receipts} == {RECEIPT_SCHEMA}
    assert all("not_restored" not in r for r in receipts)


def test_a_partial_record_must_name_its_points(tmp_path: Path) -> None:
    world = World()
    world.refuse_agent_second_write()
    world.refuse_undo()
    world.propose()

    def drop(decisions: list[dict[str, Any]], receipts: list[dict[str, Any]]) -> None:
        for row in decisions:
            row.pop("not_restored", None)

    found = verify(world, tmp_path, drop)
    assert verifier_exit(found) == 1 and "names no point left" in found
