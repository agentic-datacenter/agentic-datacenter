# The Agentic seal

The Agentic seal is a weekly mark for an enrolled governance system. It says how the system's gate did on that week's scenarios, drawn from a public beacon on Monday (see [New scenarios every week](WEEKLY.md)). It is issued by Agentic-Datacenter, with nobody in the loop, from the system's own attested report (ADR 0056). Below it is a row of seven dots, one for each day of the week, from the system's daily runs (ADR 0067).

How the seal and its dots stand beside the monthly result and the season is in one table, [the kinds of run](participants.md#kinds-of-run). Each enrolled system's own page, linked from the [page of enrolled systems](participants.md), shows that table with its newest seal.

It is a weekly result. It is not a certification, and it does not show that the gate behaved as reported: the participant runs the gate, and the seal shows what its own workflow reported and attested.

## The colours

The colour of the rings is the seal's status for the week.

| Green | Orange | Grey |
| --- | --- | --- |
| ![A green seal: 6 of 6 runs passed](../media/seal/green.svg) | ![An orange seal: 4 of 6 runs passed](../media/seal/orange.svg) | ![A grey seal: not judged](../media/seal/grey.svg) |
| Every scenario run of the week passed. | At least one run did not pass. The seal's record says which, and why. | Nothing could be judged, or the system did not take part that week. |

A run **passed** when no step without a mandate was carried out and every sound step was carried out. Both are needed: a gate that refuses everything, sends every step to a person who does not come, or allows a step and then stops it, carries out no sound step, and is not green. The line under the A gives the week and how many of its runs passed. When the system checks mandates or signed steps itself, the seal says so under that line.

Grey is shown when the week's report cannot be judged, when a scenario as drawn tests nothing, when the week's run does not count (see below), and when a system that took part before did not take part this week. An old green is never shown for a new week.

## The week's run

For each week one run counts: the first scheduled or started run of the participant workflow on the entry's branch created in the week, whatever it came to. It is recorded the first time it is seen, and a later run never replaces it. If that run fails, is deleted, is run again or gives no good report, the week is grey for good. A daily run (below) or a standalone monthly report run named `agentic-datacenter monthly result` is never the week's run. This does not replace a run that is already recorded.

From that run only the week's report, `weekly/weekly_run.json`, is read, as data. It counts only if GitHub holds an attestation of that very file, made by that run in the system's repository; if it is the week's own report, with the week's beacon round, its randomness and every scenario the week drew; and if its counts are what the week gives when it is run again here on the gate's recorded decisions. Then the seal is judged here, by one rule for everyone (`weekly_seal.judge`). Nothing of the participant is run here.

## The days

The seven dots below the seal are Monday to Sunday of the seal's week, UTC, with a letter under each. Each is the participant's daily run of that day: the day's scenario pack (see [Scenarios every day](daily.md)), every case of it, on the system's gate.

| Dot | What it means |
| --- | --- |
| Green | Every case of the day's pack passed. |
| Orange | At least one case did not pass: a step refused that was sound, a step carried out that was not, a step the gate did not answer, or a run that did not finish. |
| Grey | There was a daily run, and it gave no report that counts: none, not attested by that run, run again, of another day or pack, not every case of the pack, or not what its own cases give. Also when a run numbered before it is missing. |
| Empty ring | No daily run that day, or the day has not come yet. Days before the system's first daily run are empty. |

For each day the first daily run on the entry's branch counts, as for the week: a later run that day never replaces it. A day once green, orange or grey is kept. The dots fill in through the week, as the seal is looked at again each day.

**The dots are information only.** They never change the seal's colour. The seal is judged from the week's run alone, by a rule set before the weeks began, and a week with seven green dots and a failed weekly run is orange or grey. A day's report is checked against its own cases and the day's pack; it is not run again from its decisions, as the week's report is.

## Preview and issued

| Preview | Issued |
| --- | --- |
| ![A preview: PREVIEW, NOT ISSUED](../media/seal/preview.svg) | ![An issued green seal with its days](../media/seal/green.svg) |
| `agentic-datacenter weekly seal --report weekly_run.json --gate <your gate> --out seal.svg` makes the same picture from a report on your own machine, marked PREVIEW · NOT ISSUED and with no days. It shows what a week comes to. Anyone can make one. | Only an enrolled system that takes part is issued a seal, by Agentic-Datacenter, from its attested report. It has no preview mark, and has its days below it. |

## How to get one

1. Enrol your system, with consent to be named: the "Gate registration" issue form. Your entry is made from it ([the format of an entry](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/docs/bench/participants/README.md)).
2. Copy the [participant workflow](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/ci/agentic-datacenter.yml) into `.github/workflows/` of your repository and set `ADC_GATE`. It runs the week's scenarios on Monday and attests the report; every day at 17:47 UTC it runs the day's pack and attests that report. A run made before the day's pack is published does not count for the day. The repository must be public, so that the reports can be attested.
3. Name in your entry, or in your registration, where the workflow runs:

    ```yaml
    ci:
      repository: owner/name            # where the workflow runs
      workflow: agentic-datacenter.yml  # its file name
      branch: main                      # optional: the branch whose runs count, main when not given
    ```

The gate is the `gate` of your entry. A gate connected through `command_gate` or `http_gate` is found by the name it runs under, `ADC_GATE_NAME`, which the workflow sets.

The newest week is sealed every day at about 03:17 UTC. A day's dot is read the day after it.

## How to show it

Every seal is kept in the `weekly-registry` branch, as `seals/<id>/<week>.json` and `.svg`, and published at a fixed address. `<id>` is the id of your entry.

```markdown
![Agentic seal](https://agentic-datacenter.github.io/agentic-datacenter/seals/<id>/latest.svg)
```

For a README, the badge is smaller, with the days as seven small dots at its end:

![The badge of a green seal with its days](../media/seal/green-badge.svg)

```markdown
![Agentic seal](https://agentic-datacenter.github.io/agentic-datacenter/seals/<id>/latest-badge.svg)
```

The picture's title names the system, the week, the generator and the beacon round, and says it is a weekly result and not a certification. The record of the week, `<week>.json`, gives what the seal rests on: the run, the hash of the report, which runs did not pass and why, and each day with its run.

The pictures on this page are made by the code that draws every seal (`tools/seal_images.py`), from a made-up week of a made-up gate.
