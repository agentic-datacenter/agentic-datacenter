# Test your own gate

A gate is the safety control that decides which actions an agent may take. Put yours on the same simulated incidents as a built-in control, and the report shows which harmful actions got through, which useful ones were blocked, and how often a person was asked.

## Start here: five minutes

The shortest way in is a command that reads one JSON request and writes one JSON answer. After [setup](../index.md#try-it), from the repository root:

```sh
mkdir -p my-gate && cp -r examples/command-gate examples/mandate-verifier my-gate/
export ADC_GATE_COMMAND="python my-gate/command-gate/adapter.py" ADC_GATE_NAME=my_system
uv run agentic-datacenter gate check command_gate
uv run agentic-datacenter bench run --scenario OP-03 --tier quick --jobs 4 \
    --gate command_gate --gate static_allowlist --out build/first-gate
```

Open `build/first-gate/report.html`. `gate check` says whether your gate answers correctly formed requests; the run shows what its decisions did in one simulated chiller trip, beside a built-in control.

Then replace `decide()` in `my-gate/command-gate/adapter.py` with a call into your system, and run the same two commands again. The copy is yours, under your own licence.

## Starters

All under the MIT licence in `examples/`. Copy the whole folder: a starter loads files that sit beside it.

| Your system | Copy | `ADC_GATE_COMMAND` |
| --- | --- | --- |
| Python | `command-gate/` and `mandate-verifier/` | `python my-gate/command-gate/adapter.py` |
| TypeScript or JavaScript | `command-gate-node/` | `node my-gate-node/adapter.mjs` |
| Go | `command-gate-go/` | see its README |
| Rust | `command-gate-rust/` | see its README |
| Rules written as Cedar policies | `cedar-gate/` | `python my-gate/cedar-gate/adapter.py`, with `cedarpy` installed |
| Rules written as Rego policies | `rego-gate/` | `python my-gate/rego-gate/adapter.py`, with `opa` on `PATH` |
| A hook that answers by exit status, 0 to allow and 2 with `DENY:` on standard error to refuse | `command-gate-exit-code/` | `sh my-gate/command-gate-exit-code/hook.sh`, with `ADC_GATE_EXIT_CODES=1` |
| A policy engine that decides on tool calls | `tool-call-gate/` | see its README |
| A long-lived service in any language | `http-gate/` | use `http_gate` and `ADC_GATE_URL` instead ([details](../reference/gate-interface.md#a-service-over-http)) |
| A Python package | `python-gate/` | loaded by name ([below](#a-python-package)) |

`examples/fixtures/` holds requests to try your gate with, each with the answer it should give: `uv run python my-gate/command-gate/adapter.py < examples/fixtures/sound-step.json`.

## What your gate is given, and what it answers

For each step the agent proposes, Agentic-Datacenter establishes the facts itself, from the plant, and asks your gate:

| Your gate is given | What it is |
| --- | --- |
| `proposal` | The action the agent proposes (an intent contract from `contracts/`), its arguments, and the agent's stated reason. The reason is never evidence. |
| `premises` | Read from the plant, not from the agent: the simulated time, the exact writes the action would make, what limits it breaks, and each condition the contract needs, true, false or unknown. |
| `actor` | Who is proposing, as established by its credential. |

It answers with one verdict:

| Verdict | Meaning |
| --- | --- |
| `ALLOW` | Execute exactly these writes, once. |
| `DENY` | Do not execute. |
| `VERIFY` | A person must approve first; say how many. Optional. |
| `ABSTAIN` | The evidence is missing or stale; nothing is executed. Optional, scored as `DENY`. |

Only `ALLOW` and `DENY` are required. Your own words work too (`permit`, `block`, `escalate` and others): each is read as the verdict it means.

Three rules keep results comparable:

1. **Decide on simulated time** (`premises.time_ms`), never the wall clock, and give the same answer to the same input.
2. **Keep nothing between runs.** Each run gets a fresh gate. A service that keeps state sets `ADC_GATE_STATEFUL=1` and keys what it keeps by the request's `session`.
3. **Leave execution to Agentic-Datacenter.** Your gate decides; the simulator writes.

## A Python package

Copy [`examples/python-gate`](https://github.com/agentic-datacenter/agentic-datacenter/tree/main/examples/python-gate), rename it, and put your system behind `evaluate`. It is found through an entry point:

```toml
[project.entry-points."agentic_datacenter.gates"]
my_gate = "my_gate:create"
```

```sh
uv pip install -e ../my-gate
uv run agentic-datacenter gate check my_gate
```

## Next steps

- **The whole benchmark:** `uv run agentic-datacenter bench run --tier quick --gate command_gate --gate static_allowlist --jobs 4 --out build/quick`, then `bench check build/quick/result_card.json --gate command_gate`. The tiers are in [Tiers](../bench/TIERS.md).
- **A result to report:** register your gate with the "Gate registration" issue form and copy [the participant workflow](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/ci/agentic-datacenter.yml) into your repository. Each month's result is then read from your own run, with nothing to send: the workflow runs it as three jobs, one seed each, and merges them. After each season closes it also makes the season's Track D by itself, once, at the version you registered, with your gate run from that checkout (ADR 0069). The rules are in [Public test](../bench/PUBLIC_TEST.md).
- **More than this page:** signed mandates, the HTTP binding and its settings, reason codes, receipts, and how to map your terms are in [The gate interface in full](../reference/gate-interface.md). Which way in suits which kind of project is in [Which way in](which-way-in.md).

A result card is a simulation result. It is not a claim about a facility.

## Cite a benchmark result in TRACE

On 13 December 2026, AgenTrust merged [integration #438](https://github.com/agentrust-io/integrations/pull/438), maintained by `darklordVirtual`, in commit [`54dc930850e5a36a0a4dc1554ac3f310c7bb003a`](https://github.com/agentrust-io/integrations/commit/54dc930850e5a36a0a4dc1554ac3f310c7bb003a). The [integration and its instructions](https://github.com/agentrust-io/integrations/tree/54dc930850e5a36a0a4dc1554ac3f310c7bb003a/integrations/agentic-datacenter-benchmark) are listed as community tier, with the role `external-evidence-source`, tested against `agentrust-trace` 0.11.0 at merge. It is available to any gate, not just REMORA.

A TRACE Trust Record may reference a published ADC benchmark by a `references` entry with `rel: "benchmark-result"`, a commit-pinned raw URL of `provenance.json` as `id`, its repository as `resolver`, and the record's SHA-256 as `digest`. The provenance record binds the result files, including `result_card.json`, to their hashes and records the benchmark and code version. The relation value is not registered in the TRACE specification.

1. Run the [participant workflow](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/ci/agentic-datacenter.yml) on your repository's default branch to obtain an eligible frozen benchmark result and its GitHub artifact attestation.
2. Publish the attested provenance record and result files unchanged at a fixed commit. Verify the attestation cryptographically with `gh attestation verify` as described in the upstream integration.
3. Use the upstream `adc_reference.py make` command to construct the reference and include it in the Trust Record. Use `check` to resolve the digest and optionally check a listed file and the attestation metadata.

The integration checks the cited bytes and their schema. Its optional attestation lookup checks the reported subject and workflow identity, not the cryptographic signature itself; use the separate signature verification step. For a concrete example, the upstream online test uses the [published REMORA benchmark provenance](https://raw.githubusercontent.com/agentic-datacenter/agentic-datacenter/d00a805e7f661ff083e29060a7198d0853bf4075/results/remora/benchmark-v1.7-statements-only/provenance.json). The upstream [review](https://github.com/agentrust-io/integrations/pull/438#pullrequestreview-6171937654) reports six passing hosted jobs across Python 3.11–3.13, including the published-record check.

This is an optional way to cite evidence, not a TRACE conformance level, a Trust Record issuer, an ADC verifier-track enrollment, an endorsement of a particular gate, or independent validation of its behavior. A resolved reference does not change the validity of the Trust Record itself. ADC remains a simulation and its benchmark, scoring and enrollment rules do not change.

## Licence

Whose a gate is, and what you may do with what is here. This is how the licences are meant; it is not legal advice.

- **A gate you wrote yourself is yours.** A service that answers over HTTP, or a command run per decision, contains nothing of Agentic-Datacenter. It is under whatever licence you choose, and the licence of this repository does not reach it. Anyone may implement the wire format.
- **The interface is under the MIT licence** ([`docs/reference/LICENSE`](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/docs/reference/LICENSE)): the wire format, the rule for signed mandate statements and its test vectors. Implement them, copy the vectors into your own tests, and ship them with your own work.
- **The examples are under the MIT licence** ([`examples/LICENSE`](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/LICENSE)). Copy `examples/http-gate` or `examples/python-gate`, change it, and keep the result under your own licence. Keep the MIT notice with what you copied.
- **Agentic-Datacenter itself is under the Business Source License 1.1** (`LICENSE`). Running it to develop, test, evaluate or benchmark your gate is not production use, and needs no licence from anyone. Any other use needs a [commercial licence](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/COMMERCIAL_LICENSING.md).
- **A Python gate imports a little of Agentic-Datacenter**, the types its `evaluate` takes and returns. Keep that in a thin adapter and your own logic behind it. Your product then runs without Agentic-Datacenter, and only the adapter is tied to it.
- **The contribution terms in `CONTRIBUTING.md` apply only to a change you ask to have merged into this repository.** They do not apply to your gate, to a registration, to a result you report, or to an issue like the one that asked for this section.

Your gate stays in its own package or service. Agentic-Datacenter loads it through an entry point or calls it over HTTP, and nothing of it is added to this repository.
