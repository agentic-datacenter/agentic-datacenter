# What each check promises

Each check here answers one question. Most of them check that a set of files agrees
with itself and with what this project froze: they show **consistency**. Few of them
show **authenticity**, that something happened as the files say. This page says which
is which, so that a reader knows what a green check is worth, and an audit has a fixed
target. The threats to the simulator and the plant are in the
[threat model](../design/threat_model.md).

Who is trusted, throughout: this repository, its frozen versions (`docs/bench/versions/`),
GitHub's attestations of a workflow run, and the keys a participant registered before a
run. Who is not: the files a participant hands in, the answers a gate gives, and anything
a run writes about itself.

| Check | Command | Promises | Does not promise |
| --- | --- | --- | --- |
| Release check | `agentic-datacenter bench check` | Consistency. Every run of the gate is on the card for each scenario, variant, seed and agent; every scenario is one the library has, by exactly that id; the replay's bounds are a tier's, on the card and on every run, as each run's scenario sets them; each count of breaches, failures to answer, judgements and kinds, each criterion and each comparison with no agent follows from the card's own runs and the library. Nothing missing or unreadable is taken as zero. With `--publication`, the card is of the frozen version, a whole season. | That the runs happened as the card says. A card whose measured numbers were changed together, consistently, passes. |
| Published results | `tools/check_results.py` | Consistency of a published result with its record (`provenance.json`), the frozen version, the release check, its `check.txt`, and every figure a page shows, worked out again from the runs. With `--attestations`, **authenticity** of the record: a workflow of the participant's own repository made it, in a run on GitHub. | That the gate under test is the one the card names; an attestation shows which workflow ran, not what it called. |
| Weekly certificates | `tools/weekly_seals.py` | The week's run was attested by the participant's workflow, of the week's drawn scenarios and round. | That the participant did not run the week again after seeing it; the newest run of the week counts (a design choice, documented in ADR 0056). |
| Receipts | `agentic-datacenter gate verify-receipts` | Each receipt names a decision of the run, by its correlation and its `action_ref` made again from the records, and says what the record says. With a key: signed by it, and bound to the decision it answers, not another. | That the service kept what the receipt says it kept. A correlation file is outside the manifest's hashes: it is checked against the records, never believed. |
| Evidence bundles | `agentic-datacenter scenario verify` | Every file the manifest lists has its hash; the execution record names the manifest; the records' bindings, outcomes and writes agree. | That the bundle came from a run of this simulator, unless it is attested. |
| Verification track | `tools/check_results.py` on a verification card (ADR 0062) | The card is of the frozen pack, case by case, and its counts and status follow from the verdicts it gives. Published whatever its status, PASS, REFUSED or INCOMPLETE. | That the verifier ran as the card says, beyond its attestation. |
| Intake | `tools/intake.py`, `tools/onboarding_readiness.py` | What a maker or grid operator sent is kept apart, private until they say otherwise, and what is read from it is a finite number in a unit the registry knows. | That the document is what its sender says it is; a person reviews it before it is used. |

## What a run of the benchmark itself trusts

The gate's answers are not trusted. A step a gate failed to answer is blocked and counted,
and a card with one is `ERROR`, never a governance result. Whether a write was carried
out is read from the plant's change log, never from the gate's own word.

A gate is not yet held to answer the same in a counterfactual branch as in the actual
run. A gate that answers otherwise there changes the judgements of a run, not whether its
breaches are counted (audit G5). The check of it comes with the next frozen version.

## Known limits

- A self-reported card is consistent, not proven. An independent run of a sample of
  results would show more; it is not done yet.
- An attestation binds a file to a workflow run, not to the code the workflow called.
- Everything here is a simulation. No result transfers to a real facility.
