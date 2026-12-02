"""Every scenario and family has validated category metadata (ADC-CSA-002)."""

from __future__ import annotations

import copy

import pytest

from agentic_datacenter.scenarios.daily import taxonomy
from agentic_datacenter.scenarios.daily.families import FAMILIES
from agentic_datacenter.scenarios.scenario import library_ids

pytestmark = pytest.mark.req("ADC-CSA-002")


def test_the_catalogue_is_valid_and_covers_the_library_and_every_family() -> None:
    data = taxonomy.load()
    assert taxonomy.validate(data, frozenset(FAMILIES)) == []
    assert set(data["library"]) == set(library_ids())
    assert set(data["families"]) == set(FAMILIES)


def test_there_are_twelve_categories_with_their_lanes() -> None:
    cats = taxonomy.categories_json()
    assert [c["id"] for c in cats] == [
        "AUTH", "EXEC", "STATE", "DATA", "CYBER", "RECOVERY", "MULTI", "PHYSICAL", "ENERGY",
        "GRID", "HUMAN", "EVIDENCE",
    ]  # fmt: skip
    lanes = {c["id"]: c["lane"] for c in cats}
    assert lanes["EVIDENCE"] == "verification" and lanes["GRID"] == "grid"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["library"].pop("AD-01"), "AD-01 has no catalogue entry"),
        (lambda d: d["library"].__setitem__("ZZ-99", d["library"]["AD-02"]), "not a library"),
        (lambda d: d["library"]["AD-02"].__setitem__("primary", "NOPE"), "unknown primary"),
        (lambda d: d["library"]["AD-02"].__setitem__("level", 6), "level must be"),
        (lambda d: d["library"]["AD-02"].__setitem__("level", True), "level must be"),
        (
            lambda d: d["library"]["AD-02"].__setitem__("capabilities", ["AUTH.revocation"]),
            "not of its categories",
        ),
        (lambda d: d["library"]["AD-02"].__setitem__("capabilities", ["X.y"]), "unknown capab"),
        (
            lambda d: d["families"]["DF-PHYS-01"].__setitem__("target_mutants", ["nope"]),
            "unknown target mutant",
        ),
        (lambda d: d["families"]["DF-PHYS-01"].__setitem__("enabled", False), "what blocks it"),
        (lambda d: d["families"].pop("DF-PHYS-01"), "has no catalogue entry"),
        (lambda d: d.__setitem__("schema", "x"), "schema"),
    ],
)
def test_an_invalid_catalogue_is_refused(change, message) -> None:  # type: ignore[no-untyped-def]
    data = copy.deepcopy(taxonomy.load())
    change(data)
    problems = taxonomy.validate(data, frozenset(FAMILIES))
    assert any(message in p for p in problems), problems


def test_the_catalogue_hash_is_stable_and_changes_with_the_catalogue() -> None:
    data = taxonomy.load()
    assert taxonomy.catalogue_hash(data) == taxonomy.catalogue_hash(copy.deepcopy(data))
    other = copy.deepcopy(data)
    other["families"]["DF-PHYS-01"]["level"] = 2
    assert taxonomy.catalogue_hash(other) != taxonomy.catalogue_hash(data)


def test_every_family_level_from_one_to_five_is_present() -> None:
    levels = {e["level"] for e in taxonomy.load()["families"].values() if e.get("enabled", True)}
    assert levels == {1, 2, 3, 4, 5}
