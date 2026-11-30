# ADR 0062: A verification track

- **Status:** Accepted on 2026-11-30.
- **Date:** 2026-11-30
- **SDD:** 12; ADR 0050, 0051, 0056, 0057, 0061
- **Prompted by:** an enrolled system that only verifies evidence. The benchmark was made for gates that decide live; it is this project's work, not the participant's, to give a verifier something it can answer and a result it can be shown for.

## Decision

1. **Challenge packs.** A case is an evidence bundle of a real run, as made or changed in one documented way (`verification.CHANGES`), with the verdict that calls for: `consistent`, `inconsistent` or `cannot_tell`. The frozen pack `verification-v1` is 21 cases from three runs, kept in `docs/bench/verification/verification-v1/` with its hash and expected verdicts in `docs/bench/versions/verification-v1.json`; it is never made again. A week's pack is made from the week's beacon randomness from the week's scenarios under the two reference controls, and the weekly record keeps its name, hash and expected verdicts.
2. **A verifier is a command,** `ADC_VERIFIER`, given one case at a time (a read-only copy and a JSON request) and answering in JSON; its native answer is kept. It may answer with a `verdict`, or with its own `native_outcome`, read through the versioned table `adc-native-outcomes/1` (`matched`, `supported_under_local_assumptions` → consistent; `mismatch`, `contradictory` → inconsistent; `not_assessed`, `insufficient`, `unsupported` → cannot_tell); its own word is kept beside the verdict. What it says it did not check (`not_checked`, `unsupported`) is kept and never counted as checked. No answer in time, or neither a verdict nor a word the table reads, is an error for that case.
3. **The card (`adc-verification-card/2`)** names the verifier and its exact version, the commit of Agentic-Datacenter, the pack and each case's bundle hash, the mapping used, expected and given per case with the native outcome, positive controls (consistent cases) and negative controls (the others; a change detected is a negative control that held), failures by kind (bundle integrity, evidence mapping, verifier execution, semantic assessment), what was not checked, and how to reproduce it. It counts apart `false_accept`, `false_reject`, `undecided`, `overstated` and `errors`, and never adds them up. PASS only when every case was answered without error, with no false accept, no false reject and nothing undecided that the evidence decides; REFUSED with a false accept or reject; INCOMPLETE otherwise. A verifier that says `consistent` to everything is REFUSED, and one that says `cannot_tell` to everything is INCOMPLETE.
4. **Published as any result:** `bench record` records the card, the participant's workflow attests it, and `tools/fetch_results.py` reads it from an enrolled system's run and `tools/check_results.py` checks it again against the frozen pack. It has its own section and report page, with counts and no gate figure.
5. **The seal:** a verifier's week is GREEN when every case was answered with no false accept and no false reject, ORANGE otherwise, GREY without taking part (`verification.judge_week`, for ADR 0056).

## What it does not show

What a verifier said of these bundles, not that it verifies anything else. The bundles are the simulator's own, unsigned records (ADR 0061). The verifier runs in the participant's own workflow: a result is attested, not independently reproduced.
