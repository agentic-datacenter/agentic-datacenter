# ADR 0060: Grid requirements through the same intake, in versions

- **Status:** Accepted on 2026-11-30.
- **Date:** 2026-11-30
- **SDD:** 12; ADR 0044, 0045, 0059
- **Prompted by:** the owner's brief to make the project ready for grid actors: one public document or link by email must be enough, through the same process as equipment, with no claim of compliance or endorsement

## Decision

**The same intake.** A grid contribution is a record of ADR 0059 with an id `GR-<year>-<n>`, the same lifecycle, permissions, untrusted-document rules and report. `tools/intake.py` turns the values read into a requirements file of `grid/`'s format (ADR 0044), and only from what the document states.

**The document's own status.** "In force" or "binding" is `in_force`; "proposed", "consultation" or "draft" is `proposed`; "recommended", "recommendation" or "position" is `recommended`. Anything else stops the file until a person says which. A site-specific requirement is never made public. `status_note` quotes the status as the document gave it.

**Nothing filled in.** A file needs the authority, title, publisher, date, an https address, sections and what it applies to; a recovery requirement needs the voltage at which recovery is counted; a ramp needs a unit with time. A missing one stops the file; none has a default. A requirement the model cannot try (reactive power, power factor, oscillations, rate of change of frequency, grid forming) is kept in `not_checked` with why.

**Versions.** A file may carry `version` and `supersedes` (another file's id), and `source.digest` (`sha256:` of the document read). A revised document is a new file; the one it supersedes is kept, so a result made against it can be made again. `grid_check.versions` checks that each id is used once, each `supersedes` names a file there, and none is superseded twice.

**Two fields.** The public form asks only where and which document; status, values and interpretation are optional. It says that issues are public and never asks for topology, protection settings, vulnerabilities, connection agreements or measurements.

**What the simulator can try** is a page written by `tools/onboarding_pages.py` from a table kept by hand in that file (`docs/reference/grid-capabilities.md`); a test checks that every key and scenario it names exists in the code. The statuses themselves are a maintainer's reading, not derived from the code.

## Not done here

No new grid scenarios: the fourteen the brief lists map to GR-01 to GR-03, the recovery scenarios (ADR 0058) and the requirement checks, or need a grid that responds, which the simulator does not have. No new country file: one is made only from an authoritative document read for it, and none was read for this change. The mailbox, private transfer and NDA are as in ADR 0059.
