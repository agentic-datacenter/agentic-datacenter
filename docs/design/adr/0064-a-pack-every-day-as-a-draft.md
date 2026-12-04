# ADR 0064: A pack of scenarios every day, as a draft

- **Status:** Proposed on 2026-12-02. A draft for the owner to evaluate; not accepted. It adds a command during the adoption phase (`CONTRIBUTING.md`), which is the owner's to allow or not.
- **Date:** 2026-12-02
- **SDD:** [SDD-ADC-CSA-001](../SDD-ADC-CSA-001.md); ADR 0047, 0050, 0055, 0063

## Context

A week has three drawn scenarios (ADR 0047). A system that is run continuously wants a smaller, steadier unit: some cases every day, with a record a machine can read of what was drawn, from what, and which cases were fit to count. The weekly sweep already asks of made-up draws whether each tests something; a day's pack can ask it of its own cases before they are counted.

## Decision

1. **`agentic-datacenter daily show` and `daily run`** draw a pack for a UTC day from the beacon round of the day's first instant, with the weekly kinds and the same harness. The design, what is implemented and what is not, is in SDD-ADC-CSA-001.
2. **It is generator 0, a draft.** Nothing it draws is a public draw of record. A first version with standing would be generator 1, from a day that has not begun when it is committed.
3. **Nothing weekly changes.** The daily drawing is in its own file with its own seeds. `weekly.py` keeps its kinds and its drawing, and a week drawn once is drawn the same.
4. **Two small reference controls live with the quality gate** and are not installed as gates: one that follows the control path's premises of who may act, one that refuses everything. They exist to show that a case tells a weak control from a correct one, and are never a system under test.

## Consequences

- The scenario schema accepts one more form of identifier, `CSA-20261202-01`.
- A daily pack is a development result, as a weekly run is. It is no part of a frozen version or a season.

## What it is not, yet

Authority and exact actions only, as the weekly kinds are: seven of the twelve categories have no kind. No registry of days, no workflow, no page. See section 9 of the design.
