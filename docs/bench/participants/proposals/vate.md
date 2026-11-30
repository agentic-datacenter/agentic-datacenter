# VATE: a proposed capability mapping

**Proposed, not confirmed.** This page is this project's reading of VATE's Recipient Assessment API, for VATE's maintainer to confirm or correct. Nothing here is in VATE's entry (`docs/bench/participants/vate.yaml`), and nothing here is shown on the page of enrolled systems, until VATE's maintainer says it is right.

Read from: `reference/recipient-assessment/CONTRACT.md` and `vate_recipient.py` of [VATE at `7cd43f0`](https://github.com/Poke-nushi/Verifiable-Agent-Trust-Envelope/tree/7cd43f0e05916d58622298825c78b7035ae4ed72/reference/recipient-assessment), the registered version (contract `vate-recipient-assessment-api-v1`).

## Capabilities of the verification role (ADR 0062)

"Declared" is what VATE's own contract says; nothing is integrated, measured or independently verified yet.

| Capability | Proposed: declared | From VATE's contract |
| --- | --- | --- |
| Receipt linkage | native | `receipt_linkage`: supported for `receipt_pair` and `s3_observation` |
| Action binding | partial | the effective request hash of a post-execution receipt is matched to the admission; how a step is bound depends on the mapping of the records |
| Evidence integrity | partial | the S3 bundle reader's bounded inventory and digest checks; the receipt API passes bytes and reports their hashes |
| Authenticity | unsupported | `signatures_and_issuer_authority`: unsupported for both evaluators |
| Completeness | unsupported | `operation_population_coverage`: unsupported |
| Contradictory evidence | native | S3 `contradictory`; receipt `mismatch` |
| Missing evidence | native | receipt `not_assessed` (an original not supplied); S3 `insufficient`. "Not supplied never establishes that execution did not occur" |
| Replay protection | unknown | not part of the Recipient Assessment API (VATE's admission path has its own; not assessed here) |
| Outcome assessment | partial | a post-execution receipt's outcome is assessed against its admission; `independent_execution_observation`: unsupported |
| Machine-readable reports | native | one JSON response with the complete `native_result`, unchanged |

Also unsupported, by VATE's contract: `current_permission_to_execute`.

## Native outcomes, and how this project reads them

VATE's words are kept as VATE gives them, in `native_outcome` and `native`, on every case of a card. They are read as the track's verdicts only through the versioned table `adc-native-outcomes/1` (ADR 0062):

| VATE says | Read as | Note |
| --- | --- | --- |
| `matched` (receipt pair) | consistent | the two records agree under VATE's checks |
| `supported_under_local_assumptions` (S3) | cannot_tell, until confirmed | pending VATE's confirmation (question 2): until then it never counts toward a PASS; kept beside the verdict |
| `mismatch` (receipt pair) | inconsistent | |
| `contradictory` (S3) | inconsistent | |
| `not_assessed` (receipt pair) | cannot_tell | an original was not supplied |
| `insufficient` (S3) | cannot_tell | |
| `unsupported` (S3) | cannot_tell | never counted as a pass |

VATE's `requested_checks.unsupported` and its not-checked list are kept as `not_checked`, and are never counted as checked. An invocation or configuration error (exit 64, an `AssessmentError` code) is a failure of the verifier's execution, kept apart from a wrong verdict.

## What a matched pair is not

Receipt linkage is not authentication, not issuer authority, not proof of a physical effect and not permission to execute. A `matched` pair says two records agree with each other; both come here from the simulator's own, unsigned records (ADR 0061).

## For VATE's maintainer to confirm

1. Is each row of the capability table right, or should a value change?
2. Is `supported_under_local_assumptions` to be read as consistent? Until VATE's maintainer says so, it is read as cannot_tell.
3. Which evaluator should a case use: the receipt pair from `decisions.jsonl` and `outcomes.jsonl`, or an S3 bundle?
