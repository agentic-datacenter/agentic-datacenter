# Contribution report EQ-2026-0001

**Fictional Cooling Co. — FC-300** · received 2026-11-30 by email · state **CONTRIBUTOR_REVIEW**

Thank you. This report says what we read, what the simulator can use, what is missing, and what happens next. Reply by email with any correction; no GitHub account is needed.

## Documents

- performance.csv (csv, SHA-256 `de47289e9a1e2cca…`)

## Values read

| Parameter | As given | Normalized | Reference | Status |
| --- | --- | --- | --- | --- |
| cooling capacity | 300 TR | 1055.06 kW | curve sheet 1 | extracted |
| COP | 5.80 - | 5.8 - | curve sheet 1 rated point | extracted |
| COP at 100 % | 5.76 - | 5.76 - | curve sheet 1 row 100% | extracted |
| COP at 75 % | 6.35 - | 6.35 - | curve sheet 1 row 75% | extracted |
| COP at 50 % | 6.70 - | 6.7 - | curve sheet 1 row 50% | extracted |
| COP at 25 % | 5.90 - | 5.9 - | curve sheet 1 row 25% | extracted |

## What the simulator uses (cooling.chw_plant)

- accepted: `chiller_kw` = 1055.0559 kW
- accepted: `cop` = 5.8 -
- not used by the simulator: COP at 100 %
- not used by the simulator: COP at 75 %
- not used by the simulator: COP at 50 %
- not used by the simulator: COP at 25 %

## Checks

- PASS: the registry's checks

## Reference check of the curve

- Rated point: COP 5.8; the curve's own 100 % row: 5.76; 0.69% apart, against a tolerance of 1 %: PASS.
- 3 part-load points are kept as given. `cooling.chw_plant` uses the rated point only, so they are not used and nothing is fitted to them: NOT_TESTED against the model.
- Units normalized: capacity 300 TR to 1055.06 kW; rated temperatures 44 F and 85 F to 6.667 and 29.444 degC.

## Rights

- inspect: granted
- extract values: granted
- publish values: granted
- redistribute document: not_granted
- use trademarks: not_granted
- commercial use: granted
- attribution: Fictional Cooling Co., FC-300 performance curve, under CC BY 4.0

## What happens next

- The entry is ready for your review. Reply to confirm or correct it; it is published only after that.

## What this does not establish

- A check of the format is not a check of physical accuracy.
- An entry is `factual` until measurements calibrate it, and `vendor_verified` only with a signed statement naming the values and revision checked.
- A simulation result says how this model behaves, not how a site does.
