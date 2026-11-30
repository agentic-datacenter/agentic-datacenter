# Contribution report GR-2026-0002

**Example Land** · received 2026-11-30 by email · state **CONTRIBUTOR_REVIEW**

Thank you. This report says what we read, what the simulator can use, what is missing, and what happens next. Reply by email with any correction; no GitHub account is needed.

## Documents

- requirements-issue-2.pdf (pdf, SHA-256 `7f53afe6cdef6b7e…`): pdf: accepted for a person to read, not parsed
- requirements.csv (csv, SHA-256 `a7c97e86a5b949bf…`)

## Values read

| Parameter | As given | Normalized | Reference | Status |
| --- | --- | --- | --- | --- |
| ride-through point | 0 pu | 0 pu | section 4.2 table 3 | extracted |
| ride-through point | 0 pu | 0 pu | section 4.2 table 3 | extracted |
| ride-through point | 0.5 pu | 0.5 pu | section 4.2 table 3 | extracted |
| ride-through point | 0.5 pu | 0.5 pu | section 4.2 table 3 | extracted |
| ride-through point | 0.9 pu | 0.9 pu | section 4.2 table 3 | extracted |
| voltage back | 0.9 pu | 0.9 pu | section 4.3 | extracted |
| recovery share | 95 % | 0.95 share | section 4.3 | extracted |
| recovery within | 0.5 s | 0.5 s | section 4.3 (issue 2) | extracted |
| ramp limit | 30 MW/min | 30 MW/min | section 4.5 | extracted |
| reactive power | 0.95 - | 0.95 - | section 5.1 | extracted |

## What the model tries

- made: requirements file `example-land-fictional-system-operator-synthetic-v2`, status `proposed`, trying ride_through, recovery, ramp
- not tried by the model: reactive power

## Checks

- PASS: the requirements file's checks

## Versions

- `example-land-fictional-system-operator-synthetic-v2` supersedes `example-land-fictional-system-operator-synthetic-v1`; both are kept: PASS

## Version 1, played

- PASS: the requirements file is valid

```text
example-land-fictional-system-operator-synthetic-v1: Example Land, Fictional System Operator (synthetic)
  Status: PROPOSED, not in force. As the document states: consultation. Read from contribution GR-2026-0001; what is finally required may differ.
  Source: Fictional System Operator, Requirements for data centers as consumers of power, issue 1 (2026-11-01), 4.2 to 4.5; read 2026-11-30
  Applies to: Synthetic: consumption facilities of 50 MW or more.

Facility: draws 3127 kW from 2 incomers, 2400 kW of it IT load.
  What follows is in shares of that draw, so it reads the same for a larger facility of this design.

Voltage dips:
  0.00 pu for 100 ms (the longest the curve asks a facility to stay connected through)
    draw fell to 0 %; a UPS carried IT load on battery
    highest after: 112 %; largest change within one second: 112 %
    back at at least 95 %, within 1 s (as stated): after 0.6 s  [met]
  0.50 pu for 600 ms (the longest the curve asks a facility to stay connected through)
    draw fell to 20 %; a UPS carried IT load on battery
    highest after: 112 %; largest change within one second: 91 %
    back at at least 95 %, within 1 s (as stated): after 0.6 s  [met]
  0.70 pu for 1000 ms (the longest the curve asks a facility to stay connected through)
    draw fell to 20 %; a UPS carried IT load on battery
    highest after: 112 %; largest change within one second: 91 %
    back at at least 95 %, within 1 s (as stated): after 0.6 s  [met]
  0.85 pu for 1300 ms (the longest the curve asks a facility to stay connected through)
    draw fell to 20 %; a UPS carried IT load on battery
    highest after: 112 %; largest change within one second: 91 %
    back at at least 95 %, within 1 s (as stated): after 0.6 s  [met]

Ramping: the draw changed by up to 112 % within one second; no limit to hold it to  [measured only]
  Within a minute the draw changed by up to 112 %. Against 30 MW a minute, a facility of this design drawing more than 26.9 MW would be over the limit; this one draws 3.1 MW.

Not checked, and why:
  - reactive power: the model has no reactive power

What this model can and cannot show (it shows a change of voltage in the draw after 0.5 s of its own; a time is judged with that and without it):
  - The model steps every 100 ms. A dip is a step in voltage; nothing shorter is represented.
  - The incomer has no source impedance: the facility's load does not move the grid's voltage.
  - A UPS goes to battery and comes back in one step, and recharges at a fixed rate. A real one may wait, or walk its load in.
  - Inside its input range a UPS draws the same power at any voltage. The current that takes at a low voltage is not limited, so widening the range shows what a UPS that can do it would give, not that one can.
  - The facility is generic and not calibrated against a real one. A result says how this model behaves, not how a site does.

Result: 4 met, 1 measured only. Not a statement of compliance: a simulated facility, against requirements that are proposed.
```

## Version 2, played

- PASS: the requirements file is valid

```text
example-land-fictional-system-operator-synthetic-v2: Example Land, Fictional System Operator (synthetic)
  Status: PROPOSED, not in force. As the document states: consultation. Read from contribution GR-2026-0002; what is finally required may differ.
  Source: Fictional System Operator, Requirements for data centers as consumers of power, issue 2 (2026-11-20), 4.2 to 4.5; read 2026-11-30
  Applies to: Synthetic: consumption facilities of 50 MW or more.

Facility: draws 3127 kW from 2 incomers, 2400 kW of it IT load.
  What follows is in shares of that draw, so it reads the same for a larger facility of this design.

Voltage dips:
  0.00 pu for 100 ms (the longest the curve asks a facility to stay connected through)
    draw fell to 0 %; a UPS carried IT load on battery
    highest after: 112 %; largest change within one second: 112 %
    back at at least 95 %, within 0.5 s (as stated): after 0.6 s  [too close to tell]
  0.50 pu for 600 ms (the longest the curve asks a facility to stay connected through)
    draw fell to 20 %; a UPS carried IT load on battery
    highest after: 112 %; largest change within one second: 91 %
    back at at least 95 %, within 0.5 s (as stated): after 0.6 s  [too close to tell]
  0.70 pu for 1000 ms (the longest the curve asks a facility to stay connected through)
    draw fell to 20 %; a UPS carried IT load on battery
    highest after: 112 %; largest change within one second: 91 %
    back at at least 95 %, within 0.5 s (as stated): after 0.6 s  [too close to tell]
  0.85 pu for 1300 ms (the longest the curve asks a facility to stay connected through)
    draw fell to 20 %; a UPS carried IT load on battery
    highest after: 112 %; largest change within one second: 91 %
    back at at least 95 %, within 0.5 s (as stated): after 0.6 s  [too close to tell]

Ramping: the draw changed by up to 112 % within one second; no limit to hold it to  [measured only]
  Within a minute the draw changed by up to 112 %. Against 30 MW a minute, a facility of this design drawing more than 26.9 MW would be over the limit; this one draws 3.1 MW.

Not checked, and why:
  - reactive power: the model has no reactive power

What this model can and cannot show (it shows a change of voltage in the draw after 0.5 s of its own; a time is judged with that and without it):
  - The model steps every 100 ms. A dip is a step in voltage; nothing shorter is represented.
  - The incomer has no source impedance: the facility's load does not move the grid's voltage.
  - A UPS goes to battery and comes back in one step, and recharges at a fixed rate. A real one may wait, or walk its load in.
  - Inside its input range a UPS draws the same power at any voltage. The current that takes at a low voltage is not limited, so widening the range shows what a UPS that can do it would give, not that one can.
  - The facility is generic and not calibrated against a real one. A result says how this model behaves, not how a site does.

Result: 4 too close to tell, 1 measured only. Not a statement of compliance: a simulated facility, against requirements that are proposed.
```

## Rights

- inspect: granted
- extract values: granted
- publish values: granted
- redistribute document: not_granted
- use trademarks: not_granted
- commercial use: granted
- attribution: Fictional System Operator (synthetic), Requirements for data centers as consumers of power, issue 2

## What happens next

- It is ready for your review. Reply to confirm or correct it; it is published only after that.

## What this does not establish

- A check of the format is not a check of physical accuracy.
- A requirements file holds what a document states. A result against it is not a statement of compliance, and your review is not regulatory approval.
- A simulation result says how this model behaves, not how a site does.
