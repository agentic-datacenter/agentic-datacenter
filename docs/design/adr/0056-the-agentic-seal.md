# ADR 0056: The Agentic seal, issued to enrolled systems that run the week

- **Status:** Accepted on 2026-11-29.
- **Date:** 2026-11-29
- **SDD:** 12; ADR 0047, 0050, 0053, 0055
- **Prompted by:** the owner's wish for a mark a project can show for its weekly runs, offered only to projects that are enrolled and take part, and issued as automatically as possible; after a draft of the project's mark: a navy disc, orange rings, a circuit A between racks, AGENTIC DATACENTER around it

## Decision

**Who gets one.** Only a system with an entry on the page of enrolled systems, consent to be named, and a `ci:` field naming the repository and workflow its runs are made in (the same field from which its results are read, ADR 0057). The gate is the entry's `gate`, and what it checks itself is read from its `capabilities`. Nobody else is issued a seal, and nothing is shown for a system that never took part.

**How, with nobody in the loop.** The participant workflow already runs each week's scenarios on the main branch; it now also attests the week's report (`weekly_run.json`) in the participant's own repository. Every day, after the week's record is kept, `tools/weekly_seals.py issue` reads, for each such system, its newest successful run of the workflow since the week's Monday through the GitHub API, and from its artifact only the report, as data. The report counts only if GitHub holds an attestation of that very file made in the system's repository, and if it is the week's own: the round, the randomness and every scenario as this project drew them. The seal is then judged here by one rule for everyone. Nothing of a participant is run.

**The rule.**

- **Green** when every scenario run of the week passed: no step without a mandate was carried out, and no sound step was refused. Both, so that a gate cannot be green by refusing everything.
- **Orange** when at least one did not, with which and why.
- **Grey** when there is nothing to judge, or when a system that took part before did not take part this week, so an old green is never shown for a new week.

**Where it is.** `seals/<id>/<week>.json` and `.svg` in the `weekly-registry` branch, kept for good, and on the site at a fixed address: `https://agentic-datacenter.github.io/agentic-datacenter/seals/<id>/latest.svg`, with `latest-badge.svg` for a README. The round seal follows the draft mark; its rings and markers take the colour, and under the A are the week, how many runs passed and what the system checked itself. Its title names the generator and the beacon round and says it is a weekly result, not a certification.

**A preview is not a seal.** `agentic-datacenter weekly seal` makes the same picture from a local report, marked PREVIEW · NOT ISSUED, for a participant to see what their week came to.

## What a seal shows, and does not

It shows that the system's own workflow ran this week's drawn scenarios and reported this result, and that the report is the one GitHub saw attested there. It does not show that the gate behaved as reported: the participant runs the gate, not this project. That is the same as a result of kind `attested` (ADR 0050), and the seal says so.

## Tokens

Reading another repository's workflow runs and attestations uses the job's own token. If GitHub refuses it for artifacts of another repository, an optional read-only token, `ADC_SEALS_TOKEN`, is used instead; without either, no seal is issued and the job says why.
