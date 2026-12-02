# ADR 0057: Registering is all it takes

- **Status:** Accepted on 2026-11-29.
- **Date:** 2026-11-29
- **SDD:** 12; ADR 0025, 0036, 0050, 0051
- **Prompted by:** the first two systems from elsewhere to register. One needed sixteen comments in a day: its adapter did not answer and the run said only "exited with status 1"; its entry was written twice, once by the maintainers and once by its own pull request from a fork, which needed its checks approved by hand and was stopped three times for being behind the main branch; and a result still asks for a run, an attestation and a pull request with a folder of files.

## Decision

A system that registers does three things, and nothing else is asked of it: it fills in the registration form, copies one workflow file and sets one line in it.

1. **The entry is made from the form.** With "Listed by name" ticked, `tools/enroll.py` makes the entry from what the form says, and nothing else, and proposes it as a pull request of this repository: no fork, no checks to approve, no schema to learn. The issue is told once what happens next. An entry once made is the system's own to change. Closing the issue, or unticking the box, proposes its removal; a registration made with an earlier form, which consented in words, is never read as withdrawn. Without the box, a system is never named. Workflow `enroll`, on each change of a registration and daily.
2. **One line to set.** The participant workflow takes `ADC_GATE`, a command or a URL, and works out how the gate is reached and what its results are named; every other setting is optional. When the gate does not answer, the run says why in the gate's own words (its last line on standard error, a program not found, an answer that is not JSON).
3. **Nothing to send.** The workflow runs the standard benchmark on the stable track on the first of each month, and on request, and attests the record. If the registration names the repository that runs it, `tools/fetch_results.py` reads that run's result daily through the GitHub API (a result run counts from 2026-12-03 on, since no earlier run of the participant workflow could make a result within a hosted job's time; #187), only the files a benchmark writes and as data, checks it again as every published result is checked (ADC-BEN-017), and proposes it. A result that does not check out is not proposed, and the registration is told why. Workflow `results`.
4. **Not a merge queue.** It was tried, on 2026-11-29, so that no pull request is held back for being behind the main branch. It was taken off the same night: a queue takes a pull request only with a review from someone other than its last pusher, so none of the maintainer's own could merge, and the bypass for the maintainer's review applies to a direct merge only. A pull request is brought up to date instead, as before; for one from a fork that is done for its author.

## Why it is safe

- Nothing of a participant is run: a registration is text, a result is files, and both are read as data.
- The two flows that write push only a branch of their own (`enroll/<id>`, `results/<id>-<run>`; anything else is refused) and open a pull request. They never write to main, ask for no signing identity, and every proposal is merged by a maintainer after the required checks, which they start themselves (a pull request opened with a job's token starts none).
- A result counts only if GitHub verifies its attestation as made by the very run named, from the commit the result names.

## Not changed

What a result must be, the four kinds of how far it was checked, the rules for findings and the review of every change.
