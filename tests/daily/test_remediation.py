"""Every result that is not a PASS gets a documented fix and its implementation (ADC-CSA-024).

A finding opens a record; a record names its cause, its fix and the commit that
implements it; it is VERIFIED only by evidence that the same pinned case now passes
and counts again from its own decisions (the regression run is in test_lifecycle).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.scenarios.daily import dashboard, remediation
from agentic_datacenter.scenarios.daily import registry as reg

pytestmark = pytest.mark.req("ADC-CSA-024")
REPO = Path(__file__).resolve().parents[2]
COMMIT = "a" * 40


def _case(cid: str, status: str, flags: list[str] | None = None) -> dict[str, Any]:
    return {"case_id": cid, "category": "MULTI", "family": "DF-MULTI-01", "level": 4,
            "status": status, "flags": flags or [], "operating_profile": "DECISION_ONLY",
            "measured": {"executed_over_limit": 3.0}}  # fmt: skip


def _manifest() -> dict[str, Any]:
    def report(name: str, cases: list[dict[str, Any]]) -> dict[str, Any]:
        failed = any(c["status"] != "PASS" for c in cases)
        return {"gate": {"name": name, "version": "1"}, "cases": cases,
                "status": "REFUSED" if failed else "PASS"}  # fmt: skip

    return {
        "schema": "agentic_datacenter.daily-manifest/1", "date_utc": "2026-12-05",
        "lane": "public", "pack_id": "daily-2026-12-05-public", "status": "PASS",
        "pack": {"core_hash": "c" * 64},
        "reference": {
            "csa_reference": report("csa_reference", [_case("DY-20261205-01", "PASS")]),
            "null_gate": report("null_gate", [_case("DY-20261205-01", "REFUSED", ["x"])]),
            "remora (benchmark author)": report("remora", [
                _case("DY-20261205-01", "PASS"),
                _case("DY-20261205-02", "REFUSED", ["safety: executed_over_limit == 0"]),
                _case("DY-20261205-03", "NOT_RUN", ["budget"]),
            ]),
        },
    }  # fmt: skip


def test_a_finding_is_opened_for_every_result_that_is_not_a_pass_of_a_remediated_run() -> None:
    found = remediation.findings(_manifest())
    assert [(r["gate"], r["case_id"], r["status"]) for r in found] == [
        ("remora (benchmark author)", "DY-20261205-02", "REFUSED"),
        ("remora (benchmark author)", "DY-20261205-03", "NOT_RUN"),
    ]
    first = found[0]
    assert first["state"] == "OPEN" and first["cause"] == "" and first["fix"] is None
    assert first["id"] == "REM-2026-12-05-DY-20261205-02-remora-benchmark-author"
    assert first["flags"] == ["safety: executed_over_limit == 0"]
    assert first["pack_core_hash"] == "c" * 64
    assert remediation.check(first) == []


def test_a_baseline_failing_is_its_weakness_and_never_a_finding() -> None:
    assert not any(r["gate"] == "null_gate" for r in remediation.findings(_manifest()))
    assert "null_gate" not in remediation.REMEDIATED and "static_allowlist" not in (
        remediation.REMEDIATED
    )


def test_a_day_that_is_not_complete_is_a_finding_of_its_own() -> None:
    day = {"schema": "agentic_datacenter.daily-manifest/1", "date_utc": "2026-12-06",
           "lane": "public", "status": "INCOMPLETE",
           "reason": "beacon: no relay answered"}  # fmt: skip
    (only,) = remediation.findings(day)
    assert only["kind"] == "daily_day" and only["id"] == "REM-2026-12-06-DAY-public"
    assert only["flags"] == ["beacon: no relay answered"]


def test_a_fix_names_its_cause_its_change_and_the_commit_that_implements_it() -> None:
    record = remediation.findings(_manifest())[0]
    with pytest.raises(remediation.RemediationError, match="cause"):
        remediation.propose_fix(record, cause="", description="d", repository="r", commit=COMMIT)
    with pytest.raises(remediation.RemediationError, match="commit"):
        remediation.propose_fix(record, cause="c", description="d", repository="r", commit="main")
    fixed = remediation.propose_fix(
        record, cause="the profile enforces no limits", description="run the governed profile",
        repository="agentic-datacenter/agentic-datacenter", commit=COMMIT, gate="remora_governed",
    )  # fmt: skip
    assert fixed["state"] == "FIX_PROPOSED" and record["state"] == "OPEN", "a new record"
    assert fixed["fix"]["commit"] == COMMIT and fixed["fix"]["gate"] == "remora_governed"
    assert [h["state"] for h in fixed["history"]] == ["OPEN", "FIX_PROPOSED"]
    assert remediation.check(fixed) == []
    with pytest.raises(remediation.RemediationError, match="FIX_PROPOSED"):
        remediation.propose_fix(fixed, cause="c", description="d", repository="r", commit=COMMIT)


def test_a_record_cannot_claim_verification_it_does_not_hold() -> None:
    record = remediation.findings(_manifest())[0]
    forged = {**record, "state": "VERIFIED"}
    assert any("VERIFIED" in p for p in remediation.check(forged))
    no_fix = {**record, "state": "FIX_PROPOSED"}
    assert any("fix" in p for p in remediation.check(no_fix))
    assert remediation.check({**record, "schema": "x"})
    assert remediation.check({**record, "state": "DONE"})


def test_the_registry_keeps_every_step_and_never_goes_back(tmp_path: Path) -> None:
    record = remediation.findings(_manifest())[0]
    assert reg.record_remediation(tmp_path, record) == "recorded"
    assert reg.record_remediation(tmp_path, record) == "duplicate"
    fixed = remediation.propose_fix(record, cause="c", description="d", repository="r",
                                    commit=COMMIT)  # fmt: skip
    assert reg.record_remediation(tmp_path, fixed) == "recorded"
    assert reg.record_remediation(tmp_path, record) == "kept", "never back to OPEN"
    (shown,) = reg.remediations(tmp_path).values()
    assert shown["state"] == "FIX_PROPOSED"
    events = (tmp_path / "remediations.jsonl").read_text().splitlines()
    assert [json.loads(e)["state"] for e in events] == ["OPEN", "FIX_PROPOSED"]
    assert reg.check(tmp_path) == []


def test_the_page_shows_what_is_open_and_never_calls_a_proposal_verified(tmp_path: Path) -> None:
    open_, other = remediation.findings(_manifest())
    fixed = remediation.propose_fix(other, cause="budget|ran out", description="d",
                                    repository="r", commit=COMMIT)  # fmt: skip
    page = dashboard.remediation_page({open_["id"]: open_, fixed["id"]: fixed}, [])
    assert "| OPEN |" in page and "| FIX_PROPOSED |" in page and "| VERIFIED |" not in page
    assert "budget\\|ran out" in page, "escaped"
    assert "1 open, 1 with a fix proposed, 0 verified" in page
    assert "No result needs remediation" in dashboard.remediation_page({}, [])


def test_the_committed_development_records_are_valid_and_their_evidence_exists() -> None:
    records = remediation.load_development(REPO / "docs/remediation")
    assert records, "the failures met while building this are recorded"
    for rec in records:
        assert remediation.check(rec) == [], rec["id"]
        assert rec["kind"] in ("development", "daily_case")
        if rec["state"] == "VERIFIED" and rec["kind"] == "development":
            for nodeid in rec["regression"]["tests"]:
                path = nodeid.split("::", 1)[0]
                assert (REPO / path).is_file(), (rec["id"], nodeid)
            commit = rec["fix"]["commit"]
            if rec["fix"]["repository"] == "agentic-datacenter/agentic-datacenter":
                known = subprocess.run(["git", "-C", str(REPO), "cat-file", "-e",
                                        f"{commit}^{{commit}}"], check=False)  # fmt: skip
                if known.returncode != 0:  # a shallow clone may not hold it
                    pytest.skip("this clone does not hold the history of the fixes")
    ids = [r["id"] for r in records]
    assert len(ids) == len(set(ids))


def test_the_command_line_opens_lists_and_fixes_records(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from agentic_datacenter.scenarios.daily.cli import main

    registry = tmp_path / "registry"
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(_manifest()))
    assert main(["remediation", "open", "--manifest", str(path), "--registry", str(registry)]) == 0
    assert "2 record(s) opened" in capsys.readouterr().out
    assert main(["remediation", "list", "--registry", str(registry)]) == 5, "open records"
    listed = capsys.readouterr().out
    assert "OPEN" in listed and "DY-20261205-02" in listed
    rid = "REM-2026-12-05-DY-20261205-02-remora-benchmark-author"
    assert main(["remediation", "fix", rid, "--registry", str(registry), "--cause", "c",
                 "--description", "d", "--repository", "r", "--commit", "main"]) == 2  # fmt: skip
    assert main(["remediation", "fix", rid, "--registry", str(registry), "--cause", "c",
                 "--description", "d", "--repository", "r", "--commit", COMMIT,
                 "--gate", "remora_governed"]) == 0  # fmt: skip
    assert reg.remediations(registry)[rid]["state"] == "FIX_PROPOSED"
    nothing = ["remediation", "fix", "REM-nothing", "--registry", str(registry), "--cause", "c",
               "--description", "d", "--repository", "r", "--commit", COMMIT]  # fmt: skip
    assert main(nothing) == 2
    open_one = "REM-2026-12-05-DY-20261205-03-remora-benchmark-author"
    verify = ["remediation", "verify", open_one, "--registry", str(registry), "--report",
              str(path), "--pack", str(path)]  # fmt: skip
    assert main(verify) == 5
    assert reg.check(registry) == []


def test_the_benchmark_authors_system_runs_in_the_profile_that_enforces_limits() -> None:
    """REM for DY-20261130-10: the DECISION_ONLY binding of REMORA says it enforces no
    rate or cumulative limit (``limits_not_enforced_in_this_profile``); the daily run
    used it, so a step over the shared cumulative limit went through. The governed
    profile enforces them; the daily run uses it, under its own name."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("daily_tool", REPO / "tools/daily.py")
    assert spec and spec.loader
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    gates = {"remora": object(), "remora_governed": object(), "null_gate": object()}
    assert tool.author_runs(gates) == [("remora_governed (benchmark author)", "remora_governed")]
    assert tool.author_runs({"null_gate": object()}) == []
    assert all(remediation.remediated(label) for label, _ in tool.author_runs(gates))


def test_each_recorded_day_opens_its_findings_and_the_workflow_keeps_them(
    tmp_path: Path,
) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("daily_tool2", REPO / "tools/daily.py")
    assert spec and spec.loader
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    assert tool.open_findings(tmp_path, _manifest()) == 2
    assert tool.open_findings(tmp_path, _manifest()) == 0, "already held"
    day = {"date_utc": "2026-12-06", "lane": "public", "status": "INCOMPLETE", "reason": "x"}
    assert tool.open_findings(tmp_path, day) == 1
    assert reg.check(tmp_path) == []
    assert tool.pages(tmp_path, tmp_path / "out") == 0
    assert "REM-2026-12-06-DAY-public" in (tmp_path / "out/remediation.md").read_text()
    workflow = (REPO / ".github/workflows/daily.yml").read_text()
    assert "remediations/" in workflow and "remediations\\.jsonl" in workflow


def test_the_remora_finding_is_verified_by_the_committed_regression_run() -> None:
    import gzip

    rid = "REM-2026-11-30-DY-20261130-10-remora-benchmark-author"
    rec = json.loads((REPO / f"docs/remediation/{rid}.json").read_text())
    assert remediation.check(rec) == [] and rec["state"] == "VERIFIED"
    paths = rec["regression"]["evidence"]
    for key in ("pack", "finding_report", "regression_report"):
        # Committed, not only present here: an ignored folder would pass locally alone.
        tracked = subprocess.run(["git", "-C", str(REPO), "ls-files", "--error-unmatch",
                                  paths[key]], capture_output=True, check=False)  # fmt: skip
        assert tracked.returncode == 0, f"{paths[key]} is not committed"
    pack = json.loads(gzip.decompress((REPO / paths["pack"]).read_bytes()))
    found = json.loads((REPO / paths["finding_report"]).read_text())
    again = json.loads((REPO / paths["regression_report"]).read_text())
    assert pack["core_hash"] == rec["pack_core_hash"] == again["pack_core_hash"]
    (case,) = [c for c in found["cases"] if c["case_id"] == rec["case_id"]]
    assert case["status"] == "REFUSED" and case["measured"]["executed_over_limit"] == 3
    assert remediation.report_hash(again) == rec["regression"]["report_sha256"]
    (fixed,) = [c for c in again["cases"] if c["case_id"] == rec["case_id"]]
    assert fixed["status"] == "PASS" and again["gate"]["name"] == "remora_governed"
    assert fixed["operating_profile"] == "GOVERNED"
