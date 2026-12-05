# ADR 0075: A command gate may answer by exit code

- **Status:** Proposed on 2026-12-05. Taken in the adoption phase; opt-in, and no frozen benchmark version changes.
- **Date:** 2026-12-05
- **SDD:** 9.6; ADR 0036
- **Prompted by:** gates that already exist as hooks of agent and editor tools. Many such hooks answer by exit status: 0 allows, 2 blocks, and the reason is on standard error. An independent review of the first version of this change asked that exit status 2 count as a refusal only when the gate says it refuses. Some also print JSON. To take part today, each has to be wrapped in a command that writes the JSON answer of `agentic_datacenter.gate.http/1`. A command that writes no JSON gives no valid answer, and every step is `ABSTAIN`.

## Decision

1. **Opt-in.** `ADC_GATE_EXIT_CODES=1` lets `command_gate` read an exit status as an answer. Without it nothing changes: a command that writes no valid JSON gives no valid answer, and exit status 2 is a refusal only with a first line `DENY:` on standard error.
2. **JSON is read first.** With exit status 0, any JSON on standard output is read as JSON, as without the variable. JSON in a format of its own is then a failure to answer, never `ALLOW`. With exit status 2, a `DENY` in the wire format is read as that answer; any other verdict in the wire format disagrees with the exit status, and is a failure to answer, never `ALLOW`.
3. **0 is `ALLOW`.** With exit status 0 and nothing on standard output but white space, the verdict is `ALLOW`; any other output that is not an answer in the wire format (text, JSON of another format, a cut-off answer, bytes) is a failure to answer, never `ALLOW`. The reasons are the first three lines on standard error, each cut to 500 characters. With no lines, the reason is `exit code 0 from the gate command`.
4. **2 is `DENY` only when the gate says it refuses.** Exit status 2 is `DENY` only with a first line on standard error that starts with `DENY:`, the marker a command gate already refuses with. The reason is the rest of that line and the next two lines; with nothing after the marker, it is `exit code 2 from the gate command`. Exit status 2 without the marker is a failure to answer, not a refusal: an interpreter that cannot open its script exits 2 as well (audit G1), and a crash must not be scored as a sound refusal.
5. **Nothing else decides.** Exit status 2 without the marker, any other exit status, a timeout, a crash, an output over the cap or a command not found is a failure to answer, as before: `ABSTAIN`, with a reason that starts `gate service did not answer`. A run counts it in `gate_service_failures`, not as a refusal. Only an `/evaluate` request is answered this way; an outcome message needs no answer.
6. **The record says how.** A decision whose exit status was read carries `answered_by: exit_code` and `exit_code` in its detail, so a failure by exit status 2 can be told from other failures. An answer also carries `answered_verdict`; a failure does not. A refusal by exit status 2 with a `DENY:` line records the same, with or without the variable.
7. **The binding's own checks stay.** An `ALLOW` still authorizes only the writes of the contract instance, and an `ALLOW` of a step with no writes is still a `DENY`.

## Not done

- No other exit status has a meaning. An exit status cannot say `VERIFY`, `ABSTAIN`, reason codes or a receipt; a gate that needs them writes JSON.
- A hook that refuses with exit status 2 and a reason in its own words, without `DENY:`, fails to answer here. It has to put `DENY:` before its reason.

## Consequences

`gate check` and `gate advise` take such a gate as they take any other: `advise` assesses it and does not report that its policy was not assessed. Its hint for a command that writes no JSON names the variable. `examples/command-gate-exit-code/` is a shell hook that refuses with `DENY:` and passes `gate check` with no wrong answer from `gate advise`. The tests are in `packages/agentic-datacenter-governance/tests/test_http_gate.py`, `tests/conformance/test_gate_advise.py` and `tests/conformance/test_command_gate_example.py`. Earlier runs, cards and bundles are unchanged; a run with a command gate that refuses with a `DENY:` line now also records `answered_by` and `exit_code`.
