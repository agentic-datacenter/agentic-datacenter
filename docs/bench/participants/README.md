# Entries of enrolled systems

One file per system, `<id>.yaml`, added only after its maintainers enrolled it themselves with the registration form and ticked the consent to be listed by name. The id is the system's name in lower case with hyphens. The entry is made from the form by `tools/enroll.py` and proposed as a pull request; from then on it is the system's own to change, by pull request. Closing the issue or unticking the box proposes its removal (ADR 0057). Never without that issue. The card it lists is copied into `results/<id>/<directory>/` with the files `bench record` wrote, and `tools/reports.py` makes its page. `tools/participants.py` checks every entry and writes [`../participants.md`](../participants.md) from them; a test fails when an entry lacks its registration issue or its consent, or the page is not up to date.

```yaml
id: my-gate                      # the file name
name: My Gate                    # as the maintainers gave it
gate: my_gate                    # the name on its cards (ADC_GATE_NAME)
version: 40-character commit SHA, package hash or image digest
connection: http_gate            # http_gate, command_gate, package, chain_gate member or not_yet
relation: independent            # or benchmark_authors, or not_stated
provides: [decisions]            # what of decisions, findings, evidence, verification it brings
capabilities:                    # what of the interface it uses: uses, partial or not_used
  allow_deny: uses               # allow_deny, asks_a_person, abstains, reason_codes,
  verifies_mandates: partial     # reads_premises, authority_from_record, verifies_mandates,
  signs_receipts: not_used       # verifies_actions, verifies_readings, states_findings,
                                 # signs_receipts, keeps_state, executes_itself
enrolled:
  issue: https://github.com/agentic-datacenter/agentic-datacenter/issues/<n>
  date: 2026-12-01
  listing_consent: true          # ticked in the issue; no consent, no name
project_url: https://example.org # optional
ci:                              # optional: where the workflow runs, so results are read by themselves
  repository: owner/name
  workflow: agentic-datacenter.yml
  branch: main                   # optional: the branch whose runs count, main when not given
results:                         # oldest first; the last is shown
  - card: results/my-gate/<directory>/result_card.json   # with every file the run wrote beside it
    agentic_datacenter: benchmark-v1.7
    kind: self_reported          # or attested, independently_verified, independently_reproduced
    run: https://github.com/...  # optional: the run that made the card, with its attestation
    version: 40-character commit SHA   # for kind attested from the system's own repository: the commit that run was made from
    made: 2026-12-01             # the date the card was made
findings:
  - id: F-001
    scenario: AD-04
    seen_in: benchmark-v1.7
    summary: A decision reference was accepted twice.
    status: reported_privately   # then open, fixed or wont_fix
    fixed_in: null
    disclosed: null              # the date it was published; required once it is not private
    before:                      # optional: the figure that showed it, and where it was measured
      figure: 1 of 10 steps without a mandate carried out in AD-11
      run: https://github.com/...           # or card: a path in this repository
    after:                       # optional, once fixed: the same figure, the same scenarios
      figure: 0 of 10
      card: docs/bench/results/my-gate/<version>/result_card.json
```

A finding with `before` and `after` is shown under "What changed after a finding" on the page: the same figure each side of the fix, each linked to where it was measured. `gate advise` and a quick run of the scenario are the fastest way to measure it again.

A finding goes to the maintainers first and is described on the page once they have fixed it or agreed to its publication.

## The same rules for every system

- **Its own maintainers add it.** An entry is made from a registration issue its maintainers opened, and never on their behalf.
- **It says what it brings**, in `provides`. A system that decides nothing can take part: one that states findings, gives evidence of its own, or checks evidence.
- **It says what it uses of the interface**, in `capabilities`. A `not_used` or a `partial` is written down as carefully as a `uses`, because it says what a result of that system does not cover.
- **It says how it stands to this project**, in `relation`. A system whose maintainers are among this project's authors is listed like any other, in the order of its name, with `benchmark_authors`.
- **Being listed is not an endorsement** in either direction.

`tools/participants.py` makes two tables from the entries on the page of enrolled systems: what each system brings, and each system against each part of the interface.

## How a result is checked

Every result is checked again on every pull request, by `tools/check_results.py`, the same way whoever made it, and a result that does not check out cannot be merged. Its files must be the ones its `provenance.json` lists, its card of the frozen version named in `agentic_datacenter`, the system's gate must have run and the run finished, and each verdict in `check.txt` must be the one worked out again from the card. The card must hold exactly one run of the system's gate and of each reference control for every scripted agent, every scenario of the frozen version, every variant and every seed, one run with no agent for each, and one result row for each gate and agent, with held-out figures when it was run with held-out variants: a row given twice, missing, in place of another or of the wrong type is refused. With `--require-results`, as on every pull request, there must be at least one published result and no result folder that no entry lists; without it, a repository with no published result is reported as N/A. A result of kind `attested` must be attested by the very run named in `run`: from the commit its record names when it ran in this repository, and from the commit in the result's `version` when it ran in the system's own repository. That is the commit the workflow ran on, which can differ from the entry's registered `version`. Nothing of the system is run; only its files are read. The figures on the page are taken from the card, never typed in.

## What runs today, and what does not yet

- **Entries from a registration** (`enroll`): the job makes the entry and pushes its branch. GitHub does not yet let this repository's jobs open a pull request (an organization setting), so a maintainer opens it from the link the job gives. Until that setting is changed, an entry is proposed by a person, not by the job alone.
<<<<<<< HEAD
<<<<<<< HEAD
- **Results read from a system's run** (`results`): read only for an entry that names where its workflow runs (`ci:`). For each month, the first scheduled or started run on that branch with a result artifact is the one read, and a later run of the month never replaces it, so `ci:` is best added once the workflow makes a result that checks out. The artifact is read only up to 64 MiB: a larger one is refused before its files are read. No result has been read this way yet.
=======
- **Results read from a system's run** (`results`): read only for an entry that names where its workflow runs (`ci:`). One entry does so far, REMORA's (since 2026-12-02); no result has been read this way yet.
>>>>>>> e8cce76 (Participants README: one entry names where its workflow runs, and verifies_actions is a capability)
=======
- **Results read from a system's run** (`results`): read only for an entry that names where its workflow runs (`ci:`). REMORA's entry does, since 2026-12-02; no result has been read this way yet.
>>>>>>> d4bc4ac (Participants README: name REMORA's entry as one that names its workflow, without a count)
- **A system that only verifies evidence** is never listed as a gate: its results are in the verification section, by counts (ADR 0062).

