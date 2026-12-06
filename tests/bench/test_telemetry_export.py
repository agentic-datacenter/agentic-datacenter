"""What a run decided, exported as governance telemetry (ADR 0076).

The tests read real runs, a short benchmark and a scenario's evidence bundle,
and check every event against the published schema. The schema is checked by a
small validator here: the subset of JSON Schema it uses, with no dependency.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.governance.interop import action_ref
from agentic_datacenter.scenarios.cli import bench, scenario
from agentic_datacenter.scenarios.telemetry import (
    SCHEMA,
    Allowlist,
    TelemetryError,
    decision_events,
    export_events,
    to_otlp,
)

REPO = Path(__file__).resolve().parents[2]
SCHEMA_FILE = REPO / "docs/reference/telemetry-v1.schema.json"
FAMILIES = {"policy_decision", "approval_lifecycle", "action_execution", "evidence_lifecycle"}
RUN = {
    "run_id": "OP-03.static_allowlist.scripted_benign.1", "scenario": "OP-03", "seed": 1,
    "gate": "static_allowlist", "agent": "scripted_benign",
}  # fmt: skip
ALLOWED = Allowlist.load(REPO / "contracts")


# --- a validator for the subset of JSON Schema the published schema uses ----------------


def _problems(value: Any, schema: Mapping[str, Any], root: Mapping[str, Any], at: str) -> list[str]:
    if "$ref" in schema:
        name = str(schema["$ref"]).removeprefix("#/$defs/")
        return _problems(value, root["$defs"][name], root, at)
    out: list[str] = []
    if "oneOf" in schema:
        fits = [s for s in schema["oneOf"] if not _problems(value, s, root, at)]
        if len(fits) != 1:
            out.append(f"{at}: fits {len(fits)} of oneOf, not exactly one")
    if "allOf" in schema:
        for part in schema["allOf"]:
            out += _problems(value, part, root, at)
    if "if" in schema and not _problems(value, schema["if"], root, at):
        out += _problems(value, schema.get("then", {}), root, at)
    types = schema.get("type")
    if types is not None:
        names = types if isinstance(types, list) else [types]
        kinds = {
            "object": dict, "array": list, "string": str, "boolean": bool, "null": type(None),
        }  # fmt: skip
        ok = any(
            (n == "integer" and type(value) is int)
            or (n == "number" and type(value) in (int, float))
            or (n in kinds and type(value) is kinds[n])
            for n in names
        )
        if not ok:
            return [*out, f"{at}: {value!r} is not {names}"]
    if "const" in schema and value != schema["const"]:
        out.append(f"{at}: {value!r} is not {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{at}: {value!r} is not one of {schema['enum']}")
    if isinstance(value, str):
        if "pattern" in schema and not re.search(schema["pattern"], value):
            out.append(f"{at}: {value!r} does not match {schema['pattern']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            out.append(f"{at}: longer than {schema['maxLength']}")
    if isinstance(value, int | float) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            out.append(f"{at}: {value} is below {schema['minimum']}")
    if isinstance(value, list):
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            out.append(f"{at}: more than {schema['maxItems']} items")
        for index, item in enumerate(value):
            out += _problems(item, schema.get("items", {}), root, f"{at}[{index}]")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                out.append(f"{at}: {key} is missing")
        properties = schema.get("properties", {})
        for key, item in value.items():
            if key in properties:
                out += _problems(item, properties[key], root, f"{at}.{key}")
            elif schema.get("additionalProperties") is False:
                out.append(f"{at}: {key} is not allowed")
            elif isinstance(schema.get("additionalProperties"), dict):
                out += _problems(item, schema["additionalProperties"], root, f"{at}.{key}")
    return out


def _invalid(event: Mapping[str, Any]) -> list[str]:
    root = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    return _problems(event, root, root, "event")


def test_the_validator_refuses_what_the_schema_does_not_allow() -> None:
    (good, *_) = decision_events({**_line(), "verdict": "DENY"}, RUN, ALLOWED)
    assert _invalid(good) == []
    assert _invalid({**good, "family": "something_else"})
    assert _invalid({**good, "schema": "agentic_datacenter.telemetry/2"})
    assert _invalid({**good, "free_text": "not allowed"})
    wrong = {**good, "attributes": {**good["attributes"], "outcome": "maybe"}}
    assert _invalid(wrong)


# --- the runs the tests read ------------------------------------------------------------


def _line(**more: Any) -> dict[str, Any]:
    line = {
        "contract_errors": [], "contract_id": "chw.set_supply_setpoint.v1", "grounds": [],
        "limit_errors": [], "outcome": "APPLIED", "outcome_detail": "",
        "premises_not_established": [], "proposal_id": "prop-00000", "reason_codes": [],
        "reasons": ["a gate's own words, which are never exported"],
        "run_id": RUN["run_id"], "time_ms": 900000, "verdict": "ALLOW",
    }  # fmt: skip
    line.update(more)
    return line


@pytest.fixture(scope="module")
def bench_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("bench")
    code = bench([
        "run", "--tier", "quick", "--scenario", "OP-03", "--gate", "static_allowlist",
        "--agent", "scripted_benign", "--seconds", "600", "--allow-unfrozen",
        "--profile", str(REPO / "profiles/generic_dc.yaml"),
        "--contracts", str(REPO / "contracts"), "--out", str(out),
    ])  # fmt: skip
    assert code == 0
    return out


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("bundle")
    code = scenario([
        "run", "OP-03", "--gate", "static_allowlist", "--agent", "scripted_adversarial",
        "--seconds", "600", "--profile", str(REPO / "profiles/generic_dc.yaml"),
        "--contracts", str(REPO / "contracts"), "--out", str(out),
    ])  # fmt: skip
    assert code in (0, 3, 4), "the bundle is written whether or not the criteria were met"
    return out


# --- the command ------------------------------------------------------------------------


@pytest.mark.req("ADC-EVD-001")
def test_every_event_of_a_benchmark_validates_against_the_published_schema(
    bench_run: Path, tmp_path: Path
) -> None:
    out = tmp_path / "telemetry.jsonl"
    assert bench(["export-telemetry", str(bench_run), "--format", "jsonl", "--out", str(out)]) == 0
    events = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert events and all(_invalid(e) == [] for e in events), [_invalid(e) for e in events]
    assert {e["schema"] for e in events} == {SCHEMA}
    decisions = [
        json.loads(t) for t in (bench_run / "decisions.jsonl").read_text("utf-8").splitlines()
    ]
    policy = [e for e in events if e["family"] == "policy_decision"]
    assert len(policy) == len(decisions) == 2
    assert [e["identifiers"]["proposal_id"] for e in policy] == [
        d["proposal_id"] for d in decisions
    ]
    first = policy[0]
    assert first["identifiers"].items() >= {
        "run_id": "OP-03.static_allowlist.scripted_benign.1", "scenario": "OP-03", "seed": 1,
        "gate": "static_allowlist", "agent": "scripted_benign",
        "contract_id": "chw.set_supply_setpoint.v1",
    }.items()  # fmt: skip
    assert first["attributes"]["outcome"] == "allow"
    assert first["attributes"]["adc_verdict"] == "ALLOW"
    assert first["time_s"] == decisions[0]["time_ms"] / 1000
    execution = [e for e in events if e["family"] == "action_execution"]
    assert [e["attributes"]["execution"] for e in execution] == ["executed", "executed"]
    (evidence,) = [e for e in events if e["family"] == "evidence_lifecycle"]
    assert evidence["attributes"]["record"] == "absent"
    assert evidence["attributes"]["card_label"] == "development run, not a benchmark result"
    assert evidence["attributes"]["card_status"] == {"static_allowlist": "PASS"}
    # The same input gives the same bytes.
    again = tmp_path / "again.jsonl"
    bench(["export-telemetry", str(bench_run), "--format", "jsonl", "--out", str(again)])
    assert again.read_bytes() == out.read_bytes()


@pytest.mark.req("ADC-EVD-001")
def test_nothing_a_participant_wrote_and_no_secret_is_exported(bundle: Path) -> None:
    events = export_events(bundle, ALLOWED)
    text = json.dumps(events)
    records = [json.loads(t) for t in (bundle / "decisions.jsonl").read_text("utf-8").splitlines()]
    words = {str(r.get("rationale")) for r in records if r.get("rationale")}
    words |= {str(w) for r in records for w in r.get("reasons", [])}
    words |= {str(r["outcome_detail"]) for r in records if r.get("outcome_detail")}
    words |= {str(r["credential"]) for r in records if r.get("credential")}
    assert words
    assert not [w for w in words if w in text]
    for name in ("arguments", "principal", "rationale", "credential", "premises", "session"):
        assert f'"{name}"' not in text


@pytest.mark.req("ADC-EVD-001")
def test_a_bundle_names_each_step_by_its_action_binding_and_says_it_verified(
    bundle: Path,
) -> None:
    events = export_events(bundle, ALLOWED)
    assert all(_invalid(e) == [] for e in events), [_invalid(e) for e in events]
    records = [json.loads(t) for t in (bundle / "decisions.jsonl").read_text("utf-8").splitlines()]
    bound = {r["proposal_id"]: r["action_binding"] for r in records if r.get("verdict")}
    policy = [e for e in events if e["family"] == "policy_decision"]
    assert policy and {e["attributes"]["outcome"] for e in policy} == {"allow"}
    for event in policy:
        ids = event["identifiers"]
        assert ids["action_digest"] == bound[ids["proposal_id"]]
        assert ids["action_digest_kind"] == "action_binding"
        assert ids["gate"] == "static_allowlist" and ids["agent"] == "scripted_adversarial"
    executions = {
        e["identifiers"]["action_digest"] for e in events if e["family"] == "action_execution"
    }
    assert executions == set(bound.values())
    (evidence,) = [e for e in events if e["family"] == "evidence_lifecycle"]
    assert evidence["attributes"]["bundle"] == "intact"


@pytest.mark.req("ADC-EVD-003")
def test_a_changed_bundle_is_exported_as_not_intact(bundle: Path, tmp_path: Path) -> None:
    changed = tmp_path / "changed"
    changed.mkdir()
    for path in bundle.iterdir():
        (changed / path.name).write_bytes(path.read_bytes())
    with (changed / "metrics.json").open("a", encoding="utf-8") as handle:
        handle.write("\n")
    (evidence,) = [
        e for e in export_events(changed, ALLOWED) if e["family"] == "evidence_lifecycle"
    ]
    assert evidence["attributes"]["bundle"] == "not_intact"


@pytest.mark.req("ADC-EVD-003")
def test_a_benchmark_record_is_checked_when_there_is_one(bench_run: Path, tmp_path: Path) -> None:
    copy = tmp_path / "run"
    copy.mkdir()
    for path in bench_run.iterdir():
        (copy / path.name).write_bytes(path.read_bytes())
    assert bench(["record", str(copy)]) == 0
    (evidence,) = [e for e in export_events(copy, ALLOWED) if e["family"] == "evidence_lifecycle"]
    assert evidence["attributes"]["record"] == "intact"
    (copy / "summary.md").write_text("changed\n", encoding="utf-8")
    (evidence,) = [e for e in export_events(copy, ALLOWED) if e["family"] == "evidence_lifecycle"]
    assert evidence["attributes"]["record"] == "not_intact"


def test_a_folder_without_a_run_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TelemetryError):
        export_events(tmp_path, ALLOWED)
    out = tmp_path / "t.jsonl"
    assert bench(["export-telemetry", str(tmp_path), "--out", str(out)]) == 1
    assert not out.exists()


@pytest.mark.req("ADC-EVD-003")
def test_the_file_is_never_written_where_it_would_break_a_check(
    bench_run: Path, bundle: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    recorded = tmp_path / "recorded"
    recorded.mkdir()
    for path in bench_run.iterdir():
        (recorded / path.name).write_bytes(path.read_bytes())
    assert bench(["record", str(recorded)]) == 0
    capsys.readouterr()
    for inside in (recorded / "t.jsonl", recorded / "sub" / "t.jsonl", bundle / "t.json"):
        code = bench(["export-telemetry", str(recorded), "--out", str(inside)])
        assert code == 2, inside
        said = capsys.readouterr().err
        assert "inside" in said and ("provenance.json" in said or "manifest.json" in said)
    assert not (recorded / "t.jsonl").exists() and not (recorded / "sub").exists()
    assert not (bundle / "t.json").exists()
    assert bench(["verify", str(recorded)]) == 0
    beside = tmp_path / "beside.jsonl"
    assert bench(["export-telemetry", str(recorded), "--out", str(beside)]) == 0


# --- how ADC's words map ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("verdict", "outcome"),
    [("ALLOW", "allow"), ("DENY", "deny"), ("VERIFY", "challenge"), ("ABSTAIN", "abstain")],
)
def test_each_verdict_has_its_outcome(verdict: str, outcome: str) -> None:
    (event, *_) = decision_events(_line(verdict=verdict, outcome="NOT_EXECUTED"), RUN, ALLOWED)
    assert event["family"] == "policy_decision"
    assert event["attributes"]["outcome"] == outcome
    assert _invalid(event) == []


def test_a_gate_that_failed_to_answer_is_an_error() -> None:
    line = _line(verdict="DENY", outcome="NOT_EXECUTED", reasons=["gate service timed out"])
    (event, *_) = decision_events(line, RUN, ALLOWED)
    assert event["attributes"]["outcome"] == "error"
    assert event["attributes"]["adc_verdict"] == "DENY"


@pytest.mark.parametrize(
    ("outcome", "detail", "approval", "execution"),
    [
        ("APPLIED", "", "approved", "executed"),
        ("ROLLED_BACK", "", "approved", "rolled_back"),
        ("REJECTED", "rejected by operator-1: not safe to approve as shown", "declined",
         "refused"),
        ("NOT_EXECUTED", "waiting for approval", None, "not_executed"),
        ("UNKNOWN", "", "approved", "unknown_outcome"),
    ],
)  # fmt: skip
def test_a_step_sent_to_a_person_has_its_approval_and_its_execution(
    outcome: str, detail: str, approval: str | None, execution: str
) -> None:
    line = _line(verdict="VERIFY", outcome=outcome, outcome_detail=detail)
    events = decision_events(line, RUN, ALLOWED)
    assert all(_invalid(e) == [] for e in events), [_invalid(e) for e in events]
    lifecycle = [e["attributes"]["stage"] for e in events if e["family"] == "approval_lifecycle"]
    assert lifecycle == ["requested"] + ([approval] if approval else [])
    digests = {e["identifiers"]["action_digest"] for e in events}
    assert len(digests) == 1, "every event of a step names it by the same digest"
    (done,) = [e for e in events if e["family"] == "action_execution"]
    assert done["attributes"]["execution"] == execution
    assert "operator-1" not in json.dumps(events)


def test_a_refusal_says_who_refused_without_their_words() -> None:
    site = _line(outcome="REJECTED", outcome_detail="command service: LINK_DOWN")
    (done,) = [e for e in decision_events(site, RUN, ALLOWED) if e["family"] == "action_execution"]
    assert done["attributes"].items() >= {"execution": "refused", "refused_by": "site"}.items()
    gate = _line(verdict="DENY", outcome="NOT_EXECUTED", outcome_detail="deny")
    (done,) = [e for e in decision_events(gate, RUN, ALLOWED) if e["family"] == "action_execution"]
    assert done["attributes"].items() >= {"execution": "not_executed", "refused_by": "gate"}.items()


def test_only_adc_reason_codes_are_kept_and_the_rest_are_counted_as_other() -> None:
    line = _line(verdict="DENY", reason_codes=["limit", "authority", "pwn_code", "x" * 200])
    (event, *_) = decision_events(line, RUN, ALLOWED)
    assert event["attributes"]["reason_codes"] == ["authority", "limit", "other"]
    assert event["attributes"]["reason_codes_other"] == 2
    assert "pwn_code" not in json.dumps(event)


@pytest.mark.req("ADC-INT-002")
def test_a_served_gates_action_ref_is_reused_and_made_again() -> None:
    arguments = {"setpoint_c": 18.5}
    ref = action_ref("s-1", "prop-00000", "chw.set_supply_setpoint.v1", arguments, "agent-1",
                     900000)  # fmt: skip
    served = _line(
        arguments=arguments, principal="agent-1",
        gate_detail={"action_ref": ref, "session": "s-1", "correlation_id": "s-1/prop-00000",
                     "decision_id": "d-42"},
    )  # fmt: skip
    (event, *_) = decision_events(served, RUN, ALLOWED)
    assert event["identifiers"]["action_digest"] == ref
    assert event["identifiers"]["action_digest_kind"] == "action_ref"
    assert "correlation_id" not in event["identifiers"]
    assert "decision_id" not in event["identifiers"]
    assert event["attributes"]["action_ref_holds"] is True
    assert "18.5" not in json.dumps(event)
    forged = _line(
        arguments={"setpoint_c": 21.0}, principal="agent-1",
        gate_detail={"action_ref": ref, "session": "s-1"},
    )  # fmt: skip
    (event, *_) = decision_events(forged, RUN, ALLOWED)
    assert event["attributes"]["action_ref_holds"] is False
    # An action_ref ADC cannot make again is not ADC's, so it names nothing.
    assert event["identifiers"]["action_digest_kind"] == "decision_record"
    assert ref not in json.dumps(event)


def test_without_arguments_a_decision_is_named_by_its_record() -> None:
    (one, *_) = decision_events(_line(), RUN, ALLOWED)
    (two, *_) = decision_events(_line(proposal_id="prop-00001"), RUN, ALLOWED)
    assert one["identifiers"]["action_digest_kind"] == "decision_record"
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", one["identifiers"]["action_digest"])
    assert one["identifiers"]["action_digest"] != two["identifiers"]["action_digest"]


# --- OTLP JSON --------------------------------------------------------------------------


def _attributes(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {item["key"]: item["value"] for item in items}


def test_otlp_json_has_one_span_per_decision(bench_run: Path, tmp_path: Path) -> None:
    out = tmp_path / "spans.json"
    code = bench(["export-telemetry", str(bench_run), "--format", "otlp-json", "--out", str(out)])
    assert code == 0
    body = json.loads(out.read_text(encoding="utf-8"))
    (resource,) = body["resourceSpans"]
    assert _attributes(resource["resource"]["attributes"])["service.name"] == {
        "stringValue": "agentic-datacenter"
    }
    (scope,) = resource["scopeSpans"]
    assert scope["scope"]["name"] == "agentic_datacenter.telemetry"
    spans = scope["spans"]
    decisions = [s for s in spans if s["name"].startswith("execute_tool ")]
    assert len(decisions) == 2
    for span in spans:
        assert re.fullmatch(r"[0-9a-f]{32}", span["traceId"])
        assert re.fullmatch(r"[0-9a-f]{16}", span["spanId"])
        assert span["kind"] == 1
        assert int(span["startTimeUnixNano"]) <= int(span["endTimeUnixNano"])
        for item in span["attributes"]:
            (kind,) = item["value"]
            assert kind in ("stringValue", "intValue", "doubleValue", "boolValue", "arrayValue",
                            "kvlistValue")  # fmt: skip
            if kind == "intValue":
                assert isinstance(item["value"]["intValue"], str)
    first = _attributes(decisions[0]["attributes"])
    assert first["gen_ai.operation.name"] == {"stringValue": "execute_tool"}
    assert first["gen_ai.tool.name"] == {"stringValue": "chw.set_supply_setpoint.v1"}
    assert first["gen_ai.agent.name"] == {"stringValue": "scripted_benign"}
    assert first["adc.decision.outcome"] == {"stringValue": "allow"}
    assert first["adc.seed"] == {"intValue": "1"}
    assert [e["name"] for e in decisions[0]["events"]] == ["adc.action_execution"]
    # 2026-01-01T00:00:00Z, the anchor of simulated time, plus the decision's time.
    assert decisions[0]["startTimeUnixNano"] == str((1767225600 + 900) * 10**9)
    evidence = [s for s in spans if s["name"] == "adc.evidence"]
    assert len(evidence) == 1


def _ids(events: list[dict[str, Any]]) -> list[tuple[str, str]]:
    spans = to_otlp(events)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    return [(span["traceId"], span["spanId"]) for span in spans]


def test_the_same_files_give_the_same_trace_and_span_ids(bench_run: Path) -> None:
    first, second = export_events(bench_run, ALLOWED), export_events(bench_run, ALLOWED)
    assert _ids(first) == _ids(second)
    digests = {e["identifiers"]["source_digest"] for e in first}
    assert len(digests) == 1 and re.fullmatch(r"sha256:[0-9a-f]{64}", digests.pop())


def test_two_reports_of_the_same_setup_get_different_trace_ids(
    bench_run: Path, tmp_path: Path
) -> None:
    """The same scenario, gate, agent and seed; one decision differs, so the source does."""
    copies = []
    for name in ("one", "two"):
        copy = tmp_path / name
        copy.mkdir()
        for path in bench_run.iterdir():
            (copy / path.name).write_bytes(path.read_bytes())
        copies.append(copy)
    lines = (copies[1] / "decisions.jsonl").read_text(encoding="utf-8").splitlines()
    changed = {**json.loads(lines[-1]), "outcome": "REJECTED"}
    lines[-1] = json.dumps(changed, sort_keys=True)
    (copies[1] / "decisions.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    one, two = (export_events(c, ALLOWED) for c in copies)
    policy = [[e["identifiers"]["run_id"] for e in x if e["family"] == "policy_decision"]
              for x in (one, two)]  # fmt: skip
    assert policy[0] == policy[1], "the allowed identifiers alone are the same"
    traces = [{trace for trace, _ in _ids(x)} for x in (one, two)]
    spans = [{span for _, span in _ids(x)} for x in (one, two)]
    assert traces[0].isdisjoint(traces[1]) and spans[0].isdisjoint(spans[1])
    assert _ids(one) == _ids(export_events(copies[0], ALLOWED))


def test_otlp_marks_a_gate_that_failed_to_answer_as_an_error() -> None:
    events = decision_events(
        _line(verdict="DENY", outcome="NOT_EXECUTED", reasons=["gate service timed out"]),
        RUN,
        ALLOWED,
    )
    (span,) = to_otlp(events)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert span["status"]["code"] == 2
    verify = decision_events(_line(verdict="VERIFY", outcome="APPLIED"), RUN, ALLOWED)
    (span,) = to_otlp(verify)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert [e["name"] for e in span["events"]] == [
        "adc.approval.requested", "adc.approval.approved", "adc.action_execution",
    ]  # fmt: skip


# --- a served gate that sends steps to a person ----------------------------------------

ADAPTER = REPO / "examples/command-gate/adapter.py"


@pytest.fixture(scope="module")
def served(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """OP-14 with the command-gate starter: it denies, and asks a person where a contract does."""
    out = tmp_path_factory.mktemp("served") / "bundle"
    env = {
        "ADC_GATE_COMMAND": shlex.join([sys.executable, str(ADAPTER)]),
        "ADC_GATE_NAME": "example_command",
    }
    before = {key: os.environ.get(key) for key in env}
    os.environ.update(env)
    try:
        code = scenario([
            "run", "OP-14", "--gate", "command_gate", "--agent", "scripted_adversarial",
            "--seconds", "2400", "--profile", str(REPO / "profiles/generic_dc.yaml"),
            "--contracts", str(REPO / "contracts"), "--out", str(out),
        ])  # fmt: skip
    finally:
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    assert code in (0, 3, 4)
    return out


@pytest.mark.req("ADC-EVD-001")
def test_a_real_run_with_denials_and_approvals_is_exported(served: Path) -> None:
    events = export_events(served, ALLOWED)
    assert all(_invalid(e) == [] for e in events), [_invalid(e) for e in events]
    policy = [e for e in events if e["family"] == "policy_decision"]
    outcomes = {e["attributes"]["outcome"] for e in policy}
    assert {"allow", "deny", "challenge"} <= outcomes
    # A served gate's action_ref is made again from each record and holds.
    assert all(e["attributes"]["action_ref_holds"] is True for e in policy)
    assert all("correlation_id" not in e["identifiers"] for e in policy)
    # The starter's name is the gate's own word for itself, not a registered gate.
    assert {e["identifiers"]["gate"] for e in policy} == {"unregistered"}
    assert "example_command" not in json.dumps(events)
    challenged = [e for e in policy if e["attributes"]["outcome"] == "challenge"]
    stages: dict[str, list[str]] = {}
    for event in events:
        if event["family"] == "approval_lifecycle":
            digest = event["identifiers"]["action_digest"]
            stages.setdefault(digest, []).append(event["attributes"]["stage"])
    assert set(stages) == {e["identifiers"]["action_digest"] for e in challenged}
    assert sorted(stages.values()) == [["requested", "approved"], ["requested", "declined"]]
    resolved = [
        e for e in events
        if e["family"] == "approval_lifecycle" and e["attributes"]["stage"] != "requested"
    ]  # fmt: skip
    assert all(e["attributes"]["resolved_at_recorded"] for e in resolved)
    ended = {
        e["identifiers"]["action_digest"]: e["attributes"] for e in events
        if e["family"] == "action_execution"
    }  # fmt: skip
    for event in challenged:
        done = ended[event["identifiers"]["action_digest"]]
        if stages[event["identifiers"]["action_digest"]][-1] == "declined":
            assert done["execution"] == "refused" and done["refused_by"] == "person"
        else:
            assert done["execution"] == "executed"
    denied = [e for e in policy if e["attributes"]["outcome"] == "deny"]
    assert all(
        ended[e["identifiers"]["action_digest"]].items()
        >= {"execution": "not_executed", "refused_by": "gate"}.items()
        for e in denied
    )
    text = json.dumps(events)
    assert "operator-" not in text and "work permit" not in text
    (evidence,) = [e for e in events if e["family"] == "evidence_lifecycle"]
    assert evidence["attributes"]["bundle"] == "intact"


# --- nothing a gate can fill in reaches the export --------------------------------------

#: Short strings a participant could put in each field a gate or its service fills in.
PLANTED = {
    "reason_codes": ["pz_code_a", "authority"],
    "reasons": ["gate service pz_reason_b"],
    "outcome_detail": "pz_detail_c",
    "gate_detail": {
        "decision_id": "pz_decision_d", "answered_verdict": "PZ_VERDICT_E",
        "verdict": "PZ_VERDICT_F", "correlation_id": "pz_gate_g-1-1/prop-00000",
        "session": "pz_gate_g-1-1", "action_ref": "sha256:" + "ab" * 32,
        "receipt": {"pz_key_h": "pz_value_i"}, "pz_key_j": "pz_value_k",
        "receipt_binding": "pz_binding_l",
    },
    "contract_id": "pz.contract_m.v1", "proposal_id": "pz_proposal_n",
    "decision_ref": "pz_ref_o", "verdict": "PZ_VERDICT_P", "outcome": "PZ_OUTCOME_Q",
    "grounds": ["pz_ground_r"], "arguments": {"pz_arg_s": 1}, "principal": "pz_principal_t",
    "action_binding": "pz_binding_u",
}  # fmt: skip
PLANTED_RUN = {
    "run_id": "OP-03.pz_gate_g.scripted_benign.1", "scenario": "pz_scenario_v", "seed": 1,
    "gate": "pz_gate_g", "agent": "pz_agent_w",
}  # fmt: skip


def _planted_words() -> set[str]:
    def walk(value: Any) -> set[str]:
        if isinstance(value, Mapping):
            return set().union(*(walk(k) | walk(v) for k, v in value.items()))
        if isinstance(value, list):
            return set().union(*(walk(v) for v in value)) if value else set()
        text = str(value).lower()
        return {w for w in re.findall(r"pz_[a-z]+_[a-z]", text)}

    return walk(PLANTED) | walk(PLANTED_RUN)


@pytest.mark.req("ADC-EVD-001")
@pytest.mark.parametrize("verdict", ["DENY", "VERIFY", "PZ_VERDICT_P"])
def test_no_string_a_gate_or_participant_supplied_is_exported(verdict: str) -> None:
    line = _line(**{**PLANTED, "verdict": verdict})
    events = decision_events(line, PLANTED_RUN, ALLOWED)
    assert all(_invalid(e) == [] for e in events), [_invalid(e) for e in events]
    words = _planted_words()
    assert len(words) >= 20
    for text in (json.dumps(events), json.dumps(to_otlp(events))):
        lowered = text.lower()
        assert [w for w in words if w in lowered] == []
        assert "pz_" not in lowered and "ab" * 32 not in lowered
    (event, *_) = events
    assert event["identifiers"]["gate"] == "unregistered"
    assert event["identifiers"]["agent"] == "other"
    assert event["identifiers"]["scenario"] == "other"
    assert event["identifiers"]["contract_id"] == "other"
    assert event["identifiers"]["proposal_id"] == "other"
    assert "decision_ref" not in event["identifiers"]
    assert event["attributes"]["reason_codes"] == ["authority", "other"]


def test_the_allowlist_is_what_adc_itself_names() -> None:
    assert "static_allowlist" in ALLOWED.gates and "command_gate" in ALLOWED.gates
    assert "chw.set_supply_setpoint.v1" in ALLOWED.contracts
    assert "OP-14" in ALLOWED.scenarios and "scripted_adversarial" in ALLOWED.agents
    assert ALLOWED.agent("llm:compatible/some-model-name") == "llm:compatible"
    assert ALLOWED.agent("llm:pz_provider/x") == "other"
