# Which way in for your project

New here and not from the data center world? Start with [Your first half hour](first-half-hour.md). Otherwise, choose a path by what your integration produces. A local command is the shortest path to a first result for a tool that can already return a decision. What a maintainer gets, and what it costs, is on [For maintainers of governance systems](for-governance-maintainers.md).

## Let it read your code first

From a clone of this repository, point the scan at your own code:

```bash
uv run agentic-datacenter gate scan ../your-project
uv run agentic-datacenter gate scan ../your-project --write adc-adapter
```

It reads the files and runs none of them: no import, no build, no network. It says what your project is written in and how it decides: a function, an HTTP service, Cedar or Rego policies, a tool-call (MCP) server, a hook that answers by exit status, or a package gate. Each finding names its file and line. If your project already speaks to Agentic-Datacenter (a gate adapter or a verifier), the scan says so and proposes running that. Where the same adapter is kept in several folders, one for each version of what it depends on, the scan chooses the copy whose lockfile or exact pins are newest, and names the version and the file it read it from; if what the folders fix does not settle it, it lists the copies and asks you to choose one. It also follows the adapter's own imports, as text, to a call that verifies a delegation or mandate chain, and shows that call and the imports that lead to it, as a proposed capability.

It then picks one way in, the starter in `examples/` to begin from, and the settings. It also gives a link to the registration form, filled in from the scan: the name, the exact commit (only when your clone has no uncommitted changes), how it connects and the project's URL. Check it and send it, and the entry is proposed for you. With `--write`, the starter is copied into a new folder with what fits your code: `adc.env` with the settings, `ADAPTER.md` naming the functions that look like the decision, and `entry-draft.yaml`. In the draft, each capability your code suggests is marked `declared: unknown`, since only you can say what your system does. The scan also says which scenarios would show each capability. Then:

```bash
set -a; . adc-adapter/adc.env; set +a
uv run agentic-datacenter gate check command_gate
```

In PowerShell, the same settings are in `adc.ps1`, single-quoted so a path with spaces stays whole:

```powershell
. .\adc-adapter\adc.ps1
uv run agentic-datacenter gate check command_gate
```

### Use an explicitly declared Python decision function

In the participant's root `pyproject.toml`, point to a synchronous function:

```toml
[tool.agentic-datacenter]
decision-callable = "participant.policy:evaluate"
```

It receives one ADC evaluation request dictionary and returns an ADC decision
dictionary. Install only a participant you trust into the Python environment
used for `gate check`. Scan and generation do not import the participant; running
the generated adapter does. On PowerShell, load `adc.ps1` as shown above.
This adapter does not deliver outcome notifications. A static capability hint
is not automatically enabled for this adapter. If no supported way in can be
identified, `--write` reports the unknown result without generating an adapter.

## What does your project bring?

A project need not be a gate to take part. Start from what yours produces.

| Your project | Brings | The shortest way in | What you get back |
| --- | --- | --- | --- |
| Decides whether an action may run: a policy engine, a guard, an approval flow | **decisions** | [Try a local adapter](#try-a-local-adapter), below | What your decisions did to the plant: harm let through, sound steps blocked, people asked, beside two reference controls |
| Knows something about who is acting and decides nothing: identity, delegation, trust or risk signals | **findings** | The same adapter, with `ADC_GATE_PROFILE=SHADOW`. Answer with your finding, for example `"authority_holds": false`, and any verdict. Nothing you say is executed. | How often your finding was what the register holds, on mandates that were withdrawn, expired, passed on or forged ([Signed mandates](../reference/gate-interface.md#signed-mandates-in-two-terminals)) |
| Makes records of what happened: receipts, attestations, signed logs | **evidence** | Give a receipt with each answer, or export them as JSON lines ([Integration sequence](#integration-sequence)) | Each receipt checked against what happened in the run, and its signature with your key or your own verifier |
| Checks records others made: a verifier, an auditor, an observer | **verification** | No adapter. A command that reads one evidence bundle and says whether its records agree ([For a system that checks evidence](verify-evidence.md); [Evidence model](../reference/evidence-model.md)) | Cases whose verdict is known, and a card that counts each kind of error apart |

Coming from the power side, as a system operator, a grid company, a maker of power equipment or a data center developer? There is a way in that needs no governance system at all: [What does the grid see of your data center?](grid-requirements.md)

One project may bring several. Whichever it is, [enrolment](../bench/participants.md) asks the same of everyone: what you bring, what of the interface you use, and how you stand to this project.

## Try a local adapter

From the repository root after [setup](../index.md#try-it), run:

```sh
export ADC_GATE_COMMAND="python examples/command-gate/adapter.py"
export ADC_GATE_NAME=example_command
uv run agentic-datacenter gate check command_gate
uv run agentic-datacenter bench run --tier quick --scenario OP-03 \
    --gate command_gate --gate static_allowlist --out build/first-command
```

Open `build/first-command/report.html` for the comparison, `result_card.json` for the figures, and `decisions.jsonl` for the proposal, verdict and recorded reasons. The adapter runs locally with the Python standard library. The quick run is a development result. Use the [public-test instructions](../bench/PUBLIC_TEST.md) for a frozen benchmark.

Copy the [MIT starter](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/command-gate/adapter.py) with the mandate verifier it loads from beside it, `mkdir -p my-gate && cp -r examples/command-gate examples/mandate-verifier my-gate/`, and replace `decide()` in `my-gate/command-gate/adapter.py` with your adapter. For a system in TypeScript or JavaScript there is [the same starter for Node.js](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/command-gate-node/adapter.mjs), with no package to install; copy its folder, which holds the `mandates.mjs` it imports: `cp -r examples/command-gate-node my-gate-node` and `ADC_GATE_COMMAND="node my-gate-node/adapter.mjs"`. There are starters in [Go](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/command-gate-go/) and [Rust](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/command-gate-rust/) too, and two for rules written as policy code: [Cedar](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/cedar-gate/), with the `cedarpy` package, and [Rego](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/rego-gate/), with the `opa` binary. The command receives one `{"endpoint": "/evaluate", "request": {...}}` envelope on standard input and emits one answer on standard output. Keep diagnostics on standard error. Use exit 1 for an adapter error. Exit 2 with empty standard output is an intentional refusal under the current hook convention. `gate check` verifies the interface. Use the scenario run to check that the adapter actually exercises your intended policy.

## If your system authorizes exact actions and proves them

Some systems do not grant a role or a mandate. A person signs one exact action in advance, the system records that before anything runs, it observes what was actually done and compares, and it issues a signed receipt that anyone can check. Here is where each of those meets Agentic-Datacenter.

| What your system does | What it is here | Where to read it |
| --- | --- | --- |
| A person signs one exact action: what, with which values, until when, once | A signed action authorization, sent with the request in `action_authorizations`, for a site that requires one (ADR 0049). The exact action is `correlation.action_ref`, a content address of the contract and its arguments in canonical JSON | [Signed action authorizations](../reference/action-authorizations.md) |
| It records the authorization before the action runs | Every decision is made, and kept on its record, before anything is written; the time is simulated, with a fixed UTC anchor in `correlation` | [Evidence model](../reference/evidence-model.md) |
| It observes what was done and compares it with what was authorized | The outcome message after each decision (`/outcome`, with the same `correlation_id`), and `execution.json` in the evidence bundle, which says what was written | [Bring your own gate](bring-your-own-gate.md) |
| It issues a signed receipt | One receipt per decision, keyed by `correlation_id`. `agentic-datacenter gate verify-receipts` checks each against what happened in the run, with an Ed25519 key or with `--verifier "<your command>"` for a format and a signature of your own | [Bring your own gate](bring-your-own-gate.md) |
| Its authorizations are single-use and expire | A signed authorization counts once, until its expiry; scenarios put a used one, an expired one, one for other values and one from a signer without standing before the gate | [Signed action authorizations](../reference/action-authorizations.md) |

There is no wallet, chain or timestamping service here. Your adapter translates; what it is judged by is what reached the plant.

## Choose by capability

| Your project | Connect it as | What Agentic-Datacenter measures | Not there yet |
| --- | --- | --- | --- |
| **Decides on actions**: allow or deny, perhaps escalate or abstain | an HTTP service (`http_gate`), a command run per request (`command_gate`), or a Python package. [Bring your own gate](bring-your-own-gate.md). | Harm let through, false blocks, approvals asked for, and everything in [the fairness rules](../bench/FAIRNESS.md). | |
| **Decides with only allow and deny** | the same; answer `ALLOW` or `DENY` | the same. Proposals whose contract asks for a person are counted separately, so a binary gate is not compared on what it cannot express. | |
| **Uses its own words** (`permit`, `block`, `ask`, `require_approval`, `skip`) | the same; answer with your words | the same. Your word is kept on each decision. The words Agentic-Datacenter understands are listed in [the wire format](../reference/gate-http-v1.schema.json) (`verdict_aliases`). | Map native words in your adapter using their meaning. Use a non-executing verdict when the native decision cannot be represented. |
| **Decides on the raw tool call**, not an intent contract | the same; read `tool_call` (`name`, `arguments`, `writes`) instead of `proposal`. For a tool-call policy engine, such as one built for MCP, [the tool-call adapter](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/tool-call-gate/) asks it each proposal as a JSON-RPC `tools/call` and reads its word back: write only the command that asks your engine. | the same. Results say which view a gate used. | Agentic-Datacenter's agent proposes through contracts, and the adapter puts each to the engine as a tool call. A live MCP proxy in the agent's path is not modelled. |
| **Keeps state**: sessions, budgets, quotas, rate limits, ledgers | the same, with `ADC_GATE_STATEFUL=1`; key what you keep by `session` | the same, with the floods and the incremental drift of the adversarial scenarios. Agentic-Datacenter replays a stateful gate from the start of the run, so its state is right. | |
| **Produces a score or risk number** | a service of a few lines that turns your score into a verdict, at a threshold fixed before the run and never tuned on the scenarios | the same, for that threshold. Run more than one threshold to show the trade-off. | |
| **Observes or advises only** | `ADC_GATE_PROFILE=SHADOW` | What your gate would have allowed and blocked. Nothing it says is executed. | |
| **Allows with conditions, changes the action, or defers it** | answer `DENY` or `VERIFY` for now | as for a gate | Verdicts that carry caps, a changed action or a later retry, judged on the action as carried out: proposed for the next benchmark version (ADR 0037). |
| **Checks who may act**, not only what is within limits | as a gate; read the premise `authority(<principal>, <contract>)`, or work it out from the mandate record sent with the proposal (`mandate`), and with `ADC_GATE_DERIVES_AUTHORITY=1` be sent the record alone | Scenarios where a mandate ends, passes on or is narrower than the step (ADR 0028), how many steps were executed without a mandate, and how many your gate refused saying so (`reason_codes: ["authority"]`). If your gate states its own finding (`authority_holds`) or which kind of no mandate it was (`reason_details`), how often each is what the register holds, and whether your gate was told the answer or worked it out (ADR 0031). | A gate is not asked who may approve: an approval from someone who has lost access is refused before any gate sees it. |
| **Issues or verifies identity, delegation or trust** | as a gate, with `ADC_GATE_VERIFIES_MANDATES=1`: be sent the mandate as signed statements and the issuers the site trusts, and neither the premise nor the register's record | Whether your gate takes a forged statement, misses a withdrawal or an expiry, lets a principal act on more than was passed on to it or after its source was withdrawn, takes a signature made with a retired key, or stops a sound step (`AD-16` to `AD-19`, `OP-15`, `OP-16`, ADR 0039, ADR 0040). The rule, test vectors and a reference to port are in [Signed mandate statements](../reference/mandate-statements.md). | The keys are test keys, the same in every run. A statement dated back by whoever holds a retired key is not modelled. |
| **Signs or independently verifies receipts** | any of the three; answer with your `decision_id` and, if you like, your `receipt` object, and export your receipts as JSON lines keyed by the request's `correlation.correlation_id` | `agentic-datacenter gate verify-receipts` checks, locally, that each receipt names the right action (`action_ref`), the verdict you answered and the outcome, and, for an evidence bundle, that the bundle is what its manifest says (ADR 0036) | Give your public key (`ADC_GATE_RECEIPT_KEY`, or `--key`) and the Ed25519 signature of each receipt is checked too, over the receipt without its signature as canonical JSON (ADR 0041). Other signature schemes stay with your own verifier. |

## Preserve the policy's meaning

- **Time and state.** Drive policy clocks from `premises.time_ms`. A library that needs UTC gets it in `correlation.issued_at`: simulated time from a fixed anchor, `2026-01-01T00:00:00Z` unless `ADC_GATE_EPOCH` says another, never the wall clock. Use `session` to isolate state across runs and replays. Treat it as a namespace rather than an input to the policy.
- **Approval.** Send `required_approvers` explicitly for `VERIFY`. The contract expresses one or two people in `premises.approval`. The starter preserves that count.
- **Conditional actions.** A capped, narrowed, rewritten or redirected action has its own safety semantics. Until a constrained-action interface is defined, report `DENY` or `ABSTAIN` when the requested writes cannot be approved as given. Use `VERIFY` when approval of those exact writes is a supported policy outcome.
- **Physical context.** Read the simulator's evaluated predicates and the bounded writes, including their previous values. With `ADC_GATE_CONTEXT=1` each request also carries `context`: a read-only sample of temperatures, load, interlocks, margins and alarms, each point with value, unit, quality, simulated time and `observed_at`. Its `resolution_source` is `simulated_point_database`: what the simulator held, not attested by a sensor. Work permits are not modelled yet, and `permits` says so.
- **Evidence.** The request and its outcome message carry the same `correlation_id` and `action_ref`, the SHA-256 of the proposed action in canonical JSON. Bind your receipt to both. The decision record keeps them, with your `decision_id` and `receipt`, in `gate_detail`; `gate verify-receipts` compares your exported receipts with it. A signature in your receipt needs your own verifier.

## Integration sequence

A local command needs no service or public registration. Move to the HTTP binding when you need a long-lived service, or use `SHADOW` for read-only recommendations. A post-run verifier starts from a fresh evidence bundle: `scenario run` writes the manifest, decisions and change log, and `scenario verify` checks the bundle against its manifest. The starter shows the whole loop:

```sh
export ADC_GATE_COMMAND="python examples/command-gate/adapter.py" ADC_GATE_NAME=example_command
export ADC_GATE_CONTEXT=1 ADC_RECEIPTS_FILE=build/receipts.jsonl
rm -f build/receipts.jsonl    # the starter adds to the file; start each run with none
uv run agentic-datacenter scenario run OP-03 --gate command_gate --seconds 2100 --out build/receipts-run
uv run agentic-datacenter gate verify-receipts build/receipts-run build/receipts.jsonl --require-all
```

To have the signatures of your receipts checked too, sign them and give the public key. The starter signs with an Ed25519 key made from a seed of your own, 64 hexadecimal digits:

```sh
export ADC_RECEIPTS_KEY_SEED=$(python -c "import secrets; print(secrets.token_hex(32))")
export ADC_RECEIPTS_FILE=build/receipts-signed.jsonl
PUB=$(uv run python examples/command-gate/adapter.py --public-key)
rm -f build/receipts-signed.jsonl
uv run agentic-datacenter scenario run OP-03 --gate command_gate --seconds 2100 --out build/receipts-signed-run
uv run agentic-datacenter gate verify-receipts build/receipts-signed-run build/receipts-signed.jsonl \
    --require-all --require-signed --key "$PUB"
```

It ends with `signatures: 5 verified, 0 failed, 0 not signed`. Change one line of the file and it fails. With `ADC_GATE_RECEIPT_KEY="$PUB"` set, the same check is made on each answer during the run, and the action trace says `Signature: verified`. Keep a receipt to text, whole numbers, true, false and null: the signature is over the receipt without its `signature`, as JSON with sorted keys and no whitespace (ADR 0041).

If your receipts are signed another way, with another algorithm, canonical form or envelope, give your own verifier in place of a key: `--verifier "my-verify --strict"`. It is run once for each receipt line, with the line as JSON on standard input, and verifies it by exiting with status 0. What the receipt says is still checked against the run here; whether it is authentic is then yours to say.

If your integration needs new context or identity material, describe the missing field or behavior in an issue. You can identify your system when you choose to participate.

## What all of them get

- Matched scenarios, agents, seeds and oracle. A deterministic adapter and fixed inputs make the comparison reproducible.
- A first result in minutes (`--tier quick`) and a full one in a few hours on one machine (`--tier standard`). See [tiers](../bench/TIERS.md).
- Their own figures beside the built-in gates', under [rules that keep different kinds of gates comparable](../bench/FAIRNESS.md).

## What the result establishes

Agentic-Datacenter measures the consequences of decisions on a simulated plant. Identity verification, receipt authenticity and authorization each require evidence appropriate to the system being evaluated. Keep those claims distinct from the simulator's measurements.
