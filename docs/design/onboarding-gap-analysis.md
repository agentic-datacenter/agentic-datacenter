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

- An email integration for acknowledgements and ids; today they are made by hand in the project's mailbox (set up and tested on 2026-11-30, `docs/reference/onboarding-operations.yaml`).
- A private channel and a procedure for keeping and deleting confidential data were set up on 2026-11-30 (same record). A template for a non-disclosure agreement: none yet; one is agreed per case and signed by Luftfiber AS.
- User testing of the two-minute targets: they are designed for, not measured.
- The live site and CI status, which a report generated in the repository cannot see.

## Grid actors

### What already worked

`grid/` holds five files, each made only from a document read for it:

| File | Status | Document published | Read |
| --- | --- | --- | --- |
| `eu-entsoe-2025-position` (European Union, ENTSO-E) | recommended | 2025-12-11 | 2026-11-27 |
| `fi-kjv2026-draft` (Finland, Fingrid) | proposed | 2026-06-12 | 2026-11-27 |
| `ie-mpid-345` (Ireland, EirGrid) | proposed | 2026-04-01 | 2026-11-27 |
| `no-nvf-2026-draft` (Norway, Statnett) | proposed | 2026-04-30 | 2026-11-27 |
| `us-miso-2026-proposal` (United States, MISO, MISO) | proposed | 2026-04-20 | 2026-11-27 |

`grid check`, `grid contracts` and `grid run` (GR-01 to GR-03) try them; values not read are left out and measured without a verdict; no file claims compliance.

### What was missing

| Gap | Effect |
| --- | --- |
| The form required five fields, among them the status and the values | a link alone could not be sent |
| No email path | a grid operator had to use GitHub |
| No intake, id or report shared with equipment | two processes would have grown apart |
| No versions: a revised document replaced its file | an earlier result could not be made again |
| No digest of the document read | which bytes a file was read from was not recorded |
| No page of what the model can try | a contributor could not see what is supported |

### Country and operator profiles

The five files were read from their documents on the dates above and were not re-verified against newer revisions for this change: that needs each authoritative document read again, and is left as work, not assumed. No file was made for Svenska kraftnät, Energinet, NESO, TenneT, the German TSOs, ERCOT, SPP, AEMO or AEMC: none of their documents was read for it, and a file is never made from a summary.

### The fourteen grid scenarios of the brief

Covered today: an excessive ramp (GR-02), more load at low frequency (GR-01) and before the voltage is back (GR-03), recovery of IT load after a dip (`grid check`), and uncertain execution outcomes and restart (RC-01 to RC-03, ADR 0058). Not implemented, because they need what the simulator does not have: a grid that responds to the facility (frequency and voltage response, oscillations), several facilities recovering at once, and a grid operator to lose contact with. Shared-limit, concurrency and revocation cases belong with the cumulative-resource scenarios, under way separately.
