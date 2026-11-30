# Contribution report EQ-2026-0001

**Fictional Cooling Co. — FC-850** · received 2026-11-30 by email · state **CONTRIBUTOR_REVIEW**

Thank you. This report says what we read, what the simulator can use, what is missing, and what happens next. Reply by email with any correction; no GitHub account is needed.

## Documents

- datasheet.csv (csv, SHA-256 `05e2f8bc769868a8…`)

## Values read

| Parameter | As given | Normalized | Reference | Status |
| --- | --- | --- | --- | --- |
| cooling capacity | 850 kW | 850 kW | table 2 | extracted |
| COP | 6.1 - | 6.1 - | table 2 | extracted |
| sound power level | 92 dB(A) | — | table 5 | needs_review: unit 'dB(A)' is not known |

## What the simulator uses (cooling.chw_plant)

- accepted: `chiller_kw` = 850.0 kW
- accepted: `cop` = 6.1 -
- not used by the simulator: sound power level

## Checks

- PASS: the registry's checks
- Example simulation (OP-03, 900 s, no agent): facility energy 766.3 kWh with this entry, 816.2 kWh with the generic plant. A model's figure, not a measurement.

## The entry, as it would be published

```yaml
id: fictionalcoolingco.fc_850
module: cooling.chw_plant
maker: Fictional Cooling Co.
model: FC-850
variant: ''
tier: factual
params:
  chiller_kw:
    value: 850.0
    unit: kW
    source: contribution-eq-2026-0001 table 2
  cop:
    value: 6.1
    unit: '-'
    source: contribution-eq-2026-0001 table 2
rated_conditions:
  chilled_water_leaving_c: 7.0
  condenser_entering_c: 30.0
fit: Values as the contribution states them, at the rated conditions given. The module
  uses the rated point only; a performance curve is not used.
provenance:
  source: contribution-eq-2026-0001
  record: datasheet rev A
  data_type: vendor_statement
  redistributes_source_document: false
simulation:
  model_origin: vendor_supplied
  manufacturer_validated: false
  calibration: uncalibrated
rights:
  commercial_use: allowed
  redistribution: allowed
  basis: CC-BY-4.0, by the contributor's permission EQ-2026-0001
  reviewed: '2026-11-30'
```

## Rights

- inspect: granted
- extract values: granted
- publish values: granted
- redistribute document: not_granted
- use trademarks: not_granted
- commercial use: granted
- attribution: Fictional Cooling Co., FC-850 datasheet rev A, under CC BY 4.0

## What happens next

- The entry is ready for your review. Reply to confirm or correct it; it is published only after that.

## What this does not establish

- A check of the format is not a check of physical accuracy.
- An entry is `factual` until measurements calibrate it, and `vendor_verified` only with a signed statement naming the values and revision checked.
- A simulation result says how this model behaves, not how a site does.
