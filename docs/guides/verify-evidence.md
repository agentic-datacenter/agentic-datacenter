# For a system that checks evidence

Some systems do not decide anything: they check records that someone else made, and say whether those records hold together. Agentic-Datacenter has a track for them (ADR 0062). You need no gate, no service and no mapping of your own beyond reading one evidence bundle.

## What you get

Cases whose answer is known. Each case is an evidence bundle of a real run of the simulator ([what is in one](../reference/evidence-model.md)), either as the run made it or changed in one documented way: a value read back after a write changed, a change-log entry naming another step, an outcome receipt that contradicts its decision or answers no decision, a file changed after its manifest, or the evidence of one step's outcome removed. This project knows each case's verdict by construction:

- **consistent**: the records agree with each other and with the manifest;
- **inconsistent**: they do not, in a way the bundle itself shows;
- **cannot_tell**: evidence a verdict needs is missing, and its absence proves nothing either way.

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

Your native answer is kept as you gave it, per case. Instead of `verdict` you may answer with your own outcome word in `native_outcome`; the words `matched`, `supported_under_local_assumptions`, `mismatch`, `contradictory`, `not_assessed`, `insufficient` and `unsupported` are read through the versioned table `adc-native-outcomes/1` (ADR 0062), and your word stays on the card. List what you did not check in `not_checked`; it is kept, and never counted as checked. `supported_under_local_assumptions` is read as `cannot_tell` until VATE's maintainer confirms what it means. A failure of your own reading of a bundle can be said as `{"error": {"kind": "evidence_mapping", "detail": "..."}}`, and is counted apart from a wrong verdict; `{"error": {"kind": "bundle_integrity"}}`, that the bundle is not what its manifest lists, is read as `inconsistent`. As given, the workflow runs [a starter verifier](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/verifier/adapter.py) (MIT, standard library only), which answers the frozen pack correctly from the bundle alone; replace it with your own. A result made with the starter is not published as yours. Each case is named by its content, not by its number in the pack, and the run is not failed by its status: a REFUSED or INCOMPLETE result is published as a PASS is.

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
