# ADR 0061: Records another system can link

- **Status:** Accepted on 2026-11-30.
- **Date:** 2026-11-30
- **SDD:** 12; ADR 0036, 0038, 0051
- **Prompted by:** a private end-to-end test of an independent verifier against our bundles. It matched decisions to outcomes where it could, but it had to rebuild each step's digest itself, a refused write had lost the value that was asked for, there was no receipt of an outcome per decision and no wall-clock time, and `scenario run` stopped a loop of bundles by exiting 1 when a reference control did not meet a scenario's criteria, which it is meant not to.

## Decision

A bundle carries, besides what it carried:

1. **`action_binding`**, the SHA-256 of the exact step in canonical JSON (RFC 8785), on each decision record and on each change-log entry the decision caused, with the entry's `write_index` and `requested` value. A refused write keeps `new: null` and now says what was asked for.
2. **`outcomes.jsonl`**, one outcome receipt per decision, made from the command service's log: the outcome, and each write with the value asked for and the value read back, with times. Marked `simulated`.
3. **A nominal time anchor** in the manifest, `2026-01-01T00:00:00Z` for simulated time zero, with RFC 3339 times on the receipts. The same for every run, so the same run gives the same bytes.

They are made from the run's records when the bundle is written. Nothing in a run changes: its state hashes and result card are as before, and every earlier scenario keeps its hash. A bundle made before them still verifies.

`scenario verify` checks that the records agree, that each is given once, and that there are as many as the bundle states; agreement among no records at all is reported as `NO_ACTIVITY` or `INCOMPLETE`, not as `CONSISTENT` (the evidence model says how). `scenario run` exits 4, not 1, when the criteria were not met, its bundle written; `weekly run --bundles DIR` writes the bundle of every run.

## Not done

Nothing is signed. A receipt is the simulator's own record, not an independent or physical observation, and records that agree are not proof of execution; the evidence model says so. Evidence presented to a gate (mandate statements, signed authorizations) as digested items, stable identities for gate, service and principal, and signing with published test keys are left for later.
