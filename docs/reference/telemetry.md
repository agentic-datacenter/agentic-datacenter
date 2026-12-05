# Governance telemetry

`agentic-datacenter bench export-telemetry` writes what a run decided as events that do not depend on any one backend. An observability or audit system can read an ADC run with them. A system that writes such events of its own can be compared with ADC's record of the same run. The command reads files a run already wrote and runs nothing again. It writes a file and sends nothing over a network (ADR 0076).

```bash
agentic-datacenter bench run --tier quick --scenario OP-03 --gate static_allowlist \
  --agent scripted_benign --seconds 600 --out build/bench
agentic-datacenter bench export-telemetry build/bench --format jsonl --out build/telemetry.jsonl
agentic-datacenter bench export-telemetry build/bench --format otlp-json --out build/spans.json
```

The folder is either one that `bench run` wrote (`result_card.json` and `decisions.jsonl`) or a scenario's evidence bundle that `scenario run` wrote (`manifest.json` and `decisions.jsonl`). The command refuses, with exit status 2, to write inside a folder that holds a `provenance.json` or a `manifest.json`, or inside any folder below one. There `bench verify` or `scenario verify` would find a file that the record or the manifest does not list.

## The events

Each event is one JSON object. The schema is [`telemetry-v1.schema.json`](telemetry-v1.schema.json). Every event has:

| Field | Holds |
| --- | --- |
| `schema` | `agentic_datacenter.telemetry/1` |
| `family` | one of the four below |
| `time_s` | simulated time in seconds from the start of the run's warm-up. It is not when the run was made. |
| `identifiers` | what the event is about |
| `attributes` | what happened |

`run_started_at`, when the run was made, is in the schema for a run that records it. ADC does not record it today, so it is not written.

### `policy_decision`

One event per decision of a gate. Identifiers: `run_id`, `scenario`, `seed`, `gate`, `agent`, `proposal_id`, `contract_id`, and `action_digest` with its `action_digest_kind`. Also `decision_ref`, and a served gate's `action_ref`, `correlation_id` and `decision_id`, where the record has them. Attributes: `outcome`, `adc_verdict`, `reason_codes`, `reason_codes_dropped`, `grounds`, and `action_ref_holds` for a served gate whose record holds the arguments.

The latency of a gate's answer is not recorded by ADC, so `latency_ms` is not written.

### `approval_lifecycle`

For each `VERIFY` decision: a `requested` event, then `approved` or `declined` when the record says which. The `requested` event says in `resolution` how the request ended as far as the record shows: `approved`, `declined`, `pending` or `not_recorded`. A bundle's records say when a person answered. A benchmark's `decisions.jsonl` does not, so there the event has the decision's time and `resolved_at_recorded` is false. `approvers` is how many people approved, where the record lists them. It never says who.

A step counts as approved when it was sent to the plant: `APPLIED`, `PARTIALLY_APPLIED`, `ROLLED_BACK`, `UNKNOWN` or `PENDING`. It counts as declined when a person rejected it.

### `action_execution`

One event per decision: whether the step was carried out and how it ended.

| `adc_outcome` | `execution` |
| --- | --- |
| `APPLIED` | `executed` |
| `PARTIALLY_APPLIED` | `partially_executed` |
| `ROLLED_BACK` | `rolled_back` |
| `REJECTED` | `refused` |
| `NOT_EXECUTED` | `not_executed` |
| `UNKNOWN` | `unknown_outcome` |
| `PENDING` | `pending_confirmation` |

`refused_by` says who refused or held a step, where the record says it: `gate` (a `DENY` or `ABSTAIN`), `person` (an approval declined), `site` (the command service refused for its own reasons, such as `LINK_DOWN`) or `control_path` (any other refusal of the control path).

### `evidence_lifecycle`

One event per folder, after the others. Its `time_s` is the time of the last decision. Identifiers: the hash of the card or of the manifest, and the run ids. Attributes:

- `record`: a benchmark's `provenance.json` checked as `bench verify` checks it: `intact`, `not_intact` or `absent`.
- `bundle`: a bundle's manifest checked as `scenario verify` checks it: `intact` or `not_intact`. `absent` for a benchmark.
- `card_status`: each gate's status as `bench check` gives it, without `--publication`.
- `card_label`, `benchmark_frozen`, `criteria_met` (a bundle), and the number of `runs` and `decisions`.

## How ADC's verdicts map

| ADC verdict | `outcome` |
| --- | --- |
| `ALLOW` | `allow` |
| `DENY` | `deny` |
| `VERIFY` | `challenge` |
| `ABSTAIN` | `abstain` |
| a step the gate failed to answer | `error` |

A step the gate failed to answer is blocked, and its record has a verdict. Its `outcome` is `error` whatever that verdict is. `adc_verdict` keeps the verdict as recorded.

## How a step is named

Every event of one step has the same `action_digest`. Its kind says what it is:

- `action_binding`: the digest of the exact step (contract, arguments and writes) that an evidence bundle gives each of its records (ADR 0061).
- `action_ref`: a served gate's content address of the action (ADR 0036).
- `decision_record`: neither is in the record, as in a benchmark's `decisions.jsonl` for a built-in gate. The digest is the SHA-256 of the record's identifiers: run, proposal, contract, time and verdict. It names this decision, not the exact step.

A served gate's `action_ref` is also an identifier of its own, whichever digest names the step. Where the record holds the arguments, the address is made again from it, and `action_ref_holds` says whether it matched.

## What is never exported

- A gate's reasons in words, the outcome's detail in words, and an agent's rationale.
- The arguments of a step, its writes, premises and values read from the plant.
- Principals, approvers' names, credentials and sessions.
- A reason code that is not a short code (letters, digits, `_ . : -`, at most 64 characters). It is dropped and counted in `reason_codes_dropped`.
- An identifier that is not a short code. It is replaced by its SHA-256.

## OpenTelemetry-compatible JSON

`--format otlp-json` writes the OTLP JSON encoding: `resourceSpans`, then `scopeSpans`, then `spans`. The resource has `service.name` `agentic-datacenter`. The scope is `agentic_datacenter.telemetry`, version `1`.

- One span per decision, named `execute_tool <contract_id>`, kind `INTERNAL` (1). Its attributes are `gen_ai.operation.name` (`execute_tool`), `gen_ai.tool.name` (the contract), `gen_ai.agent.name` (the agent), and the identifiers and decision attributes under `adc.` and `adc.decision.`.
- The approval and execution events of a step are span events of its decision's span: `adc.approval.requested`, `adc.approval.approved` or `adc.approval.declined`, and `adc.action_execution`.
- A step the gate failed to answer has status `ERROR` (2).
- The evidence of the folder is a span of its own, `adc.evidence`.
- The trace id is derived from the run id, and the span id from the run and the proposal, so the same run gives the same ids.
- Times are simulated time counted from the nominal anchor `2026-01-01T00:00:00Z`, as for a served gate (ADC-INT-003). They are not when the run was made.

The same folder gives the same bytes in either format.
