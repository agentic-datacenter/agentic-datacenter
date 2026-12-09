# Examples

Small gate examples and a facility to start your own from, and a recorded run of a language-model agent. Everything in this directory is under the MIT licence (`LICENSE` here), not the licence of the rest of the repository: copy it, change it and keep the result under whatever licence you choose.

| Example | What it is |
| --- | --- |
| `command-gate/adapter.py` | A local JSON-in/JSON-out gate, standard library only. Start here for a first run without an HTTP service. |
| `command-gate-node/adapter.mjs` | The same starter in JavaScript, for Node.js 18 or later, with no package to install. Its answers, receipts and signatures are the Python starter's. For a system written in TypeScript or JavaScript. |
| `command-gate-go/` | The same starter in Go, standard library only (Go 1.19 or later). It checks no signatures and refuses a request that asks it to. |
| `command-gate-rust/main.rs` | The same starter in Rust, one file and no crates (Rust 1.63 or later). It checks no signatures and refuses a request that asks it to. |
| `cedar-gate/` | A command gate whose rules are Cedar policies (`policies/*.cedar`), evaluated with the `cedarpy` package. The policies do what the Python starter does. |
| `rego-gate/` | A command gate whose rules are Rego policies (`policies/*.rego`), evaluated by the `opa` binary. The same rules as the Cedar gate. |
| `command-gate-exit-code/` | A command gate that answers by exit status, as a hook does: 0 allows, 2 with `DENY: <reason>` on standard error refuses. A shell script, run with `ADC_GATE_EXIT_CODES=1`. |
| `tool-call-gate/` | A command gate that asks a tool-call policy engine of your own, as an MCP `tools/call`, and reads its word back. Write only the command that asks your engine; `policy.py` is a small one to start from. |
| `fixtures/` | Requests to try an adapter with offline, in any language, each with what it should answer; made by `tools/gen_reference.py` from the cases of `gate advise`. |
| `http-gate/server.py` | An HTTP gate, standard library only. Use this when you need a long-lived service. |
| `mandate-verifier/verify.py` | Who may act, worked out from signed mandate statements: the rule of `docs/reference/mandate-statements.md` in a hundred lines, to copy or port. Needs `cryptography`. Runs the test vectors. |
| `ci/agentic-datacenter.yml` | A workflow to copy into your own repository, with one line to set (`ADC_GATE`): the interface check, one run with its receipts and a quick benchmark on every change, the week's scenarios every Monday and a result to report every month. |
| `ci/agentic-datacenter-verifier.yml` | The workflow for a system that checks evidence (ADR 0062), with one line to set (`ADC_VERIFIER`): the week's cases every Monday and the frozen pack every month. |
| `verifier/adapter.py` | A starter verifier (MIT, standard library only) that answers one case of the verification track. |
| `python-gate/` | A gate as a Python package, found by Agentic-Datacenter through an entry point. |
| `call4agents-gate/` | A Python gate that carries each allowed step out through [Call4Agents](https://github.com/salahmakboul/call4agents), an enrolled system: a step on a point whose last step has no known outcome is not carried out, and a signed exact step is carried out once. Needs `call4agents==0.8.0`. |
| `guardnous-gate/` | An HTTP gate that asks [GuardNous](https://github.com/guardnous/guardnous)' change-gate policy how many people must approve a step. Loads that policy from a checkout named by `GUARDNOUS_SRC`; nothing of it is copied here. |
| `byodc/` | A facility bundle: six PODs of three kinds on the generic plant (ADR 0033). Start your own facility from it. |
| `llm-agent/` | The transcript of a run of a language-model agent, made by a scripted stand-in, that replays with no key (ADR 0035). |

Start with the [local quickstart](../docs/guides/which-way-in.md#try-a-local-adapter), or see [Bring your own gate](../docs/guides/bring-your-own-gate.md) for the full interface and [Bring your agent](../docs/guides/bring-your-own-agent.md) for a language model as the agent.
