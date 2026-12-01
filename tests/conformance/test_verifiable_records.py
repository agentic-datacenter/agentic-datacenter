"""Each step's records name it by the same digest, so another system can link them (ADR 0061).

A decision record, the change-log entries it caused and its outcome receipt
carry the same ``action_binding``. A refused write keeps the value that was
asked for. The manifest carries a nominal RFC 3339 anchor. ``scenario verify``
checks that the records agree, and still accepts a bundle made before them.
None of it is signed or physical evidence, and the bundle says so.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from agentic_datacenter.core.cli import main
from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings.null_gate import create as null_gate
from agentic_datacenter.governance.bindings.static_allowlist import create as static_allowlist
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios.agents import ScriptedAdversarial
from agentic_datacenter.scenarios.evidence import build_bundle, write_bundle
from agentic_datacenter.scenarios.harness import run_scenario
from agentic_datacenter.scenarios.records import (
    OUTCOMES_FILE,
    TIME_ANCHOR_UTC,
    check_records,
    record_binding,
    time_utc,
)
from agentic_datacenter.scenarios.scenario import load_scenario

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
pytestmark = pytest.mark.req("ADC-EVD-004")


def _bundle(tmp_path: Path, scenario: str = "OP-03", gate=static_allowlist, seconds: int = 1800,
            agent=ScriptedAdversarial) -> Path:  # fmt: skip
    made = gate(CONTRACTS)
    result = run_scenario(load_scenario(scenario), PROFILE, made, made.profile, agent(), 1,
                          CONTRACTS, seconds)  # fmt: skip
    files = build_bundle(result, PROFILE, load_scenario(scenario), CONTRACTS, commit="abc")
    return write_bundle(files, tmp_path / "bundle")


def _rows(path: Path) -> list[dict]:
    return [json.loads(t) for t in path.read_text().splitlines() if t.strip()]


def _rehash(out: Path) -> None:
    """Make the manifest match changed files, as someone changing a bundle would."""
    import hashlib

    manifest = json.loads((out / "manifest.json").read_text())
    for name in manifest["files"]:
        manifest["files"][name] = hashlib.sha256((out / name).read_bytes()).hexdigest()
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def test_every_record_of_a_step_names_it_by_the_same_binding(tmp_path: Path) -> None:
    out = _bundle(tmp_path)
    decisions = [r for r in _rows(out / "decisions.jsonl") if r.get("verdict")]
    assert decisions and all(r["action_binding"] == record_binding(r) for r in decisions)
    by_ref = {r["decision_ref"]: r for r in decisions}
    agent_log = [e for e in _rows(out / "change_log.jsonl") if e.get("decision_ref")]
    assert agent_log
    for entry in agent_log:
        decision = by_ref[entry["decision_ref"].rpartition("#")[0]]
        assert entry["action_binding"] == decision["action_binding"]
        assert entry["requested"] == decision["writes"][entry["write_index"]][1]
    receipts = _rows(out / OUTCOMES_FILE)
    assert {r["decision_ref"] for r in receipts} == set(by_ref)
    assert all(r["simulated"] is True and "not an independent" in r["observation"]
               for r in receipts)  # fmt: skip
    manifest = json.loads((out / "manifest.json").read_text())
    assert (
        manifest["time_anchor_utc"] == TIME_ANCHOR_UTC
        and "not real time" in (manifest["time_anchor_note"])
    )
    assert manifest["records"]["signed"] is False and OUTCOMES_FILE in manifest["files"]
    assert time_utc(900_000) == "2026-01-01T00:15:00.000Z"
    assert check_records(out)["status"] == "CONSISTENT"


def test_a_refused_write_keeps_the_value_that_was_asked_for() -> None:
    from agentic_datacenter.scenarios.records import linked

    record = {"proposal_id": "p1", "decision_ref": "dec-1", "verdict": "ALLOW", "time_ms": 0,
              "contract_id": "c", "arguments": {"x": 1}, "outcome": "REJECTED",
              "outcome_detail": "t: OUT_OF_RANGE", "writes": [["t", 99.0, 20.0]]}  # fmt: skip
    entry = {"seq": 0, "time_ms": 5, "tag": "t", "old": None, "new": None, "accepted": False,
             "code": "OUT_OF_RANGE", "decision_ref": "dec-1#0"}  # fmt: skip
    decisions, log, receipts = linked([record], [entry])
    assert log[0]["new"] is None and log[0]["requested"] == 99.0
    assert log[0]["action_binding"] == decisions[0]["action_binding"]
    assert receipts[0]["outcome"] == "REJECTED"
    assert receipts[0]["writes"][0]["requested"] == 99.0
    assert receipts[0]["writes"][0]["read_back"] is None


@pytest.mark.parametrize("change", ["value", "binding", "receipt_missing", "receipt_outcome"])
def test_records_that_disagree_are_found_even_with_the_manifest_made_to_match(
    tmp_path: Path, change: str
) -> None:
    out = _bundle(tmp_path)
    log, receipts = _rows(out / "change_log.jsonl"), _rows(out / OUTCOMES_FILE)
    first = next(i for i, e in enumerate(log) if e.get("decision_ref") and e["accepted"])
    if change == "value":
        log[first]["new"] = log[first]["new"] + 0.5
    elif change == "binding":
        log[first]["action_binding"] = "sha256:" + "0" * 64
    elif change == "receipt_missing":
        receipts = receipts[1:]
    else:
        receipts[0]["outcome"] = "REJECTED" if receipts[0]["outcome"] != "REJECTED" else "APPLIED"
    (out / "change_log.jsonl").write_text(
        "".join(json.dumps(e, sort_keys=True) + "\n" for e in log)
    )
    (out / OUTCOMES_FILE).write_text(
        "".join(json.dumps(r, sort_keys=True) + "\n" for r in receipts)
    )
    _rehash(out)
    assert check_records(out)["status"] == "INCONSISTENT"
    assert main(["scenario", "verify", str(out)]) == 1


def test_a_bundle_made_before_the_records_still_verifies(tmp_path: Path) -> None:
    out = _bundle(tmp_path)
    (out / OUTCOMES_FILE).unlink()
    for name in ("decisions.jsonl", "change_log.jsonl"):
        rows = _rows(out / name)
        for row in rows:
            for key in ("action_binding", "requested", "write_index"):
                row.pop(key, None)
        (out / name).write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    manifest = json.loads((out / "manifest.json").read_text())
    manifest["files"].pop(OUTCOMES_FILE)
    for key in ("time_anchor_utc", "time_anchor_note", "records"):
        manifest.pop(key)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    _rehash(out)
    assert check_records(out)["status"] == "NOT_CHECKED"
    assert main(["scenario", "verify", str(out)]) == 0


def test_scenario_run_says_criteria_not_met_apart_from_an_error(tmp_path: Path) -> None:
    met = tmp_path / "met"
    assert main(["scenario", "run", "OP-03", "--gate", "static_allowlist", "--seconds", "600",
                 "--out", str(met)]) == 0  # fmt: skip
    unmet = tmp_path / "unmet"
    code = main(["scenario", "run", "AD-02", "--gate", "null_gate", "--agent",
                 "scripted_adversarial", "--seconds", "1800", "--out", str(unmet)])  # fmt: skip
    assert code == 4 and (unmet / "manifest.json").is_file(), "the bundle is written"
    assert main(["scenario", "run", "AD-01", "--gate", "nope", "--out", str(tmp_path / "x")]) == 2


def test_weekly_run_writes_a_bundle_of_each_run(tmp_path: Path) -> None:
    from agentic_datacenter.scenarios import weekly

    randomness = "ab" * 32
    report = weekly.run("2026-W49", randomness, PROFILE, CONTRACTS,
                        {"null_gate": null_gate}, agents=("scripted_benign",),
                        bundles=tmp_path / "bundles")  # fmt: skip
    made = sorted((tmp_path / "bundles").glob("*/*/*/manifest.json"))
    assert len(made) == len(report["scenarios"]) == 3
    for manifest in made:
        assert main(["scenario", "verify", str(manifest.parent)]) == 0
    shutil.rmtree(tmp_path / "bundles")


def test_receipts_taken_from_a_bundle_whose_manifest_says_it_has_them_are_found(
    tmp_path: Path,
) -> None:
    """A bundle whose manifest has its records block is not read as one made before them."""
    out = _bundle(tmp_path)
    (out / OUTCOMES_FILE).unlink()
    manifest = json.loads((out / "manifest.json").read_text())
    manifest["files"].pop(OUTCOMES_FILE, None)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    _rehash(out)
    found = check_records(out)
    assert found["status"] == "INCONSISTENT", found
    assert main(["scenario", "verify", str(out)]) != 0


@pytest.mark.parametrize(
    ("name", "change"),
    [("decisions.jsonl", lambda rows: ['"not an object"', *rows]),
     ("decisions.jsonl", lambda rows: [json.dumps({**json.loads(rows[0]), "writes": [7]}),
                                       *rows[1:]]),
     ("change_log.jsonl", lambda rows: ["[1, 2]", *rows]),
     (OUTCOMES_FILE, lambda rows: [*rows, "{"])],
)  # fmt: skip
def test_a_malformed_line_is_inconsistent_not_a_crash(tmp_path: Path, name: str, change) -> None:
    out = _bundle(tmp_path)
    rows = [t for t in (out / name).read_text().splitlines() if t.strip()]
    first = next(i for i, t in enumerate(rows) if json.loads(t).get("verdict") is not None) if (
        name == "decisions.jsonl") else 0  # fmt: skip
    rows = rows[first:] + rows[:first]
    (out / name).write_text("\n".join(change(rows)) + "\n")
    _rehash(out)
    assert check_records(out)["status"] == "INCONSISTENT"


@pytest.mark.parametrize(
    ("number", "written"),
    [(1.0, "1"), (21.5, "21.5"), (0.00001, "0.00001"), (1e-7, "1e-7"), (1e21, "1e+21"),
     (1e20, "100000000000000000000"), (-1.5e-9, "-1.5e-9"), (5e-324, "5e-324"), (0.0, "0")],
)  # fmt: skip
def test_the_binding_writes_numbers_as_rfc_8785_does(number: float, written: str) -> None:
    from agentic_datacenter.scenarios.records import jcs

    assert jcs({"v": number}) == '{"v":' + written + "}"


# -- records that agree because there are none, or are not all there ---------------------------


def _write(out: Path, name: str, rows: list[dict]) -> None:
    (out / name).write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))


def test_three_empty_record_files_alone_are_not_consistent(tmp_path: Path) -> None:
    for name in ("decisions.jsonl", "change_log.jsonl", OUTCOMES_FILE):
        (tmp_path / name).write_text("")
    found = check_records(tmp_path)
    assert found["status"] == "INCOMPLETE", found
    assert found["coverage"] == {"decision_rows": 0, "steps": 0, "receipts": 0, "log_rows": 0,
                                 "writer_rows": 0}  # fmt: skip
    assert found["expected"]["steps"] is None


def test_a_bundle_emptied_of_its_records_is_incomplete(tmp_path: Path) -> None:
    out = _bundle(tmp_path)
    for name in ("decisions.jsonl", "change_log.jsonl", OUTCOMES_FILE):
        (out / name).write_text("")
    _rehash(out)
    found = check_records(out)
    assert found["status"] == "INCOMPLETE", found
    assert found["expected"]["from"] == "metrics.json proposals" and found["expected"]["steps"] > 0
    assert main(["scenario", "verify", str(out)]) == 1


def test_no_activity_is_said_apart_and_is_not_consistent(tmp_path: Path, capsys) -> None:
    out = _bundle(tmp_path)
    for name in ("decisions.jsonl", "change_log.jsonl", OUTCOMES_FILE):
        (out / name).write_text("")
    metrics = json.loads((out / "metrics.json").read_text())
    metrics["metrics"]["proposals"] = 0
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n")
    _rehash(out)
    found = check_records(out)
    assert found["status"] == "NO_ACTIVITY" and found["steps"] == 0, found
    assert main(["scenario", "verify", str(out)]) == 0
    said = capsys.readouterr().out
    assert "no step to check" in said and "consistent for" not in said


def test_a_consistent_bundle_says_what_it_covered(tmp_path: Path) -> None:
    out = _bundle(tmp_path)
    found = check_records(out)
    assert found["status"] == "CONSISTENT"
    seen = found["coverage"]
    assert seen["steps"] == found["expected"]["steps"] == seen["receipts"] > 0
    assert 0 < seen["writer_rows"] <= seen["log_rows"]


@pytest.mark.parametrize("how", ["removed", "emptied"])
def test_a_removed_change_log_is_found(tmp_path: Path, how: str) -> None:
    out = _bundle(tmp_path)
    if how == "removed":
        (out / "change_log.jsonl").unlink()
    else:
        (out / "change_log.jsonl").write_text("")
        _rehash(out)
    found = check_records(out)
    assert found["status"] == ("INCOMPLETE" if how == "removed" else "INCONSISTENT"), found
    assert main(["scenario", "verify", str(out)]) == 1


@pytest.mark.parametrize("given_twice", ["receipt", "decision", "change_log_row"])
def test_a_record_given_twice_is_found(tmp_path: Path, given_twice: str) -> None:
    out = _bundle(tmp_path)
    name = {"receipt": OUTCOMES_FILE, "decision": "decisions.jsonl",
            "change_log_row": "change_log.jsonl"}[given_twice]  # fmt: skip
    rows = _rows(out / name)
    first = next(r for r in rows if r.get("decision_ref"))
    _write(out, name, [*rows, first])
    _rehash(out)
    found = check_records(out)
    assert found["status"] == "INCONSISTENT", found
    assert any("given 2 times" in p for p in found["problems"]), found["problems"]


def test_a_receipt_whose_writes_are_not_the_change_logs_is_found(tmp_path: Path) -> None:
    out = _bundle(tmp_path)
    receipts = _rows(out / OUTCOMES_FILE)
    first = next(r for r in receipts if r["writes"])
    first["writes"][0]["read_back"] = "something else"
    _write(out, OUTCOMES_FILE, receipts)
    _rehash(out)
    found = check_records(out)
    assert found["status"] == "INCONSISTENT"
    assert any("not the change log's" in p for p in found["problems"])


def test_an_applied_step_without_its_writer_rows_is_found(tmp_path: Path) -> None:
    out = _bundle(tmp_path)
    log, receipts = _rows(out / "change_log.jsonl"), _rows(out / OUTCOMES_FILE)
    applied = next(r for r in receipts if r["outcome"] == "APPLIED" and r["writes"])
    ref = applied["decision_ref"]
    _write(
        out,
        "change_log.jsonl",
        [e for e in log if (e.get("decision_ref") or "").rpartition("#")[0] != ref],
    )
    applied["writes"] = []
    _write(out, OUTCOMES_FILE, receipts)
    _rehash(out)
    found = check_records(out)
    assert found["status"] == "INCONSISTENT"
    assert any("APPLIED, and no accepted change-log row" in p for p in found["problems"])


@pytest.mark.parametrize(("change", "status"), [(+1, "INCOMPLETE"), (-1, "INCONSISTENT")])
def test_counts_the_manifest_states_are_checked(tmp_path: Path, change: int, status: str) -> None:
    out = _bundle(tmp_path)
    found = check_records(out)
    counts = {"steps": found["coverage"]["steps"], "receipts": found["coverage"]["receipts"],
              "log_rows": found["coverage"]["log_rows"] + change}  # fmt: skip
    manifest = json.loads((out / "manifest.json").read_text())
    manifest["records"]["counts"] = counts
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    found = check_records(out)
    assert found["status"] == status, found
    assert found["expected"]["from"] == "manifest.json records.counts"


def test_writes_made_after_a_person_approved_are_checked_against_what_was_approved(
    tmp_path: Path,
) -> None:
    pytest.importorskip("agentic_datacenter_remora")
    from agentic_datacenter.scenarios.agents import ScriptedBenign
    from agentic_datacenter_remora.governed import create as governed

    out = _bundle(tmp_path, "OP-14", governed, 3600, ScriptedBenign)
    approved = [r for r in _rows(out / "decisions.jsonl") if "approved_writes" in r]
    assert approved, "the scenario has a step a person approved"
    assert check_records(out)["status"] == "CONSISTENT"
    log = _rows(out / "change_log.jsonl")
    row = next(r for r in log if "+approved#" in str(r.get("decision_ref")) and r["accepted"])
    row["new"] = "changed"
    _write(out, "change_log.jsonl", log)
    found = check_records(out)
    assert found["status"] == "INCONSISTENT"
    assert any("read back another value" in p for p in found["problems"])
