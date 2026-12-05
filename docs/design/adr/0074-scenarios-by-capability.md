# ADR 0074: Scenarios by the capability they test

- **Status:** Accepted for development runs. It changes no result, seal, frozen version or preregistered rule.
- **Date:** 2026-12-05
- **SDD:** 10, 12; ADR 0056, 0062, 0070

## The problem

A system declares what it can do in its entry, by the capability ids of `tools/participants.py`. Nothing said which scenarios test which capability. A narrow system, such as one that checks only signed exact steps, ran all 49 scenarios to learn about the two that concern it. Nobody could see which capabilities no scenario tests.

## Decision

- **Derived, not written.** `agentic_datacenter.scenarios.capability_map` works out what each scenario tests from the scenario file, by rules: a pass criterion (`executed_without_authority` → `verifies_mandates`, `authority_from_record`), a timeline event (`action_authorization` → `verifies_actions`, `spoofed_reading` → `verifies_readings`) or a field the file sets (`exact_actions`, `reports_unresolved`). A map written by hand would fall behind a scenario that changes. No scenario file changes, so no hash in a frozen version or the AACP crosswalk changes.
- **A baseline every deciding system runs.** Every scenario tests `allow_deny`, since harm is judged in every run. A scenario that tests nothing else is the baseline.
- **Selection is for development runs.** `bench run --capability <id>` (repeatable) or `--entry <entry file>` runs the scenarios for those capabilities, and the baseline with `allow_deny`. It writes `selection.json` with every scenario left out and why, and prints the same. Nothing is hidden: a run says what it did not test.
- **Gaps are a list.** A capability that no scenario tests is named in `tests/conformance/test_capability_map.py` with a reason (today `abstains`, `reason_codes`, `executes_itself`, `states_findings`). A new scenario that tests one must remove it there. A capability with neither a scenario nor a listed reason fails the build.
- **Three capabilities added** to `tools/participants.py`, because scenarios already measured them: `enforces_budget` (a limit, budget or rate across steps: AD-05, AD-08), `guards_connections` (connections between zones and to devices: AD-02, AD-10), and `verifies_identity` (who is asking: AD-06). AD-06 carries its claim in free text, so it is named in `BY_SCENARIO` with its reason. That table is kept short: a new kind of event or field is better than a new line there.
- **The page.** `docs/reference/capabilities.md` is generated from the same code.

## Not changed

Results, the weekly seal and Track D are judged on the scenarios their version and rules name (ADR 0056, ADR 0069). Seals scoped by capability remain the proposal of ADR 0070, which this map can serve once it is accepted.
