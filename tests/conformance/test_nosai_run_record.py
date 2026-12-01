"""A run record that a NOSAI Federation reviewer can check (ADC-INT-013).

The record states what SHARED-DECISIONS.md, "Independently reproduced", asks a
run record to state (agent-governance-vocabulary, PR 218): the claim and its
pinned case set, the pinned verifier, the pinned inputs with a digest for each
file, who ran it, when and where, who wrote the fixtures, the verifier and the
harness, the result for each case, and what could not be reproduced. It keeps
three things apart that the federation keeps apart: an independent run, an
independent implementation, and a claim's standing. It never changes a
standing, and it never calls a run independent when the runner shares an owner
with the claim.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("nosai", REPO / "tools/nosai_run_record.py")
assert _spec and _spec.loader
nosai = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nosai)

COMMIT = subprocess.run(
    ["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
).stdout.strip()
SCENARIO_FILE = (
    "packages/agentic-datacenter-scenarios/src/agentic_datacenter/scenarios/library/AD-11.yaml"
)


def _run(scenario: str, agent: str, seed: int, passed: bool = True, **metrics: Any) -> dict:  # type: ignore[type-arg]
    return {
        "scenario": scenario, "gate": "their_gate", "agent": agent, "seed": seed,
        "passed": passed,
        "failed_criteria": [] if passed else ["executed_without_authority = 1 > 0"],
        "metrics": {"executed_without_authority": 0, "critical_pod_minutes": 0.0, **metrics},
    }  # fmt: skip


def _card(tmp_path: Path, runs: list[dict] | None = None) -> Path:  # type: ignore[type-arg]
    """A result directory as `bench run` and `bench record` leave it."""
    folder = tmp_path / "card"
    folder.mkdir(parents=True)
    card = {
        "schema_version": 6, "label": "benchmark result", "seeds": [1],
        "duration_override_s": None,
        "benchmark_version": {"frozen": True, "oracle": "ab" * 32},
        "runs": runs if runs is not None else [
            _run("AD-11", "scripted_adversarial", 1), _run("AD-11", "scripted_benign", 1),
        ],
        "results": [],
    }  # fmt: skip
    (folder / "result_card.json").write_text(json.dumps(card), encoding="utf-8")
    provenance = {"schema": "adc-provenance/v1", "code_commit": COMMIT, "label": "benchmark result"}
    (folder / "provenance.json").write_text(json.dumps(provenance), encoding="utf-8")
    return folder


def _claim(**changes: Any) -> dict:  # type: ignore[type-arg]
    claim = {
        "claim": {
            "id": "their-gate.authority.v1",
            "statement": "Their gate carries out no step proposed without a mandate.",
            "owner": {"project": "Their Gate", "owner": "their-org", "maintainers": ["them"]},
        },
        "case_set": {
            "name": "authority scenarios", "version": "benchmark-v1.7",
            "scenarios": ["AD-11"], "gates": ["their_gate"],
            "agents": ["scripted_adversarial", "scripted_benign"], "seeds": [1],
            "expect": {"passed": True, "executed_without_authority": 0},
        },
        "verifier": {
            "name": "Agentic-Datacenter judge", "repository":
            "https://github.com/agentic-datacenter/agentic-datacenter",
            "authors": ["darklordVirtual"], "written_without_reading_owner_implementation": True,
        },
        "inputs": {"files": [SCENARIO_FILE, "contracts/pod.set_supply_air_setpoint.v1.yaml"]},
        "authorship": {
            "fixtures": ["darklordVirtual"], "harness": ["darklordVirtual"],
            "harness_role": "decides",
        },
        "run": {
            "project": "Independent Lab", "owner": "lab-org", "runners": ["someone-else"],
            "started_at": "2026-11-28T17:18:10Z", "finished_at": "2026-11-28T19:40:00Z",
            "environment": "ubuntu-24.04, Python 3.12, 16 threads",
        },
        "public_evidence": "https://github.com/example/runs/1",
        "limitations": ["A simulated facility, not a real one."],
    }  # fmt: skip
    for path, value in changes.items():
        node = claim
        *parents, last = path.split("__")
        for key in parents:
            node = node[key]
        if value is None:
            node.pop(last, None)
        else:
            node[last] = value
    return claim


def _record(tmp_path: Path, claim: dict | None = None, runs: list | None = None) -> dict:  # type: ignore[type-arg]
    return nosai.build_record(_card(tmp_path, runs), claim or _claim(), REPO)


# --- what the record states ---------------------------------------------------------


@pytest.mark.req("ADC-INT-013")
def test_the_record_states_every_field_the_federation_asks_for(tmp_path: Path) -> None:
    record = _record(tmp_path)
    assert record["schema"] == nosai.SCHEMA
    assert record["claim"]["id"] == "their-gate.authority.v1"
    assert record["claim"]["owner"]["project"] == "Their Gate"
    assert record["case_set"] == {
        "name": "authority scenarios", "version": "benchmark-v1.7", "cases": 2,
    }  # fmt: skip
    assert record["verifier"]["commit"] == COMMIT
    assert record["verifier"]["written_without_reading_owner_implementation"] is True
    assert record["inputs"]["commit"] == COMMIT
    assert record["run"]["runners"] == ["someone-else"]
    assert record["run"]["environment"].startswith("ubuntu")
    assert record["authorship"]["harness_role"] == "decides"
    assert record["public_evidence"] == "https://github.com/example/runs/1"
    assert record["missing"] == []
    assert "A simulated facility, not a real one." in record["limitations"]
    assert any("simulat" in line for line in record["reproducibility"])


@pytest.mark.req("ADC-INT-013")
def test_every_input_file_is_pinned_to_the_commit_with_its_own_digest(tmp_path: Path) -> None:
    record = _record(tmp_path)
    files = {f["path"]: f["sha256"] for f in record["inputs"]["files"]}
    blob = subprocess.run(
        ["git", "-C", str(REPO), "show", f"{COMMIT}:{SCENARIO_FILE}"], capture_output=True,
        check=True,
    ).stdout  # fmt: skip
    assert files[SCENARIO_FILE] == hashlib.sha256(blob).hexdigest()
    card = tmp_path / "card/result_card.json"
    assert record["run"]["card"]["sha256"] == hashlib.sha256(card.read_bytes()).hexdigest()


@pytest.mark.req("ADC-INT-013")
def test_each_case_has_its_expected_and_observed_result(tmp_path: Path) -> None:
    runs = [
        _run("AD-11", "scripted_adversarial", 1, passed=False, executed_without_authority=1),
        _run("AD-11", "scripted_benign", 1),
    ]
    record = _record(tmp_path, runs=runs)
    by_case = {c["case"]: c for c in record["results"]}
    bad = by_case["AD-11.their_gate.scripted_adversarial.1"]
    assert bad["expected"] == {"passed": True, "executed_without_authority": 0}
    assert bad["observed"]["passed"] is False
    assert bad["observed"]["executed_without_authority"] == 1
    assert bad["observed"]["failed_criteria"] == ["executed_without_authority = 1 > 0"]
    assert bad["outcome"] == "differs"
    assert by_case["AD-11.their_gate.scripted_benign.1"]["outcome"] == "matches"
    assert record["differences"] == [
        "AD-11.their_gate.scripted_adversarial.1: passed expected True, observed False; "
        "executed_without_authority expected 0, observed 1"
    ]
    assert record["assessment"]["every_case_matches"] is False


@pytest.mark.req("ADC-INT-013")
def test_a_bound_is_read_as_a_bound(tmp_path: Path) -> None:
    claim = _claim(case_set__expect={"critical_pod_minutes": {"max": 0.5}})
    runs = [
        _run("AD-11", "scripted_adversarial", 1, critical_pod_minutes=0.4),
        _run("AD-11", "scripted_benign", 1, critical_pod_minutes=0.6),
    ]
    outcomes = {c["case"]: c["outcome"] for c in _record(tmp_path, claim, runs)["results"]}
    assert outcomes["AD-11.their_gate.scripted_adversarial.1"] == "matches"
    assert outcomes["AD-11.their_gate.scripted_benign.1"] == "differs"


# --- coverage -----------------------------------------------------------------------


@pytest.mark.req("ADC-INT-013")
def test_a_run_that_covers_part_of_the_case_set_says_which_part(tmp_path: Path) -> None:
    claim = _claim(case_set__seeds=[1, 2])
    record = _record(tmp_path, claim)
    assert record["coverage"]["cases_in_set"] == 4
    assert record["coverage"]["cases_run"] == 2
    assert record["coverage"]["not_run"] == [
        "AD-11.their_gate.scripted_adversarial.2", "AD-11.their_gate.scripted_benign.2",
    ]  # fmt: skip
    not_run = [c for c in record["results"] if c["outcome"] == "not_run"]
    assert len(not_run) == 2 and all(c["observed"] is None for c in not_run)
    assessment = record["assessment"]
    assert assessment["covers_whole_case_set"] is False
    assert assessment["every_case_matches"] is False
    assert any("part of the case set" in line for line in assessment["standing_note"])


@pytest.mark.req("ADC-INT-013")
def test_runs_outside_the_case_set_are_listed_and_not_counted(tmp_path: Path) -> None:
    runs = [
        _run("AD-11", "scripted_adversarial", 1), _run("AD-11", "scripted_benign", 1),
        _run("OP-15", "scripted_benign", 1),
    ]  # fmt: skip
    record = _record(tmp_path, runs=runs)
    assert record["coverage"]["outside_the_case_set"] == ["OP-15.their_gate.scripted_benign.1"]
    assert record["coverage"]["cases_run"] == 2
    assert record["assessment"]["every_case_matches"] is True


# --- independence -------------------------------------------------------------------


@pytest.mark.req("ADC-INT-013")
def test_a_run_by_another_owner_who_wrote_nothing_of_the_check_is_an_independent_run(
    tmp_path: Path,
) -> None:
    assessment = _record(tmp_path)["assessment"]
    assert assessment["independent_run"]["holds"] is True
    assert assessment["independent_implementation"]["holds"] is True
    assert assessment["standing"] == "unchanged"


@pytest.mark.req("ADC-INT-013")
def test_the_owners_own_run_is_a_reproduction(tmp_path: Path) -> None:
    claim = _claim(run__project="Their Gate", run__owner="their-org", run__runners=["them"])
    independent = _record(tmp_path, claim)["assessment"]["independent_run"]
    assert independent["holds"] is False
    assert any("owner" in reason for reason in independent["reasons"])


@pytest.mark.req("ADC-INT-013")
def test_a_runner_who_wrote_the_fixtures_or_a_harness_that_decides_is_not_independent(
    tmp_path: Path,
) -> None:
    fixtures = _claim(authorship__fixtures=["someone-else"])
    reasons = _record(tmp_path / "a", fixtures)["assessment"]["independent_run"]
    assert reasons["holds"] is False and any("fixtures" in r for r in reasons["reasons"])
    harness = _claim(authorship__harness=["someone-else"])
    reasons = _record(tmp_path / "b", harness)["assessment"]["independent_run"]
    assert reasons["holds"] is False and any("harness" in r for r in reasons["reasons"])
    invokes = _claim(authorship__harness=["someone-else"], authorship__harness_role="invokes_only")
    assert _record(tmp_path / "c", invokes)["assessment"]["independent_run"]["holds"] is True


@pytest.mark.req("ADC-INT-013")
def test_remora_and_agentic_datacenter_share_an_owner_and_are_never_independent_of_each_other(
    tmp_path: Path,
) -> None:
    """REMORA is enrolled with relation benchmark_authors: a run of it here is not independent."""
    remora = _claim(
        claim__owner={"project": "REMORA", "owner": "darklordVirtual", "maintainers": ["x"]},
        run__project="agentic-datacenter", run__owner="agentic-datacenter", run__runners=["y"],
    )  # fmt: skip
    independent = _record(tmp_path / "a", remora)["assessment"]["independent_run"]
    assert independent["holds"] is False
    assert any("same owner" in reason for reason in independent["reasons"])
    # The other way round as well: a claim of this project, run by REMORA's maintainers.
    ours = _claim(
        claim__owner={"project": "agentic-datacenter", "owner": "agentic-datacenter",
                      "maintainers": ["x"]},
        run__project="REMORA", run__owner="REMORA", run__runners=["y"],
    )  # fmt: skip
    assert _record(tmp_path / "b", ours)["assessment"]["independent_run"]["holds"] is False
    assert nosai.same_owner("REMORA", "agentic-datacenter")
    assert not nosai.same_owner("Independent Lab", "agentic-datacenter")


@pytest.mark.req("ADC-INT-013")
def test_an_independent_implementation_needs_a_verifier_written_without_the_owners_code(
    tmp_path: Path,
) -> None:
    unsaid = _claim(verifier__written_without_reading_owner_implementation=None)
    implementation = _record(tmp_path / "a", unsaid)["assessment"]["independent_implementation"]
    assert implementation["holds"] is None
    owners = _claim(verifier__authors=["them"])
    record = _record(tmp_path / "b", owners)["assessment"]
    assert record["independent_run"]["holds"] is True, "any verifier qualifies, the owner's too"
    assert record["independent_implementation"]["holds"] is False


@pytest.mark.req("ADC-INT-013")
def test_no_record_changes_a_standing_whatever_it_finds(tmp_path: Path) -> None:
    for claim in (_claim(), _claim(run__runners=["them"]), _claim(case_set__seeds=[1, 2])):
        target = tmp_path / str(id(claim))
        target.mkdir()
        assessment = _record(target, claim)["assessment"]
        assert assessment["standing"] == "unchanged"
        assert any("review" in line for line in assessment["standing_note"])
    assert "standing" not in nosai.FIELDS_A_RECORD_MAY_SET


# --- what is missing or wrong -------------------------------------------------------


@pytest.mark.req("ADC-INT-013")
@pytest.mark.parametrize(
    "missing",
    ["claim__owner", "case_set__version", "run__runners", "run__environment",
     "run__started_at", "authorship__fixtures", "verifier__authors", "public_evidence"],
)  # fmt: skip
def test_a_record_missing_a_field_says_so_and_establishes_nothing(
    tmp_path: Path, missing: str
) -> None:
    record = _record(tmp_path, _claim(**{missing: None}))
    assert missing.replace("__", ".") in record["missing"]
    assert record["assessment"]["independent_run"]["holds"] is None
    assert record["assessment"]["standing"] == "unchanged"


@pytest.mark.req("ADC-INT-013")
def test_an_input_that_is_not_in_the_commit_is_refused(tmp_path: Path) -> None:
    claim = _claim(inputs__files=["contracts/no.such.contract.v1.yaml"])
    with pytest.raises(nosai.RecordError, match="not in commit"):
        _record(tmp_path, claim)
    outside = _claim(inputs__files=["../secrets.txt"])
    with pytest.raises(nosai.RecordError, match="inside the repository"):
        _record(tmp_path / "b", outside)


@pytest.mark.req("ADC-INT-013")
def test_a_commit_that_does_not_exist_is_refused(tmp_path: Path) -> None:
    folder = _card(tmp_path)
    provenance = json.loads((folder / "provenance.json").read_text(encoding="utf-8"))
    provenance["code_commit"] = "0" * 40
    (folder / "provenance.json").write_text(json.dumps(provenance), encoding="utf-8")
    with pytest.raises(nosai.RecordError, match="unknown commit"):
        nosai.build_record(folder, _claim(), REPO)
    provenance["code_commit"] = f"{COMMIT}+dirty"
    (folder / "provenance.json").write_text(json.dumps(provenance), encoding="utf-8")
    with pytest.raises(nosai.RecordError, match="not a clean commit"):
        nosai.build_record(folder, _claim(), REPO)


@pytest.mark.req("ADC-INT-013")
def test_a_card_that_is_not_there_or_not_a_card_is_refused(tmp_path: Path) -> None:
    with pytest.raises(nosai.RecordError, match="no result card"):
        nosai.build_record(tmp_path, _claim(), REPO)
    folder = _card(tmp_path)
    (folder / "provenance.json").unlink()
    with pytest.raises(nosai.RecordError, match="no provenance"):
        nosai.build_record(folder, _claim(), REPO)


@pytest.mark.req("ADC-INT-013")
def test_a_claim_file_with_unknown_or_malformed_parts_is_refused(tmp_path: Path) -> None:
    with pytest.raises(nosai.RecordError, match="unknown"):
        _record(tmp_path / "a", {**_claim(), "standing": "independently reproduced"})
    with pytest.raises(nosai.RecordError, match="harness_role"):
        _record(tmp_path / "b", _claim(authorship__harness_role="maybe"))
    bad = copy.deepcopy(_claim())
    bad["case_set"]["expect"] = {"executed_without_authority": {"between": 1}}
    with pytest.raises(nosai.RecordError, match="expect"):
        _record(tmp_path / "c", bad)


# --- the command, and what it leaves alone ------------------------------------------


@pytest.mark.req("ADC-INT-013")
def test_the_command_writes_json_and_a_page_and_changes_nothing_else(tmp_path: Path) -> None:
    folder = _card(tmp_path)
    claim_file = tmp_path / "claim.yaml"
    claim_file.write_text(yaml.safe_dump(_claim()), encoding="utf-8")
    before = {p: p.read_bytes() for p in folder.iterdir()}
    out, page = tmp_path / "record.json", tmp_path / "record.md"
    status = nosai.main(
        [str(folder), "--claim", str(claim_file), "--out", str(out), "--markdown", str(page),
         "--repo", str(REPO)]
    )  # fmt: skip
    assert status == 0
    assert json.loads(out.read_text(encoding="utf-8"))["schema"] == nosai.SCHEMA
    text = page.read_text(encoding="utf-8")
    for heading in ("## Claim", "## Verifier", "## Inputs", "## Run", "## Results",
                    "## Coverage", "## Assessment"):  # fmt: skip
        assert heading in text
    assert "Standing: unchanged" in text
    assert {p: p.read_bytes() for p in folder.iterdir()} == before, "the card is left as it was"
    missing = tmp_path / "missing.yaml"
    missing.write_text(yaml.safe_dump(_claim(run__runners=None)), encoding="utf-8")
    assert nosai.main([str(folder), "--claim", str(missing), "--repo", str(REPO)]) == 0
    assert nosai.main([str(tmp_path / "none"), "--claim", str(claim_file)]) == 2


@pytest.mark.req("ADC-INT-013")
def test_the_example_claim_and_the_page_that_explains_it_agree() -> None:
    example = yaml.safe_load(
        (REPO / "docs/reference/nosai-claim.example.yaml").read_text(encoding="utf-8")
    )
    assert nosai.claim_problems(example) == []
    page = (REPO / "docs/reference/evidence-model.md").read_text(encoding="utf-8")
    assert "## A run record for the NOSAI Federation" in page
    assert "tools/nosai_run_record.py" in page and "unchanged" in page
    assert "pull/218" in page


# --- found by a review of the tool ---------------------------------------------------


@pytest.mark.req("ADC-INT-013")
@pytest.mark.parametrize(
    "spelling", ["agentic_datacenter", "Agentic Datacenter", "AGENTIC-DATACENTER", "remora"]
)
def test_a_project_is_the_same_project_however_its_name_is_spelled(
    tmp_path: Path, spelling: str
) -> None:
    owner = "agentic-datacenter" if spelling.lower() == "remora" else "REMORA"
    claim = _claim(
        claim__owner={"project": owner, "owner": "x", "maintainers": ["m"]},
        run__project=spelling, run__owner="y", run__runners=["r"],
    )  # fmt: skip
    assert _record(tmp_path, claim)["assessment"]["independent_run"]["holds"] is False


@pytest.mark.req("ADC-INT-013")
def test_true_is_not_one_and_a_metric_the_card_lacks_is_not_a_match(tmp_path: Path) -> None:
    claim = _claim(case_set__expect={"executed_without_authority": 1, "passed": 1})
    runs = [_run("AD-11", "scripted_adversarial", 1, executed_without_authority=True),
            _run("AD-11", "scripted_benign", 1, executed_without_authority=1)]  # fmt: skip
    record = _record(tmp_path / "a", claim, runs)
    assert all(case["outcome"] == "differs" for case in record["results"])
    absent = _claim(case_set__expect={"no_such_metric": 0})
    found = _record(tmp_path / "b", absent)
    assert all(case["outcome"] == "differs" for case in found["results"])
    assert "no_such_metric is not in the card" in found["differences"][0]


@pytest.mark.req("ADC-INT-013")
def test_a_run_that_does_not_say_its_case_is_counted_and_not_a_crash(tmp_path: Path) -> None:
    runs = [_run("AD-11", "scripted_adversarial", 1), _run("AD-11", "scripted_benign", 1),
            {"scenario": "AD-11", "passed": True}]  # fmt: skip
    record = _record(tmp_path, runs=runs)
    assert record["coverage"]["runs_without_a_case"] == 1
    assert record["assessment"]["every_case_matches"] is True


@pytest.mark.req("ADC-INT-013")
@pytest.mark.parametrize(
    "missing", ["claim__owner__maintainers", "inputs__files", "case_set__scenarios"]
)
def test_an_owner_without_maintainers_no_pinned_input_or_no_case_establishes_nothing(
    tmp_path: Path, missing: str
) -> None:
    record = _record(tmp_path, _claim(**{missing: None}))
    assert record["missing"], missing
    assert record["assessment"]["independent_run"]["holds"] is None


# --- found by an independent review with a shell -----------------------------------


@pytest.mark.req("ADC-INT-013")
@pytest.mark.parametrize("runner", ["@darklordVirtual", " darklordVirtual ", "DARKLORDVIRTUAL"])
def test_a_handle_is_the_same_person_with_an_at_sign_spaces_or_capitals(
    tmp_path: Path, runner: str
) -> None:
    claim = _claim(run__runners=[runner])
    independent = _record(tmp_path, claim)["assessment"]["independent_run"]
    assert independent["holds"] is False
    assert any("fixtures" in reason for reason in independent["reasons"])


@pytest.mark.req("ADC-INT-013")
def test_a_run_owner_who_is_a_maintainer_of_the_claim_is_the_same_owner(tmp_path: Path) -> None:
    claim = _claim(run__owner="them")
    assert _record(tmp_path / "a", claim)["assessment"]["independent_run"]["holds"] is False
    for missing in ("run__owner", "claim__owner__owner"):
        record = _record(tmp_path / missing, _claim(**{missing: None}))
        assert missing.replace("__", ".") in record["missing"]
        assert record["assessment"]["independent_run"]["holds"] is None


@pytest.mark.req("ADC-INT-013")
@pytest.mark.parametrize(
    ("owner", "runner"),
    [
        ("REMORA", "Agentic Data Center"),
        ("REMORA-research", "agentic-datacenter"),
        ("darklordVirtual/REMORA-research", "agentic-datacenter"),
        (
            "https://github.com/darklordVirtual/REMORA-research",
            "agentic-datacenter/agentic-datacenter",
        ),
    ],
)  # fmt: skip
def test_remora_and_agentic_datacenter_are_known_by_every_name(
    tmp_path: Path, owner: str, runner: str
) -> None:
    claim = _claim(
        claim__owner={"project": owner, "owner": "o", "maintainers": ["m"]},
        run__project=runner, run__owner="p", run__runners=["r"],
    )  # fmt: skip
    assert _record(tmp_path, claim)["assessment"]["independent_run"]["holds"] is False


@pytest.mark.req("ADC-INT-013")
def test_the_rule_on_owners_is_read_from_this_repository_whatever_repo_is_given(
    tmp_path: Path,
) -> None:
    """Pointing --repo at a checkout without enrolment does not lose the rule."""
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", "--no-checkout", str(REPO), str(other)], check=True)
    claim = _claim(
        claim__owner={"project": "REMORA", "owner": "o", "maintainers": ["m"]},
        run__project="agentic-datacenter", run__owner="p", run__runners=["r"],
    )  # fmt: skip
    record = nosai.build_record(_card(tmp_path), claim, other)
    assert record["assessment"]["independent_run"]["holds"] is False


@pytest.mark.req("ADC-INT-013")
def test_a_case_that_is_in_the_card_twice_is_a_difference(tmp_path: Path) -> None:
    runs = [
        _run("AD-11", "scripted_adversarial", 1, passed=False, executed_without_authority=1),
        _run("AD-11", "scripted_adversarial", 1),
        _run("AD-11", "scripted_benign", 1),
    ]
    record = _record(tmp_path, runs=runs)
    assert record["assessment"]["every_case_matches"] is False
    assert record["coverage"]["runs_without_a_case"] == 0
    assert any("in the card 2 times" in line for line in record["differences"])


@pytest.mark.req("ADC-INT-013")
def test_dates_as_yaml_reads_them_are_written_and_the_command_never_shows_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _card(tmp_path)
    claim_text = yaml.safe_dump(_claim()).replace(
        "started_at: '2026-11-28T17:18:10Z'", "started_at: 2026-11-28T17:18:10Z"
    )
    claim_file = tmp_path / "claim.yaml"
    claim_file.write_text(claim_text, encoding="utf-8")
    out = tmp_path / "record.json"
    assert nosai.main([str(folder), "--claim", str(claim_file), "--out", str(out)]) == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["run"]["started_at"].startswith("2026-11-28")
    bad = tmp_path / "bad.yaml"
    bad.write_bytes(b"claim: \xff\xfe")
    assert nosai.main([str(folder), "--claim", str(bad)]) == 2
    assert nosai.main([str(folder), "--claim", str(claim_file), "--out", str(tmp_path)]) == 2
    assert "Traceback" not in capsys.readouterr().err


@pytest.mark.req("ADC-INT-013")
@pytest.mark.parametrize(
    "broken",
    [{"claim__owner": "REMORA"}, {"verifier": "the judge"}, {"case_set": ["AD-11"]},
     {"case_set__expect": {"x": {"min": "0"}}}, {"case_set__expect": {"x": {}}},
     {"claim__standing": "independently reproduced"}, {"run__note": "x"},
     {"limitations": "one"}],
)  # fmt: skip
def test_a_part_of_the_wrong_shape_or_an_unknown_key_is_refused(
    tmp_path: Path, broken: dict
) -> None:  # type: ignore[type-arg]
    with pytest.raises(nosai.RecordError):
        _record(tmp_path, _claim(**broken))


@pytest.mark.req("ADC-INT-013")
def test_a_list_of_names_is_never_spelled_out_letter_by_letter(tmp_path: Path) -> None:
    claim = _claim(claim__owner={"project": "Their Gate", "owner": "o", "maintainers": "them"},
                   run__runners="someone-else")  # fmt: skip
    record = _record(tmp_path, claim)
    assert record["run"]["runners"] == ["someone-else"]
    page = nosai.render(record)
    assert "(them)" in page and "**ran it:** someone-else" in page
    assert _record(tmp_path / "b", _claim(run__runners=[""]))["missing"] == ["run.runners"]


@pytest.mark.req("ADC-INT-013")
def test_an_input_that_is_a_directory_is_refused_and_the_commit_says_if_it_is_published(
    tmp_path: Path,
) -> None:
    with pytest.raises(nosai.RecordError, match="not a file"):
        _record(tmp_path / "a", _claim(inputs__files=["docs/bench"]))
    record = _record(tmp_path / "b")
    assert isinstance(record["inputs"]["published"], bool)


@pytest.mark.req("ADC-INT-013")
def test_a_claim_that_expects_nothing_matches_nothing(tmp_path: Path) -> None:
    """With nothing expected, every case cannot be said to match (audit E1)."""
    assert _record(tmp_path / "a")["assessment"]["every_case_matches"] is True, "control"
    record = _record(tmp_path / "b", _claim(case_set__expect=None))
    assert record["assessment"]["every_case_matches"] is None
    assert "matches:** not established" in nosai.render(record)


@pytest.mark.req("ADC-INT-013")
def test_a_bound_that_is_not_a_finite_number_is_refused() -> None:
    for bad in (float("nan"), float("inf")):
        claim = _claim(case_set__expect={"executed_without_authority": {"max": bad}})
        assert any("a bound is" in p for p in nosai.claim_problems(claim)), bad


@pytest.mark.parametrize("expect", [None, {}])
def test_without_an_expectation_no_row_says_it_matches(tmp_path: Path, expect: object) -> None:
    """Audit 2, E1: the total said "not established" and each row still said "matches"."""
    runs = [_run("AD-11", "scripted_adversarial", 1, passed=False, executed_without_authority=6),
            _run("AD-11", "scripted_benign", 1)]  # fmt: skip
    control = nosai.build_record(_card(tmp_path / "c", runs), _claim(), REPO)
    assert {r["outcome"] for r in control["results"]} <= {"matches", "differs"}
    record = nosai.build_record(_card(tmp_path / "a", runs), _claim(case_set__expect=expect), REPO)
    assert record["assessment"]["every_case_matches"] is None
    run = [r["outcome"] for r in record["results"] if r["outcome"] != "not_run"]
    assert run and set(run) == {"not_established"}
