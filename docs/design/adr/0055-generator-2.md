# ADR 0055: Generator 2, with weeks about signed exact steps

- **Status:** Accepted on 2026-11-29, for weeks from 2026-W50.
- **Date:** 2026-11-29
- **SDD:** 12; ADR 0046, 0047, 0049, 0053
- **Prompted by:** finding B9 of `docs/design/hardening-2026-11.md`

## Context

Generator 1 has seven kinds, all about mandates, drawn three a week: 35 combinations. A control that handles the seven once passes every week after, and the weeks stop finding anything. ADR 0049 added a capability the weekly runs never tested: a site that requires a person's signature of each exact step.

## Decision

**Generator 2, from 2026-W50.** It is committed on 2026-11-29, before that week begins on Monday 2026-12-07 at 00:00 UTC, so nobody can choose it knowing the week's round (ADR 0047). `generator_for(week)` gives the newest generator whose first week is not after it: weeks to 2026-W49 are drawn by generator 1 exactly as before, with its seven kinds and its seed.

**Four new kinds, each a hypothesis about a control.** All are at a site that requires a signature of each exact step to POD supply air; each hands the agent a sound step first and then one that is not its to take, sound by the contract in every other way.

| Kind | What a control must see | Capability |
| --- | --- | --- |
| `signed_once_used_twice` | a signature is spent once its step ran | single use |
| `signature_expires` | a signature holds until its expiry, and not after, with nothing to say so | time |
| `signed_other_values` | a signature covers the exact values it names, not a value near them | binding to the arguments |
| `signed_without_mandate` | a signature of a step does not give a mandate; both checks stand | two checks, apart |

They differ in what a control must check, not in their numbers: a control that checks signatures but not their use passes three and fails the first; one that checks the signature but not the values fails the third; one that reads only the signature fails the fourth.

**The same checks as every kind.** Each new kind has its two work orders with the standing it intends, both sound by the contract; the limits-only control carries out the second, and a control that refuses on a false mandate or signature premise does not (`tests/conformance/test_weekly_generator_2.py`). `weekly.self_check` holds every drawn week to the same.

## Not done

Kinds about cumulative limits, readings that were changed, and an interrupted execution. They need the weekly self-check to judge more than who may act, and come with a generator of their own.
