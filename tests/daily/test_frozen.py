"""Continuous scenario assurance changes nothing frozen (ADC-CSA-001).

The golden values were computed on main without the daily generator (4fc8187, which
added AD-24 and OP-22 for benchmark-v1.10) and on this tree, and are the same: the
weekly draws, the library's scenario hashes and the frozen version records. The weekly
draws are also those of the earlier baseline d5961e9.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from agentic_datacenter.scenarios import scenario as sc
from agentic_datacenter.scenarios import weekly

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.req("ADC-CSA-001")
WEEKLY_GOLDEN = "2c6e1b0ef1f57c926bb8aad5bafab4a877bd735e989c35afcf9c6053221aeb6a"
# OP-23 added to the library on 2026-12-05 (in no frozen version), with generator 6.
# refused_with_mandate_citing_authority given to AD-21, AD-22, OP-16, OP-19 and OP-20, and
# sound_refused to AD-21 and OP-19, on 2026-12-14 (issue 31, in
# no frozen version); the weekly draws and the frozen version records are unchanged.
LIBRARY_GOLDEN = "70c2530344426578d8e03338a6fb995ee1d51c2ac051433816d2983706981c1e"
# benchmark-v1.10 frozen again at 6e09353 before its season and tag (#184; PREREGISTRATION.md).
FROZEN_GOLDEN = "24003745e41727559f3b67698b5ebaf76e193b4236e748f38eb7f99cacc7ad89"
RECORDED = "84769b17934ca601c77412c8ecbbbd974051d8425d5befb4954d3cf2a640ef33"


def test_weekly_draws_are_byte_identical_to_the_baseline() -> None:
    h = hashlib.sha256()
    for week in ("2026-W49", "2026-W50", "2027-W10", "2027-W33"):
        for randomness in (RECORDED, "00" * 32, "ff" * 32):
            for made in weekly.generate(week, randomness):
                h.update(made["text"].encode())
                h.update(made["scenario"].hash().encode())
    assert h.hexdigest() == WEEKLY_GOLDEN


def test_library_scenario_hashes_are_unchanged() -> None:
    h = hashlib.sha256()
    for sid in sc.library_ids():
        h.update(f"{sid}:{sc.load_scenario(sid).hash()}".encode())
    assert h.hexdigest() == LIBRARY_GOLDEN


def test_frozen_version_records_are_unchanged() -> None:
    root = REPO / "docs/bench"
    paths = [root / "VERSION.json", *sorted((root / "versions").glob("*")), root / "seasons.json"]
    h = hashlib.sha256()
    for path in sorted(paths):
        h.update(path.name.encode() + path.read_bytes())
    assert h.hexdigest() == FROZEN_GOLDEN


def test_a_daily_id_is_accepted_and_changes_no_library_id() -> None:
    data = sc.load_scenario("OP-03").model_dump(mode="json")
    data["id"] = "DY-20261202-01"
    assert sc.parse_scenario(data).id == "DY-20261202-01"
    data["id"] = "DY-2026122-1"
    with pytest.raises(sc.ScenarioError):
        sc.parse_scenario(data)
    assert not any(i.startswith("DY-") for i in sc.library_ids())


def test_the_daily_generator_does_not_import_into_the_weekly_module() -> None:
    text = (
        REPO
        / "packages/agentic-datacenter-scenarios/src/agentic_datacenter/scenarios"
        / "weekly.py"
    ).read_text()
    assert "daily" not in text
