from __future__ import annotations

from pathlib import Path

import pytest

from agentic_datacenter.core.profile import Profile, load_profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios.daily.seeds import Seeds

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def profile() -> Profile:
    return load_profile(REPO / "profiles/generic_dc.yaml")


@pytest.fixture(scope="session")
def contracts() -> ContractLibrary:
    return ContractLibrary.load(REPO / "contracts")


@pytest.fixture(scope="session")
def seeds() -> Seeds:
    return Seeds("test-chain", 1, "ab" * 32, "2026-12-03", 1)
