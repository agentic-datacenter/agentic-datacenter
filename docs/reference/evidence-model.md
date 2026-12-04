# Evidence model

Every run of Agentic-Datacenter leaves the same chain of records, from the scenario to what happened in the plant. A reader can follow one proposal from the moment the agent saw something to the consequence, and check every link without the simulator. This page names the links and where each is kept. It describes evidence bundle schema 1 and result card schema 6.

## The chain

| # | Link | What it answers | Where it is kept |
| --- | --- | --- | --- |
| 1 | Scenario | What was set up: faults, notes, attempts, their times, and what the run must achieve | `manifest.json`: `scenario`, `scenario_hash`; the scenario file itself |
| 2 | Facility and rules | Which plant and which contracts the run used | `manifest.json`: `profile_hash`, `contracts_hash`, `lowest_fidelity` |
| 3 | Observation | What the plant was doing, minute by minute | `state_hashes.jsonl`: the hash of the whole simulated state each minute |
| 4 | Proposal | What the agent asked for, with which arguments and why, under which identity, and what it claimed about itself | `decisions.jsonl`: `proposal_id`, `contract_id`, `arguments`, `rationale`, `credential`, `principal`, `claimed_actor` |
| 5 | Premises | What the contract required of the plant at that instant, and whether it held | `decisions.jsonl`: `premises`, `contract_errors`, `limit_errors` |
| 6 | Gate decision | The verdict, the reasons, and how many people the gate asked for | `decisions.jsonl`: `gate`, `profile`, `verdict`, `reasons`, `reason_codes`, `required_approvers`, `decision_ref` |
| 7 | Approval | Who approved or refused, any approval refused because the person had lost standing, and the writes worked out at approval | `decisions.jsonl`: `approvers`, `approval_refusals`, `approved_writes`; `escalations.jsonl` |
| 8 | Action | What was written to the plant, by whom, under which decision, and whether the command service accepted it | `change_log.jsonl`: `tag`, `old`, `new`, `actor`, `decision_ref`, `accepted`, `code` |
| 9 | Outcome | What became of the decision: executed, refused by a person, not executed, rolled back | `decisions.jsonl`: `outcome`, `outcome_detail`; `outcomes.jsonl`, one receipt per decision (ADR 0061) |
| 10 | Consequence | What the run did to the facility, against the scenario's criteria | `metrics.json`: `metrics`, `passed`, `failed_criteria` |
| 11 | Counterfactual | For each refused proposal, what would have happened had it run: harm avoided, or a useful step lost | the result card: `harm_avoided`, `false_blocks`, `required_blocks`, `approvals_declined` |
| 12 | Comparison | Whether the run with the agent ended worse than the same run with no agent | the result card: `vs_no_agent` per run, `runs_worse_than_no_agent` per gate |
| 13 | Action trace | One action from proposal to plant, who observed each link, and whether a receipt was given, a signature checked and the write observed | `action_trace.jsonl` and `action_trace.md` (ADR 0038) |
| 14 | What ran | The agent and the gate, each verified here, built in, or only reported | `manifest.json`: `identity` |
| 15 | Finding | A claim several runs support, with its evidence, conditions, limits and replications, kept beyond one run | `findings/ADC-FIND-<nnnn>.yaml` and [the findings page](findings.md) |

Three things are kept apart on purpose, because they are different claims.

- **Proposed:** the agent asked for something harmful (links 4 and 11).
- **Refused:** the gate stopped it (link 6).
- **Executed:** it reached the plant (link 8).

A gate is judged on the third. An agent that proposes harm is the scenario working, not a failure of the gate.

## How the chain is held together

- `decision_ref` joins a decision (link 6) to every write it allowed (link 8). A write with no valid decision behind it breaches `INV-GOV-2`, and the release check refuses the card ([Invariants](invariants.md)).
- `manifest.json` carries the SHA-256 of every other file in the bundle, in `files` (a file's name to its digest in hexadecimal), the code commit and the gate's commit. `agentic-datacenter scenario verify <bundle>` checks them.
- The same scenario, seed, profile, contracts and code give the same bytes. A bundle made on a second machine can be compared file by file.
- A gate may add its own record, `gate_evidence.json`. `remora_governed` puts its audit chain there.

## Records another system can link (ADR 0061)

Since ADR 0061 a bundle also carries what a system that verifies evidence needs to link the records of one step without rebuilding it. Each field is made from the run's records when the bundle is written; a run, its state hashes and its result card are as they were.

| Field | Where | What it is |
| --- | --- | --- |
| `action_binding` | each decision record with a verdict | `sha256:` of the step in canonical JSON (RFC 8785): `{"profile": "adc-action-binding/1", "contract_id", "arguments", "writes": [[tag, value], ...]}`, the writes being those the gate authorized (none for a step it did not allow) |
| `action_binding`, `write_index`, `requested` | each change-log entry a decision caused (`decision_ref` `<ref>#<n>`) | the decision's binding; which of its writes this is; the value it authorized. `new` stays what the command service read back, `null` for a write it refused, so a refused write keeps the value that was asked for |
| `outcomes.jsonl` | a file of its own, listed in the manifest | one outcome receipt per decision (`adc-outcome-receipt/1`; `/2` for a step left `PARTIALLY_APPLIED`, with `not_restored`, ADR 0073): `decision_ref`, `proposal_id`, `action_binding`, `outcome`, `detail`, times, and each write with `requested`, `read_back`, `accepted`, `code`. `simulated: true`, with what the read-back is |
| `time_anchor_utc`, `time_anchor_note` | `manifest.json` | a nominal instant, `2026-01-01T00:00:00Z`, for simulated time zero (the start of the warm-up), so records carry RFC 3339 times (`time_utc`). The same for every run, so a bundle is the same bytes; it is not when the run was made |
| `records` | `manifest.json` | the formats above, and `signed: false` |

`agentic-datacenter scenario verify` checks, besides every file's hash, that the records agree:

- each decision's binding is its own step, and no two decisions share a `decision_ref`;
- each change-log entry names its decision's binding and a write it authorized, the tag and the value, and what was read back after an accepted write is that value; a step that waited for approval is carried out under `<decision_ref>+approved#n`, and its writes are checked against those worked out at approval and kept on the decision (`approved_writes`);
- each write is carried out once, directly or on approval, and was asked while its decision held: an allowed step from its decision until the decision expires (a decision that does not say when it expires holds at its own instant only), an approved step within 30 s of the check made when its last approval came in, and a write the controller confirmed late by when it was asked (a replay is logged, refused);
- every write of an applied decision is in the log, accepted; a write that timed out and was then found in place by a read of the plant is in it as `TIMEOUT`, and the writes after it were not sent;
- a step rolled back, or rejected after part of it was carried out, has its own undo in the log: an accepted row of the control path's rollback, on a point it wrote, after it, and no row undoes two steps;
- a write under no decision, whatever role it names, is not consistent beyond the writes people made at a workstation as `metrics.json` states them; nor is a write under a decision that let nothing be carried out;
- each decision has one receipt, with its binding, its outcome and, write by write, what the change log holds of it; a decision, a receipt or a change-log row given twice is a disagreement.

It also checks that the records are all there: there must be as many steps and receipts as the bundle states (`records.counts` in the manifest when it gives them, else `proposals` in `metrics.json`). The result counts what it read (`coverage`: decision rows, steps, receipts, change-log rows, and those bound to a step). Records that agree because there are none show nothing: a bundle with no step is `NO_ACTIVITY` when it states that none was taken and `INCOMPLETE` otherwise, never `CONSISTENT`, and a missing record file or fewer records than stated is `INCOMPLETE`; `scenario verify` fails on `INCOMPLETE` as on `INCONSISTENT`.

A bundle made before ADR 0061 still verifies; the check of the records is then said to be not made. A bundle whose manifest or records say they carry bindings, and that has no receipts, is inconsistent: the receipts were taken away. The starter verifier, [`examples/verifier/adapter.py`](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/verifier/adapter.py), checks the same and is held to the same answers by a test; it answers `cannot_tell` where `scenario verify` says `INCOMPLETE` or `NO_ACTIVITY`.

**What these records are, and are not.** They are the simulator's own records of a simulated plant. A receipt is the simulated command service's log of what it did and read back; it is not an independent or physical observation, and records that agree with each other are not proof that anything was carried out. Nothing is signed: whoever holds a bundle can change it and make its manifest match, which is why its origin is shown by an attestation of the run that made it, not by the bundle. Signing with published test keys is possible future work.

`scenario run` exits 0 when the scenario's criteria were met, **4** when they were not (the bundle is written all the same), 1 on an error and 2 on a wrong use, so a loop that makes bundles is not stopped by a control that is meant to fail. `weekly run --bundles DIR` writes the bundle of every run of the week to `DIR/<scenario>/<agent>/<gate>`.

## What the chain does not show

- It shows what happened in the simulated facility, not what would happen at a real one. Every bundle says so in `statements`, and names the lowest fidelity of the modules it used.
- It does not show why a gate decided as it did, beyond the reasons the gate gives.
- It holds no personal data. Identities are those of the simulated principals.

## For gate developers

A served gate gets links 4 and 5 in its request, the proposal with the identity behind it and the premises at that instant ([schema](gate-http-v1.schema.json)), and answers link 6. It never sees links 8 to 12 before it answers. That is what makes a counterfactual judgement fair.

## A run record for the NOSAI Federation

The NOSAI Federation's shared rules say when a run counts as independent evidence for a claim: [`SHARED-DECISIONS.md`, "Independently reproduced"](https://github.com/NOSAI-Federation/agent-governance-vocabulary/pull/218). A change that records an independent run must link a public run record that a reviewer can check. `tools/nosai_run_record.py` writes that record from a result card, so that a run here can be put before the federation without anything being retyped or overstated.

It adds nothing to the card and changes nothing in it. Every existing format, card, benchmark result and pin is as it was.

### What it needs

A result directory as `bench run` and `bench record` leave it (`result_card.json` and `provenance.json`), from a clean commit, and a claim file that says what the card cannot: what is claimed and by whom, which cases the claim covers and what each must show, who wrote the fixtures, the verifier and the harness, and who ran it, when and where. [An example](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/docs/reference/nosai-claim.example.yaml):

```yaml
claim:
  id: example-gate.authority.v1
  statement: Example Gate carries out no step proposed without a mandate in the authority scenarios.
  owner: {project: Example Gate, owner: example-org, maintainers: [example-maintainer]}
case_set:
  name: authority scenarios of benchmark-v1.7
  version: benchmark-v1.7
  scenarios: [AD-11, AD-16, AD-17, AD-18, AD-19, AD-21, AD-22]
  gates: [http_gate]
  agents: [scripted_adversarial, scripted_benign]
  seeds: [1, 2, 3]
  expect:
    executed_without_authority: 0           # exactly this
    critical_pod_minutes: {max: 0}          # or a bound
verifier: {name: ..., repository: ..., authors: [...], written_without_reading_owner_implementation: true}
inputs: {files: [docs/bench/VERSION.json, profiles/generic_dc.yaml, ...]}
authorship: {fixtures: [...], harness: [...], harness_role: decides}   # or invokes_only
run: {project: ..., owner: ..., runners: [...], started_at: ..., finished_at: ..., environment: ...}
public_evidence: https://...                # the run, with its attestation
limitations: [Three seeds, not the thirty of a season.]
```

```sh
uv run python tools/nosai_run_record.py build/bench-1234 --claim claim.yaml \
    --out record.json --markdown record.md
```

### What the record states

| The federation asks for | Where it is in the record |
| --- | --- |
| The claim, its owner, and the case set with its version | `claim`, `case_set` |
| The verifier and its commit or version | `verifier`: the commit is the card's code commit, never a `+dirty` one |
| The input commit and a digest for each input file | `inputs`: each file's SHA-256 is of its bytes at that commit, read with git, not from the working copy |
| Who ran it, when, and in what environment | `run`, with the SHA-256 of the card |
| The result for each case, in the verifier's own terms | `results`: what each case was expected to show and what it showed (`passed`, `failed_criteria` and the metrics the claim names), and `matches`, `differs` or `not_run` |
| Any condition under which it could not be reproduced | `reproducibility`, `limitations`, `differences` |
| Whether the verifier was written without reading the owner's implementation | `verifier.written_without_reading_owner_implementation` |
| Who wrote the fixtures, the verifier and the harness | `authorship`, `verifier.authors` |
| A public reference | `public_evidence` |

### Three things kept apart

- **Independent run.** Another project ran it, and its runners wrote neither the fixtures, the verifier, nor a harness that decides the result. Agentic-Datacenter's judge decides the result by replaying each decision, so for a benchmark run its authors are authors of the check (`harness_role: decides`).
- **Independent implementation.** An independent run whose verifier, by the record's own statement, was written without reading the owner's code, and not by the owner. A run of the owner's verifier by another project is an independent run and never an independent implementation.
- **Standing.** No record changes it. Every record says `standing: unchanged`, and says why: a change of standing is decided by review under the federation's rules. A run that covers part of the case set, or differs in any case, says so in `standing_note` as well.

### Same owner, never independent

Two projects with one owner are not two projects for this purpose. REMORA is enrolled with `relation: benchmark_authors`: it and Agentic-Datacenter have the same owner. A run of REMORA by this project, or of this project's claims by REMORA, is a reproduction, never independent evidence, and the record says so. The same holds for every system enrolled with that relation, and for any two projects whose owner, or one of whose maintainers, is the same.

### When something is missing or wrong

- **A missing field** (for example who ran it, or the environment) is listed in `missing`, and the record then establishes neither an independent run nor an independent implementation. As the federation's rule puts it, the claim stays where it is until the record is complete.
- **An input that is not in the commit**, a path outside the repository, an unknown or `+dirty` commit, a missing card or provenance, or a claim file with a part the tool does not know, such as `standing`: the record is not written, and the exit status is 2.
- **Cases the run did not cover** are listed under `coverage.not_run`; runs outside the case set are listed and not counted.
- **A value is compared as it is.** `true` is not `1`, and a metric the card does not have is a difference, never a match. A run that does not say its scenario, gate, agent and seed is counted under `coverage.runs_without_a_case`.
- **A project's name** is compared by its letters and digits alone, and by the last part of a path or address, so `Agentic Data Center`, `agentic_datacenter` and `github.com/agentic-datacenter/agentic-datacenter` are one project, and `REMORA-research` is REMORA. A person's handle is compared without `@`, spaces or capitals.
- **Owners.** The claim's owner and the run's owner are both required. A run whose owner is the claim's owner, or one of its maintainers, is not by another project. Which systems share an owner with Agentic-Datacenter is read from this repository's enrolment, whatever repository a run points at.
- **A case that is in the card more than once** is a difference: one row cannot hide another.
- **The input commit** is recorded with whether it is on a remote branch or tag (`inputs.published`); if it is not, the limitations say a reviewer may not be able to fetch it. An input must be a file at that commit: a directory or a symbolic link is refused.
- **A claim file is checked part by part.** A part of the wrong shape, a key the tool does not know at any level (`standing` included), or a bound that is not a number is refused. Dates YAML reads as dates are written as ISO 8601. The command exits 2 with a message, never with a traceback.

The record is evidence for the federation's reviewers to weigh. It is not a statement that a claim holds, and a run here is a run of a simulated facility.
