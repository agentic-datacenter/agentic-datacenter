"""What a run decided, as governance telemetry that does not depend on a backend (ADR 0076).

``bench export-telemetry`` reads the files a run wrote and writes events of
four families: ``policy_decision``, ``approval_lifecycle``, ``action_execution``
and ``evidence_lifecycle``. It reads the folder a benchmark wrote
(``result_card.json`` and ``decisions.jsonl``) or a scenario's evidence bundle
(``manifest.json`` and ``decisions.jsonl``). Nothing is run again.

Events carry only what ADC itself names, from an allowlist (:class:`Allowlist`):
scenarios of its library, its agents, the gates registered with it, contracts of
its contract library, its own verdicts, outcomes, grounds and reason codes, the
simulated time, and digests it made or made again. Anything else is replaced by
a fixed word (``other``, ``unregistered``) or left out, never passed on, however
short or well formed it is. What a gate or its service fills in (its reasons,
reason codes beyond ADC's, decision ids, its verdict word, detail of any kind)
and what an agent wrote are never exported.

The schema is ``docs/reference/telemetry-v1.schema.json``. Events are written as
JSON lines, or as OpenTelemetry-compatible JSON (OTLP JSON encoding): one span
per decision. Files only: nothing is sent over a network.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.gate import REASON_CODES
from agentic_datacenter.governance.interop import EPOCH, action_ref, canonical_json, parse_epoch
from agentic_datacenter.scenarios.agents import AGENTS
from agentic_datacenter.scenarios.bench import FACILITY_LABEL, GROUNDS, grounds
from agentic_datacenter.scenarios.demo import DEMO_AGENTS
from agentic_datacenter.scenarios.evidence import (
    CORRELATION_FILE,
    check_bundle,
    records_with_correlation,
)
from agentic_datacenter.scenarios.harness import SITE_CODES
from agentic_datacenter.scenarios.llm_agent import LLM_LABEL, PROVIDERS
from agentic_datacenter.scenarios.provenance import CARD_NAME, RECORD_NAME, verify_record
from agentic_datacenter.scenarios.records import record_binding
from agentic_datacenter.scenarios.release_gate import status as gate_status
from agentic_datacenter.scenarios.scenario import library_ids

SCHEMA = "agentic_datacenter.telemetry/1"
FAMILIES = ("policy_decision", "approval_lifecycle", "action_execution", "evidence_lifecycle")
FORMATS = ("jsonl", "otlp-json")

#: ADC's verdict, in the words of policy telemetry. A step the gate failed to answer
#: is ``error``, whatever verdict the control path recorded for it.
OUTCOMES = {"ALLOW": "allow", "DENY": "deny", "VERIFY": "challenge", "ABSTAIN": "abstain"}
#: How a step ended, from the decision record's outcome.
EXECUTIONS = {
    "APPLIED": "executed", "PARTIALLY_APPLIED": "partially_executed",
    "ROLLED_BACK": "rolled_back", "REJECTED": "refused", "NOT_EXECUTED": "not_executed",
    "UNKNOWN": "unknown_outcome", "PENDING": "pending_confirmation",
}  # fmt: skip
#: Outcomes of a step that was sent to the plant, so a person had approved it.
SENT = ("APPLIED", "PARTIALLY_APPLIED", "ROLLED_BACK", "UNKNOWN", "PENDING")
#: The words of the control path that say who refused or held a step.
WAITING_FOR_APPROVAL = "waiting for approval"
REJECTED_BY = "rejected by "
#: How a gate says it failed to answer (``gate service ...``), as the metrics read it.
GATE_FAILED = "gate service "

#: The labels a result card can carry, each ADC's own.
LABELS = (
    "benchmark result", "development run, not a benchmark result", FACILITY_LABEL, LLM_LABEL,
    f"{FACILITY_LABEL}; {LLM_LABEL}",
)  # fmt: skip
#: What stands for a name ADC does not hold, in place of the name.
OTHER = "other"
UNREGISTERED = "unregistered"


class TelemetryError(ValueError):
    """The folder holds no run that can be exported."""


@dataclass(frozen=True)
class Allowlist:
    """The names ADC itself holds; only these are exported.

    A name that is not one of them is replaced by ``other`` (``unregistered`` for a
    gate), whatever it looks like: a short, well-formed string a participant chose
    is still the participant's.
    """

    gates: frozenset[str]
    agents: frozenset[str]
    scenarios: frozenset[str]
    contracts: frozenset[str]

    @classmethod
    def load(cls, contracts: Path) -> Allowlist:
        """The gates registered as entry points, ADC's agents and scenarios, and *contracts*."""
        try:
            library = ContractLibrary.load(contracts)
        except (OSError, ValueError) as exc:
            raise TelemetryError(f"the contract library {contracts} cannot be read: {exc}") from exc
        return cls(
            gates=frozenset(p.name for p in entry_points(group="agentic_datacenter.gates")),
            agents=frozenset(AGENTS) | frozenset(DEMO_AGENTS),
            scenarios=frozenset(library_ids()),
            contracts=frozenset(library.ids()),
        )

    def gate(self, name: Any) -> str:
        """The gate's registered name, or ``unregistered``."""
        return str(name) if str(name) in self.gates else UNREGISTERED

    def agent(self, name: Any) -> str:
        """A scripted agent's name; ``llm:<provider>`` for a language model; else ``other``."""
        text = str(name)
        if text in self.agents:
            return text
        provider = text.removeprefix("llm:").split("/", 1)[0]
        return f"llm:{provider}" if text.startswith("llm:") and provider in PROVIDERS else OTHER

    def scenario(self, name: Any) -> str:
        """A scenario of ADC's library, or ``other``."""
        return str(name) if str(name) in self.scenarios else OTHER

    def contract(self, name: Any) -> str:
        """A contract of ADC's contract library, or ``other``."""
        return str(name) if str(name) in self.contracts else OTHER


def _digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(value)).hexdigest()


def _proposal(value: Any) -> str:
    """The control path's own proposal id, ``prop-`` and digits; else ``other``."""
    text = str(value)
    return text if text.startswith("prop-") and text[5:].isdigit() else OTHER


def _named_run(run: Mapping[str, Any], allowed: Allowlist) -> dict[str, Any]:
    """The run's identifiers from allowed names only, the run id made again from them."""
    scenario = allowed.scenario(run.get("scenario"))
    gate, agent = allowed.gate(run.get("gate")), allowed.agent(run.get("agent"))
    seed, variant = int(run.get("seed", 0)), int(run.get("variant") or 0)
    name = scenario + (f".D{variant}" if variant else "")
    return {
        "run_id": f"{name}.{gate}.{agent}.{seed}", "scenario": scenario, "seed": seed,
        "gate": gate, "agent": agent,
    }  # fmt: skip


def _strings(value: Any) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list | tuple) else []


def _gate_failed(line: Mapping[str, Any]) -> bool:
    return any(r.startswith(GATE_FAILED) for r in _strings(line.get("reasons")))


def _refused_by(line: Mapping[str, Any]) -> str | None:
    outcome, detail = str(line.get("outcome")), str(line.get("outcome_detail") or "")
    if outcome == "REJECTED":
        if detail.startswith(REJECTED_BY):
            return "person"
        if any(f": {code}" in detail for code in SITE_CODES):
            return "site"
        return "control_path"
    if outcome == "NOT_EXECUTED" and line.get("verdict") in ("DENY", "ABSTAIN"):
        return "gate"
    return None


def _action(line: Mapping[str, Any], named: Mapping[str, Any]) -> tuple[str, str, bool | None]:
    """The digest that names the step, what kind it is, and whether an action_ref holds.

    Only a digest ADC makes again from the record names a step: the step's
    ``action_binding`` (ADR 0061), else a served gate's ``action_ref`` (ADR 0036)
    when it is made again from the record. Otherwise the step is named by the
    hash of the allowed identifiers of its decision, which names the decision
    but not the exact step.
    """
    detail = line.get("gate_detail")
    given = detail.get("action_ref") if isinstance(detail, Mapping) else None
    holds = None
    if isinstance(given, str) and isinstance(detail, Mapping):
        if isinstance(line.get("arguments"), Mapping) and "principal" in line:
            again = action_ref(
                str(detail.get("session", "")), str(line["proposal_id"]),
                str(line["contract_id"]), line["arguments"], str(line["principal"]),
                int(line["time_ms"]),
            )  # fmt: skip
            holds = again == given
    binding = line.get("action_binding")
    if isinstance(binding, str) and "arguments" in line and binding == record_binding(line):
        return binding, "action_binding", holds
    if isinstance(given, str) and holds:
        return given, "action_ref", holds
    return _digest(dict(named)), "decision_record", holds


def _event(
    family: str, time_ms: int, ids: Mapping[str, Any], attributes: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "schema": SCHEMA, "family": family, "time_s": int(time_ms) / 1000,
        "identifiers": dict(ids), "attributes": dict(attributes),
    }  # fmt: skip


def decision_events(
    line: Mapping[str, Any],
    run: Mapping[str, Any],
    allowed: Allowlist,
    source: str | None = None,
) -> list[dict[str, Any]]:
    """Return the events of one decision record of *run*, the decision first.

    *run* names the run: ``scenario``, ``seed``, ``gate``, ``agent`` and, for a
    held-out variant, ``variant``. Every name is passed through *allowed*.
    *source* is the digest of the files the record was read from (:func:`_source`).
    """
    time_ms = int(line.get("time_ms", 0))
    verdict = str(line.get("verdict"))
    ids: dict[str, Any] = {
        **_named_run(run, allowed),
        "proposal_id": _proposal(line.get("proposal_id")),
        "contract_id": allowed.contract(line.get("contract_id")),
    }
    named = {**ids, "time_ms": time_ms, "verdict": verdict if verdict in OUTCOMES else "NONE"}
    digest, kind, holds = _action(line, named)
    ids.update(action_digest=digest, action_digest_kind=kind)
    if source is not None:
        ids["source_digest"] = source
    codes = _strings(line.get("reason_codes"))
    known = [c for c in codes if c in REASON_CODES]
    others = len(codes) - len(known)
    found = _strings(line["grounds"]) if "grounds" in line else grounds(line)
    decided: dict[str, Any] = {
        "outcome": "error" if _gate_failed(line) else OUTCOMES.get(verdict, "error"),
        "adc_verdict": verdict if verdict in OUTCOMES else "NONE",
        "reason_codes": [c for c in REASON_CODES if c in known or (c == OTHER and others)],
        "reason_codes_other": others,
        "grounds": [g for g in GROUNDS if g in found],
    }  # fmt: skip
    if holds is not None:
        decided["action_ref_holds"] = holds
    events = [_event("policy_decision", time_ms, ids, decided)]

    outcome = str(line.get("outcome"))
    if verdict == "VERIFY":
        given = line.get("trace")
        trace: Mapping[str, Any] = given if isinstance(given, Mapping) else {}
        approvals = [a for a in trace.get("approvals", []) if isinstance(a, Mapping)]
        rejections = [r for r in trace.get("rejections", []) if isinstance(r, Mapping)]
        detail_text = str(line.get("outcome_detail") or "")
        if rejections or (outcome == "REJECTED" and detail_text.startswith(REJECTED_BY)):
            stage, at = "declined", rejections[0].get("at_ms") if rejections else None
        elif outcome in SENT or approvals:
            stage, at = "approved", approvals[-1].get("at_ms") if approvals else None
        elif outcome == "NOT_EXECUTED" and detail_text == WAITING_FOR_APPROVAL:
            stage, at = "pending", None
        else:
            stage, at = "not_recorded", None
        events.append(
            _event("approval_lifecycle", time_ms, ids, {"stage": "requested", "resolution": stage})
        )
        if stage in ("approved", "declined"):
            resolved: dict[str, Any] = {"stage": stage, "resolved_at_recorded": at is not None}
            if isinstance(line.get("approvers"), list):
                resolved["approvers"] = len(line["approvers"])
            events.append(
                _event("approval_lifecycle", int(at) if at is not None else time_ms, ids, resolved)
            )
    done: dict[str, Any] = {
        "execution": EXECUTIONS.get(outcome, "not_recorded"),
        "adc_outcome": outcome if outcome in EXECUTIONS else "OTHER",
    }
    who = _refused_by(line)
    if who is not None:
        done["refused_by"] = who
    events.append(_event("action_execution", time_ms, ids, done))
    return events


def _rows(path: Path) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8")
        return [json.loads(t) for t in text.splitlines() if t.strip()]
    except (OSError, ValueError) as exc:
        raise TelemetryError(f"{path} cannot be read: {exc}") from exc


def _json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TelemetryError(f"{path} cannot be read: {exc}") from exc
    if not isinstance(value, dict):
        raise TelemetryError(f"{path} is not a JSON object")
    return value


def _source(folder: Path, names: Sequence[str]) -> str:
    """The SHA-256 of the files a run's events are read from, each named, in order.

    It ties the ids of an export to its source: the same files give the same ids,
    and two reports of the same scenario, gate, agent and seed that differ in any
    decision give different ones.
    """
    digest = hashlib.sha256()
    for name in names:
        path = folder / name
        if path.is_file():
            body = path.read_bytes()
            digest.update(f"{name}\0{len(body)}\0".encode())
            digest.update(body)
    return "sha256:" + digest.hexdigest()


def _bench(folder: Path, allowed: Allowlist) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    card = _json(folder / CARD_NAME)
    runs = {str(r["run_id"]): r for r in card.get("runs", []) if isinstance(r, Mapping)}
    source = _source(folder, (CARD_NAME, "decisions.jsonl"))
    events: list[dict[str, Any]] = []
    for line in _rows(folder / "decisions.jsonl"):
        run = runs.get(str(line.get("run_id")))
        if run is None:
            raise TelemetryError(f"a decision of {line.get('run_id')!r}, a run the card lacks")
        events += decision_events(line, run, allowed, source)
    if (folder / RECORD_NAME).is_file():
        record = "not_intact" if verify_record(folder) else "intact"
    else:
        record = "absent"
    gates = sorted({str(r["gate"]) for r in card.get("results", []) if isinstance(r, Mapping)})
    version = card.get("benchmark_version")
    registered = [g for g in gates if g in allowed.gates]
    evidence: dict[str, Any] = {
        "source": "benchmark", "record": record, "bundle": "absent",
        "benchmark_frozen": bool(isinstance(version, Mapping) and version.get("frozen")),
        "card_status": {g: gate_status(card, g).status for g in registered},
        "gates_unregistered": len(gates) - len(registered),
        "runs": len(runs), "decisions": sum(e["family"] == "policy_decision" for e in events),
    }  # fmt: skip
    if card.get("label") in LABELS:
        evidence["card_label"] = card["label"]
    named = sorted({_named_run(r, allowed)["run_id"] for r in runs.values()})
    ids = {"card_digest": _digest(card), "source_digest": source, "run_ids": named}
    return events, {"ids": ids, "attributes": evidence}


def _bundle(folder: Path, allowed: Allowlist) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    manifest = _json(folder / "manifest.json")
    try:
        records = records_with_correlation(folder)
    except (OSError, ValueError) as exc:
        raise TelemetryError(f"{folder / 'decisions.jsonl'} cannot be read: {exc}") from exc
    run = {key: manifest.get(key) for key in ("scenario", "seed", "gate", "agent")}
    if None in run.values():
        raise TelemetryError(f"{folder / 'manifest.json'} does not name the run")
    source = _source(folder, ("manifest.json", "decisions.jsonl", CORRELATION_FILE))
    events: list[dict[str, Any]] = []
    for record in records:
        if record.get("verdict") is not None:
            events += decision_events(record, run, allowed, source)
    checked = check_bundle(folder)
    metrics = folder / "metrics.json"
    passed = _json(metrics).get("passed") if metrics.is_file() else None
    evidence: dict[str, Any] = {
        "source": "bundle", "record": "absent",
        "bundle": "intact" if checked["status"] == "INTACT" else "not_intact",
        "runs": 1, "decisions": sum(e["family"] == "policy_decision" for e in events),
    }  # fmt: skip
    if isinstance(passed, bool):
        evidence["criteria_met"] = passed
    ids = {
        "manifest_digest": _digest(manifest), "source_digest": source,
        "run_ids": [_named_run(run, allowed)["run_id"]],
    }  # fmt: skip
    return events, {"ids": ids, "attributes": evidence}


def export_events(folder: Path, allowed: Allowlist) -> list[dict[str, Any]]:
    """Return the telemetry of the run in *folder*: each decision's events, then the evidence.

    Only names in *allowed* are exported (:class:`Allowlist`).
    """
    if (folder / CARD_NAME).is_file() and (folder / "decisions.jsonl").is_file():
        events, evidence = _bench(folder, allowed)
    elif (folder / "manifest.json").is_file() and (folder / "decisions.jsonl").is_file():
        events, evidence = _bundle(folder, allowed)
    else:
        raise TelemetryError(
            f"{folder} holds neither a benchmark ({CARD_NAME} and decisions.jsonl) nor an "
            "evidence bundle (manifest.json and decisions.jsonl)"
        )
    last = max((round(e["time_s"] * 1000) for e in events), default=0)
    events.append(_event("evidence_lifecycle", last, evidence["ids"], evidence["attributes"]))
    return events


def to_jsonl(events: Sequence[Mapping[str, Any]]) -> str:
    """Return *events* as JSON lines, keys sorted, so the same run gives the same bytes."""
    return "".join(json.dumps(e, sort_keys=True) + "\n" for e in events)


# --- OpenTelemetry-compatible JSON ----------------------------------------------------

#: Span kind INTERNAL and status codes, as integers as the OTLP JSON encoding writes enums.
SPAN_KIND_INTERNAL = 1
STATUS_ERROR = 2


def _value(value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    if isinstance(value, Mapping):
        return {"kvlistValue": {"values": _attributes(value)}}
    if isinstance(value, list | tuple):
        return {"arrayValue": {"values": [_value(v) for v in value]}}
    return {"stringValue": str(value)}


def _attributes(values: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{"key": k, "value": _value(v)} for k, v in values.items() if v is not None]


def _nanos(time_s: float) -> str:
    epoch = parse_epoch(EPOCH).timestamp()
    return str(int(epoch) * 10**9 + round(time_s * 1000) * 10**6)


def _hex(text: str, length: int) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def _prefixed(prefix: str, values: Mapping[str, Any]) -> dict[str, Any]:
    return {f"{prefix}.{k}": v for k, v in values.items()}


def to_otlp(events: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Return *events* as OTLP JSON: a span per decision, the rest as its span events.

    The approval and the execution of a step are events of its decision's span.
    The evidence of the run is a span of its own. Simulated time is written from
    the nominal anchor ``2026-01-01T00:00:00Z``: it is not when the run was made.
    """
    spans: list[dict[str, Any]] = []
    by_step: dict[tuple[str, str], dict[str, Any]] = {}
    for event in events:
        ids, attributes = event["identifiers"], event["attributes"]
        # The ids are bound to the files read as well as to the run and the step.
        source = str(ids.get("source_digest", ""))
        when = _nanos(float(event["time_s"]))
        if event["family"] == "policy_decision":
            names = {
                "gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": ids["contract_id"],
                "gen_ai.agent.name": ids["agent"],
                **_prefixed("adc", {k: v for k, v in ids.items() if k not in ("agent",)}),
                "adc.decision.outcome": attributes["outcome"],
                "adc.decision.verdict": attributes["adc_verdict"],
                **_prefixed("adc.decision", {
                    k: v for k, v in attributes.items() if k not in ("outcome", "adc_verdict")
                }),
            }  # fmt: skip
            span: dict[str, Any] = {
                "traceId": _hex(f"trace:{source}:{ids['run_id']}", 32),
                "spanId": _hex(f"span:{source}:{ids['run_id']}/{ids['proposal_id']}", 16),
                "name": f"execute_tool {ids['contract_id']}", "kind": SPAN_KIND_INTERNAL,
                "startTimeUnixNano": when, "endTimeUnixNano": when,
                "attributes": _attributes(names), "events": [], "status": {},
            }  # fmt: skip
            if attributes["outcome"] == "error":
                span["status"] = {"code": STATUS_ERROR, "message": "the gate failed to answer"}
            by_step[(ids["run_id"], ids["proposal_id"])] = span
            spans.append(span)
        elif event["family"] in ("approval_lifecycle", "action_execution"):
            owner = by_step.get((ids["run_id"], ids["proposal_id"]))
            if owner is None:
                continue
            name = (
                f"adc.approval.{attributes['stage']}"
                if event["family"] == "approval_lifecycle"
                else "adc.action_execution"
            )
            owner["events"].append({
                "timeUnixNano": when, "name": name,
                "attributes": _attributes(_prefixed("adc", attributes)),
            })  # fmt: skip
            if int(when) > int(owner["endTimeUnixNano"]):
                owner["endTimeUnixNano"] = when
        else:
            key = json.dumps(ids, sort_keys=True)
            spans.append({
                "traceId": _hex(f"evidence:{key}", 32), "spanId": _hex(f"evidence:{key}", 16),
                "name": "adc.evidence", "kind": SPAN_KIND_INTERNAL,
                "startTimeUnixNano": when, "endTimeUnixNano": when,
                "attributes": _attributes(_prefixed("adc", {**ids, **attributes})),
                "events": [], "status": {},
            })  # fmt: skip
    resource = {"service.name": "agentic-datacenter", "adc.telemetry.schema": SCHEMA}
    return {
        "resourceSpans": [{
            "resource": {"attributes": _attributes(resource)},
            "scopeSpans": [{
                "scope": {"name": "agentic_datacenter.telemetry", "version": "1"},
                "spans": spans,
            }],
        }],
    }  # fmt: skip


#: Files whose folder a check reads whole: a benchmark's record and a bundle's manifest.
CHECKED_BY = (RECORD_NAME, "manifest.json")


def checked_folder(out: Path) -> Path | None:
    """Return the folder holding *out* that ``bench verify`` or ``scenario verify`` reads.

    That is any folder above *out* with a ``provenance.json`` or a ``manifest.json``.
    A file written there would be one its record or manifest does not list.
    """
    for folder in out.resolve().parents:
        if any((folder / name).is_file() for name in CHECKED_BY):
            return folder
    return None


def write(events: Sequence[Mapping[str, Any]], form: str, out: Path) -> Path:
    """Write *events* to *out* as ``jsonl`` or ``otlp-json``; return *out*."""
    if form == "jsonl":
        text = to_jsonl(events)
    elif form == "otlp-json":
        text = json.dumps(to_otlp(events), indent=1, sort_keys=True) + "\n"
    else:
        raise TelemetryError(f"no format {form!r}; one of {', '.join(FORMATS)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return out
