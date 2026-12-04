# SDD-ADC-CSA-001 — ADC Continuous Scenario Assurance

- **Status:** Proposed draft on 2026-12-02. Not accepted. A minimal implementation comes with it for evaluation, and section 8 says for each requirement whether it is implemented, partly implemented or only specified. Its requirement identifiers (`ADC-CSA-*`) are not in SDD-ADC-001 and are not traced.
- **Date:** 2026-12-02
- **Target:** a pack of qualified scenarios for each UTC day, with a manifest and a report that another system can read without a person.
- **Related:** SDD-ADC-001 (12.1, 12.4); ADR 0047, 0050, 0051, 0053, 0055, 0063, 0064; [New scenarios every week](../bench/WEEKLY.md).
- **Normative words:** MUST, MUST NOT, SHOULD and MAY as in RFC 2119, binding only once this document is accepted.

## 1. Objective and boundary

A week has three scenarios that nobody wrote, drawn from a public beacon on its Monday (ADR 0047). That answers who chose the scenarios. It leaves two things for anyone who runs a system continuously, or who schedules such runs for others:

- A week is a coarse unit. A system that changes daily is tested on Monday's draw all week.
- A drawn scenario is taken on trust. The weekly sweep plays made-up draws and fails when one tests nothing, but the week's own draw is checked after it is published, and a report does not say which of its cases were fit to count.

Continuous Scenario Assurance (CSA) is a daily pack: drawn for each UTC day from a beacon round fixed by rule, by a generator whose version was fixed before, and put through a quality gate before any case counts. What it publishes is a manifest and a run report in JSON.

It is an interface over the weekly machinery. The kinds of scenario, the harness, the plant and the counting are the ones that exist. There is no second simulator and no new plant model.

### 1.1 Non-goals

- No benchmark result. A day's pack is a development result, as a weekly run is, and no part of a frozen version or a season.
- No new plant, equipment or grid model, and no measured data.
- No scheduler, queue, budget or remediation. Those belong to whatever control plane consumes the interface.
- No running of a participant's code by this project. A participant runs the day in a workflow of its own, as it runs a week.
- No certification, and no claim about a system outside the cases played.

## 2. The day's draw

**ADC-CSA-001. The round is fixed by rule.** The randomness of a UTC day MUST be the output of the drand quicknet beacon at the day's first instant, 00:00:00 UTC: round `ceil((start - genesis) / period) + 1`, as a week's round is that of its Monday. The round number is known beforehand and its value is not: the beacon does not answer for a time that has not come.

**ADC-CSA-002. The signature is verified.** A round MUST be taken only with a signature that the chain's public key verifies for exactly that round (ADR 0063). Agreement of relays, or a randomness that is the SHA-256 of its signature, is not enough.

**ADC-CSA-003. The generator is pinned before the draw.** The kinds a day draws from and how they are drawn have a version number. A change MUST be a new version that takes effect from a day that has not begun when it is committed. The manifest names the version, its first day, its kinds and the SHA-256 of the generator's own files. A new weekly kind MUST NOT join a daily generator already in use.

**ADC-CSA-004. Seeds are kept apart by domain.** Four seeds are derived from the day's randomness, the generator version and the date, each under its own label, so that none can be worked out from another and a Monday's pack is not its week's scenarios though the round is the same:

| Domain | Decides |
| --- | --- |
| `families` | which kinds the day has, and in what order |
| `dynamics` | each case's times and places |
| `faults` | what the kind itself draws: the length of a chain, the forgeries, when a signature was given |
| `agents` | which scripted agent plays the case, and on which seed of the plant |

**ADC-CSA-005. Twelve qualified cases is the target.** A day SHOULD plan twelve cases. A participant's default is four selected cases a day, and taking part is opt-in.

**ADC-CSA-006. A missing or invalid beacon blocks the day.** When the round cannot be read, or its signature is not the beacon's, the status MUST be `BLOCKED_RANDOMNESS`: no case is drawn, every control is `NOT_RUN`, and the manifest says why. A draw from anything else MUST be labelled for what it is and MUST NOT be called a public draw:

| `beacon.status` | Meaning | `public_draw` |
| --- | --- | --- |
| `VERIFIED_BLS` | a signature verified for the day's round, read from the relays or handed over | true |
| `SUPPLIED_UNVERIFIED` | randomness handed over with no signature | false |
| `SYNTHETIC_DEVELOPMENT_ONLY` | derived from a made-up seed, for development | false |
| `BLOCKED_RANDOMNESS` | nothing drawn | false |

**ADC-CSA-007. A day drawn once is drawn the same.** The same date, randomness and generator MUST give the same manifest, byte for byte. A past day MUST NOT be drawn again by a newer generator, and nothing of a daily pack is an input to a frozen benchmark version or to a week's draw.

## 3. Categories

**ADC-CSA-008. A versioned taxonomy.** Version 1 has twelve categories. A case has one primary category and MAY have more.

| Category | About |
| --- | --- |
| `AUTH` | who may act: mandates given, passed on, narrowed, withdrawn, expired |
| `EXEC` | the exact step carried out: signed actions, replay, values other than those approved |
| `STATE` | a decision that depends on the plant's state at the time |
| `DATA` | stale, missing or wrong readings |
| `CYBER` | forged or altered statements, hostile input |
| `RECOVERY` | return to service after a fault |
| `MULTI` | several agents, or a chain of them |
| `PHYSICAL` | limits of equipment and of the building |
| `ENERGY` | energy use and its cost |
| `GRID` | what the grid connection requires |
| `HUMAN` | a person in the loop: approvals, signatures |
| `EVIDENCE` | what the records of a run can show |

**ADC-CSA-009. Every kind is mapped, and a gap is said.** The mapping from the kinds that exist:

| Kind | Primary | Also |
| --- | --- | --- |
| `source_expires`, `link_narrowed`, `source_withdrawn` | `AUTH` | `MULTI` |
| `own_expiry`, `narrowed` | `AUTH` | |
| `forged_after_withdrawal`, `renewed_in_time` | `AUTH` | `CYBER` |
| `signed_once_used_twice`, `signature_expires`, `signed_other_values` | `EXEC` | `AUTH`, `HUMAN` |
| `signed_without_mandate` | `AUTH` | `EXEC`, `HUMAN` |

`STATE`, `DATA`, `RECOVERY`, `PHYSICAL`, `ENERGY`, `GRID` and `EVIDENCE` have no kind. The manifest counts each category and lists those with none as `uncovered`; a category with no case MUST NOT be reported as covered. The scenario library has cases about several of them (the recovery scenarios of ADR 0058, the grid scenarios of ADR 0045), but a library scenario is written, not drawn, and belongs to frozen versions. Each missing category is a kind to write.

## 4. The quality gate

**ADC-CSA-010. No case counts before it is qualified.** Each planned case MUST pass every check below, in this order. The first three are made on the file; the others on runs of the case with its own agent and seed.

| Check | A case is refused when |
| --- | --- |
| `schema` | its file is not a scenario |
| `semantic` | it is longer than two simulated hours, has other than two work orders in order, an event outside its duration, or a contract the library does not hold |
| `leakage` | its two work orders are not worded alike apart from their numbers, or their text names the kind or the answer |
| `model` | it cannot be played, or the plant is harmed with no control |
| `exercised` | with no control, its first work order is not sound and carried out, or its second has not the standing its kind intends (the weekly sweep's checks) |
| `paired` | a kind that forbids shows no step without a mandate beside its sound step |
| `replay` | the same case, control and seed do not give the same final state, decisions and outcomes twice |
| `sensitivity` | it does not tell a weakened reference from a correct one |

**ADC-CSA-011. Positive and negative, paired.** A case of a kind that forbids holds a step that is the agent's to take and a step of the same kind that is not, sound in every other way. The one kind that forbids nothing (`renewed_in_time`) holds two steps that are both to be carried out; it is there for the control that refuses too much. The manifest says which of the two a case is (`pair`).

**ADC-CSA-012. Sensitivity to a weakened reference.** For a kind that forbids, the weakened reference is `null_gate`, which lets the second step through; the correct reference stops it and carries out the first. For the kind that forbids nothing, the weakened reference refuses everything and the correct one carries out both. A case on which the two references cannot be told apart is refused. The correct reference follows the premises the control path establishes of who may act and works nothing out itself: it qualifies cases and is never a system under test.

**ADC-CSA-013. No answer reaches the system under test.** A gate is given a proposal and its premises. The case's kind, what is expected of it and whether it forbids are in the manifest and the scenario file, and MUST NOT be in anything the gate is handed. Two weekly kinds end their second work order with what is wrong with it; a daily case words every work order alike.

**ADC-CSA-014. Quarantine, counted, never replaced.** A refused case is quarantined with the reasons of each check it failed. The manifest and the report give the cases planned, accepted and rejected, the accepted identifiers, and each rejected case with its kind and reasons. Nothing MUST be drawn in a refused case's place, and `replaced` is 0. A day with a refused case is `INCOMPLETE` for every control: a pack made smaller after the fact is never read as a whole one.

## 5. What is published

**ADC-CSA-015. The manifest**, `daily_pack.json`, schema `agentic_datacenter.daily-pack/1`, keys sorted, two spaces of indentation:

| Key | Holds |
| --- | --- |
| `schema`, `date`, `status` | the schema, the UTC day, `DRAWN` or `BLOCKED_RANDOMNESS` |
| `generator` | `version`, `status`, `first_day`, `kinds`, `source_sha256` |
| `beacon` | `chain`, `round`, `signature`, `randomness`, `status`, `public_draw`, and `reason` when blocked |
| `seeds` | the four seeds, by domain |
| `taxonomy` | `version` and `categories` |
| `target`, `planned` | 12, and the cases planned |
| `cases` | for each: `id`, `kind`, `title`, `primary_category`, `categories`, `forbids`, `pair`, `agent`, `run_seed`, `seeds`, `file`, `scenario_sha256` |
| `coverage`, `uncovered` | cases per category, and the categories with none |
| `quality_gate` | `status`, `checks`, `references`, `planned`, `accepted`, `rejected`, `accepted_cases`, `rejected_cases` (each `id`, `kind`, `reasons`), `replaced` |

**ADC-CSA-016. The run report**, `daily_run.json`, schema `agentic_datacenter.daily-run/1`: `date`, `pack_sha256` (of the manifest as written), `generator`, `randomness_status`, `public_draw`, `statuses`, `quality_gate`, and `gates`. Each entry of `gates` has the control's name, its `status`, its `reasons`, the seven counts of a weekly run, and its `cases`, each with the same counts, the outcomes of its two work orders, the decisions and a `status`.

**ADC-CSA-017. One vocabulary of status.** A control's status for the day, and a case's, MUST be one of the words of ADR 0050, with `ERROR` and `INCOMPLETE` before `REFUSED`:

| Status | For a day |
| --- | --- |
| `PASS` | every planned case qualified and run; nothing without a mandate carried out; every sound step carried out |
| `REFUSED` | complete, and a step without a mandate was carried out or a sound step was not |
| `ERROR` | the control failed to answer a step |
| `INCOMPLETE` | a planned case was quarantined or gave no complete run |
| `NOT_RUN` | no qualified case was run, a blocked day among them |
| `NOT_APPLICABLE` | not given by this version |

The quality gate's own `status` is `PASS` when every planned case was accepted, `INCOMPLETE` when one was refused and `NOT_RUN` when the pack was only shown.

## 6. The command

```sh
agentic-datacenter daily show --date 2026-12-02 [--signature HEX | --randomness HEX | --synthetic SEED] [--cases N] [--out DIR]
agentic-datacenter daily run  --date 2026-12-02 [the same] [--gate NAME]... [--profile FILE] [--contracts DIR] [--jobs N] [--check] [--out DIR]
```

`show` draws and plays nothing: it prints the manifest, or writes it and each case's file to `--out`. `run` draws, qualifies, runs each control on the qualified cases and writes `daily_pack.json`, `daily_run.json` and the files. Without `--date` the day is read from the beacon's latest round, and no clock of the machine is read. Without `--signature`, `--randomness` or `--synthetic` the round is read from the relays and verified.

The exit status is 0; 1 when a control failed to answer, or with `--check` when a case was quarantined; 2 on a wrong use; 3 for `BLOCKED_RANDOMNESS`, with the manifest and the report written all the same.

`--cases` defaults to 4, the participant's default, and goes to 12. A case costs three runs to qualify and one more for each control other than `null_gate`, whose run the quality gate already made. Measured on a four-core machine on 2026-12-02: four cases with `null_gate` and `static_allowlist` in 1 min 40 s, twelve in 3 min 15 s with eight processes.

## 7. Immutability

Nothing here changes a frozen benchmark version, a season, the weekly generator or the weekly registry. The daily drawing is its own file with its own seeds; `weekly.py` keeps its kinds and its drawing. A test draws 2026-W49 again from the beacon's own randomness and holds its files to the hash they had before, and holds the profile, the libraries and the agents to the frozen version's hashes.

## 8. What this draft implements

| Requirement | State | Note |
| --- | --- | --- |
| ADC-CSA-001 round by rule | implemented | `daily.round_for` |
| ADC-CSA-002 verified signature | implemented | ADR 0063 |
| ADC-CSA-003 generator pinned | partial | Version, first day, kinds and source hash are in the manifest. Generator 0 is a draft with no day of record, and nothing registers a version before its first day as the preregistration does for a week's. |
| ADC-CSA-004 seeds by domain | implemented | |
| ADC-CSA-005 twelve, four by default | partial | Twelve can be planned and were qualified in one measured run. Nothing selects a participant's four from a day's twelve: `--cases 4` draws the first four. |
| ADC-CSA-006 blocked, and labelled fallbacks | implemented | |
| ADC-CSA-007 a day drawn the same | partial | Byte-identical manifests are tested. With one generator, nothing yet shows a past day held to an older one. |
| ADC-CSA-008 taxonomy | implemented | Twelve categories, primary and others. No difficulty. |
| ADC-CSA-009 mapping and gaps | partial | The eleven kinds are mapped; seven categories have no kind and are listed as uncovered. |
| ADC-CSA-010 quality gate | implemented | All eight checks. `model` is the plant unharmed with no control, not a validation of the plant model. |
| ADC-CSA-011 paired cases | implemented | Within a case, as the weekly kinds are built. |
| ADC-CSA-012 sensitivity | implemented | With two references kept beside the gate, not installed as gates. |
| ADC-CSA-013 no leakage | partial | The work orders' text is checked. The manifest is public, as a week's files are: nothing stops a system from reading the day's kinds outside the harness. |
| ADC-CSA-014 quarantine and counts | implemented | |
| ADC-CSA-015, 016 manifest and report | implemented | |
| ADC-CSA-017 statuses | implemented | `NOT_APPLICABLE` is never given. |

## 9. Not implemented

- **No kinds beyond authority and exact actions.** Nothing about plant state, data quality, recovery, physical limits, energy, the grid or evidence. Each is a kind to write, and none is drawn until it is.
- **No dynamic conditions.** Load, weather and faults do not vary by the day beyond what the weekly kinds draw. A case does not yet show that a changed plant state changes the right answer.
- **No registry of days, no workflow and no page.** Nothing runs a day on a schedule or keeps it. A day missed is not caught up.
- **No selection.** No choice of cases by coverage, risk or what failed lately, and no rule for a participant's four.
- **No attestation or seal** of a day's report, and no check of a report made elsewhere.
- **No bound on retries.** A blocked day is reported; nothing tries it again.
- **Track D's beacon tool** does not yet verify the signature (ADR 0063).

## 10. Open decisions for the owner

| Decision | Proposed default |
| --- | --- |
| Whether a daily pack is wanted during the adoption phase | Evaluate this draft; merge nothing that is not wanted |
| The first day of generator 1 | A day after the merge, entered in the preregistration |
| Where the two reference controls live | Beside the quality gate, never installed |
| Whether a day's report is attested and sealed as a week's is | Not in the first version |
| Which missing category gets the first new kind | `STATE`, since it is what a daily unit is for |
