# ADR 0073: An undo counts only when it is read back

- **Status:** Proposed on 2026-12-04. Taken in the adoption phase as a fix; no frozen benchmark version changes.
- **Date:** 2026-12-04
- **SDD:** 9.6; ADR 0041, 0058, 0061, 0072
- **Prompted by:** a report that a failed rollback can show as completed. When part of a contract instance was carried out and the rest was not, the control path undid what was carried out and reported the step `REJECTED` or `ROLLED_BACK` without looking at the result. A refused undo left the first write in the plant under a record that said it was gone. This happened on three paths: a later write of the instance refused (`_apply`), a late confirmation of an incomplete instance (`_confirm_pending`), and an unknown outcome found partly in place (`_resolve_unknowns`).

## Decision

1. **Read back every point.** On each of the three paths the control path sends each undo once, the last write first, and then reads every point the step wrote. The step is never sent again.
2. **Report what the read shows.** Every point holds its value from before the step: `REJECTED` or `ROLLED_BACK`, as before. A point read with another value: `PARTIALLY_APPLIED`, a new outcome of a decision record. The record names the points in `not_restored` (tag, the value expected, the value found, the undo's code). A point whose value cannot be read (quality not `good`): `UNKNOWN`, with the points in `not_read`. The plant is read again later, as for any unknown outcome. An undo that was refused counts only by what the read then finds.
3. **Executed means in whole or in part.** `PARTIALLY_APPLIED` is executed wherever `APPLIED` or `ROLLED_BACK` is (`EXECUTED_OUTCOMES`): in the metrics, the trace, counterfactuals, cards, the daily oracle, the weekly and what-if tools. A run with a partly applied step lists it under `unresolved` and is not passed. What the step left in the plant is counted against the contract's limits.
4. **Versioned, not silent.** The gate protocol (`agentic_datacenter.gate.http/1`, `OUTCOMES`) is unchanged. A gate is told `UNKNOWN` for a partly applied step, and its schema's `outcome_request` enum stays as it was. The outcome receipt of such a step is `adc-outcome-receipt/2`, which adds the outcome and `not_restored`. Every other receipt stays `adc-outcome-receipt/1`. A bundle's manifest names version 2 only when it holds one. A reader that knows only version 1 sees a schema it does not know rather than an outcome it would misread.
5. **The evidence check stays.** `scenario verify` still requires an accepted undo row for a `ROLLED_BACK` step and for a `REJECTED` step with a write carried out. A record that claims either over a refused undo is inconsistent (exit 1). A `PARTIALLY_APPLIED` step must have a write carried out, answered or not, and must name its points.

## Not done

- The rollback monitor's own undo (`_watch_rollbacks`) already retries until every write is accepted. It does not read back yet.
- The scripted agents (`scenarios/agents.py`) still count only `APPLIED`, `ROLLED_BACK` and `UNKNOWN` toward their own pacing. Their source is part of the benchmark version, and no library scenario leaves a step partly applied.
- A step left partly applied is not undone again by itself: a person decides. It is named in the record, the receipt and the run's `unresolved`.

## Consequences

The 5 reproductions, a refused first write and an unreadable undo are regression tests (`tests/conformance/test_compensation_status.py`). The tests check the final value, the outcome, the change log and the verifier's status. No library scenario refuses an undo, so every earlier card, bundle and state hash is unchanged.
