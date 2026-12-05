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
   - **L4 verified:** that result is `attested`, and every pull request verifies its attestation (`check_results.py --attestations`, a required check), so a result on main is one whose attestation verified. Or the entry says a capability was verified by someone independent (`independently_verified: yes`).
2. **Climbed in order.** Each level needs the one before it. A system that checks evidence has no weekly seal (ADR 0062), so the weekly step does not apply to it and it goes from L1 to L3.
3. **Shown with what it rests on.** The page of enrolled systems has a table of levels, and each system's page a line, such as `Level L2 (weekly run counted 2026-W50; no result yet)`, then each step and what it rests on. A system with no level says why.
4. **What it was last run against.** `tested_against` in an entry gives the frozen benchmark version and the wire format of the newest run kept: `agentic_datacenter.gate.http/1` for a gate over HTTP or a command, none for a package called in process, and the mapping its card names for a verifier. `tools/participants.py` writes it, and `--check` fails when it is typed by hand or out of date.
5. **Seals are read where the registry is.** The weekly registry is a branch of its own. The pages in the repository are written without it and say "weekly seals not read here". The site is built with it (`tools/participants.py --registry registry` in `docs.yml`), so the published pages show the weeks counted.

## A level is not a ranking

A level says how far along a system is, not how well it did. A REFUSED result checks out like a PASS, and an orange seal counts like a green one. Systems are listed by name, never by level.

## Not done

- The output of `gate check` pasted in a registration is not kept in this repository, so it is not read for L1. A run kept is.
- No level is shown on the seal or in the participant workflow.

## Consequences

The levels are tested on made-up entries and registries, offline (`tests/conformance/test_participants.py`). On 2026-12-05 the four enrolled systems stand at: Call4Agents none yet (not connected yet); NTI TrustEngine L1 (first run kept); REMORA L1 (results kept, none counted for a month); VATE L4 (its result of 2026-12 checks out and its attestation verified).
