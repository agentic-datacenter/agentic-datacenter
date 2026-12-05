# ADR 0077: A level for each enrolled system, from evidence

- **Status:** Proposed on 2026-12-05, and built with it in `tools/participants.py`. No seal, result or figure changes because of it.
- **Date:** 2026-12-05
- **SDD:** 12; ADR 0050, 0056, 0062, 0069
- **Prompted by:** the page of enrolled systems said what each system declares and what each run came to, but not how far along the journey each system is: connected, run once, taking part each week, with a result, with that result verified. A reader had to work it out from four tables.

## Decision

1. **Five levels, each resting on evidence.** `level()` in `tools/participants.py` works out a system's level from the files of this repository, and from the weekly registry when it is given. It never reads a level from an entry.
   - **L0 connected:** the entry says how the system is connected (`connection`), and it is not `not_yet`. This is the one step that rests on the entry's word: a run is what shows it.
   - **L1 checked:** a run of the system is kept: a first run in `reports`, or a result in `results`. Either was run here with the system's gate answering.
   - **L2 weekly:** a weekly run of the system counted for a seal: a seal in `seals/<id>/<week>.json` of the weekly registry that names the run it was judged from, whatever its colour (`tools/weekly_seals.py`). A grey seal for a week not taken part in, or whose run does not count, names no run and is not enough.
   - **L3 result:** a counted result, a month's or a season's Track D, that `tools/check_results.py` checks out from its own files.
   - **L4 verified:** someone independent verified a capability of the system, and Agentic-Datacenter's own tooling checked that: who made the check, that they are independent of the system, and that the version checked is the system's. No tool checks this yet, so no system is at L4 (`independent_checked` in `tools/participants.py` says so).
2. **Climbed in order.** Each level needs the one before it. A system that checks evidence has no weekly seal (ADR 0062), so the weekly step does not apply to it and it goes from L1 to L3.
3. **Attested is a property, not a level.** A result attested by the run that made it proves who made the files, not that someone independent verified anything. Every pull request verifies the attestation (`check_results.py --attestations`, a required check), and the level is shown as "L3, attested". It never lifts a system to L4.
4. **A listed verification is not a checked one.** An entry may say `independently_verified: yes`, and must then name `verified_by`, the https link of the check, and `verified_version`, the version checked; `yes` without both is refused. That is the entry's word. It is shown beside the level, "independent verification listed, not checked", with the link and the version, and never lifts a system to L4.
5. **Shown with what it rests on, and where it was read from.** The page of enrolled systems has a table of levels, and each system's page a line, such as `Level L2 (weekly run counted 2026-W50; no result yet), read from main and the weekly registry`, then each step and what it rests on. "Read from main" or "read from main and the weekly registry" tells a page in the repository from one on the site. A system with no level says why.
6. **What it was last run against, as the run recorded it.** `tested_against` in an entry gives the benchmark and the wire format of the newest run kept, and only as that run's summary or card records them. A gate's summary records its frozen benchmark version, but no run records the version of the gate protocol it used, so a gate's wire format is `unknown`, never today's. A verifier's card records its pack and the mapping its answers were read with (`adc-native-outcomes/1`). `tools/participants.py` writes it, and `--check` fails when it is typed by hand or out of date.
7. **Seals are read where the registry is.** The weekly registry is a branch of its own. The pages in the repository are written without it and say "weekly seals not read here". The site is built with it (`tools/participants.py --registry registry` in `docs.yml`), so the published pages show the weeks counted.

## A level is not a ranking

A level says how far along a system is, not how well it did. A REFUSED result checks out like a PASS, and an orange seal counts like a green one. Systems are listed by name, never by level.

## Not done

- The output of `gate check` pasted in a registration is not kept in this repository, so it is not read for L1. A run kept is.
- No level is shown on the seal or in the participant workflow.
- Nothing checks an independent verification yet, so L4 cannot be reached. A check of who verified, and of the version, is for a later change.
- A run does not record the gate protocol version it used. Until it does, a gate's wire format stays `unknown`.

## Consequences

The levels are tested on made-up entries and registries, offline (`tests/conformance/test_participants.py`). On 2026-12-05 the four enrolled systems stand at: Call4Agents none yet (not connected yet); NTI TrustEngine L1 (first run kept); REMORA L1 (results kept, none counted for a month); VATE L3, attested (its result of 2026-12 checks out and is attested by its run; no independent verification is checked). What each was last run against: NTI TrustEngine `benchmark-v1.9`, REMORA `benchmark-v1.7`, each with wire format unknown; VATE `verification-v1`, `adc-native-outcomes/1`.
