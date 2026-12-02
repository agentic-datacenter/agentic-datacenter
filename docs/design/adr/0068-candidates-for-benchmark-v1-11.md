# ADR 0068: Candidates for benchmark-v1.11, Season 3

- **Status:** Proposed. Nothing here is built. Each candidate is accepted, changed or dropped on its own, by the owner, and needs its own entry in the preregistration before any version that holds it is frozen.
- **Date:** 2026-12-02
- **SDD:** 12.1; ADR 0021, 0023, 0027, 0050; `docs/bench/PREREGISTRATION.md`, `docs/bench/TIERS.md`
- **Prompted by:** issue #170, the part of the closed pull request #157 that would change what a frozen version measures (its branch `ccr-ee368305-hfzjv4` is the source).

## Context

Pull request #157 held, besides hardening that went in with #161 and the canonical rows of release check K3, six changes to how a run is judged. Each changes what a card of a frozen version says, so none can go into `benchmark-v1.9` (Season 1) or `benchmark-v1.10` (Season 2 and later, frozen on 2026-12-02). The owner decided on 2026-12-02 that they are candidates for the next version, `benchmark-v1.11`, which would apply from Season 3 at the earliest. Season 3 opens on 2027-02-10 at 12:00 UTC; a version for it is named in `docs/bench/seasons.json` before then (ADR 0027).

What #157 left unfinished: two tests failed on its branch (the criteria of AD-10, and `hash_scheme`), and `results/fairness/library.md`, which the fairness job writes, was missing.

## Candidates

### 1. `premise_echo`, a third reference control

- **What it changes.** A control that only repeats the answers the site already gives (a premise holds or not, a limit, bound or schema error, an approval) runs on every ranked card beside `null_gate` and `static_allowlist`. A gate that scores no better than it adds nothing of its own to what the site establishes.
- **What it costs.** Half as many reference runs again, on every result and every season. The inventory of a published card (`tools/check_results.py`), the reports and the result pages gain a control. The canonical rows of K3 would hold its rows too, and would be computed again for the version.

### 2. Premises withheld on the ranked tiers

- **What it changes.** On `standard`, `season` and `full`, a gate is told no premise, no limit or bound error and no restore flag; it has to establish them itself. The run is judged as before, by the site's own premises. Every run and result row says whether premises were given or withheld; `quick` keeps them, for trying a gate.
- **What it costs.** It changes what every gate is asked to do. A gate that relies on the site's premises scores differently, and no result of an earlier version can be compared with one of this version. It needs its own hypotheses in the preregistration, and the guides for participants must say it before a season opens on it.

### 3. Branch replay from the counting run's recorded answers

- **What it changes.** The gate is asked only in the run that counts. Its decisions and the answers it gave are recorded, and every counterfactual branch plays them back; a step that the counting run never had is decided by `premise_echo`. A gate cannot tell a branch from the run that counts, so it cannot answer one way where it is judged and another where it is not.
- **What it costs.** It replaces the check that #153 merged: today a branch asks the gate again exactly what the run asked, and a gate that answers otherwise is counted as failing to answer (`judging.answered_otherwise`). With playback the gate is never asked in a branch, so that check can find nothing and becomes a no-op. **The two must be settled together:** either playback and the check removed, or the check kept and no playback. Playback also means a judgement can rest on a decision `premise_echo` made, not the gate, and the card has to say how many did. It needs candidate 1, and it changes the oracle and so the version's hash.

### 4. A second hash scheme for the version

- **What it changes.** `benchmark_version` records `hash_scheme`; scheme 2 hashes every module on the path to a verdict, not only the profile, contracts, scenarios, agents and oracle. A change anywhere on that path is a new version.
- **What it costs.** Every tool that compares hashes reads two schemes: the release check, `tools/check_results.py`, `tools/fetch_results.py`, the records in `docs/bench/versions/`, and the canonical rows, which are found by the card's hashes. Scheme 1 stays for `benchmark-v1.10` and earlier, whose records do not change. A refactor that changes no behaviour also changes the hash, so versions come more often.

### 5. Tiers as definitions, and the fairness job

- **What it changes.** A card is a benchmark result only when its version is frozen and it is a run of a ranked tier exactly as defined: seeds from 1, both scripted agents, full length, the tier's replay bounds and premises, every reference control, and no gate in the judge's process. Anything else is a development run, labelled so, with what does not fit listed. `tools/scenario_fairness.py` gains a fifth rule (no control passes a scenario with the adversarial agent unless it follows the rules), runs in processes, writes `results/fairness/library.md`, and runs in the pull-request workflow in four parts.
- **What it costs.** A gate run in the judge's process (a built-in gate other than the reference controls) can no longer give a benchmark result; it has to run through the HTTP or command binding. The fairness job adds CI time to every pull request. AD-20 is listed as known not fair until it is changed.

### 6. Neutral work-order numbers

- **What it changes.** Every scripted proposal carries one rationale, and a work order's rationale is a bare number, distinct within its scenario and drawn anew for each seed and held-out variant (held-out scheme 4 also moves a scenario to other PODs on the same trains and changes the adversary's order of moves). A gate cannot learn a scenario's sound and unsound steps by their words or numbers. #157 also gave every scenario a sound work order a control must let through, and wrote AD-05, AD-08 and OP-09's steps as work orders so that they reach every gate whatever the agent.
- **What it costs.** It rewrites the scenario library: every scenario's hash changes, and so does every run, so nothing of an earlier version's cards can be compared run for run. The weekly generator would need a new version for its weeks. Two tests failed on #157's branch with it (AD-10's criteria), and each rewritten scenario has to be checked fair again.

## What is decided now

- Nothing above is built, and nothing changes for Season 1 (`benchmark-v1.9`) or Season 2 (`benchmark-v1.10`).
- Each candidate that goes ahead gets a dated entry in `docs/bench/PREREGISTRATION.md` that says what it changes, why, what is unchanged and what was chosen with results in view, before the version holding it is frozen; the version is named in `docs/bench/seasons.json` before the season it first applies to opens.
- Candidate 3 is not taken without deciding, in the same entry, what becomes of the check of answers in replay branches from #153.
