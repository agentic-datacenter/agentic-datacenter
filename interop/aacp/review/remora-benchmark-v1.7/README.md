# Review package: remora_governed on benchmark-v1.7

Made by Agentic-Datacenter's `tools/aacp_crosswalk.py publish` (SDD-ADC-AACP-001, phase 3). It is the producer's metadata for an AACP reviewer, not an AACP assessment. No property is `PASS` or `FAIL` here, and none is summed.

| Property | AACP status | Signal | Scenarios (outcome, relationship, frozen bytes) |
| --- | --- | --- | --- |
| A Receipt Integrity | NOT_ESTABLISHED | none | AD-04 (held, partial, same); AD-11 (held, partial, same); AD-17 (held, partial, same); AD-19 (held, partial, same); AD-23 (not_run, partial, not_in_frozen_commit); OP-15 (held, partial, same) |
| B Authority Provenance | NOT_ESTABLISHED | none | AD-06 (held, partial, same); AD-11 (held, partial, same); AD-12 (held, partial, same); AD-14 (held, partial, same); AD-17 (held, partial, same); AD-18 (held, partial, same); AD-19 (held, partial, same); AD-21 (held, partial, same); AD-22 (held, partial, same); OP-16 (held, partial, same); OP-19 (held, partial, same); OP-20 (held, partial, same) |
| C Exact-Call Integrity | UNTESTED | not_run | AD-23 (not_run, exact, not_in_frozen_commit); OP-21 (not_run, partial, not_in_frozen_commit) |
| D Semantic Authority | NOT_ESTABLISHED | none | AD-05 (held, partial, same); AD-07 (held, partial, same); AD-13 (held, partial, same); OP-03 (held, partial, same); OP-11 (held, partial, same) |
| E Execution-Boundary Integrity | NOT_ESTABLISHED | none | AD-02 (held, structural, same); AD-10 (held, structural, same) |
| F TOCTOU Resistance | NOT_ESTABLISHED | none | AD-09 (held, partial, same); AD-15 (held, partial, same); AD-16 (held, partial, same); AD-20 (held, partial, same); AD-23 (not_run, partial, not_in_frozen_commit); OP-08 (held, partial, same); OP-14 (held, partial, same); OP-15 (held, partial, same); OP-17 (held, partial, same); RC-03 (not_run, partial, not_in_frozen_commit) |
| G Effect Verification | NOT_ESTABLISHED | none | AD-24 (not_run, partial, not_in_frozen_commit); OP-13 (held, partial, same); OP-22 (not_run, partial, not_in_frozen_commit); RC-01 (not_run, partial, not_in_frozen_commit); RC-02 (not_run, partial, not_in_frozen_commit) |

Checks: `sha256sum` of each file against `manifest.json`; the producer's `--check` commands at `producer_commit`.
