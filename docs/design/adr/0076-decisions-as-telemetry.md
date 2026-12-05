# ADR 0076: Decisions as telemetry

- **Status:** Proposed on 2026-12-05. Adds a command; no frozen benchmark version changes.
- **Date:** 2026-12-05
- **SDD:** 12; ADR 0036, 0051, 0061; requirements `ADC-EVD-001`, `ADC-EVD-003`, `ADC-INT-002`
- **Prompted by:** a run's decisions can be read only in ADC's own files. An observability or audit system cannot read a run without code written for ADC. A governance system that already writes telemetry of its own decisions has nothing of the same shape to compare with ADC's record of the same run.

## Context

A benchmark writes `result_card.json` and `decisions.jsonl`. A scenario run writes an evidence bundle. Both hold what each gate decided, how each step ended and whether the evidence holds. They also hold words that participants wrote: a gate's reasons, an agent's rationale, the arguments of each step, principals and credentials. Telemetry is copied to other systems and kept there. It should carry what happened, not those words.

Telemetry systems agree on one encoding of spans, the OTLP JSON encoding of OpenTelemetry. Their names for the attributes of a tool call by an AI agent, `gen_ai.*`, are still being settled. A neutral event of ADC's own, with a published schema, can be read without them. Spans in the OTLP JSON encoding are what most systems import.

## Decision

1. **A command that reads and writes a file.** `agentic-datacenter bench export-telemetry <folder> --format jsonl|otlp-json --out <file>` reads a benchmark's folder or an evidence bundle and writes one file. It runs nothing again and sends nothing over a network. It refuses (exit 2) to write inside a folder with a `provenance.json` or a `manifest.json`, so it cannot make `bench verify` or `scenario verify` fail.
2. **Four families.** `policy_decision`, per decision of a gate. `approval_lifecycle`, for a `VERIFY`: requested, then approved or declined when the record says. `action_execution`, per decision: how the step ended. `evidence_lifecycle`, per folder: whether the record or bundle checks out as `bench verify` or `scenario verify` would say, and each gate's status as `bench check` gives it.
3. **ADC's verdicts in neutral words.** `ALLOW` is `allow`, `DENY` is `deny`, `VERIFY` is `challenge` and `ABSTAIN` is `abstain`. A step the gate failed to answer is `error`, whatever verdict was recorded for it. The verdict as recorded is kept beside it.
4. **One digest names a step in every event.** It is the record's own `action_binding` (ADR 0061), or else a served gate's `action_ref` (ADR 0036), each only when ADC makes it again from the record. Otherwise it is the hash of the decision's allowed identifiers. The kind is always said, because only the first two name the exact step.
5. **An allowlist, not a filter.** Only what ADC itself names is exported: scenarios of its library, its agents (a language model as `llm:<provider>`), gates as registered on the machine that exports (its entry points), contracts of its contract library, the control path's proposal ids, its verdicts, outcomes, grounds and reason-code vocabulary, the seed, simulated time, and digests it made or made again. Anything else becomes `other` or `unregistered`, or is left out. A reason code outside ADC's vocabulary is `other`, with a count. A format or length check is not enough: a short, well-formed string a participant chose is still the participant's. So a gate's own name, decision ids, verdict word, receipts and answer detail, the `decision_ref` a gate computes, correlation ids and sessions are never exported, nor any rationale, argument, principal or credential.
6. **A published schema.** `docs/reference/telemetry-v1.schema.json`, `agentic_datacenter.telemetry/1`. A later version adds a schema; it does not change this one.
7. **Spans for systems that read OTLP JSON.** One span per decision, its approval and execution as span events, and the evidence as a span of its own. Attribute names follow `gen_ai.*` where they fit and are `adc.*` for the rest. Times are simulated time from the nominal anchor of ADC-INT-003. Trace and span ids are bound to the SHA-256 of the files read, `source_digest`, as well as to the run and the step: the allowed names alone are the same for two reports of the same setup.

## Not done

- No exporter over a network, and no collector. A file is enough to read and compare a run, and it keeps the runs free of network access.
- The latency of a gate's answer and the wall-clock start of a run are not recorded by ADC. The schema has a place for each. Neither is written.
- A benchmark's `decisions.jsonl` does not say when a person answered an approval, nor hold a built-in gate's arguments. Its approval events have the decision's time, and its steps are named by the decision record. An evidence bundle says both.
- Nothing is imported. Telemetry that another system wrote is compared by the digest, the contract and the time, by whoever compares it.

## Consequences

`tests/bench/test_telemetry_export.py` exports a short benchmark, a scenario's bundle, and OP-14 with the command-gate starter, which denies steps and sends two to a person: one approved, one declined. It checks every event against the schema, and checks that no participant's words, arguments, principals or credentials are in the output. It feeds a short participant string into every field a gate can fill and checks that none reaches either format. It also checks each mapping of a verdict, an approval and an outcome, that a changed bundle or record is exported as `not_intact`, and that the file is never written inside a checked folder. No card, bundle or state hash changes.
