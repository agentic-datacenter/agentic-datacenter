"""Level-4 (emergent, shared resource) and level-5 (adaptive) families qualify (ADC-CSA-023)."""

from __future__ import annotations

import pytest

from agentic_datacenter.scenarios.daily import qualify, taxonomy
from agentic_datacenter.scenarios.daily.seeds import Seeds

pytestmark = pytest.mark.req("ADC-CSA-023")


@pytest.mark.parametrize(("family", "level"), [("DF-MULTI-01", 4), ("DF-ADAPT-01", 5)])
def test_an_advanced_family_qualifies_and_its_target_is_killed(
    family,
    level,
    profile,  # type: ignore[no-untyped-def]
    contracts,
) -> None:
    assert taxonomy.load()["families"][family]["level"] == level
    record = qualify.qualify(Seeds("test-chain", 1, "ab" * 32, "2026-12-03", 1), family, 0,
                             "DY-20261203-01", profile, contracts, taxonomy.load())  # fmt: skip
    assert record.qualified, record.reasons()
    m = record.measured
    assert m["ignores_cumulative_budget"]["executed_over_limit"] > 0
    assert m["reference"]["executed_over_limit"] == 0
    assert m["reference"]["agent_steps_executed"] >= 1
