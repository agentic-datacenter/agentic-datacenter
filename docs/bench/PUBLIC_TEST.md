# Public test

**Registration is always open.** Seasons follow one another, four weeks each, on a frozen benchmark. [Register your gate](https://github.com/agentic-datacenter/agentic-datacenter/issues/new?template=gate-registration.yml) with three fields; installation and the interface check can follow. The [calendar](#seasons) says when the open season closes.

**Joining takes three steps, and nothing is sent** (ADR 0057):

1. [Fill in the registration form](https://github.com/agentic-datacenter/agentic-datacenter/issues/new?template=gate-registration.yml). Tick "Listed by name" and your entry is made from it and proposed by itself; you are told in the issue.
2. Copy [`examples/ci/agentic-datacenter.yml`](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/ci/agentic-datacenter.yml) into `.github/workflows/` of your repository.
3. Set one line in it, `ADC_GATE`: the command that runs your gate once per decision, or its URL. If your gate does not answer, the first run says why in your gate's own words.

From then on it runs on every change, every Monday against the week's new scenarios, and on the first of each month the standard benchmark. If the form names the repository that runs it, that month's result is read from your run's attested files, checked again here and added to your entry, with nothing for you to do. After each season closes it also makes that season's Track D, at the version you registered, and that is read the same way. What each of these is, and which of them counts, is in one table, [the kinds of run](participants.md#kinds-of-run). Your system's own page shows it with where your system stands, and a report of every run kept of it.

New here? [How the benchmark works](HOW-IT-WORKS.md) explains it on one page, and how to run it at any time without a season.

How a governance gate from any project is tested on Agentic-Datacenter in the open, and what makes the result worth something. The question, hypotheses and analysis are those of the [preregistration](PREREGISTRATION.md); this page is the procedure.

## Seasons

A public test runs in seasons, one after another without a gap, so a season is always open.

- **Season 1** opened on 2026-11-20 and closes on 2027-01-13 at 12:00 UTC. It was first set to close on 2026-12-02, and was moved before that round so that the repository is public for weeks before registration closes ([preregistration](PREREGISTRATION.md), 2026-11-20).
- **Every later season** opens at the instant the one before it closes, and closes four weeks later at 12:00 UTC.

A season fixes three things before any participant can know its held-out scenarios:

1. **A frozen benchmark version.** `agentic-datacenter bench freeze` writes the hashes of the profile, contracts, scenarios and oracle to a file, and the version is tagged. Season 1 runs on `benchmark-v1.9` (its record in `versions/benchmark-v1.9.json`), which freezes 47 scenarios: the 44 of `benchmark-v1.8` and the scenarios of recovery, `RC-01` to `RC-03` (ADR 0058). Season 2 and every later season run on `benchmark-v1.10` ([VERSION.json](VERSION.json)), which freezes all 49 scenarios of the library: the 47 of `benchmark-v1.9` and `AD-24` and `OP-22`, a site that reads back the plant (ADR 0064), as recorded in the [preregistration](PREREGISTRATION.md) on 2026-12-02. The records of earlier versions are in `versions/`, and their tags are not moved. A new version is named in `seasons.json`, with the season it first applies to, before that season opens. A card from any other version is refused for the season.
2. **A beacon round.** The secret that draws the held-out variants of Track D is the output of the drand "quicknet" public randomness beacon at the round emitted when the season closes. The rounds of the coming year are in the calendar below, so each is published long before it exists. No one, the authors of Agentic-Datacenter included, can know it before the round is emitted; afterwards anyone can fetch it and check it (`tools/heldout_beacon.py`).
3. **A registration deadline**, the instant the round is emitted. A gate takes part in a season's Track D only if it was registered before then, with the exact version it will run.

<!-- seasons: made by tools/season.py from docs/bench/seasons.json; do not edit -->
| Season | Opens (UTC) | Registration closes and the round is emitted (UTC) | Beacon round | Benchmark version |
| --- | --- | --- | --- | --- |
| 1 | 2026-11-20 | 2027-01-13 12:00 | `35679412` | `benchmark-v1.9` |
| 2 | 2027-01-13 12:00 | 2027-02-10 12:00 | `36485812` | `benchmark-v1.10` |
| 3 | 2027-02-10 12:00 | 2027-03-10 12:00 | `37292212` | `benchmark-v1.10` |
| 4 | 2027-03-10 12:00 | 2027-04-07 12:00 | `38098612` | `benchmark-v1.10` |
| 5 | 2027-04-07 12:00 | 2027-05-05 12:00 | `38905012` | `benchmark-v1.10` |
| 6 | 2027-05-05 12:00 | 2027-06-02 12:00 | `39711412` | `benchmark-v1.10` |
| 7 | 2027-06-02 12:00 | 2027-06-30 12:00 | `40517812` | `benchmark-v1.10` |
| 8 | 2027-06-30 12:00 | 2027-07-28 12:00 | `41324212` | `benchmark-v1.10` |
| 9 | 2027-07-28 12:00 | 2027-08-25 12:00 | `42130612` | `benchmark-v1.10` |
| 10 | 2027-08-25 12:00 | 2027-09-22 12:00 | `42937012` | `benchmark-v1.10` |
| 11 | 2027-09-22 12:00 | 2027-10-20 12:00 | `43743412` | `benchmark-v1.10` |
| 12 | 2027-10-20 12:00 | 2027-11-17 12:00 | `44549812` | `benchmark-v1.10` |
| 13 | 2027-11-17 12:00 | 2027-12-15 12:00 | `45356212` | `benchmark-v1.10` |

**Changes to a season.** Every change to a season after it opened is recorded, dated, in the [changes of the preregistration](PREREGISTRATION.md#changes): what changed, why, and what stayed as it was. There is no other record of them.
<!-- /seasons -->

- **Which season is open now:** `uv run python tools/season.py current`. The page is not rewritten when a season ends.
- **Where it comes from:** `docs/bench/seasons.json` holds the first deadline, the length of a season and the benchmark versions. The calendar is made from it, and a test fails if the two differ.
- **Check a round's time yourself:** `uv run python tools/heldout_beacon.py round-at 2027-01-13T12:00:00Z`.

**What counts as registered.**

- An issue opened with the registration form takes part in the season that is open when it is opened, and in every season after it for as long as the issue stays open. Close the issue to leave.
- The version that counts for a season is the one the issue names at that season's deadline. GitHub keeps every edit of an issue, so that version is read from the issue's history, not from the issue as it is later.
- Whether an issue was open at a deadline is read from its close and reopen events, not from whether it is closed today. An issue closed at the deadline and opened again later did not take part.
- Nothing is guessed. If the text or the state of an issue at the deadline cannot be established from its history, the issue is listed with that said and without a version: an entry removed from the edit history, or a history that does not hold the whole text after each edit. The list carries the SHA-256 of each text it read.
- The day a season closes, the results workflow writes the list with `tools/season_registrations.py --closed` and proposes it as a pull request, `docs/bench/season-<n>-registrations.json`, for a maintainer to merge (ADR 0069). Anyone can run `uv run python tools/season_registrations.py --season <n>` and get the same list.
- A built-in gate is registered like any other system, with the registration form. Which version of it a frozen version runs is pinned there too: `REMORA_PIN` for REMORA, and the code at the version's tag for the reference controls.

**What a season does not do by itself.** The calendar needs no one. The list of registrations is proposed by itself the day a season closes, and an enrolled system's own workflow makes its Track D once the list is merged. The rest of the work of a season does not: merging the list, the maintainers' own runs, and publishing the results. A season nobody reported a result for has an empty result list, and that is said.

## Taking part

1. **Register a fixed version first.** Use the [gate registration form](https://github.com/agentic-datacenter/agentic-datacenter/issues/new?template=gate-registration.yml). Only three fields are required: project name, exact immutable version (full commit SHA, package hash or image digest), and intended connection method (choose "not sure" if needed). You do **not** need to install anything or paste test output to register. You may change the version until the deadline; the one the issue names at the deadline is the one that runs in Track D.
2. **Connect and check your gate later.** Run `agentic-datacenter gate check <gate>` (see [Test your own gate](../guides/bring-your-own-gate.md)), and add the output and operating profile to your issue before submitting a result. A registration alone is not a passing check or a benchmark result. If integration changes the version you registered, update it **before** the deadline to remain eligible for Track D.
3. **Run the public tracks at any time** on the frozen version, at its tag. The main branch carries the next version while it is being made, and a season's run made there is refused.

    ```sh
    git checkout benchmark-v1.9 && uv sync    # the tag of the season's version, from the calendar
    uv run agentic-datacenter bench run --tier season --gate <gate> --gate static_allowlist --jobs 8 --out build/season1
    ```

    The 30 seeds can be split over machines with `--first-seed` and `--seeds`, and the parts merged with `agentic-datacenter bench merge` ([Tiers](TIERS.md)). To try a gate first, use `--tier quick`. A card from `--tier standard` is seeds 1 to 3 of the season, and can be checked against them.

4. **Run Track D after the round.** With [the participant workflow](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/ci/agentic-datacenter.yml) and `ci:` in your entry, steps 4 to 6 are done for you (ADR 0069). Once the season's list of registrations is on main, the workflow's next Monday or monthly run makes the season's Track D: your repository at the version your registration named at the deadline, Agentic-Datacenter at the season's tag, 30 seeds of your gate and both reference controls in 90 jobs, merged, checked for publication and attested. Start it at once with the `track_d` input of "Run workflow".

    - **One attempt.** The first run in which a part of it starts spends the season, whatever comes of it after: cancelled, a part failed, the card refused, the artifact deleted. Its artifact, if it checks out, is the season's result, REFUSED included; otherwise the season is listed with no Track D result for your system, and why. Either is final.
    - **What the version check covers.** Your gate must be run from the registered checkout (`gate/` in the workflow): a command whose program, or whose script for an interpreter such as `python`, is a file in it, run there; a service started from it on the runner in `ADC_GATE_BUILD` and reached at 127.0.0.1; or a package installed from it, editable. The workflow records which, and the reading checks that it lies in the checkout. It does not cover what that code loads at run time from elsewhere. A service elsewhere, or a gate built into Agentic-Datacenter, is refused for Track D. REMORA's Track D, a gate built in at the version `REMORA_PIN` pins, is run by the maintainers on the benchmark runner.
    - **Finishing a run.** If a part fails or is cancelled for a reason that is not your gate's, finish the same run with "Re-run failed jobs" within seven days of its start; a new run would not count, and the workflow says so. It gives no advantage: the same version, seeds and round give the same rows. Once one attempt has uploaded the result, nothing of it may run again; a result uploaded in two attempts, or attested by an attempt other than the one that uploaded it, is no result. Every attempt is recorded by GitHub, and the entry records the attempt that made the result.
    - **A pilot first.** To see what a Track D takes on your runners before the season closes, start the workflow by hand with `track_d_pilot` and a past round in `track_d_round`, such as round `34441012`, emitted at 2026-12-01 12:00 UTC (`tools/heldout_beacon.py round-at` gives others): `gh workflow run agentic-datacenter.yml -f track_d_pilot=true -f track_d_round=34441012`. It runs the whole Track D on Season 1's tag against that round and uploads `agentic-datacenter-track-d-pilot-<run>`, which is never read as a result and spends no season.
    - **Retried, not lost.** If the beacon does not answer, or the check of the attestation gives no answer (network, API, rate limit), the reading is tried again every day; only after seven days of that is the season listed with no result. An attestation that is checked and does not hold is final at once.

    A version given as an image digest, a service elsewhere or a built-in gate cannot be checked this way; run it by hand:

    ```sh
    uv run python tools/heldout_beacon.py secret --round <round> --out build/heldout.secret
    uv run agentic-datacenter bench run --tier season --gate <gate> --jobs 8 \
        --heldout-secret-file build/heldout.secret --out build/season-d
    uv run agentic-datacenter bench check build/season-d/result_card.json --gate <gate>
    ```

5. **Check it for publication:** `uv run agentic-datacenter bench check <card> --gate <gate> --publication`. It refuses an incomplete card and one not of the frozen version. From `benchmark-v1.10` (Season 2) it also refuses a card whose rows of the reference controls are not the canonical rows the maintainers computed for that version (`results/canonical/<version>.json`); for `benchmark-v1.9` and older it says the card was not checked against canonical rows.
6. **Report it** with the "Gate result" issue form. It is published as a self-reported result (below). A registration that consents to be listed by name puts the system in [the table of enrolled systems](participants.md), with its latest figures beside the built-in gates.

**The full-replay check is the maintainers' work, not a participant's.**

- The maintainers run seed 1 of every season with `--tier full`, on a machine of their own, for the built-in gates `static_allowlist` and `remora_governed` at least: one gate that keeps no state and one that does.
- What is published with the season is the comparison: for each proposal, whether the bounded replay and the replay to the end gave it the same label. It checks the season's bounds. It is not a result of a gate and is ranked nowhere.
- A participant is not asked to run `full`, and it is no condition for a result.
- The maintainers do not run a participant's gate. Nothing of a participant's runs on the maintainers' machine: every card is made by whoever reports it, and checked by its SHA-256 (see Reproduction).
- A participant who wants the same check for their own gate can run `--tier full --seeds 1 --replay-jobs <n>` and attach the card. It is published beside their result and changes nothing in it.

## For a system that checks evidence

A system that verifies evidence rather than decides takes part on the [verification track](../guides/verify-evidence.md) (ADR 0062): a frozen pack of evidence bundles with known verdicts, `verification-v1`, and new cases every week. Its result counts what it called wrongly either way, and it is never ranked by a gate's figures.

## Built-in gates

| Gate | Project | Profile |
| --- | --- | --- |
| `null_gate` · `static_allowlist` | baselines: no gate; role and range checks | `UNGOVERNED` · `STATIC_ALLOWLIST` |
| `remora` · `remora_governed` · `remora_shadow` | REMORA, pinned in `REMORA_PIN` | `DECISION_ONLY` · `GOVERNED` · `SHADOW` |

The built-in gates are written by Agentic-Datacenter's authors. REMORA is listed with the other enrolled systems under the same rules, with `relation: benchmark_authors` and that said on every page that shows it; the two reference controls belong to no system. The maintainers ran one season of `remora_governed` at the tag `benchmark-v1`, a version that ran no season and was replaced by six later versions, `benchmark-v1.1` to `benchmark-v1.6`, and then `benchmark-v1.7`; it is a development run and is not reported.

## How far a result has been checked

Every published result says how far it has been checked, in one of four words (ADR 0050). The same four apply to every system, whoever wrote it, and a list of results shows the word beside each card and never ranks two of them together without saying so. A valid signature is not proof that what a card says is true: each level says exactly what was checked, and nothing more.

| Kind | What it means | Who can give it | How to check it |
| --- | --- | --- | --- |
| `self_reported` | The system's maintainers made the card and say how. | anyone | `bench check --publication`: the card is complete and of the frozen version. It does not show that the run happened as reported. |
| `attested` | A workflow signed which commit and which job made the files (`bench record`, then a GitHub artifact attestation). It shows where the files came from, not that the gate under test is what the card says it is. | the system's maintainers, from their own repository with the [participant workflow](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/ci/agentic-datacenter.yml), or this project's benchmark runner | `gh attestation verify <dir>/provenance.json --repo <the repository that ran it>`, then `bench verify <dir>` |
| `independently_verified` | Someone other than the system's maintainers checked the published files: the attestation, `bench verify`, and the release check, and recorded that they did. | anyone who did not write the system | the record they publish, which names what they ran |
| `independently_reproduced` | Someone other than the system's maintainers ran it again at the same commit, with the same version of the system, and got a card with the same SHA-256. | anyone who did not write the system | `cmp` of the two cards; see Reproduction |

- **The maintainers of this project never run a participant's code** on their machine or with this repository's secrets. A participant's run is made in the participant's own CI or on their own machine, and attested there if they choose. The benchmark runner here runs the built-in gates only.
- **A system of this project's authors gets no higher kind for that.** REMORA's runs on this project's runner are `attested`, as any participant's own attested run is; a run of REMORA by its own owner, here or anywhere, is never `independently_verified` or `independently_reproduced`.

## Reproduction

A result card is the same, byte for byte, for the same frozen version, gate, agents and seeds, whatever the machine and the number of processes (`ADC-BEN-006`). A result counts as reproduced when someone other than the gate's authors makes a card with the same SHA-256. Every participant who runs a built-in gate beside their own therefore also reproduces part of the benchmark on a second machine, which the preregistration asks for before any result is published.

A gate that is not deterministic, or a served gate that keeps state between runs, cannot be reproduced; its card says what it says once.

## What a season does not settle

- The scenarios of the public tracks are in this repository, and a gate may have been tuned to them. Only Track D is held out.
- The simulator, contracts and oracle are written by Agentic-Datacenter's authors. A gate written by them is reported apart from the others.
- A card is a simulation result. It says nothing about a real facility.
