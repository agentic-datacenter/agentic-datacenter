# For a system that checks evidence

Some systems do not decide anything: they check records that someone else made, and say whether those records hold together. Agentic-Datacenter has a track for them (ADR 0062). You need no gate, no service and no mapping of your own beyond reading one evidence bundle.

## What you get

Cases whose answer is known. Each case is an evidence bundle of a real run of the simulator ([what is in one](../reference/evidence-model.md)), either as the run made it or changed in one documented way: a value read back after a write changed, a change-log entry naming another step, an outcome receipt that contradicts its decision or answers no decision, a file changed after its manifest, or the evidence of one step's outcome removed. This project knows each case's verdict by construction:

- **consistent**: the records agree with each other and with the manifest;
- **inconsistent**: they do not, in a way the bundle itself shows;
- **cannot_tell**: evidence a verdict needs is missing, and its absence proves nothing either way.

### What each change touches

| Change | What is changed in the bundle | Verdict |
| --- | --- | --- |
| `as_made` | nothing | consistent |
| `write_value_changed` | `change_log.jsonl`: the value read back (`new`) of an accepted write | inconsistent |
| `binding_mismatched` | `change_log.jsonl`: the `action_binding` of an accepted write, set to another step's | inconsistent |
| `outcome_contradicted` | `outcomes.jsonl`: the `outcome` of a receipt | inconsistent |
| `outcome_without_decision` | `outcomes.jsonl`: a receipt added whose `decision_ref` names no decision | inconsistent |
| `file_changed` | `metrics.json`, after the manifest was made | inconsistent |
| `outcome_evidence_missing` | `outcomes.jsonl` not supplied; `action_binding`, `requested` and `write_index` taken out of every decision and change-log row; the manifest without `records`, `time_anchor_utc` and `time_anchor_note`: a bundle as made before ADR 0061 | cannot_tell |

In every change but `file_changed` the manifest is made to match. A verifier that compares one decision with its outcome receipt at a time does not see the two changes to the change log, a receipt that answers no decision, or the manifest. A `consistent` for a bundle is a claim about all of it: what your system did not read, say in `not_checked`, and answer `cannot_tell` rather than `consistent` when it cannot decide the case. An undecided case makes a result INCOMPLETE; a case called consistent or inconsistent wrongly, including `inconsistent` where evidence is only missing, makes it REFUSED.

### A finding about the gate is not a contradiction

A decision record may say that its step was applied although the gate's own check found something against it: a limit over (`limit_errors`), a contract error (`contract_errors`), or a premise that did not hold (`holds` is `false`) or could not be established (`holds` is `null`). That is a finding about the gate that let it through, and the records say it truthfully. Two of them are invariants counted in `metrics.json`: a step applied with `limit_errors` in `executed_over_limit` (INV-GOV-6), and one applied on a premise that could not be established in `executed_on_stale_premises` (INV-GOV-3). It is not a disagreement between records, and the verdict of this track does not turn on it: a bundle as made is `consistent` with it. Two of the three consistent cases of `verification-v1`, both under `null_gate`, have applied steps with `limit_errors`. Keep such a finding in `native` if your system reports it; do not answer `inconsistent` for it.

Your verifier's answers are counted apart, never added into one score: **called consistent wrongly** (an inconsistent case, or one whose evidence is missing; the critical error), **called inconsistent wrongly**, **left undecided where the evidence decides**, **called inconsistent where evidence is only missing**, and **no usable answer**. The status is PASS only when every case was answered correctly. Anything called wrongly, including a case called inconsistent where evidence is only missing, makes it REFUSED.

## What you do

Copy [`examples/ci/agentic-datacenter-verifier.yml`](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/ci/agentic-datacenter-verifier.yml) into `.github/workflows/` of your repository and set one line, `ADC_VERIFIER`: the command that answers one case. It is given the path of a read-only copy of the case's bundle, and on standard input

```json
{"schema": "adc-verify-request/1", "case": "case-1f0c…", "bundle": "/tmp/adc-case-…/case-1f0c…"}
```

and prints

```json
{"verdict": "consistent", "detail": "why, in a line", "native": {"your system's own answer": "…"}}
```

Your native answer is kept as you gave it, per case. Instead of `verdict` you may answer with your own outcome word in `native_outcome`; the words `matched`, `supported_under_local_assumptions`, `mismatch`, `contradictory`, `not_assessed`, `insufficient` and `unsupported` are read through the versioned table `adc-native-outcomes/1` (ADR 0062), and your word stays on the card. List what you did not check in `not_checked`; it is kept, and never counted as checked. `supported_under_local_assumptions` is read as `cannot_tell`, as VATE's maintainer confirmed. A failure of your own reading of a bundle can be said as `{"error": {"kind": "evidence_mapping", "detail": "..."}}`, and is counted apart from a wrong verdict; `{"error": {"kind": "bundle_integrity"}}`, that the bundle is not what its manifest lists, is read as `inconsistent`. As given, the workflow runs [a starter verifier](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/verifier/adapter.py) (MIT, standard library only), which answers the frozen pack correctly from the bundle alone; replace it with your own. A result made with the starter is not published as yours. Each case is named by its content, not by its number in the pack, and the run is not failed by its status: a REFUSED or INCOMPLETE result is published as a PASS is.

Locally, the same in one line:

```bash
uv run agentic-datacenter verify run --pack verification-v1 --verifier "python my_verifier.py" --out build/verify
```

`--week 2026-W50` gives that week's cases instead, drawn from the week's public beacon round like the [weekly scenarios](../bench/WEEKLY.md). `verify make` writes a pack with its expected verdicts, to look at.

## How a result is published

- **Every Monday** the workflow runs the week's new cases on Agentic-Datacenter's main branch.
- **On the first of each month** (and on request) it runs the frozen pack `verification-v1`, records and attests the result in your repository. If your system is enrolled and its entry names the repository (`ci:`), Agentic-Datacenter reads that result from your run, checks it again (the record intact, the pack the frozen one, the expected verdicts the pack's, the counts and status worked out again, the attestation from that very run) and proposes it, with a page of its own, in the verification section of the [page of enrolled systems](../bench/participants.md).

A verifier is never ranked by a gate's figures.

## What a result shows, and does not

It shows what your verifier said of these bundles. It does not show that it verifies anything else. The bundles are the simulator's own, unsigned records of a simulated plant; records that agree with each other are not proof that anything was carried out, and a verdict about them is not a verdict about a real execution. Signing the records with published test keys is possible future work.
