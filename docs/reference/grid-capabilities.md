# What the simulator can try of grid requirements

Written by `tools/onboarding_pages.py` from a table kept by hand there; a test checks that every key and scenario it names exists in the code. The simulator has no grid that responds to a facility: a result says how a simulated facility behaves against a stated requirement, never that a grid stays stable, and never compliance. Any document is welcome for review: what is not implemented is kept for when it is.

## Connection requirements

| Capability | Status | Tried by | Data needed | Limit |
| --- | --- | --- | --- | --- |
| Voltage ride-through | Implemented | key `ride_through` | curve of pu against ms | a dip is a step every 100 ms; the incomer has no source impedance |
| Frequency ride-through | Not implemented | — | frequency against time | the model has no grid frequency to ride through |
| Continuous operating ranges | Partially implemented | key `continuous` | low and high pu | voltage only; no frequency range |
| Load recovery | Implemented | key `recovery` | share of the draw, time, voltage at which it is counted | a UPS returns in one step |
| Active power ramp rates | Implemented | key `ramp`; scenario GR-02 | MW/min or %/s | measured on the generic facility |
| Maximum load steps | Partially implemented | key `ramp.max_step_mw` | MW | kept in the file and not yet tried |
| Reconnection conditions | Not implemented | — | conditions and delays | not modelled |
| Reactive power | Not implemented | — | Q range against P or V | the model has no reactive power |
| Power factor | Not implemented | — | power factor range | the model has no reactive power |
| Protection behaviour | Not implemented | — | protection settings classes | grid-side protection is not modelled |

## Flexibility

| Capability | Status | Tried by | Data needed | Limit |
| --- | --- | --- | --- | --- |
| Demand response and workload curtailment | Experimental | contract `it.set_workload_ceiling.v1`; scenarios GR-01 to GR-03 | a ceiling and when it applies | a governance test, not a market or grid model |
| Emergency load reduction | Experimental | contract `it.set_workload_ceiling.v1` | the reduction asked and how fast | the grid does not respond to it |
| Load restoration | Experimental | scenario GR-03 | conditions for restoring load | restoration is judged against the voltage being back, nothing more |
| Scheduled consumption limits and dynamic power envelopes | Not implemented | — | the envelope against time | not modelled |
| Battery charging constraints | Not implemented | — | charging limits | a UPS recharges at a fixed rate |
| Availability and activation periods | Not implemented | — | periods and notice | not modelled |

## Energy markets

| Capability | Status | Tried by | Data needed | Limit |
| --- | --- | --- | --- | --- |
| Day-ahead, intraday and imbalance prices | Partially implemented | the what-if tool takes an energy price per kWh | a price series from the requester | never assumed; not in grid checks |
| Congestion signals, grid tariffs, flexibility activation | Not implemented | — | the signal | not modelled |
| Carbon intensity | Not implemented | — | intensity against time | not modelled |

## Dynamic grid behaviour

| Capability | Status | Tried by | Data needed | Limit |
| --- | --- | --- | --- | --- |
| Frequency response | Not implemented | key `low_frequency` is kept as a threshold only | response curve | the grid's frequency does not respond to the facility |
| Voltage response, oscillations | Not implemented | — | — | the incomer has no source impedance; the grid does not respond |
| Load synchronization and simultaneous recovery | Partially implemented | key `recovery` | share and time | one facility's own swing after a dip; not several facilities |
| Grid-forming and grid-following behaviour | Not implemented | — | — | converters are not modelled |
| Active and reactive power interactions | Not implemented | — | — | no reactive power |
