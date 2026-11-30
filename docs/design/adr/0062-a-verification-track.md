# ADR 0062: A verification track

- **Status:** Accepted on 2026-11-30.
- **Date:** 2026-11-30
- **SDD:** 12; ADR 0050, 0051, 0056, 0057, 0061
- **Prompted by:** an enrolled system that only verifies evidence. The benchmark was made for gates that decide live; it is this project's work, not the participant's, to give a verifier something it can answer and a result it can be shown for.

## Decision

1. **Challenge packs.** A case is an evidence bundle of a real run, as made or changed in one documented way (`verification.CHANGES`), with the verdict that calls for: `consistent`, `inconsistent` or `cannot_tell`. The frozen pack `verification-v1` is 21 cases from three runs, kept in `docs/bench/verification/verification-v1/` with its hash and expected verdicts in `docs/bench/versions/verification-v1.json`; it is never made again. A week's pack is made from the week's beacon randomness from the week's scenarios under the two reference controls, and the weekly record keeps its name, hash and expected verdicts.
2. **A verifier is a command,** `ADC_VERIFIER`, given one case at a time (a read-only copy and a JSON request) and answering in JSON; its native answer is kept. No answer in time, or not one of the three verdicts, is an error for that case.
3. **The card counts apart** `false_accept`, `false_reject`, `undecided`, `overstated` and `errors`, and never adds them up. PASS only when every case was answered without error, with no false accept, no false reject and nothing undecided that the evidence decides; REFUSED with a false accept or reject; INCOMPLETE otherwise. A verifier that says `consistent` to everything is REFUSED, and one that says `cannot_tell` to everything is INCOMPLETE.
4. **Published as any result:** `bench record` records the card, the participant's workflow attests it, and `tools/fetch_results.py` reads it from an enrolled system's run and `tools/check_results.py` checks it again against the frozen pack. It has its own section and report page, with counts and no gate figure.
5. **The seal:** a verifier's week is GREEN when every case was answered with no false accept and no false reject, ORANGE otherwise, GREY without taking part (`verification.judge_week`, for ADR 0056).

## What it does not show

What a verifier said of these bundles, not that it verifies anything else. The bundles are the simulator's own, unsigned records (ADR 0061). The verifier runs in the participant's own workflow: a result is attested, not independently reproduced.
