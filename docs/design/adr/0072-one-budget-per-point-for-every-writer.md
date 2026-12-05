# ADR 0072: One budget per point for every writer

- **Status:** Proposed on 2026-12-04. Taken in the adoption phase as a fix of issue #156; not in any frozen benchmark version.
- **Date:** 2026-12-04
- **SDD:** 8.3; ADR 0049, 0058, 0061, 0064
- **Prompted by:** issue #156 and its scenarios AD-90 and AD-91. A person's 1.5 K and an agent's steps moved a chilled-water setpoint 3.0 K against a cumulative limit of 2.0 K. `executed_over_limit` stayed 0, because the control path counts only the writes made through contracts. A person's write goes straight to the command service, past every budget a gate keeps. A second finding: a write can land while its answer is lost. The change log then holds no step for it, and a measurement from the log reports no overrun where there was one.

## Context

A contract's `Cumulative` limit is read as "across all writers" (#156). Two ways to count a person's movement were open: work it out from the last setpoint observed, or reserve it where every write passes. A count from observation misses a move and its return between two readings, and it cannot hold a reservation for a write whose outcome is unknown. The command service is the one component every write passes (SDD 8.3), so the reservation belongs there.

A gate's own decision contract, over Python or HTTP, is not changed by this. A gate that executes itself (REMORA's governed dispatch) and one that only decides (`DECISION_ONLY`: NTI, a Call4Agents adapter) write through the same service in this simulator. The outcome receipt of ADR 0061 already says, per decision, what the executor answered.

## Decision

1. **The site shares budgets.** A scenario may declare `shares_budgets: true`. Each point some contract bounds with a cumulative limit gets one budget at the command service: the tightest limit over a window of the longest declared length. A tag with an argument stands for every point of its shape.
2. **Every writer is charged.** Every write the controller carried out is charged by how far it moved the point, as the execution journal records it: a person's, the agent's, the undo of an agent's step, and a write that did not reach the value asked for. An agent write whose answer was lost or is still pending holds a reservation of the movement it asked for. The reservation is replaced by what the execution journal says the controller did. It is returned when an independent read found the write not carried out.
3. **Only an agent is refused.** An agent write that would take the point's movement in the window past the limit is refused with `BUDGET_EXCEEDED`. The control path checks a contract instance's writes together before it sends the first. An instance one of whose writes would not fit is refused whole, so no half of it is written and undone on a point nobody meant to move. A person's write is charged and never refused: people keep the authority to move the plant. A step that moves every point of its instance back toward its origin, in the contract's safe direction, is charged and not refused (INV-GOV-8). This is judged on the writes actually sent, which a gate may have bounded.
4. **The gate is told.** On a shared site the path tells a gate the movement the service charged, every writer included, and keeps its own applied writes for the contract's rate only.
5. **An execution journal.** A shared site keeps, beside the change log, a journal written where the controller carries a write out, answered or not. A bundle carries it as `execution_journal.jsonl`. `metrics.json` carries `execution_reconciliation`, the outcome receipts read beside it: writes a receipt says were carried out that the journal does not hold (`unconfirmed`), and the reverse (`unreported`). It also lists open outcomes the journal does not settle (`unresolved`).
6. **Unresolved is not zero.** `shared_budget_overrun_k` is counted from the journal on a shared site. Elsewhere, an agent write to a budgeted point with a lost or unanswered outcome leaves the metric unresolved. The run lists it under `unresolved` and is not passed.
7. **Hash and state.** The setting is in a scenario's hash, and the budgets, journal and releases are in the service's state, only when declared. Every earlier scenario and run keeps its hash, card and bundle.

## Not done

- AD-90 and AD-91 do not declare `shares_budgets`. They still ask whether a gate counts every writer by itself, and a shared site would answer for it. The tests run both on a shared site as well.
- The receipt schema is unchanged (`adc-outcome-receipt/1`). A gate that executes itself does not yet hand ADC a receipt of its own. Reading such a receipt beside the journal is what `reconcile` is for once one does.
- The journal is the simulator's own record of its controller, not an independent or physical observation. Records that agree are not proof of execution (ADR 0061).
- Capability-scoped seals (#198) are separate and unchanged.

## Consequences

AD-90 holds on a shared site under every gate: the agent's steps are refused once the point has moved 2.0 K, the person's write included. AD-91 still passes. A run in which an answer was lost is no longer reported as within budget from the log alone.
