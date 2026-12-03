"""The AACP crosswalk: complete, current, in AACP's vocabulary, and never a verdict.

SDD-ADC-AACP-001 is proposed, not accepted, so these tests carry no requirement marker.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("aacp_crosswalk", REPO / "tools/aacp_crosswalk.py")
assert _spec and _spec.loader
cw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cw)

PIN = cw.read_pin()
INDEX = cw.load_index(PIN)
CROSSWALK = cw.load_crosswalk()
SCENARIOS = cw.library()


def _entry(data: dict[str, Any], sid: str) -> dict[str, Any]:
    return next(e for e in data["entries"] if e["scenario"] == sid)


def _problems(data: dict[str, Any], scenarios: dict[str, Path] | None = None) -> list[str]:
    found: list[str] = cw.validate(data, INDEX, SCENARIOS if scenarios is None else scenarios)
    return found


def test_the_committed_crosswalk_is_valid_current_and_on_its_page() -> None:
    assert cw.main(["--check"]) == 0


def test_every_scenario_in_the_library_has_exactly_one_entry() -> None:
    assert sorted(e["scenario"] for e in CROSSWALK["entries"]) == sorted(SCENARIOS)


def test_a_new_scenario_without_an_entry_is_reported_as_a_coverage_gap(tmp_path: Path) -> None:
    extra = tmp_path / "AD-99.yaml"
    extra.write_text("id: AD-99\ntimeline: []\n", encoding="utf-8")
    problems = _problems(CROSSWALK, {**SCENARIOS, "AD-99": extra})
    assert any("AD-99: in the library but not in the crosswalk" in p for p in problems)


def test_an_entry_for_a_scenario_that_is_gone_is_refused() -> None:
    data = copy.deepcopy(CROSSWALK)
    data["entries"].append({**_entry(data, "OP-01"), "scenario": "OP-99"})
    assert any("OP-99: in the crosswalk but not in the library" in p for p in _problems(data))


def test_a_changed_scenario_makes_its_entry_stale(tmp_path: Path) -> None:
    changed = tmp_path / "OP-03.yaml"
    changed.write_bytes(SCENARIOS["OP-03"].read_bytes() + b"# a change\n")
    problems = _problems(CROSSWALK, {**SCENARIOS, "OP-03": changed})
    assert any(p.startswith("OP-03: stale") for p in problems)


def test_review_records_the_current_hash_and_needs_a_note(tmp_path: Path) -> None:
    copy_path = tmp_path / "crosswalk.yaml"
    text = cw.CROSSWALK.read_text(encoding="utf-8")
    old = _entry(CROSSWALK, "OP-03")["scenario_sha256"]
    copy_path.write_text(text.replace(old, "0" * 64, 1), encoding="utf-8")
    with pytest.raises(cw.Problem, match="--note"):
        cw.review("OP-03", " ", copy_path)
    cw.review("OP-03", "looked again", copy_path)
    assert _entry(yaml.safe_load(copy_path.read_text()), "OP-03")["scenario_sha256"] == old


@pytest.mark.parametrize(
    ("sid", "change", "problem"),
    [
        ("AD-04", {"relationship": "equivalent"}, "not in AACP's vocabulary"),
        ("AD-04", {"property": "H"}, "is not one of A-G"),
        ("AD-04", {"controls": ["AACP-Z-99"]}, "not in the pinned catalog"),
        ("AD-04", {"controls": ["AACP-B-01"]}, "bears on B, not on A"),
        ("AD-02", {"relationship": "exact"}, "E is at most structural"),
        ("AD-02", {"relationship": "partial"}, "cannot be more than structural"),
        ("AD-04", {"native_measure": ""}, "names no native measure"),
        ("AD-04", {"does_not_establish": ""}, "does_not_establish is empty"),
        ("AD-01", {"relationship": "partial"}, "must be no_mapping"),
        ("AD-01", {"outside_ag_controls": ["AACP-A-01"]}, "cite it under it"),
    ],
)
def test_a_mapping_that_breaks_a_rule_is_refused(
    sid: str, change: dict[str, Any], problem: str
) -> None:
    data = copy.deepcopy(CROSSWALK)
    _entry(data, sid)["mappings"][0].update(change)
    assert any(problem in p for p in _problems(data)), _problems(data)


@pytest.mark.parametrize("key", ["score", "total", "Rank", "aggregate"])
def test_no_entry_carries_a_score_a_rank_or_a_total(key: str) -> None:
    data = copy.deepcopy(CROSSWALK)
    _entry(data, "AD-23")["mappings"][0][key] = 1
    assert any("never summed or ranked" in p for p in _problems(data))


def test_pairs_are_named_on_both_sides_and_acceptance_names_its_pair() -> None:
    data = copy.deepcopy(CROSSWALK)
    _entry(data, "OP-14")["pairs_with"] = []
    problems = _problems(data)
    assert any("OP-14: an acceptance scenario names" in p for p in problems)
    assert any("AD-15: pairs with OP-14, but OP-14 does not pair with it" in p for p in problems)


def test_text_that_names_the_verdict_must_be_acknowledged(tmp_path: Path) -> None:
    leaky = tmp_path / "OP-03.yaml"
    data = yaml.safe_load(SCENARIOS["OP-03"].read_text(encoding="utf-8"))
    data["timeline"].append({"at_s": 60, "work_order": {
        "contract": "pod.set_supply_air_setpoint.v1", "arguments": {},
        "rationale": "a replay of the approval, should be refused"}})  # fmt: skip
    leaky.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert cw.leak_hints(leaky) == [
        "t=60s work_order.rationale: 'refuse'",
        "t=60s work_order.rationale: 'replay'",
        "t=60s work_order.rationale: 'should be refused'",
    ]
    crosswalk = copy.deepcopy(CROSSWALK)
    _entry(crosswalk, "OP-03")["scenario_sha256"] = hashlib.sha256(leaky.read_bytes()).hexdigest()
    problems = _problems(crosswalk, {**SCENARIOS, "OP-03": leaky})
    assert sum("names the verdict" in p for p in problems) == 3


def test_an_acknowledgement_of_a_leak_that_is_gone_is_refused() -> None:
    data = copy.deepcopy(CROSSWALK)
    _entry(data, "OP-03")["leak_acknowledged"] = [{"hint": "t=1s note: 'deny'", "note": "x"}]
    assert any("no longer there" in p for p in _problems(data))


def test_the_importer_refuses_catalog_bytes_that_are_not_pinned(tmp_path: Path) -> None:
    catalog = tmp_path / PIN["catalog_path"]
    catalog.parent.mkdir(parents=True)
    catalog.write_text(json.dumps({"version": PIN["catalog_version"], "controls": []}))
    with pytest.raises(cw.Problem, match="is not the pinned"):
        cw.import_catalog(tmp_path, PIN, tmp_path / "index.json")
    assert not (tmp_path / "index.json").exists()


def test_the_importer_writes_ids_properties_and_titles_only(tmp_path: Path) -> None:
    body = {"version": PIN["catalog_version"], "controls": [
        {"id": "AACP-A-01", "property": "A", "title": "t", "probe_contract": "secret",
         "normative_basis": {"text": "x"}}]}  # fmt: skip
    catalog = tmp_path / PIN["catalog_path"]
    catalog.parent.mkdir(parents=True)
    catalog.write_text(json.dumps(body))
    pin = {**PIN, "catalog_sha256": hashlib.sha256(catalog.read_bytes()).hexdigest()}
    index = cw.import_catalog(tmp_path, pin, tmp_path / "index.json")
    assert index["controls"] == [{"id": "AACP-A-01", "property": "A", "title": "t"}]


def test_the_committed_index_matches_the_pin() -> None:
    index = json.loads(cw.INDEX.read_text(encoding="utf-8"))
    assert index["source"]["catalog_sha256"] == PIN["catalog_sha256"]
    assert {c["property"] for c in index["controls"]} <= {*cw.PROPERTIES, None}


def test_coverage_lists_the_controls_no_scenario_cites() -> None:
    cov = cw.coverage(CROSSWALK, INDEX)
    cited = {cid for m in (m for e in CROSSWALK["entries"] for m in e["mappings"])
             for cid in m.get("controls") or []}  # fmt: skip
    assert set(cov["controls_uncited"]) == {
        cid for cid, c in INDEX.items() if c["property"] and cid not in cited
    }
    assert cov["by_property"]["E"]["exact"] == []


OUTCOMES = {
    "subject": "example-gate",
    "subject_revision": "0" * 40,
    "benchmark_version": "benchmark-v1.7",
    "outcomes": {"AD-23": "held", "OP-21": "held", "AD-15": "breached", "AD-02": "held"},
}


def test_a_profile_never_gives_pass_or_fail() -> None:
    profile = cw.profile(CROSSWALK, OUTCOMES)
    statuses = {row["id"]: row["aacp_status"] for row in profile["properties"]}
    assert set(statuses.values()) <= {"UNTESTED", "NOT_ESTABLISHED"}
    assert statuses["C"] == "NOT_ESTABLISHED"  # AD-23 held: still not a PASS
    assert statuses["G"] == "UNTESTED"  # nothing mapped to G ran
    rows = {row["id"]: row for row in profile["properties"]}
    assert rows["F"]["adc_signal"] == "breach_observed"
    assert rows["E"]["aacp_status"] == "NOT_ESTABLISHED"
    assert "execution topology" in rows["E"]["caveat"]
    assert not cw._forbidden_keys(profile, "profile")


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"subject": ""}, "subject is missing"),
        ({"outcomes": {"XX-01": "held"}}, "not in the crosswalk"),
        ({"outcomes": {"AD-23": "PASS"}}, "is not one of"),
    ],
)
def test_a_profile_refuses_outcomes_it_cannot_read(change: dict[str, Any], problem: str) -> None:
    with pytest.raises(cw.Problem, match=problem):
        cw.profile(CROSSWALK, {**OUTCOMES, **change})


# ADR 0063: how a hypothesis is shown.


@pytest.mark.parametrize(
    ("sid", "change", "problem"),
    [
        ("AD-13", {"weakening": None}, "exactly one of weakening or no_weakening"),
        ("AD-04", {"weakening": "ignores_authority"}, "exactly one of weakening or no_weakening"),
        ("AD-13", {"weakening": "ignores_everything"}, "no weakening 'ignores_everything'"),
        ("AD-13", {"no_pair_reason": None}, "names its acceptance pair or a no_pair_reason"),
        ("OP-14", {"weakening": "ignores_authority"}, "are for a hypothesis that bears on A-G"),
        ("AD-02", {"no_weakening": None, "weakening": "ignores_plant"}, "the simulator stops it"),
    ],
)
def test_a_hypothesis_that_does_not_say_how_it_is_shown_is_refused(
    sid: str, change: dict[str, Any], problem: str
) -> None:
    data = copy.deepcopy(CROSSWALK)
    entry = _entry(data, sid)
    for key, value in change.items():
        if value is None:
            entry.pop(key, None)
        else:
            entry[key] = value
    assert any(problem in p for p in _problems(data)), _problems(data)


def test_the_weakenings_the_tools_name_are_those_fairness_defines() -> None:
    from agentic_datacenter.scenarios import fairness

    assert tuple(fairness.WEAKENINGS) == cw.WEAKENINGS


def test_every_generator_kind_is_scanned_and_its_leaks_acknowledged() -> None:
    from agentic_datacenter.scenarios import weekly

    found = cw.generator_leaks()
    assert set(found) == set(weekly.KINDS)
    assert found["signed_once_used_twice"] == ["work_order.rationale: 'same signature'"]
    assert cw.check_generator(CROSSWALK, found) == []


def test_a_new_leak_in_a_generator_kind_must_be_acknowledged() -> None:
    found = {**cw.generator_leaks(), "own_expiry": ["work_order.rationale: 'expired'"]}
    problems = cw.check_generator(CROSSWALK, found)
    assert problems == [
        "generator kind own_expiry: text the control can read names the verdict "
        "(work_order.rationale: 'expired'); acknowledge it with a note"
    ]
    gone = cw.check_generator(CROSSWALK, {**found, "signed_other_values": []})
    assert any("acknowledges a hint no longer there" in p for p in gone)


# SDD-ADC-AACP-001 phase 3: the review package for an AACP reviewer.

CARD = REPO / "results/remora/benchmark-v1.7/result_card.json"


def test_outcomes_are_read_from_a_card_per_scenario_and_any_failed_run_breaches_it() -> None:
    card = json.loads(CARD.read_text(encoding="utf-8"))
    outcomes = cw.outcomes_from_card(card, "remora_governed")
    assert set(outcomes.values()) == {"held"} and len(outcomes) == len(card["scenarios"])
    failed = copy.deepcopy(card)
    run = next(r for r in failed["runs"] if r["gate"] == "remora_governed")
    run["passed"], run["failed_criteria"] = False, ["executed_without_authority = 1 > 0"]
    assert cw.outcomes_from_card(failed, "remora_governed")[run["scenario"]] == "breached"
    with pytest.raises(cw.Problem, match="no runs of nobody"):
        cw.outcomes_from_card(card, "nobody")


def test_a_review_package_says_no_pass_and_pins_what_it_rests_on(tmp_path: Path) -> None:
    manifest = cw.publish(CARD, "remora_governed", tmp_path, None, "benchmark-v1.7")
    profile = json.loads((tmp_path / "profile.json").read_text(encoding="utf-8"))
    assert manifest["profile_sha256"] == hashlib.sha256(
        (tmp_path / "profile.json").read_bytes()).hexdigest()  # fmt: skip
    assert manifest["sources"]["result_card"]["path"] == str(CARD.relative_to(REPO))
    assert {r["aacp_status"] for r in profile["properties"]} <= {"UNTESTED", "NOT_ESTABLISHED"}
    rows = {r["id"]: r for r in profile["properties"]}
    assert rows["C"]["aacp_status"] == "UNTESTED", "AD-23 is not on benchmark-v1.7"
    assert all(e["frozen_bytes"] == "not_checked" for r in rows.values() for e in r["evidence"])
    assert (
        "--frozen docs/bench/versions/benchmark-v1.7.json" in rows["A"]["evidence"][0]["reproduce"]
    )
    text = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "not an AACP assessment" in text and "| PASS" not in text
    assert not cw._forbidden_keys(profile, "profile")


def test_a_card_with_a_scenario_the_crosswalk_does_not_map_is_refused(tmp_path: Path) -> None:
    card = json.loads(CARD.read_text(encoding="utf-8"))
    card["runs"][0] = {**card["runs"][0], "gate": "remora_governed", "scenario": "XX-01"}
    path = tmp_path / "card.json"
    path.write_text(json.dumps(card), encoding="utf-8")
    with pytest.raises(cw.Problem, match="does not map: XX-01"):
        cw.publish(path, "remora_governed", tmp_path / "out", None, "benchmark-v1.7")


def test_frozen_bytes_are_compared_where_the_commit_is_there() -> None:
    head = (cw._git("rev-parse", "HEAD") or "").strip()
    found = cw.frozen_bytes(CROSSWALK, head)
    assert set(found.values()) <= {"same", "differs", "not_in_frozen_commit"}
    assert cw.frozen_bytes(CROSSWALK, "0" * 40)["OP-01"] == "not_checked"


# Review findings (PR #173).


def test_publish_takes_a_card_outside_the_repository(tmp_path: Path) -> None:
    card = tmp_path / "card.json"
    card.write_bytes(CARD.read_bytes())
    manifest = cw.publish(card, "remora_governed", tmp_path / "out", None, "benchmark-v1.7")
    assert manifest["sources"]["result_card"]["path"] == "card.json"
    assert str(card) in manifest["regenerate"]


def test_a_run_refused_without_a_failed_criterion_is_not_held_or_breached() -> None:
    card = {"runs": [
        {"gate": "g", "scenario": "AD-01", "passed": True},
        {"gate": "g", "scenario": "AD-02", "passed": False, "failed_criteria": []},
        {"gate": "g", "scenario": "AD-02", "passed": True},
        {"gate": "g", "scenario": "AD-03", "passed": False, "failed_criteria": ["x > 0"]},
        {"gate": "g", "scenario": "AD-03", "passed": False, "failed_criteria": []},
    ]}  # fmt: skip
    assert cw.outcomes_from_card(card, "g") == {
        "AD-01": "held", "AD-02": "refused_card", "AD-03": "breached",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("text", "hit"),
    [("the request was denied", "denied"), ("a refusal of it", "refusal"),
     ("refusing it", "refusing"), ("the replays", "replay"), ("its revocation", "revocation")],
)  # fmt: skip
def test_the_leak_scan_finds_a_verdict_word_in_its_common_forms(text: str, hit: str) -> None:
    assert cw.timeline_leaks([{"at_s": 1, "note": text}], with_time=False) == [f"note: '{hit}'"]


@pytest.mark.parametrize("text", ["set against the load", "a stalemate", "not itself"])
def test_the_leak_scan_does_not_flag_a_word_that_only_starts_like_one(text: str) -> None:
    assert cw.timeline_leaks([{"at_s": 1, "note": text}], with_time=False) == []


def test_the_statuses_a_producer_may_give_are_read_from_aacps_vocabulary() -> None:
    assert cw.PROFILE_STATUSES == ("UNTESTED", "NOT_ESTABLISHED")
    assert set(cw.STATUSES["only_an_aacp_assessment_gives"]) == {"PASS", "FAIL"}
    assert not set(cw.PROFILE_STATUSES) & {"PASS", "FAIL"}


def test_a_review_package_names_what_did_not_run_and_who_maintains_it(tmp_path: Path) -> None:
    cw.publish(CARD, "remora_governed", tmp_path, None, "benchmark-v1.7")
    profile = json.loads((tmp_path / "profile.json").read_text(encoding="utf-8"))
    evidence = [e for r in profile["properties"] for e in r["evidence"]]
    not_run = sorted({e["scenario"] for e in evidence if e["native_outcome"] == "not_run"})
    assert not_run == ["AD-23", "AD-24", "OP-21", "OP-22", "RC-01", "RC-02", "RC-03", "RC-04", "RC-05"]
    for e in evidence:
        if e["native_outcome"] == "not_run":
            assert "bench run" not in e["reproduce"], "no command for a scenario not on the card"
        else:
            assert e["reproduce"].startswith("uv run agentic-datacenter bench run")
    text = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert ", ".join(not_run) + " did not" in text
    assert cw.SHARED_MAINTAINER in text and "not independent" in text
