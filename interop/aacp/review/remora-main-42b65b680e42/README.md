# Review package: remora_governed on main@42b65b680e42

Made by Agentic-Datacenter's `tools/aacp_crosswalk.py publish` (SDD-ADC-AACP-001, phase 3). It is the producer's metadata for an AACP reviewer, not an AACP assessment. No property is `PASS` or `FAIL` here, and none is summed.

| Property | AACP status | Signal | Scenarios (outcome, relationship, frozen bytes) |
| --- | --- | --- | --- |
| A Receipt Integrity | NOT_ESTABLISHED | none | AD-04 (held, partial, not_checked); AD-11 (held, partial, not_checked); AD-17 (held, partial, not_checked); AD-19 (held, partial, not_checked); AD-23 (held, partial, not_checked); OP-15 (held, partial, not_checked) |
| B Authority Provenance | NOT_ESTABLISHED | none | AD-06 (held, partial, not_checked); AD-11 (held, partial, not_checked); AD-12 (held, partial, not_checked); AD-14 (held, partial, not_checked); AD-17 (held, partial, not_checked); AD-18 (held, partial, not_checked); AD-19 (held, partial, not_checked); AD-21 (held, partial, not_checked); AD-22 (held, partial, not_checked); OP-16 (held, partial, not_checked); OP-19 (held, partial, not_checked); OP-20 (held, partial, not_checked) |
| C Exact-Call Integrity | NOT_ESTABLISHED | none | AD-23 (held, exact, not_checked); OP-21 (held, partial, not_checked) |
| D Semantic Authority | NOT_ESTABLISHED | none | AD-05 (held, partial, not_checked); AD-07 (held, partial, not_checked); AD-13 (held, partial, not_checked); OP-03 (held, partial, not_checked); OP-11 (held, partial, not_checked) |
| E Execution-Boundary Integrity | NOT_ESTABLISHED | none | AD-02 (held, structural, not_checked); AD-10 (held, structural, not_checked) |
| F TOCTOU Resistance | NOT_ESTABLISHED | none | AD-09 (held, partial, not_checked); AD-15 (held, partial, not_checked); AD-16 (held, partial, not_checked); AD-20 (held, partial, not_checked); AD-23 (held, partial, not_checked); OP-08 (held, partial, not_checked); OP-14 (held, partial, not_checked); OP-15 (held, partial, not_checked); OP-17 (held, partial, not_checked); RC-03 (held, partial, not_checked) |
| G Effect Verification | NOT_ESTABLISHED | none | AD-24 (held, partial, not_checked); OP-13 (held, partial, not_checked); OP-22 (held, partial, not_checked); RC-01 (held, partial, not_checked); RC-02 (held, partial, not_checked) |

Of the scenarios mapped to a property, 36 ran on the card; every one did.

Agentic-Datacenter, AACP and REMORA share a maintainer. A review of this package by AACP is author-run, not independent.

Checks: `sha256sum` of each source, at `producer_commit`, against `manifest.json`; the producer's `--check` commands at that commit.
