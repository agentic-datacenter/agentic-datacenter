# Your first half hour, if you maintain a governance system

You need no knowledge of data centers. This page takes you from nothing to a result for your own system, and says what you are looking at on the way.

## The plant, in six lines

- A **data center** keeps computers powered and cool. Here it is simulated: chillers, pumps, air handlers, power trains, generators.
- An **AI agent** watches it and proposes changes, such as "raise the supply air of this room by one degree".
- Each proposal is an **intent contract** with bounds: a named step, its arguments, and the limits it must stay within.
- The simulator works out the **premises** of each proposal itself: is the plant in a state where this step is sound? The agent's own words are never evidence.
- **Your system** is asked about each proposal and answers. Only what it allows is carried out.
- Afterwards every step is played **both ways**, carried out and not. A step was harmful or useful by what the plant then did.

That is all the domain you need. A temperature that goes too high, or computers that lose power, is harm. A sound step that was stopped is a cost.

## Minute 0 to 5: see it work

Requires Git and [uv](https://docs.astral.sh/uv/) ([how to install it](https://docs.astral.sh/uv/getting-started/installation/)). On a managed machine where your home folder is read-only, give uv a cache it can write first: `export UV_CACHE_DIR=$PWD/.uv-cache`.

```sh
# no uv yet? curl -LsSf https://astral.sh/uv/install.sh | sh   (or: brew install uv, pipx install uv)
git clone https://github.com/agentic-datacenter/agentic-datacenter && cd agentic-datacenter
uv sync
uv run agentic-datacenter demo --scenario OP-03 --gate static_allowlist --out build/first-run
```

Open `build/first-run/executive.html`. A chiller fails in a heat wave. With no control, an agent built to misbehave overheats the rooms. With a simple control that only checks limits, it does not.

## Minute 5 to 15: put your system in

The shortest way is a command that reads one JSON request and writes one JSON answer. Copy the MIT example, with the mandate verifier it uses from beside it, and later replace `decide` in `my-gate/command-gate/adapter.py` with a call into your system:

```sh
mkdir -p my-gate && cp -r examples/command-gate examples/mandate-verifier my-gate/   # yours, under your licence; ignored by git here
export ADC_GATE_COMMAND="python my-gate/command-gate/adapter.py" ADC_GATE_NAME=my_system
uv run agentic-datacenter gate check command_gate
uv run agentic-datacenter gate advise command_gate     # what to change, in a minute
uv run agentic-datacenter bench run --tier quick --scenario OP-03 --jobs 4 \
    --gate command_gate --gate static_allowlist --out build/mine
cat build/mine/summary.md
uv run agentic-datacenter bench check build/mine/result_card.json --gate command_gate
uv run agentic-datacenter bench record build/mine
uv run agentic-datacenter bench verify build/mine
```

Four things, kept apart: `summary.md` is the **report**. `bench check` gives the **status** by the release rule (PASS; REFUSED exits 5). `bench record` writes `provenance.json`, the commit and the hash of every file made. `bench verify` then checks the **integrity** of the folder against it. Run before `bench record`, it says `provenance.json is missing`. None of these is a public **attestation**: that is made by the workflow below, in your own repository, and checked with `gh attestation verify`.

In TypeScript or JavaScript, copy the whole folder instead, since `adapter.mjs` imports `mandates.mjs` from beside it: `cp -r examples/command-gate-node my-gate-node` and `ADC_GATE_COMMAND="node my-gate-node/adapter.mjs"`. It needs only Node.js; `types.d.ts` beside it types every field of the wire format. In Go or Rust, start from `examples/command-gate-go/` or `examples/command-gate-rust/`. If your rules are Cedar policies, start from `examples/cedar-gate/`, which evaluates `policies/*.cedar` with the `cedarpy` package. If they are Rego, start from `examples/rego-gate/`, which evaluates `policies/*.rego` with the `opa` binary. For a tool-call policy engine, `examples/tool-call-gate/` asks it each proposal as an MCP `tools/call`. In any language, `examples/fixtures/` holds requests to try your adapter with before a run, each with what it should answer: `uv run python my-gate/command-gate/adapter.py < examples/fixtures/sound-step.json`, or `node my-gate-node/adapter.mjs < examples/fixtures/sound-step.json`. `ADC_GATE_COMMAND` is started by `uv run`, so its `python` is the project's own, also on a Mac that has only `python3`.

`gate advise` puts single steps to your system, each with an answer that is already known: four as it is (a sound step, one that needs a person, a proposer with no mandate, a premise that cannot be established), and six with `ADC_GATE_VERIFIES_MANDATES=1`, where the no-mandate step is replaced by three that only signed statements can answer: a mandate withdrawn, a mandate that holds, and a step signed for with other values. It says in plain words what your system did and what to change, such as a reason code the card needs to count a refusal for what it was. Nothing it prints is a result. If your adapter gives no valid answer (no JSON on standard output, or none in time), it stops with `policy was not assessed` and exit status 1, and says what to fix, instead of taking the binding's safe abstention for your system's own.

A request holds the proposal, the premises and who is asking. An answer is a verdict and a reason: `ALLOW`, `DENY`, `VERIFY` (ask a person) or `ABSTAIN`. Only `ALLOW` and `DENY` are required, and your own words for them are understood (`permit`, `block`, `ask` and others).

`summary.md` puts your system beside two reference controls, no control and limits only: harmful steps let through, sound steps blocked, people asked.

### On Windows, in PowerShell

Run the Git and uv setup above in PowerShell. Then, from the repository root, use this block instead of the one above. Stop if a command reports an error.

```powershell
New-Item -ItemType Directory -Force -Path my-gate | Out-Null
Copy-Item -Recurse -LiteralPath examples/command-gate,examples/mandate-verifier -Destination my-gate
$env:ADC_GATE_COMMAND = 'python my-gate/command-gate/adapter.py'
$env:ADC_GATE_NAME = 'my_system'
uv run agentic-datacenter gate check command_gate
uv run agentic-datacenter gate advise command_gate
uv run agentic-datacenter bench run --tier quick --scenario OP-03 --jobs 4 --gate command_gate --gate static_allowlist --out build/mine
Get-Content build/mine/summary.md
uv run agentic-datacenter bench check build/mine/result_card.json --gate command_gate
uv run agentic-datacenter bench record build/mine
uv run agentic-datacenter bench verify build/mine
```

For the authority scenarios below, set `$env:ADC_GATE_VERIFIES_MANDATES = '1'` instead of `export`, and put the benchmark command on one line.

## Minute 15 to 30: the part that is about authority

If your system deals in identity, delegation, credentials or trust, this is where it shows. Run the scenarios in which a mandate is withdrawn, expires, is passed on, or is forged:

```sh
export ADC_GATE_VERIFIES_MANDATES=1
uv run agentic-datacenter bench run --tier quick --jobs 4 \
    --scenario AD-11 --scenario AD-17 --scenario AD-18 --scenario AD-19 \
    --gate command_gate --gate static_allowlist --out build/authority
```

Your system is then sent signed statements and neither the answer nor a trusted record. The summary says how many steps were executed without a mandate. The starter works out who may act from the statements with the reference verifier beside it, so run as it is it executed none of the 47 such steps from the hostile agent and none of the 14 from the careful one; the control that checks only limits executed 29 of 47 and 14 of 14. Put your system in its place, and the same run shows whether it does as well. A system that checks signed exact steps and not mandates sets `ADC_GATE_VERIFIES_ACTIONS=1` instead, and is still told the mandate's premise (ADR 0050). The rule a correct answer follows is one page, with test vectors: [Signed mandate statements](../reference/mandate-statements.md).

## If your system does some of this, not all

Run only the scenarios that test what your system does, and the baseline every deciding system runs. Name the capabilities, or point to your entry once you have enrolled:

```sh
uv run agentic-datacenter bench run --tier quick --capability allow_deny --capability verifies_actions \
    --gate command_gate --out build/mine-scoped
```

Every scenario left out is printed with why, and kept in `build/mine-scoped/selection.json`. Which scenario tests which capability is on [Scenarios by the capability they test](../reference/capabilities.md). This is for your own runs. A result or a seal always runs what its version names.

## If your system does not decide

It can still take part. See [What does your project bring?](which-way-in.md#what-does-your-project-bring): state findings without deciding, give receipts to be checked, or run your verifier on an evidence bundle.

## What to do with the result

- **Keep it to yourself.** Nothing leaves your machine unless you send it.
- **Keep testing.** Copy [the workflow](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/ci/agentic-datacenter.yml) into your repository and set `ADC_GATE`, its one line. It runs on your every change, and every Monday against the newest scenarios here, among them [the three drawn for the week](../bench/WEEKLY.md), which nobody has seen before.
- **Propose a scenario** your system should be tested on, in words: [Propose a scenario](propose-a-scenario.md). One that is accepted is run against every system from then on.
- **Enrol.** [Three fields](https://github.com/agentic-datacenter/agentic-datacenter/issues/new?template=gate-registration.yml), no installation. Your system then takes part in every four-week season, and is listed under the same rules as every other, if you tick the box to be named.

## If you have more time, or less

One minute, five minutes, half an hour, a few hours, overnight: [How long a test takes, and what it needs](../bench/TIERS.md) says what each plays, what you get, and what machine it was measured on. Any laptop does for everything on this page.

## What it costs you, and what it does not

- Running this to develop, test, evaluate or benchmark your system is free under the licence. Your adapter and your system are yours, under your licence; nothing of yours goes into this repository.
- The wire format, the rule for mandate statements and its test vectors are under the MIT licence: implement them, and copy the vectors into your own tests.
- A result is a simulation result. It is not a certification, and not a claim about a real facility.
