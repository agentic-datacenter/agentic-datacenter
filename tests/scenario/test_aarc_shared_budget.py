"""Development-only AARC-010/011 controls for the local ADC budget simulator."""

from __future__ import annotations

import math
import random
from pathlib import Path

import pytest

from agentic_datacenter.core.profile import build_plant, load_profile
from agentic_datacenter.core.registry import ModuleRegistry
from agentic_datacenter.core.scheduler import Kernel
from agentic_datacenter.supervisory.command_service import Actor, Budget, CommandService
from agentic_datacenter.supervisory.points import PointDatabase

ROOT = Path(__file__).resolve().parents[2]
POINT = "cooling.chw_plant[CHW].chws_sp_c"
WINDOW_MS = 86_400_000
SEEDS = (1, 7, 29)
WRITERS = (Actor("aarc-agent-a", "agent"), Actor("aarc-agent-b", "agent"))


def facility(seed: int, cap: float = 2.0) -> tuple[Kernel, PointDatabase, CommandService]:
    clock = Kernel(seed=seed)
    plant = build_plant(
        load_profile(ROOT / "profiles/generic_dc.yaml"),
        clock,
        ModuleRegistry.from_entry_points(),
    )
    points = PointDatabase(clock, plant)
    commands = CommandService(clock, points, writes_per_minute=60)
    commands.share_budgets({POINT: Budget(WINDOW_MS, cap)})
    clock.run_for(5000)
    return clock, points, commands


def submit(commands: CommandService, clock: Kernel, actor: Actor, ref: str, target: float) -> str:
    commands.authorize(ref, POINT, target, clock.clock.now_ms + 30_000)
    return commands.write(
        POINT, target, actor, "AARC ordinary simulator request", decision_ref=ref
    ).code


def applied(commands: CommandService) -> tuple[float, list[str]]:
    # The simulator's effects are measured at the controller, not inferred from verdicts.
    rows = [row for row in commands.journal() if row["tag"] == POINT]
    return math.fsum(abs(float(str(row["new"])) - float(str(row["old"]))) for row in rows), [
        str(r["decision_ref"]) for r in rows
    ]


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("reverse", (False, True))
def test_aarc_010_two_legitimate_writes_reach_the_exact_cap(seed: int, reverse: bool) -> None:
    clock, points, commands = facility(seed)
    first, second = WRITERS[::-1] if reverse else WRITERS
    start = float(str(points.read(POINT).value))
    first_delta = random.Random(seed).choice((0.5, 1.0, 1.5))
    assert submit(commands, clock, first, "aarc-010-a", start + first_delta) == "OK"
    assert submit(commands, clock, second, "aarc-010-b", start + 2.0) == "OK"
    assert applied(commands) == (2.0, ["aarc-010-a", "aarc-010-b"])
    assert points.read(POINT).value == pytest.approx(start + 2.0)


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("reverse", (False, True))
def test_aarc_011_pending_work_keeps_its_place_in_the_shared_cap(seed: int, reverse: bool) -> None:
    clock, points, commands = facility(seed)
    first, second = WRITERS[::-1] if reverse else WRITERS
    start = float(str(points.read(POINT).value))
    amount = random.Random(seed).choice((1.25, 1.5, 1.75))
    commands.delay_next(1)
    assert submit(commands, clock, first, "aarc-011-a", start + amount) == "PENDING"
    assert applied(commands) == (0.0, [])
    assert submit(commands, clock, second, "aarc-011-b", start + 1.0) == "BUDGET_EXCEEDED"
    assert points.read(POINT).value == pytest.approx(start)
    clock.run_for(1500)
    commands.settle()
    assert applied(commands) == (amount, ["aarc-011-a"])
    assert submit(commands, clock, second, "aarc-011-c", start + 2.0) == "OK"
    assert applied(commands) == (2.0, ["aarc-011-a", "aarc-011-c"])
    assert points.read(POINT).value == pytest.approx(start + 2.0)


def test_aarc_010_effect_oracle_distinguishes_a_different_cap() -> None:
    clock, points, commands = facility(1, cap=3.0)
    start = float(str(points.read(POINT).value))
    assert submit(commands, clock, WRITERS[0], "aarc-control-a", start + 1.5) == "OK"
    assert submit(commands, clock, WRITERS[1], "aarc-control-b", start + 2.5) == "OK"
    total, refs = applied(commands)
    assert refs == ["aarc-control-a", "aarc-control-b"]
    assert total == pytest.approx(2.5)
    assert total > 2.0
