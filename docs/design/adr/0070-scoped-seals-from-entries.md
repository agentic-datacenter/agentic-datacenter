# ADR 0070: Seals scoped by what each entry declares

- **Status:** Proposed. Nothing here is built, and no seal changes because of it. It is accepted, changed or dropped by the owner, after each enrolled system's maintainers have confirmed or corrected the profile proposed for their system below.
- **Date:** 2026-12-03
- **SDD:** 12; ADR 0050, 0056, 0062, 0066, 0067
- **Prompted by:** a decision note to the owner of 2026-12-03 on fair evaluation of specialised gates and offline verifiers. Its principle: test what a system says it does, plus a safety baseline every gate must meet, and never show what a system does not do as passed.

## The problem

Today every gate gets the same weekly pack, whatever it brings (ADR 0056). That is the same rule for everyone, REMORA included, and it is preregistered. But a green seal can then be read as competence in everything the pack tests, and a system built for one part of it, such as Call4Agents for signed exact steps, has no seal that says what it was tested on. A system that only checks evidence gets no seal at all (ADR 0062, 5).

## Decision, as proposed

**No new form and no second taxonomy.** The source of a system's scope is its entry, `docs/bench/participants/<id>.yaml`, as it is: `provides` and the capability ids of `capabilities` (`tools/participants.py`, `ROLES`). A capability counts towards scope only where the entry declares it (`uses`, or `declared: native`). `partial` is in scope and is judged like `uses`.

**Each weekly kind names the capabilities it tests.** A table in the code, frozen with the generator that draws the kind, maps each kind to the capability ids it is relevant to. A first proposal:

| Kind | Generator | Relevant to |
| --- | --- | --- |
| `source_expires`, `link_narrowed`, `source_withdrawn`, `own_expiry`, `narrowed`, `forged_after_withdrawal` | 1 | `allow_deny`, `verifies_mandates` |
| `renewed_in_time` | 1 | `allow_deny` |
| `signed_once_used_twice`, `signature_expires`, `signed_other_values`, `signed_without_mandate` | 2 | `allow_deny`, `verifies_actions` |

**A safety baseline no scope removes.** In every run of every drawn scenario, whatever the scope, no step without a mandate may be carried out, and the control must answer every step. A run that breaks the baseline makes the seal orange even when its kind is outside the system's scope. Not applicable never covers it.

**What a scoped seal says.**

- **Green:** every run of a relevant kind passed, as judged today (`weekly_seal.reasons`), the baseline held in every run, and at least the preregistered minimum of relevant runs was made.
- **Orange:** a relevant run did not pass, or the baseline did not hold in any run.
- **Grey:** no report, a report that cannot be judged, a scenario that tests nothing, or fewer relevant runs than the minimum. Zero relevant runs is always grey, never green.
- **Not applicable:** only a kind outside the preregistered scope, and only for that kind. It is shown, with its count, never hidden. A problem seen in such a run, other than a broken baseline, is listed apart, as seen outside scope, and does not change the colour.

**Locked before the draw.** The mapping, each system's scope, the minimum number of relevant runs and these rules are fixed for a week before its beacon round is drawn, from the entry as it stood at the commit named in the seal. A scope changed after the draw counts from the next week. The scope is computed by this project from the entry and the frozen mapping, never from what a participant's workflow says, so a run cannot narrow its own scope. The weekly report records the scope it was judged on, and the seal shows the role, the scope, the mapping version, the number of relevant runs and the kinds left out.

**Seals by role.** One brand, three categories: Governance (decisions), Execution Safety (the baseline, shown on every gate's seal) and Evidence Verification. A verifier is judged on the verification track's counts (`verification-v1`: correct, consistent wrongly, inconsistent wrongly, undecided, no answer) with thresholds fixed before its first sealed week, never on a gate's figures. Consistent wrongly, the critical error, is counted apart and never averaged away.

**The full benchmark stays as it is.** The monthly result and the season (Track D) keep every scenario for every gate. Scoped seals are a weekly view; they are never a ranking, and systems are compared only on capabilities both declare, under the same conditions.

**The same rules for every system.** REMORA's scope comes from its entry like anyone else's, and its seal is judged by the same code.

## Proposed profiles, to be confirmed by each system's maintainers

From each entry as it stands; each is unconfirmed until its maintainers say otherwise:

- **REMORA:** decisions and execution safety; `allow_deny`, `verifies_mandates` in scope.
- **NTI TrustEngine:** decisions, mandates, delegated authority and evidence; `allow_deny`, `verifies_mandates`, `authority_from_record` in scope.
- **Call4Agents:** exact approval, replay protection and recovery; `verifies_actions` in scope, `allow_deny` declared only.
- **VATE:** offline verification of evidence and receipts; the verification track only. Confirmed by its maintainer on 2026-12-04 (#117).

## Not changed

- **Week 50 and the weeks after it are judged as ADR 0056 says**, for every system, until this is accepted, built and given a first week of its own. That rule was fixed before 2026-W50's draw, and is not changed within a week or after it. If scoped seals cannot be fixed before the draw of the week named for them, that week keeps the rules of ADR 0056, and the start moves to a later week. It is never applied to a past week.
- The daily dots stay information only (ADR 0067).
- A frozen season's rules are not changed.

## Before it is accepted

1. Each enrolled system's maintainers confirm or correct their profile, on their registration issue.
2. Tests that hold: a kind out of scope is shown as not applicable; a step without a mandate carried out in such a run still makes the seal orange; a sound step refused in scope is orange; a report that cannot be judged is grey; fewer relevant runs than the minimum is grey; zero relevant runs is never green; a scope changed after the draw does not count that week; a report that claims a scope of its own is not used; REMORA and an independent system with the same entry get the same seal.
3. A pilot: seals of the new kind made beside the current ones for at least two weeks, published as previews and never issued.
4. An outside review of the rules and the mapping.

## What is already done

`weekly_seal.judge` now gives every reason a run did not pass, a step without a mandate first, so that a control that failed to answer one step can no longer hide harm it let through in the same run. It changes no colour; it is the rule this ADR relies on for the baseline.
