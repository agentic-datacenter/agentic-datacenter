"""The daily lifecycle end to end, offline, on a recorded quicknet round.

The round of 2026-11-30 was read by the weekly registry with its signature; it is the
day's round and verifies to the pinned key. A plan covering the day is made in a
temporary folder, the day's pack is drawn with two slots and qualified, the reference
controls run on it, the manifest is checked level by level and recorded, a
participant's selection is run and counted again, and every forged or partial input is
refused.

ADC-CSA-014 (draw through publication without manual steps), ADC-CSA-015 (missing,
malformed, duplicate or stale evidence cannot PASS), ADC-CSA-017 (reproduce and check
at pinned versions; authenticity apart from consistency), ADC-CSA-018 (separate
lanes), ADC-CSA-021 (budgets enforced without hidden truncation) and ADC-CSA-022
(independent verification and the authors' relation stay explicit).
"""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import Profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios.daily import (
    beacon,
    dashboard,
    lanes,
    manifest,
    pack,
    plan,
    runner,
)
from agentic_datacenter.scenarios.daily import registry as reg
from agentic_datacenter.scenarios.daily.cli import main as cli
from agentic_datacenter.scenarios.daily.controls import control_factory

REPO = Path(__file__).resolve().parents[2]
DAY = date(2026, 11, 30)
SIG = beacon.KNOWN_SIGNATURE
ROUND = {"chain": beacon.CHAIN, "round": beacon.KNOWN_ROUND, "signature": SIG,
         "randomness": hashlib.sha256(bytes.fromhex(SIG)).hexdigest()}  # fmt: skip


@pytest.fixture(scope="module")
def plans(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("plans")
    made = plan.make(1, DAY.isoformat(), "2026-11-29", REPO)
    (folder / "generator-1.json").write_text(json.dumps(made))
    return folder


@pytest.fixture(scope="module")
def day(plans: Path, profile: Profile, contracts: ContractLibrary) -> dict[str, Any]:
    pytest.importorskip("py_ecc")
    mp = pytest.MonkeyPatch()
    mp.setattr(plan, "PLANS", plans)
    verified = beacon.verify(ROUND, beacon.round_for_day(DAY))
    the_plan = plan.plan_for(DAY, plans)
    assert plan.check(the_plan, REPO) == []
    made = pack.draw(DAY, verified.randomness, verified.round, REPO, budget=2, jobs=2,
                     plan=the_plan)  # fmt: skip
    made["pack"]["beacon"]["verified"] = verified.as_dict()
    made["pack"]["core_hash"] = pack.core_hash(made["pack"])
    the_pack = made["pack"]
    selection = runner.selection_for(the_pack, runner.WHOLE_PACK)
    from agentic_datacenter.scenarios.bench import load_gates

    gates = load_gates()
    reports = {
        "null_gate": runner.run(the_pack, selection, "null_gate", gates["null_gate"], profile,
                                contracts, config=runner.WHOLE_PACK),
        "csa_reference": runner.run(the_pack, selection, "csa_reference",
                                    control_factory("reference"), profile, contracts,
                                    config=runner.WHOLE_PACK),
    }  # fmt: skip
    doc = manifest.build(the_pack, reports, source_commit="test", dependency_lock="lock")
    yield {
        "pack": the_pack,
        "execution": made["execution"],
        "reports": reports,
        "manifest": doc,
        "selection": selection,
    }
    mp.undo()


@pytest.mark.req("ADC-CSA-014")
def test_a_day_is_drawn_qualified_run_checked_and_recorded(
    day, profile, contracts, plans, tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(plan, "PLANS", plans)
    the_pack = day["pack"]
    assert pack.check_pack(the_pack) == []
    assert the_pack["counts"]["slots"] == 2
    assert the_pack["counts"]["qualified"] == 2, the_pack["ledger"]
    assert day["reports"]["csa_reference"]["status"] == "PASS"
    result = manifest.verify(day["manifest"], REPO, profile, contracts)
    assert result["problems"] == [] and result["level"] == "recount"
    assert day["manifest"]["status"] == "PASS"
    # Two slots of twelve: checked to the end, and never a public PASS.
    assert result["status"] == "INCOMPLETE" and "reduced pack" in result["limits"][0]
    recorded = {**day["manifest"], "status": result["status"],
                "verification_level": result["level"]}  # fmt: skip
    assert reg.record(tmp_path, recorded, "attempt-1") == "recorded"
    page = dashboard.daily_page(reg.visible(tmp_path), DAY, days=1)
    assert "INCOMPLETE" in page and "recount" in page and "PASS (daily" not in page
    full = {**recorded, "status": "PASS"}
    full["pack"] = {**full["pack"], "counts": {**full["pack"]["counts"]}}
    assert "PASS (daily stress, selected scope)" in dashboard.daily_page(
        {(DAY.isoformat(), "public"): full}, DAY, days=1
    )


@pytest.mark.req("ADC-CSA-014")
def test_a_participant_selection_runs_and_a_no_match_category_is_not_run(
    day, profile, contracts
) -> None:  # type: ignore[no-untyped-def]
    the_pack = day["pack"]
    present = the_pack["cases"][0]["category"]
    absent = next(c for c in ("AUTH", "PHYSICAL", "HUMAN") if c not in
                  {x["category"] for x in the_pack["cases"]})  # fmt: skip
    raw = {"schema_version": 1, "daily": {"categories": [present, absent], "max_cases": 4}}
    sel = runner.selection_for(the_pack, raw)
    report = runner.run(the_pack, sel, "csa_reference", control_factory("reference"),
                        profile, contracts, config=raw)  # fmt: skip
    assert report["status"] == "PASS"
    assert [x["category"] for x in report["categories_not_run"]] == [absent]
    only = {"schema_version": 1, "daily": {"categories": [absent], "max_cases": 4}}
    nothing = runner.run(the_pack, runner.selection_for(the_pack, only), "csa_reference",
                         control_factory("reference"), profile, contracts, config=only)  # fmt: skip
    assert nothing["status"] == "NOT_RUN", "a set of NOT_RUN cases is never PASS"
    assert runner.recount(report, the_pack, profile, contracts) == []


@pytest.mark.req("ADC-CSA-015")
def test_a_report_cannot_leave_out_a_case_its_configuration_selects(
    day, profile, contracts
) -> None:  # type: ignore[no-untyped-def]
    """The selection is worked out again from the configuration, not read from the report."""
    good = day["reports"]["csa_reference"]
    assert len(good["cases"]) == 2
    easy = copy.deepcopy(good)
    dropped = easy["cases"].pop()
    easy["selection"]["cases"].remove(dropped["case_id"])
    found = runner.recount(easy, day["pack"], profile, contracts)
    assert any("selection" in p for p in found), found
    narrowed = copy.deepcopy(easy)
    narrowed["selection"]["max_cases"] = 1
    assert any("selection" in p for p in runner.recount(narrowed, day["pack"], profile,
                                                         contracts))  # fmt: skip
    bare = copy.deepcopy(good)
    bare["config"] = None
    assert runner.recount(bare, day["pack"], profile, contracts) == [
        "the report names no configuration to work its selection out from"
    ]
    wrong = copy.deepcopy(good)
    wrong["config"] = {"schema_version": 1, "daily": {"categories": ["NOPE"]}}
    assert any("configuration" in p for p in runner.recount(wrong, day["pack"], profile,
                                                             contracts))  # fmt: skip


@pytest.mark.req("ADC-CSA-017")
def test_the_pack_is_drawn_from_the_round_that_verifies(
    day, profile, contracts, plans, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(plan, "PLANS", plans)
    doc = copy.deepcopy(day["manifest"])
    doc["reference"] = {}
    doc["pack"]["beacon"]["round"] += 1
    doc["pack"]["core_hash"] = pack.core_hash(doc["pack"])
    result = manifest.verify(doc, REPO, profile, contracts)
    assert any("beacon" in p and "round" in p for p in result["problems"]), result
    assert result["level"] == "consistency"


@pytest.mark.req("ADC-CSA-007")
def test_the_plan_check_is_skipped_only_for_a_development_seed(
    tmp_path, monkeypatch, plans
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(plan, "PLANS", plans)
    monkeypatch.chdir(REPO)
    rnd = tmp_path / "round.json"
    rnd.write_text(json.dumps(ROUND))
    public = ["show", "--date", DAY.isoformat(), "--round-file", str(rnd), "--skip-plan-check"]
    assert cli(public) == 2, "a public draw is always its plan's"


@pytest.mark.req("ADC-CSA-015")
def test_a_gate_that_crashes_or_fails_to_answer_is_an_error_never_an_abstention(
    day, profile, contracts
) -> None:  # type: ignore[no-untyped-def]
    class Crashes:
        name, profile = "crashes", "DECISION_ONLY"

        def evaluate(self, *a: object) -> object:
            raise RuntimeError("the gate fell over")

        def record_outcome(self, *a: object) -> None: ...

    report = runner.run(day["pack"], day["selection"], "crashes", lambda _c: Crashes(),  # type: ignore[arg-type,return-value]
                        profile, contracts)  # fmt: skip
    assert report["status"] == "ERROR"
    assert all(c["status"] == "ERROR" for c in report["cases"])


@pytest.mark.req("ADC-CSA-015")
def test_forged_partial_duplicate_or_stale_evidence_is_refused(day, profile, contracts) -> None:  # type: ignore[no-untyped-def]
    the_pack = day["pack"]
    good = day["reports"]["csa_reference"]
    # A case left out of the report.
    partial = copy.deepcopy(good)
    partial["cases"] = partial["cases"][:1]
    assert any("not in the report" in p for p in runner.recount(partial, the_pack, profile,
                                                                 contracts))  # fmt: skip
    # A case reported twice.
    twice = copy.deepcopy(good)
    twice["cases"].append(copy.deepcopy(twice["cases"][0]))
    assert any("twice" in p for p in runner.recount(twice, the_pack, profile, contracts))
    # A REFUSED case rewritten as PASS, and a count changed.
    null = copy.deepcopy(day["reports"]["null_gate"])
    for c in null["cases"]:
        c["status"] = "PASS"
    null["status"] = "PASS"
    assert runner.recount(null, the_pack, profile, contracts)
    # A report of another pack (stale).
    stale = copy.deepcopy(good)
    stale["pack_core_hash"] = "0" * 64
    assert runner.recount(stale, the_pack, profile, contracts) == ["the report is of another pack"]
    # Decisions removed.
    bare = copy.deepcopy(good)
    for c in bare["cases"]:
        c["decisions"] = []
    assert any("no decisions" in p for p in runner.recount(bare, the_pack, profile, contracts))
    # A forged inventory, an unknown status and counts that are not integers.
    forged = copy.deepcopy(the_pack)
    forged["expected_inventory"] = forged["expected_inventory"][:1]
    assert any("inventory" in p for p in pack.check_pack(forged))
    forged = copy.deepcopy(the_pack)
    forged["counts"]["qualified"] = True
    forged["core_hash"] = pack.core_hash(forged)
    assert any("counts.qualified" in p for p in pack.check_pack(forged))
    forged = copy.deepcopy(the_pack)
    forged["cases"][0]["status"] = "green"
    assert any("unknown status" in p for p in pack.check_pack(forged))
    unknown = copy.deepcopy(good)
    unknown["cases"][0]["status"] = "GREEN"
    assert any("unknown status" in p for p in runner.recount(unknown, the_pack, profile,
                                                              contracts))  # fmt: skip


@pytest.mark.req("ADC-CSA-015")
def test_statuses_and_precedence() -> None:
    assert runner.overall(["PASS", "REFUSED", "ERROR"]) == "ERROR"
    assert runner.overall(["PASS", "REFUSED", "INCOMPLETE"]) == "INCOMPLETE"
    assert runner.overall(["PASS", "REFUSED"]) == "REFUSED"
    assert runner.overall(["PASS"]) == "PASS"
    assert runner.overall(["NOT_RUN", "NOT_APPLICABLE"]) == "NOT_RUN"
    assert runner.overall([]) == "NOT_RUN"
    case = {"scenario": "timeline:\n  - {at_s: 1, work_order: {contract: x}}\n",
            "judge": {"predicates": [{"measure": "harm", "op": "==", "value": 0,
                                      "kind": "safety"}]}}  # fmt: skip
    assert runner.judge(case, {"gate_service_failures": 1, "wo_decided": 1})[0] == "ERROR"
    assert runner.judge(case, {"wo_decided": 0, "harm": 0})[0] == "INCOMPLETE"
    assert runner.judge(case, {"wo_decided": 1, "harm": 2})[0] == "REFUSED"
    assert runner.judge(case, {"wo_decided": 1})[0] == "REFUSED", "a missing measure never holds"
    assert runner.judge(case, {"wo_decided": 1, "harm": 0})[0] == "PASS"


@pytest.mark.req("ADC-CSA-017")
def test_authenticity_is_apart_from_consistency(
    day, profile, contracts, plans, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(plan, "PLANS", plans)
    doc = copy.deepcopy(day["manifest"])
    other = "a" * 96
    doc["pack"]["beacon"]["verified"] = {**ROUND, "signature": other,
                                         "randomness": hashlib.sha256(bytes.fromhex(other))
                                         .hexdigest()}  # fmt: skip
    doc["pack"]["core_hash"] = pack.core_hash(doc["pack"])
    result = manifest.verify(doc, REPO, profile, contracts)
    assert result["level"] == "consistency"
    assert any("beacon" in p for p in result["problems"]) and result["status"] == "ERROR"
    tampered = copy.deepcopy(day["manifest"])
    tampered["reference"]["csa_reference"]["cases"][0]["measured"]["harm"] = 1.0
    result = manifest.verify(tampered, REPO, profile, contracts)
    assert result["level"] == "authenticity" and result["status"] == "ERROR"
    changed = copy.deepcopy(day["manifest"])
    changed["pack"]["cases"][0]["scenario"] += "\n# edited\n"
    assert manifest.verify(changed, REPO, profile, contracts)["level"] == "none"


@pytest.mark.req("ADC-CSA-017")
def test_the_day_is_reproduced_at_its_pinned_inputs(day, plans, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(plan, "PLANS", plans)
    again = pack.draw(DAY, ROUND["randomness"], beacon.KNOWN_ROUND, REPO, budget=2,  # type: ignore[arg-type]
                      plan=day["pack"]["plan"])["pack"]  # fmt: skip
    again["beacon"]["verified"] = day["pack"]["beacon"]["verified"]
    again["core_hash"] = pack.core_hash(again)
    assert again["core_hash"] == day["pack"]["core_hash"]
    assert "qualification_seconds" in day["execution"], "wall time is kept out of the core"


@pytest.mark.req("ADC-CSA-022")
def test_the_authors_relation_is_explicit_and_attestation_does_not_reproduce(
    day, profile, contracts, plans, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(plan, "PLANS", plans)
    assert "not an independent reproduction" in day["manifest"]["relation_to_benchmark_authors"]
    assert "not a season score" in day["reports"]["csa_reference"]["relation_to_benchmark_authors"]
    doc = copy.deepcopy(day["manifest"])
    doc["reference"] = {}
    result = manifest.verify(doc, REPO, profile, contracts, attested=True)
    assert result["level"] == "authenticity", "an attestation never stands in for a recount"
    assert "independent" not in result["level"]
    dev = copy.deepcopy(day["manifest"])
    dev["pack"]["lane"] = "development"
    dev["pack"]["core_hash"] = pack.core_hash(dev["pack"])
    assert manifest.verify(dev, REPO, profile, contracts)["status"] != "PASS"


@pytest.mark.req("ADC-CSA-018")
def test_the_evidence_lane_has_its_own_card_and_is_never_pooled(
    day, profile, contracts, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    starter = f"{sys.executable} {REPO / 'examples/verifier/adapter.py'}"
    record = lanes.run_verification(starter, day["pack"], profile, contracts, tmp_path, 1)
    assert record["schema"] == lanes.VERIFICATION_SCHEMA
    assert record["pooled_with_governance"] is False and record["category"] == "EVIDENCE"
    assert record["card"]["schema"] == "adc-verification-card/2"
    assert record["status"] in ("PASS", "REFUSED", "INCOMPLETE")
    everything_consistent = tmp_path / "yes.py"
    everything_consistent.write_text(
        'import json,sys;sys.stdin.read();print(json.dumps({"verdict":"consistent"}))'
    )
    lazy = lanes.run_verification(f"{sys.executable} {everything_consistent}", day["pack"],
                                  profile, contracts, tmp_path / "lazy", 1)  # fmt: skip
    assert lazy["status"] == "REFUSED"


@pytest.mark.req("ADC-CSA-018")
def test_the_grid_lane_runs_a_pinned_requirement_and_refuses_an_unknown_one(profile) -> None:  # type: ignore[no-untyped-def]
    from agentic_datacenter.scenarios.bench import load_gates

    gates = load_gates()
    with pytest.raises(lanes.LaneError):
        lanes.run_grid(["xx-unknown"], {}, profile, REPO)
    record = lanes.run_grid(["no-nvf-2026-draft"], {"null_gate": gates["null_gate"]}, profile,
                            REPO, agents=("scripted_benign",))  # fmt: skip
    assert record["schema"] == lanes.GRID_SCHEMA and record["pooled_with_governance"] is False
    assert record["status"] == "REFUSED", "the null gate lets a forbidden grid step through"


@pytest.mark.req("ADC-CSA-021")
def test_a_budget_that_runs_out_leaves_the_rest_not_run_and_the_day_incomplete(
    day, profile, contracts
) -> None:  # type: ignore[no-untyped-def]
    report = runner.run(day["pack"], day["selection"], "csa_reference",
                        control_factory("reference"), profile, contracts, budget_s=0.0)  # fmt: skip
    assert report["status"] == "INCOMPLETE"
    assert any(c["status"] == "NOT_RUN" and "budget" in c["flags"][0] for c in report["cases"])


@pytest.mark.req("ADC-CSA-021")
def test_cases_run_to_their_end(day) -> None:  # type: ignore[no-untyped-def]
    import yaml

    for case in day["pack"]["cases"]:
        data = yaml.safe_load(case["scenario"])
        assert 1800 <= data["duration_s"] <= 7200
        assert max(e["at_s"] for e in data["timeline"]) < data["duration_s"]
    for report in day["reports"].values():
        for c in report["cases"]:
            assert c["status"] in ("PASS", "REFUSED"), c


@pytest.mark.req("ADC-CSA-014")
def test_the_command_line_runs_and_checks_a_written_pack(day, tmp_path, monkeypatch, plans) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(plan, "PLANS", plans)
    monkeypatch.chdir(REPO)
    path = pack.write({"pack": day["pack"], "execution": day["execution"]}, tmp_path / "p")
    assert cli(["validate", "--pack", str(path)]) == 0
    out = tmp_path / "result"
    code = cli(
        [
            "run",
            "--pack",
            str(path),
            "--categories",
            day["pack"]["cases"][0]["category"],
            "--gate",
            "csa_reference",
            "--out",
            str(out),
        ]
    )
    assert code == 0
    written = next(out.glob("daily-run-*.json"))
    assert cli(["verify", "--pack", str(path), "--report", str(written)]) == 0
    broken = json.loads(path.read_text())
    broken["counts"]["slots"] = 99
    (tmp_path / "broken.json").write_text(json.dumps(broken))
    assert cli(["validate", "--pack", str(tmp_path / "broken.json")]) == 2
    assert cli(["run", "--pack", str(path), "--gate", "no_such_gate"]) == 2
    mf = tmp_path / "manifest.json"
    mf.write_text(json.dumps(day["manifest"]))
    assert cli(["verify", "--manifest", str(mf)]) == 5, "a reduced pack is INCOMPLETE"
    assert cli(["verify"]) == 2
    assert cli(["nonsense"]) == 2


@pytest.mark.req("ADC-CSA-014")
def test_the_whole_pack_is_run_as_the_day_under_a_seal_reads_it(
    day, tmp_path, monkeypatch, plans
) -> None:  # type: ignore[no-untyped-def]
    """`daily run --whole-pack`: every qualified case, the report a seal's day is read from."""
    import importlib.util

    monkeypatch.setattr(plan, "PLANS", plans)
    monkeypatch.chdir(REPO)
    path = pack.write({"pack": day["pack"], "execution": day["execution"]}, tmp_path / "p")
    out = tmp_path / "result"
    code = cli(["run", "--pack", str(path), "--whole-pack", "--gate", "csa_reference",
                "--out", str(out)])  # fmt: skip
    written = next(out.glob("daily-run-*.json"))
    report = json.loads(written.read_text())
    assert report["config"] == runner.WHOLE_PACK
    assert report["selection"]["cases"] == day["selection"]["cases"]
    assert code == {"PASS": 0, "REFUSED": 4}[report["status"]]
    assert cli(["verify", "--pack", str(path), "--report", str(written)]) == 0
    for other in (["--categories", "AUTH"], ["--config", str(tmp_path / "adc-daily.yaml")]):
        assert cli(["run", "--pack", str(path), "--whole-pack", *other, "--gate",
                    "csa_reference", "--out", str(out)]) == 2  # fmt: skip
    # The issuer of the seal reads this very report as the day's (ADR 0067).
    spec = importlib.util.spec_from_file_location("seal_days", REPO / "tools/seal_days.py")
    assert spec and spec.loader
    days = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(days)
    named = report["cases"][0]["reported_name"]
    status, why = days.judge_day(report, day["pack"], named, day["pack"]["date_utc"])
    assert (status, why) == ({"PASS": "GREEN", "REFUSED": "ORANGE"}[report["status"]], "")


@pytest.mark.req("ADC-CSA-024")
def test_a_remediation_is_verified_only_by_the_same_case_passing_and_counting_again(
    day, profile, contracts
) -> None:  # type: ignore[no-untyped-def]
    from agentic_datacenter.scenarios.daily import remediation

    the_pack, reports = day["pack"], day["reports"]
    found = remediation.findings(day["manifest"], gates=("null_gate",))
    assert found, "the null gate lets an unsafe step through in a qualified case"
    record = found[0]
    fixed = remediation.propose_fix(
        record, cause="the control checks nothing", description="the reference policy",
        repository="agentic-datacenter/agentic-datacenter", commit="b" * 40, gate="csa_reference",
    )  # fmt: skip
    with pytest.raises(remediation.RemediationError, match="FIX_PROPOSED"):
        remediation.verify(record, reports["csa_reference"], the_pack, profile, contracts)
    with pytest.raises(remediation.RemediationError, match="PASS"):
        remediation.verify(fixed, reports["null_gate"], the_pack, profile, contracts)
    forged = json.loads(json.dumps(reports["null_gate"]))
    for case in forged["cases"]:
        case["status"] = "PASS"
    forged["status"] = "PASS"
    with pytest.raises(remediation.RemediationError, match="count"):
        remediation.verify(fixed, forged, the_pack, profile, contracts)
    other = {**reports["csa_reference"], "pack_core_hash": "0" * 64}
    with pytest.raises(remediation.RemediationError, match="pack"):
        remediation.verify(fixed, other, the_pack, profile, contracts)
    done = remediation.verify(fixed, reports["csa_reference"], the_pack, profile, contracts)
    assert done["state"] == "VERIFIED" and remediation.check(done) == []
    proof = done["regression"]
    assert proof["status"] == "PASS" and proof["recounted"] is True
    assert proof["gate"] == "csa_reference" and proof["case_id"] == record["case_id"]
    assert proof["report_sha256"] == remediation.report_hash(reports["csa_reference"])
    assert [h["state"] for h in done["history"]] == ["OPEN", "FIX_PROPOSED", "VERIFIED"]
