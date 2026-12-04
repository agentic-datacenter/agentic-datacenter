# ADR 0063: A round is taken as read only when the beacon signed it

- **Status:** Proposed on 2026-12-02, with its implementation, in a draft pull request for the owner to evaluate.
- **Date:** 2026-12-02
- **SDD:** 12.1, 12.4; ADR 0003, 0023 (Track D), 0047, 0053

## Context

ADR 0047 takes a week's randomness from the drand quicknet beacon, and takes a round as read when two relays give the same answer and the randomness is the SHA-256 of the signature. Both checks are about the relays. Two relays that agree show that two relays said the same; a randomness derived from its signature shows that the answer has the beacon's form. Neither shows that the beacon said it. Anyone who answers for two relays, or who writes a round into the registry's `randomness.json`, can choose a signature, derive its randomness, and pass both checks.

The beacon signs each round with a key held in parts by the organizations that run it, and publishes the public key. The signature was kept all along and never checked.

## Decision

1. **The signature is checked against the chain's public key.** Quicknet's scheme is `bls-unchained-g1-rfc9380`: the signature is a point of G1 (48 bytes), the public key a point of G2, and the message the SHA-256 of the round number as eight bytes, big-endian. `agentic_datacenter.scenarios.beacon.verify(round, signature)` returns the randomness only when the pairing equation holds for exactly that round. The public key is a constant in that file, beside the chain hash. A signature of another round, a changed one, the point at infinity and a point outside the subgroup are refused.
2. **Where it is checked.** In `weekly.fetch_round`, for each relay: a relay whose signature is not the beacon's is passed over like one that is down, and two that verify are still needed. In the registry, whenever a kept round is used (`RandomnessCache.randomness`) and whenever the registry is checked (`weekly_registry.verify`), whatever the entry says of itself.
3. **What is recorded.** A round read from now on is kept with `"verification": "VERIFIED_BLS"`, and a record made from it says the same in `randomness_provenance`. Both are additions under the schemas as they are. An entry or record stored before has no such field, is not rewritten, and is as valid as it was: its signature is checked when it is used. The one round stored so far, 34397812 of 2026-W49, verifies.
4. **Without a network.** `weekly show` and `weekly run` take `--signature`: it is verified for the week's own round and the randomness is derived from it. `--randomness` alone still draws, since a draw is a function of the value; the report then says `"randomness_status": "SUPPLIED_UNVERIFIED"`, and `VERIFIED_BLS` only when a signature was checked. Randomness that came with no signature is never called verified.
5. **One dependency: `py-ecc`** (MIT), with `eth-utils`, `eth-typing`, `eth-hash`, `toolz` and `cytoolz`. It is a pure Python implementation of BLS12-381 with hashing to the curve as RFC 9380 has it. One check takes about a quarter of a second, and a week needs two. The alternatives were to write the pairing here, which nobody should, or a binding to a C library, which is faster and adds a compiled part to every installation for a check made a few times a week.

## Consequences

- A round in the registry can be checked by anyone with the public key, with no relay asked.
- Relays are no longer trusted for what a round is, only for delivering it. Two are still asked, so that one relay that is down or wrong does not stop a week.
- Tests that make up rounds cannot sign them. They take the stand-in fixture `stand_in_beacon`, which says so; the check itself is tested on the real round in `tests/conformance/test_beacon_signature.py`.
- The dependency is in every installation of `agentic-datacenter-scenarios`.

## What it does not show

- That the public key in the file is quicknet's is shown here by the one real round it verifies, and by anyone who compares it with the chain's own `/info`. This project's build could not reach the relays when the constant was written, so that comparison is the reader's to make.
- `tools/heldout_beacon.py` (Track D) reads the same beacon for a season's deadline and does not yet check the signature. It should use the same function.
- A beacon whose threshold of operators colluded could sign what it liked. Nothing here addresses that.
