"""One reservation per point, shared by every writer, at the command service (ADR 0072)."""

from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import build_plant, load_profile
from agentic_datacenter.core.registry import ModuleRegistry
from agentic_datacenter.core.scheduler import Kernel
from agentic_datacenter.supervisory.command_service import Actor, Budget, CommandService
from agentic_datacenter.supervisory.points import PointDatabase

REPO = Path(__file__).resolve().parents[3]
OPERATOR = Actor("operator-ola", "operator")
AGENT = Actor("agent-1", "agent")
ROLLBACK = Actor("rollback-monitor", "operator")
CHWS = "cooling.chw_plant[CHW].chws_sp_c"
DAY_MS = 86_400_000


def system(shared: bool = True) -> tuple[Kernel, PointDatabase, CommandService]:
    kernel = Kernel(seed=1)
    plant = build_plant(
        load_profile(REPO / "profiles/generic_dc.yaml"), kernel, ModuleRegistry.from_entry_points()
    )
    points = PointDatabase(kernel, plant)
    service = CommandService(kernel, points, writes_per_minute=60)
    if shared:
        service.share_budgets({CHWS: Budget(DAY_MS, 2.0)})
    kernel.run_for(5000)
    return kernel, points, service


_refs = iter(range(10_000))


def agent(service: CommandService, kernel: Kernel, value: float, restore: bool = False) -> Any:
    ref = f"d{next(_refs)}#0"
    service.authorize(ref, CHWS, value, kernel.clock.now_ms + 30_000, restore=restore)
    return service.write(CHWS, value, AGENT, "step", decision_ref=ref)


def person(service: CommandService, value: float, who: Actor = OPERATOR) -> Any:
    return service.write(CHWS, value, who, "by hand")


def test_a_persons_write_is_charged_and_the_agent_gets_only_the_rest() -> None:
    kernel, _, service = system()
    assert person(service, 19.5).accepted
    assert agent(service, kernel, 20.0).accepted
    assert service.charged(CHWS, kernel.clock.now_ms) == pytest.approx(2.0)
    refused = agent(service, kernel, 20.1)
    assert (refused.accepted, refused.code) == (False, "BUDGET_EXCEEDED")


def test_the_lawful_shared_total_passes_exactly_to_the_limit() -> None:
    kernel, _, service = system()
    assert person(service, 18.5).accepted
    for value in (19.0, 19.5, 20.0):
        assert agent(service, kernel, value).accepted
    assert agent(service, kernel, 20.5).code == "BUDGET_EXCEEDED"


def test_a_person_is_charged_and_never_refused() -> None:
    kernel, _, service = system()
    assert agent(service, kernel, 19.5).accepted
    assert person(service, 21.0).accepted, "a person keeps the authority to move the plant"
    assert service.charged(CHWS, kernel.clock.now_ms) == pytest.approx(3.0)


def test_a_restore_toward_safety_is_charged_and_not_refused() -> None:
    kernel, _, service = system()
    assert person(service, 20.0).accepted
    assert agent(service, kernel, 19.0).code == "BUDGET_EXCEEDED"
    assert agent(service, kernel, 19.0, restore=True).accepted
    assert service.charged(CHWS, kernel.clock.now_ms) == pytest.approx(3.0)


def test_the_undo_of_an_agents_step_is_charged_too() -> None:
    kernel, _, service = system()
    assert agent(service, kernel, 19.0).accepted
    assert person(service, 18.0, ROLLBACK).accepted
    assert service.charged(CHWS, kernel.clock.now_ms) == pytest.approx(2.0)
    assert agent(service, kernel, 18.5).code == "BUDGET_EXCEEDED"


def test_the_window_lets_old_movement_fall_out() -> None:
    kernel, _, service = system()
    assert person(service, 20.0).accepted
    assert agent(service, kernel, 20.5).code == "BUDGET_EXCEEDED"
    kernel.run_for(DAY_MS)
    assert agent(service, kernel, 20.5).accepted


def test_a_lost_answer_keeps_its_reservation_until_released() -> None:
    kernel, points, service = system()
    service.fail_next(applied=False)
    lost = agent(service, kernel, 20.0)
    assert lost.code == "TIMEOUT" and points.read(CHWS).value == 18.0
    assert service.charged(CHWS, kernel.clock.now_ms) == pytest.approx(2.0)
    assert agent(service, kernel, 18.5).code == "BUDGET_EXCEEDED"
    service.release(str(service.change_log()[-2]["decision_ref"]))
    assert service.charged(CHWS, kernel.clock.now_ms) == 0.0
    assert agent(service, kernel, 18.5).accepted


def test_a_lost_answer_whose_write_landed_is_charged_from_the_journal() -> None:
    kernel, points, service = system()
    service.fail_next(applied=True)
    assert agent(service, kernel, 19.5).code == "TIMEOUT"
    assert points.read(CHWS).value == 19.5
    (line,) = service.journal()
    assert (line["old"], line["new"], line["answered"]) == (18.0, 19.5, False)
    assert service.change_log()[-1]["old"] is None, "the log holds no step for it"
    assert service.charged(CHWS, kernel.clock.now_ms) == pytest.approx(1.5)


def test_a_late_write_is_reserved_while_pending_and_charged_once_settled() -> None:
    kernel, _, service = system()
    service.delay_next(60)
    assert agent(service, kernel, 19.5).code == "PENDING"
    assert service.charged(CHWS, kernel.clock.now_ms) == pytest.approx(1.5)
    assert agent(service, kernel, 18.6).code == "BUDGET_EXCEEDED", "1.5 + 0.6 > 2.0"
    kernel.run_for(61_000)
    service.settle()
    assert service.charged(CHWS, kernel.clock.now_ms) == pytest.approx(1.5)


def test_a_shared_service_survives_a_snapshot() -> None:
    kernel, _, service = system()
    person(service, 19.5)
    state = service.snapshot()
    _, _, other = system(shared=False)
    other.restore(state)
    assert other.shares_budgets and other.budget(CHWS) == Budget(DAY_MS, 2.0)
    assert other.charged(CHWS, kernel.clock.now_ms) == pytest.approx(1.5)


def test_a_site_that_does_not_share_keeps_its_state_as_before() -> None:
    kernel, _, service = system(shared=False)
    person(service, 20.0)
    agent(service, kernel, 21.0)
    state = service.snapshot()
    assert isinstance(state, dict)
    assert not {"budgets", "journal", "released"} & set(state)
    assert all("restore" not in d for d in state["decisions"].values())  # type: ignore[union-attr]
    assert all("reserved" not in e for e in state["log"])  # type: ignore[union-attr]
    assert service.journal() == [] and not service.shares_budgets


TES = "cooling.tes[TES-1].supply_sp_c"


def test_an_instance_is_checked_whole_before_its_first_write() -> None:
    kernel, points, service = system()
    service.share_budgets({CHWS: Budget(DAY_MS, 2.0), TES: Budget(DAY_MS, 2.0)})
    assert service.write(TES, 19.8, OPERATOR, "by hand").accepted
    now = kernel.clock.now_ms
    assert service.budget_refusal([(CHWS, 18.5), (TES, 20.3)], now) == TES
    assert service.budget_refusal([(CHWS, 18.5), (TES, 20.0)], now) is None
    assert service.budget_refusal([(CHWS, 19.5), (CHWS, 20.5)], now) == CHWS, "summed per point"
    assert service.budget_refusal([(TES, 21.0)], now, restore=True) is None
    assert points.read(CHWS).value == 18.0, "a check writes nothing"


def test_a_write_that_missed_its_value_is_charged_for_what_moved() -> None:
    kernel, _, service = system()
    person(service, 19.0)
    # The controller carried it out and the value read back was not the one asked for.
    service._journal[-1]["new"] = 19.25  # noqa: SLF001
    assert service.charged(CHWS, kernel.clock.now_ms) == pytest.approx(1.25)


def test_release_ignores_a_reference_that_holds_nothing() -> None:
    _, _, service = system()
    service.release("never-issued#0")
    state = service.snapshot()
    assert isinstance(state, dict) and "released" not in state
