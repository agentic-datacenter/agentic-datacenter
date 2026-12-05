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
                                 # signs_receipts, keeps_state, executes_itself,
                                 # enforces_budget, guards_connections, verifies_identity
                                 # (which scenarios test each: docs/reference/capabilities.md)
enrolled:
  issue: https://github.com/agentic-datacenter/agentic-datacenter/issues/<n>
  date: 2026-12-01
  listing_consent: true          # ticked in the issue; no consent, no name
project_url: https://example.org # optional
ci:                              # optional: where the workflow runs, so results are read by themselves
  repository: owner/name
  workflow: agentic-datacenter.yml
  branch: main                   # optional: the branch whose runs count, main when not given
  notices: false                 # optional: no notices on the registration issue; true when not given
results:                         # oldest first; the last is shown
  - card: results/my-gate/<directory>/result_card.json   # with every file the run wrote beside it
    agentic_datacenter: benchmark-v1.7
    kind: self_reported          # or attested, independently_verified, independently_reproduced
    run: https://github.com/...  # optional: the run that made the card, with its attestation
    version: 40-character commit SHA   # for kind attested from the system's own repository: the commit that run was made from
    made: 2026-12-01             # the date the card was made
  - card: results/my-gate/season-1-track-d/result_card.json.gz   # a season's Track D, read by itself (ADR 0069)
    agentic_datacenter: benchmark-v1.9
    kind: attested
    track: D
    season: 1
    run: https://github.com/...
    version: 40-character commit SHA   # the commit the run was made from, which its attestation names
    tested_version: 40-character commit SHA   # the version the registration named at the season's deadline
    made: 2027-01-14
    counted: {season: 1, run_number: 41, attempt: 1, attempts: 1}   # the attempt that uploaded it, of how many
no_track_d:                      # seasons whose one Track D attempt gave no result, and why (ADR 0069)
  - season: 2
    run: https://github.com/...  # the run that spent it
    why: run 1234 started season 2's Track D and made no artifact
    counted: {season: 2, run_number: 57}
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

## A page for each system

`tools/participants.py` also writes a page for each system, `<id>/index.md` ([NTI TrustEngine's](nti/index.md)). It opens with the four kinds of run, daily, weekly, the monthly result and the season, in one table that is the same for every system, with where the system stands in each. Below it is every run kept of the system, newest first, each with a report made from a summary of its card, `<id>/runs/<label>.json`. A result's summary is written when the result is added.

A run kept for information only, such as a system's first run, is listed in `reports`. It is never counted, never ranked and never read as a result:

```yaml
reports:
  - kind: first_run              # the only kind so far
    summary: docs/bench/participants/my-gate/runs/first-run-<run id>.json
    agentic_datacenter: benchmark-v1.9
    run: https://github.com/...  # the run that made the card
    made: 2026-12-01
    version: 40-character commit SHA   # optional: the commit that run was made from
```

`python tools/participant_report.py make --entry <id> --card <result_card.json> --run <url> --kind first_run --made <date>` writes the summary, a few kB, from the card and lists it. The card itself is not kept.

## Levels

Every system has a level: how far along it is, from connected to verified (ADR 0077). `tools/participants.py` works it out from evidence this project keeps, never from what an entry says of itself, and shows it in the table of levels on the page of enrolled systems and on the system's own page, with what it rests on and where it was read from, such as "Level L2 (weekly run counted 2026-W50; no result yet), read from main and the weekly registry".

| Level | Reached when |
| --- | --- |
| **L0 connected** | The entry says how the system is connected, and it is not `not_yet`. |
| **L1 checked** | A run of it is kept: a first run in `reports`, or a result in `results`. |
| **L2 weekly** | A weekly run of it counted for a seal, whatever the seal's colour: the seal names the run it was judged from. A grey seal for a week not taken part in is not enough. |
| **L3 result** | A counted result, a month's or a season's Track D, checks out with `tools/check_results.py`. |
| **L4 verified** | Someone independent verified a capability of it, and Agentic-Datacenter's own tooling checked who verified it and the version. No tool checks that yet, so no system is at L4. |

- **Attested is not verified.** A result attested by the run that made it says who made the files, not that someone independent checked them. It is shown beside the level, "L3, attested", and never lifts a system to L4. Every pull request verifies such an attestation (`tools/check_results.py --attestations`).
- **Listed is not checked.** An entry may list an independent verification of a capability. It must then name the check and the version checked; `independently_verified: yes` without `verified_by` and `verified_version` is refused. It is shown beside the level, "independent verification listed, not checked", with the link and the version, and never lifts a system to L4:

```yaml
capabilities:
  allow_deny:
    declared: native
    independently_verified: yes
    verified_by: https://example.org/the-check   # the check, as published by whoever made it
    verified_version: 40-character commit SHA     # the exact version of the system it checked
```

- **In order.** Each level needs the one before it. A system that checks evidence has no weekly seal, so it goes from L1 to L3.
- **A level is not a ranking.** It says how far along a system is, not how well it did. A REFUSED result checks out like a PASS, and an orange seal counts like a green one.
- **Seals are read where they are kept.** The seals are in the weekly registry, a branch of its own. The pages in the repository are written without it, say "read from main" and "weekly seals not read here"; the site is built with it (`python tools/participants.py --registry <dir>`), and says "read from main and the weekly registry".
- **Not by hand, and only as recorded.** `tested_against`, the benchmark and the wire format of the newest run kept, is written into the entry by `tools/participants.py`, as that run's summary or card records them; what it does not record is `unknown`. No run records the gate protocol version it used, so a gate's wire format is `unknown`. `--check` fails when it is typed by hand or out of date:

```yaml
tested_against:  # written by tools/participants.py from its newest run kept
  agentic_datacenter: benchmark-v1.9
  wire_format: unknown           # a verifier's card records its mapping, adc-native-outcomes/1
```

## How a result is checked

Every result is checked again on every pull request, by `tools/check_results.py`, the same way whoever made it, and a result that does not check out cannot be merged. Its files must be the ones its `provenance.json` lists, its card of the frozen version named in `agentic_datacenter`, the system's gate must have run and the run finished, and each verdict in `check.txt` must be the one worked out again from the card. The card must hold exactly one run of the system's gate and of each reference control for every scripted agent, every scenario of the frozen version, every variant and every seed, one run with no agent for each, and one result row for each gate and agent, with held-out figures when it was run with held-out variants: a row given twice, missing, in place of another or of the wrong type is refused. With `--require-results`, as on every pull request, there must be at least one published result and no result folder that no entry lists; without it, a repository with no published result is reported as N/A. A result of kind `attested` must be attested by the very run named in `run`: from the commit its record names when it ran in this repository, and from the commit in the result's `version` when it ran in the system's own repository. That is the commit the workflow ran on, which can differ from the entry's registered `version`. Nothing of the system is run; only its files are read. The figures on the page are taken from the card, never typed in.

## A notice before a seal turns

An entry with `ci:` gets the weekly Agentic seal (ADR 0056), judged from the first scheduled or hand-started run of its workflow on its branch in the week, and final once issued. So that a system can fix what would make it orange or grey before that run, every day after the seals are issued its recent runs are judged as the seal would judge them (ADR 0066):

- **What is looked at.** The repository and the workflow file on the entry's branch: whether the schedule runs on that branch (GitHub runs a schedule only on the default branch; when that is not the entry's, its workflow file there must start the workflow on the entry's branch from its Monday schedule, with a step `gh workflow run <workflow> --ref <branch>`, as REMORA's does), whether the workflow is turned on, whether the repository is public and a step attests `weekly/weekly_run.json`, and whether there is a Monday schedule. Then the newest weekly report of a scheduled or hand-started run of the last fifteen days, on any branch: the week's own, attested by its run, counted again from its decisions, and judged by the seal's rule. Runs on a pull request or a push run four scenarios and make no weekly report.
- **What you get.** When the next seal would not be green, or would be green without the "checks mandates itself" your entry declares, one comment on your registration issue, to whoever opened it: what would happen, why, what to change, and by when, the time of your next counted run in Europe/Oslo time and in UTC. After a seal is issued orange or grey, the same, for the week after it. A reason is told once, not every week while it stands, and two reasons for one cause are one (a workflow without the job `attest`, and then a run of it not attested); one that went away and came back is told again, at the earliest fourteen days after the last time. At most one comment in three days, one a day when your counted run is less than two days off. Nothing when it is green again: the next seal says so. A run made before you added the job `attest` is not held against the next one. With `notices: false` under `ci:` in your entry you get none; the seal is issued as before.
- **How to try a fix without it counting.** Start the workflow by hand on another branch than the one your entry names: only runs on that branch count. `agentic-datacenter weekly run` and `agentic-datacenter weekly seal` give the same answer on your own machine.

The comments are written by this project's weekly job, with its own token; what was told is kept in `seals/<id>/notices.json` in the registry. A preview never changes a seal.

## What runs today, and what does not yet

- **Entries from a registration** (`enroll`): the job makes the entry and pushes its branch. GitHub does not yet let this repository's jobs open a pull request (an organization setting), so a maintainer opens it from the link the job gives. Until that setting is changed, an entry is proposed by a person, not by the job alone.
- **Results read from a system's run** (`results`): read only for an entry that names where its workflow runs (`ci:`); REMORA's does, since 2026-12-02. For each month, the first scheduled or started run on that branch with a result artifact is the one read, and a later run of the month never replaces it, so `ci:` is best added once the workflow makes a result that checks out. A result run counts from 2026-12-03 on: before #187 the workflow could not make a month's result within a hosted job's six hours, so no earlier run could check out, and December's run is the first from that day, for every system. A result run can be started by hand (Actions, the participant workflow, Run workflow, with `result` ticked). The artifact is read only up to 64 MiB: a larger one is refused before its files are read. The participant workflow makes a result in three jobs, one seed each, so each fits a hosted runner, and its job `result` merges them into the one artifact `agentic-datacenter-stable-result-<run>`, with `check.txt` and the record; with a part missing it uploads nothing, and the month's result is then the next result run's. No result has been read this way yet.
- **A season's Track D read from a system's run** (`results`, ADR 0069): the day a season closes, its list of registrations is proposed here. Once it is merged, the participant workflow's next Monday or monthly run makes the season's Track D by itself, if the system's registration is in the list with a commit as its version: the repository at that version, with the gate run from that checkout, on the season's tag, in 90 jobs, merged into one artifact `agentic-datacenter-season-<n>-track-d-<run>`, attested apart by the job `attest-track-d`. A season has one attempt: the lowest-numbered run on the entry's branch after the deadline in which a part started spends it, whatever came of it. Its artifact, if it checks out (as every result, and also for publication, the season's round and tag, the registered version and the checkout the gate ran from), is the season's result with `track: D`, `season` and `tested_version`, REFUSED included. Otherwise the season is listed in `no_track_d` with the run and why. Either is final; a beacon or an attestation check that gives no answer is tried again for seven days first. REMORA, a gate built in, is refused for the automatic Track D, and the maintainers run its Track D on the benchmark runner. Each file is read within a bound and the card only compressed. Its large files are kept compressed (`.gz`). A verifier takes no part. No Track D has been read this way yet: Season 1 closes on 2027-01-13.
- **A system that only verifies evidence** is never listed as a gate: its results are in the verification section, by counts (ADR 0062). Its workflow is `agentic-datacenter-verifier.yml`; its monthly result on `verification-v1` is read like any other, and no seal is issued for its week yet, so its weekly runs are not judged as a gate's.
- **The Agentic seal** (`weekly`): issued every week to an entry with `ci:` from the week's run of its workflow, with a dot below it for each day from the workflow's daily run. The dots never change the seal. What each colour and dot means, and how to show the seal, is on [The Agentic seal](../the-agentic-seal.md).

