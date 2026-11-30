# Onboarding of makers and grid actors: gap analysis

The state of `main` at `668db09` (2026-11-30), before ADR 0059, against the owner's briefs for equipment makers and grid actors.

## What already worked

- **The equipment registry** (`equipment/`, ADR 0034): entries with tier (`factual`, `calibrated`, `vendor_verified`), provenance, rights (commercial use and redistribution must be allowed), sources pinned by commit or a maker's own under CC BY 4.0; `agentic-datacenter equipment check` checks an entry and tries it in the generic facility; `tools/equipment_modelica.py` makes entries from the Modelica Buildings Library with a line cited for every value; a conformance test holds all of it.
- **Facilities** (ADR 0033): a bundle names `registry:<id>`; values are read only from the registry.
- **Calibration** (`docs/calibration/`): how measured data can be contributed, privately.
- **Grid requirements** (ADR 0044, 0045): five files in `grid/` with source, status (`proposed`, `recommended`, `in_force`) and only values read from the document; `grid check`, `grid contracts`, `grid run` with GR-01 to GR-03; a public form.
- **Licensing and provenance:** CC BY 4.0 for makers' entries, third-party notices, a tier that never changes a ranking.

## What was missing, and what created friction

| Gap | Effect on a maker or a grid actor |
| --- | --- |
| The only way in for a maker was a YAML entry, a command and a pull request | a product manager could not contribute |
| No email path, no mailto link, no stated handling of email | email, the easiest path, did not exist |
| No equipment issue form | a maker without git could not register anything |
| No contribution id, lifecycle or record | nothing could be tracked or answered |
| Rights as two flags on an entry | inspecting, extracting, publishing values, republishing the document, trademarks and commercial use were not told apart |
| No intake of documents | a datasheet had to be turned into YAML by the contributor |
| No unit normalization or record of original values | values in TR, °F or EER had to be converted by hand, untraced |
| No handling of untrusted documents | macros, formulas and instructions in documents had no stated treatment |
| No report back to a contributor | a maker got nothing readable in return |
| No capability matrix by kind of equipment | a maker could not see whether their equipment is modelled |
| No directory of makers with their role | "named as a source" and "contributed" were not distinguished |
| The grid form required five fields, among them the status and the values | too much for one link |
| No readiness gate | nothing said when it is safe to invite anyone |

## What remains outside the code

- An email integration for acknowledgements and ids; today they are made by hand.
- A private transfer channel, a retention and deletion procedure, and an NDA template for confidential data.
- User testing of the two-minute targets: they are designed for, not measured.
- The live site and CI status, which a report generated in the repository cannot see.
