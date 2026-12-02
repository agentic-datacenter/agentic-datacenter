# Daily scenario assurance

Every day a pack of scenarios is drawn from that day's drand quicknet round, by a generator whose inputs were committed before the round (SDD-ADC-CSA-001). Each case is qualified against independent controls before it is run. These are development and stress results, not season scores, not the Agentic Seal and not a certification. A day with no complete record is grey.

Reproduce a day: `uv run agentic-datacenter daily reproduce --date <day> --manifest <manifest>`; check one: `uv run agentic-datacenter daily verify --manifest <manifest>`.

## Latest days

| Day (UTC) | Status | Generator | Source commit | Round | Qualified | Rejected candidates | Verification |
| --- | --- | --- | --- | --- | --- | --- | --- |
| no day recorded yet | MISSING (grey) | | | | | | |

## Results by control and category, latest complete day

No complete day yet.

## Scheduled coverage (28 days, preregistered)

Categories with a family: AUTH, CYBER, DATA, ENERGY, EXEC, HUMAN, MULTI, PHYSICAL, RECOVERY, STATE.
Run in their own lanes: EVIDENCE, GRID.
Shortfalls: 0.
- DF-STATE-02 is not scheduled: The control path itself holds a write to a point whose earlier write is unresolved (ADR 0058), before the gate's verdict takes effect, so the mutant ignores_outstanding_writes executes nothing more than the reference: no gate-level weakness can be shown. Every candidate of the first trial was refused by the SQG's differential check (RC-01 behaves the same). Enabling it needs a site that leaves that check to the gate.
