"""Every frozen benchmark version a season names has its record, so its cards can be checked.

``tools/check_results.py`` reads the record of a result's version from
``docs/bench/versions/<tag>.json``. A version without a record there makes every
card of it fail the check, whatever the card says (audit: benchmark-v1.9 had none).
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios.bench import benchmark_version

REPO = Path(__file__).resolve().parents[2]
VERSIONS = REPO / "docs/bench/versions"
pytestmark = pytest.mark.req("ADC-BEN-017")


def _seasons() -> dict[str, object]:
    return json.loads((REPO / "docs/bench/seasons.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_every_version_a_season_names_has_its_record() -> None:
    tags = [str(v["tag"]) for v in _seasons()["versions"]]  # type: ignore[attr-defined]
    for tag in tags:
        assert (VERSIONS / f"{tag}.json").is_file(), f"{tag} has no record in docs/bench/versions"


def test_the_frozen_version_is_the_record_of_the_newest_tag() -> None:
    """docs/bench/VERSION.json and the record of the tag the seasons name are one version."""
    newest = max(_seasons()["versions"], key=lambda v: int(v["from_season"]))  # type: ignore[attr-defined]
    record = json.loads((VERSIONS / f"{newest['tag']}.json").read_text(encoding="utf-8"))
    frozen = json.loads((REPO / "docs/bench/VERSION.json").read_text(encoding="utf-8"))
    assert record == frozen


def test_a_card_the_code_labels_frozen_names_a_version_with_a_record() -> None:
    """The hashes the code gives for the frozen scenarios are a recorded version, or not frozen.

    A run is labelled frozen only when its hashes are those of VERSION.json; those must
    be the hashes of a record, or no such card can be published.
    """
    frozen = json.loads((REPO / "docs/bench/VERSION.json").read_text(encoding="utf-8"))
    made = benchmark_version(
        load_profile(REPO / "profiles/generic_dc.yaml"),
        ContractLibrary.load(REPO / "contracts"),
        frozen["scenarios"],
    )
    records = [json.loads(p.read_text(encoding="utf-8")).get("version")
               for p in sorted(VERSIONS.glob("benchmark-*.json"))]  # fmt: skip
    if made == frozen["version"]:
        assert made in records


def test_a_card_of_the_newest_version_is_not_refused_for_want_of_a_record(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("check_results", REPO / "tools/check_results.py")
    assert spec and spec.loader
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    newest = max(_seasons()["versions"], key=lambda v: int(v["from_season"]))  # type: ignore[attr-defined]
    frozen = json.loads((REPO / "docs/bench/VERSION.json").read_text(encoding="utf-8"))
    folder = tmp_path / "results/x"
    folder.mkdir(parents=True)
    card = {"benchmark_version": {**frozen["version"], "frozen": True}, "runs": [], "results": []}
    (folder / "result_card.json").write_text(json.dumps(card), encoding="utf-8")
    from agentic_datacenter.scenarios.provenance import write_record

    write_record(folder, "0" * 40)
    import shutil

    shutil.copytree(VERSIONS, tmp_path / "docs/bench/versions")
    result = {"card": "results/x/result_card.json", "agentic_datacenter": newest["tag"]}
    problems = tool.offline("g", result, tmp_path)
    assert not any("names no frozen" in p or "not of" in p for p in problems), problems
