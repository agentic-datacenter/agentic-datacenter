# ADR 0067: A dot for each day under the seal

- **Status:** Accepted on 2026-12-02 by the owner.
- **Date:** 2026-12-02
- **SDD:** 12; ADR 0050, 0056, 0065
- **Prompted by:** the owner's wish that the seal show how a system did on each day of its week as well, without changing what the seal says. The picture the owner approved: the seal as it is, and below it a row of seven dots, Monday to Sunday, a letter under each, and a line with the week and how many of its runs passed.

## Decision

**The seal does not change.** Its colour is judged as before, from the week's counted run, by `weekly_seal.judge` and its counts (ADR 0056). That rule is preregistered. The days are shown beside it and are information only: whatever the days are, the seal's colour is the one the week's report gives.

**A daily run in the participant workflow.** `examples/ci/agentic-datacenter.yml` gets a third schedule, every day at 05:47 UTC, and a `daily` input for a run started by hand. Such a run is named `agentic-datacenter daily` (`run-name`), and only it. It runs one job, `daily`: the day's pack from the `daily-registry` branch (ADR 0065), at the commit it was drawn with, every case of it, on the participant's gate (`agentic-datacenter daily run --whole-pack`). Its report, `daily-run-<day>.json`, is uploaded as `adc-daily-report-<run id>` and attested by its own job, `attest-daily`, which runs no code, as the job `attest` does for the weekly report. The job `gate` does not run on a daily run.

**A daily run is never the week's run.** `tools/weekly_seals.py` does not count a run named `agentic-datacenter daily` as the run of the week. Without this, a daily run made on Monday before the weekly one, or after a Monday the scheduler missed, would be the first run of the week, give no weekly report, and make the week grey for good.

**What a dot is.** For each day, the run that counts is the first run of the workflow on the entry's branch, scheduled or started by hand, created that UTC day and named as a daily run, whatever it came to. It is recorded the first time it is seen, and a later run of the day never replaces it: the same rule as for the week.

- **Green:** the report is attested by that run, is of that day and of the pack this project published for it, holds every case of the pack once under the entry's gate, its overall status is what its cases give, and every case passed.
- **Orange:** the same holds, and a case did not pass (REFUSED, ERROR or INCOMPLETE).
- **Grey:** the run gives no such report: none, more than one, not attested by that run, run again, gone, of another day or pack, not the whole pack, or not what its own cases give; or a run numbered before it is missing.
- **Empty:** no daily run that day, or the day has not come. Days before a system's first daily run are empty, so a system that has not taken up the daily run shows seven empty dots.

A day once green, orange or grey is kept for good. `tools/weekly_seals.py issue` looks up the days of a seal that is kept as well, every day, so the dots fill in through the week; it writes them into the seal (`days`: seven entries, each with `date` and `status`) and into its pictures. The days are read in `tools/seal_days.py`.

**Not counted again.** A day's report is checked against its own cases and the day's pack, not run again from its decisions as the week's report is (ADR 0056). Counting every system's day again would take minutes per system each day, and a day changes no seal.

## Consequences

- The picture of an issued seal is 240 by 316 instead of 240 by 240; a preview made from a local report has no days and keeps its size. The badge has seven small dots at its end.
- A participant must copy the new workflow to get dots. Until then its dots are empty, and its seal is as before.
- The daily run costs one short job a day in the participant's repository.
- When the day's first daily run comes before this project has published the day's pack, the run fails, and the dot is grey: a run started later that day does not replace it. The schedule is three hours after the pack is usually published, for that reason.

## Not done

- No notice is sent about a day.
- Nothing about a day reaches the monthly result.

## Amendment, 2026-12-17: the run that counts is made once the day is published

From 2026-12-05 GitHub started the scheduled `daily` run of this repository between 10:00 and 22:00 UTC, not at 02:17, so a participant's daily run at 05:47 UTC found no pack. That run was the first of the day, so it counted, and every day was grey for a reason that was not the participant's. Two changes follow. The run that counts for a day is now the first daily run made once the day's manifest was first committed to the `daily-registry` branch (`tools/seal_days.py`). A run made before then is not the day's attempt, and a day with no such run stays empty. The participant workflow runs the day's pack at 17:47 UTC, and `daily` here is tried at 02:17, 08:17 and 14:17 UTC. Days that were already settled grey are kept, as this ADR says.
