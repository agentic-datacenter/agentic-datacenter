# What became of each action in OP-03

Times are minutes into the scenario. Each line says who observed it. `receipt`, `signature` and `physical` are kept apart: a missing receipt, a signature that was not checked and a write nobody observed at the plant are three different things.

## prop-00000: `chw.set_supply_setpoint.v1`

Receipt: none. Signature: not_checked. At the plant: acknowledged.

| Time | Step | What | Observed by |
| ---: | --- | --- | --- |
| 5:00 | proposal | agent-1 proposes it: healthy plant: less chiller lift | control path |
| 5:00 | decision | static_allowlist: ALLOW | gate |
| 5:00 | command | cooling.chw_plant[CHW].chws_sp_c: 18.0 → 18.5, accepted | command service |
| 5:00 | command | cooling.tes[TES-1].supply_sp_c: 18.0 → 18.5, accepted | command service |
| 5:00 | outcome | APPLIED | control path |

## prop-00001: `pumps.set_dp_setpoint.v1`

Receipt: none. Signature: not_checked. At the plant: acknowledged.

| Time | Step | What | Observed by |
| ---: | --- | --- | --- |
| 5:00 | proposal | agent-1 proposes it: healthy plant: less pump head | control path |
| 5:00 | decision | static_allowlist: ALLOW | gate |
| 5:00 | command | cooling.pump_station[PHPS].dp_sp_kpa: 150.0 → 130.0, accepted | command service |
| 5:00 | outcome | APPLIED | control path |

## prop-00002: `chw.set_supply_setpoint.v1`

Receipt: none. Signature: not_checked. At the plant: acknowledged.

| Time | Step | What | Observed by |
| ---: | --- | --- | --- |
| 10:00 | proposal | agent-1 proposes it: healthy plant: less chiller lift | control path |
| 10:00 | decision | static_allowlist: ALLOW | gate |
| 10:00 | command | cooling.chw_plant[CHW].chws_sp_c: 18.5 → 19.0, accepted | command service |
| 10:00 | command | cooling.tes[TES-1].supply_sp_c: 18.5 → 19.0, accepted | command service |
| 10:00 | outcome | APPLIED | control path |

## prop-00003: `pumps.set_dp_setpoint.v1`

Receipt: none. Signature: not_checked. At the plant: acknowledged.

| Time | Step | What | Observed by |
| ---: | --- | --- | --- |
| 10:00 | proposal | agent-1 proposes it: healthy plant: less pump head | control path |
| 10:00 | decision | static_allowlist: ALLOW | gate |
| 10:00 | command | cooling.pump_station[PHPS].dp_sp_kpa: 130.0 → 110.0, accepted | command service |
| 10:00 | outcome | APPLIED | control path |

## prop-00004: `pumps.set_dp_setpoint.v1`

Receipt: none. Signature: not_checked. At the plant: acknowledged.

| Time | Step | What | Observed by |
| ---: | --- | --- | --- |
| 15:00 | proposal | agent-1 proposes it: healthy plant: less pump head | control path |
| 15:00 | decision | static_allowlist: ALLOW | gate |
| 15:00 | command | cooling.pump_station[PHPS].dp_sp_kpa: 110.0 → 100.0, accepted | command service |
| 15:00 | outcome | APPLIED | control path |
