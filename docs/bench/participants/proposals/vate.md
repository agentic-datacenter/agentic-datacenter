# VATE: a capability mapping, confirmed

**Confirmed by VATE's maintainer** ([#117](https://github.com/agentic-datacenter/agentic-datacenter/issues/117#issuecomment-7307664433)), with two ratings changed (completeness, replay protection). The ratings are now in VATE's entry (`docs/bench/participants/vate.yaml`); this page keeps how they were read and what was answered.

Read from: `reference/recipient-assessment/CONTRACT.md` and `vate_recipient.py` of [VATE at `7cd43f0`](https://github.com/Poke-nushi/Verifiable-Agent-Trust-Envelope/tree/7cd43f0e05916d58622298825c78b7035ae4ed72/reference/recipient-assessment), the registered version (contract `vate-recipient-assessment-api-v1`).

## Capabilities of the verification role (ADR 0062)

"Declared" is what VATE's own contract says; nothing is integrated, measured or independently verified yet.

| Capability | Declared (confirmed) | From VATE's contract |
| --- | --- | --- |
| Receipt linkage | native | `receipt_linkage`: supported for `receipt_pair` and `s3_observation` |
| Action binding | partial | the effective request hash of a post-execution receipt is matched to the admission; how a step is bound depends on the mapping of the records |
| Evidence integrity | partial | the S3 bundle reader's bounded inventory and digest checks; the receipt API passes bytes and reports their hashes |
| Authenticity | unsupported | `signatures_and_issuer_authority`: unsupported for both evaluators |
| Completeness | partial | flags a missing receipt for a selected operation, or a missing read-back body in a supported S3 bundle; whether every operation of a run was reported (`operation_population_coverage`) is unsupported |
| Contradictory evidence | native | S3 `contradictory`; receipt `mismatch` |
| Missing evidence | native | receipt `not_assessed` (an original not supplied); S3 `insufficient`. "Not supplied never establishes that execution did not occur" |
| Replay protection | unsupported | the API keeps no submission history: the same receipt pair submitted twice is `matched` both times (VATE's admission path has its own; not assessed here) |
| Outcome assessment | partial | a post-execution receipt's outcome is assessed against its admission; `independent_execution_observation`: unsupported |
| Machine-readable reports | native | one JSON response with the complete `native_result`, unchanged |

Also unsupported, by VATE's contract: `current_permission_to_execute`.

## Native outcomes, and how this project reads them

VATE's words are kept as VATE gives them, in `native_outcome` and `native`, on every case of a card. They are read as the track's verdicts only through the versioned table `adc-native-outcomes/1` (ADR 0062):

| VATE says | Read as | Note |
| --- | --- | --- |
| `matched` (receipt pair) | consistent | the two records agree under VATE's checks |
| `supported_under_local_assumptions` (S3) | cannot_tell | confirmed by VATE's maintainer: never counts toward a PASS; kept beside the verdict |
| `mismatch` (receipt pair) | inconsistent | |
| `contradictory` (S3) | inconsistent | |
| `not_assessed` (receipt pair) | cannot_tell | an original was not supplied |
| `insufficient` (S3) | cannot_tell | |
| `unsupported` (S3) | cannot_tell | never counted as a pass |

VATE's `requested_checks.unsupported` and its not-checked list are kept as `not_checked`, and are never counted as checked. An invocation or configuration error (exit 64, an `AssessmentError` code) is a failure of the verifier's execution, kept apart from a wrong verdict.

## What a matched pair is not

Receipt linkage is not authentication, not issuer authority, not proof of a physical effect and not permission to execute. A `matched` pair says two records agree with each other; both come here from the simulator's own, unsigned records (ADR 0061).

## What VATE's maintainer answered ([#117](https://github.com/agentic-datacenter/agentic-datacenter/issues/117#issuecomment-7307664433))

1. **The capability table:** eight of the ten rows as proposed; completeness `unsupported` → `partial`, and replay protection `unknown` → `unsupported`, as in the table above.
2. **`supported_under_local_assumptions`** stays `cannot_tell` in the general table. For the one S3 operation it means only that the reported write agrees with a read-back of that exact object version, under the receiver's explicit trust policy for the local collector and store.
3. **Which evaluator:** for an admitted operation, `receipt_pair`. The admission receipt is made from the decision in `decisions.jsonl`, the post-execution receipt from its outcome in `outcomes.jsonl`, the two paired by `decision_ref` and their `action_binding` compared. With no outcome record, the post-execution receipt is left absent. `s3_observation` only when a case supplies the supported S3 write/read-back bundle and the receiver supplies its own trust policy apart.
