# ADR 0069: A season's Track D, made by the participant's own workflow and read back here

- **Status:** Accepted on 2026-12-02 by the owner.
- **Date:** 2026-12-02
- **SDD:** 12; ADR 0027, 0050, 0057
- **Prompted by:** the owner's decision that an enrolled system's own workflow runs a season's Track D by itself after the season closes, at the exact version it registered, and that this project reads the result as it reads a monthly result.

## Context

Track D is the held-out part of a season. Its variants are drawn from the drand round emitted at the season's deadline, so nobody can know them before. Until now a participant ran it by hand: fetch the round's secret, run the season tier with it, check the card for publication, and report it with an issue form (docs/bench/PUBLIC_TEST.md, steps 4 to 6). The monthly result already needs nothing of the participant: its workflow makes it, and `tools/fetch_results.py` reads, checks and proposes it.

Three things make Track D larger than a monthly result:

- **Time.** The season tier is thirty seeds. With three held-out variants of each scenario, each seed is four times the runs of a seed of the standard benchmark. One seed of the standard benchmark with both reference controls takes about two hours on a hosted runner; one seed of Track D with all three gates would take about eight, more than a hosted job may run (six hours). One seed of one gate takes about a third of that.
- **Size.** A standard card of 756 runs is 8 MB. A season's Track D card of the system's gate and both reference controls is about 35,000 runs: some hundreds of MB, more than a file of a GitHub repository may be. It compresses about thirty times.
- **Which version.** A registration names the version that runs in Track D at the deadline. The workflow runs on the participant's newest commit.

## Decision

**1. When it is due, decided by a tested function.** On the Monday and the monthly schedule (not the daily run of ADR 0067), and when started by hand with `track_d`, the job `track-d-plan` runs `tools/track_d.py due` with the run's own token (`actions: read`). Track D is due for a season when: the season has closed; its list of registrations is on main here (`docs/bench/season-<n>-registrations.json`); the system's registration issue (its entry's `enrolled.issue`) is in it, open at the deadline, with a commit as its version; the run is on the entry's branch; and no earlier scheduled or started run of the workflow on that branch, since the deadline, made that season's artifact or is making it now. The newest such season comes first. It says why in the job summary either way. A verifier takes no part. A version given as an image digest cannot be checked out by the workflow, and is said to be run by hand.

**2. The registered version, on the season's tag.** Every Track D job checks out the participant's repository at the registered version, not at the commit the run was made from, and checks that it is. Agentic-Datacenter is checked out at the season's frozen tag, not at the version of the season that is open now. If the registered version cannot be checked out, the plan job fails and says why, and nothing runs or is uploaded.

**3. Ninety parts, one card.** The job `track-d` runs one seed of one gate each: the system's own, `static_allowlist` and `null_gate`, the reference controls a published card must hold beside it. Thirty seeds by three gates, each about a third of a hosted job's limit. The secret is read once, by the plan job, from two relays. If a part fails, the others stop (`fail-fast`). The job `Track D, season <n>, the result` checks that all ninety parts are there, ran on one commit, that commit the season's tag, and the system's parts at the registered version; merges them with `bench merge`; writes `bench check --publication` to `check.txt`; writes `track_d.json` (season, round, tag, registered version, the commit that ran, the secret); records the files with `bench record`; and uploads one artifact, `agentic-datacenter-season-<n>-track-d-<run>`. With a part missing it uploads nothing, and the next Monday or monthly run tries the season again. The decisions are uploaded apart, as large as the card, and are not read here. The job `attest-track-d` signs the record as `attest` signs the rest, apart from it, so that the week's report is not held up for many hours.

**4. Read like a monthly result, once a season.** `tools/track_d.py sync`, every day in the results workflow, reads for each enrolled entry with `ci:` and each closed season it is registered for the first completed scheduled or started run on its branch, created after the deadline, that made the season's artifact. It counts, whatever it came to, and is final. A run missing from the numbers before it refuses the season, and so does an earlier run whose result job succeeded and whose artifact is gone. The artifact is read up to 64 MiB, and each file in it up to 1 GiB uncompressed. Only the named files are read. It is checked by `tools/check_results.py` as every published result is, and also: the card is of the season's frozen version, PASS or REFUSED for publication (thirty seeds, the season's bounds), with three held-out variants whose commitment is that of the season's round, read again from the beacon; and `track_d.json` names the season, its round and tag, and the very version the registration named at the deadline, as the commit that ran. Then it is proposed as a pull request, and listed in the entry with `track: D`, `season`, `tested_version` and `counted: {season, run_number}`. `version` stays the commit the run was made from, which the attestation names. A Track D that does not check out is not proposed, and the registration issue is told why, once.

**5. Large files kept compressed.** A file of a result larger than 1 MiB is kept as `<name>.gz`, made the same way every time (`tools/cards.py`). The record lists each file as the run made it, so `check_results`, the pages and `bench verify` read them uncompressed. A result's page says how to compare and verify such files.

**6. The list of registrations, the day a season closes.** `tools/season_registrations.py --closed` runs every day in the results workflow. For each closed season with no list, it writes the list from each registration issue's history at the deadline and proposes it as a pull request. Once a maintainer merges it, each registered system's workflow makes the season's Track D at its next Monday or monthly run.

## What it does not do

- It does not run a participant's code here. Track D runs in the participant's repository, as the monthly result does.
- It does not end the manual path. A participant without the workflow, or with an image digest as its version, runs steps 4 to 6 of the public test by hand.
- It does not make the run faster. Ninety jobs of a few hours each, with twenty at a time on a free plan, take most of a day.
- The time of a part is an estimate from the measurements in docs/bench/TIERS.md, not a measurement of Track D on a hosted runner. A gate much slower than the built-in ones may need more than one hosted job for a seed.
