# Agentic-Datacenter

Test autonomous data center operations before they reach production. A simulation-only model of a data center's operational technology, partitioned into IEC 62443 zones and conduits, in which AI-driven control decisions and the safety controls around them ("gates") can be tried, compared and benchmarked.

## Try it

[Open it in GitHub Codespaces](https://codespaces.new/agentic-datacenter/agentic-datacenter), or run it on your own machine, with git, Python 3.12 or later and [uv](https://docs.astral.sh/uv/) ([how to install it](https://docs.astral.sh/uv/getting-started/installation/)):

```sh
# no uv yet? curl -LsSf https://astral.sh/uv/install.sh | sh   (or: brew install uv, pipx install uv)
git clone https://github.com/agentic-datacenter/agentic-datacenter && cd agentic-datacenter
uv sync
uv run agentic-datacenter demo --scenario OP-03 --gate static_allowlist --out build/first-run
```

Open `build/first-run/index.html` to compare the same chiller trip with and without the built-in safety control. The first install downloads dependencies. The simulator needs no API key.

## Take part with a governance system

1. **[Your first half hour](guides/first-half-hour.md):** your system behind the MIT starter adapter, and a first result beside two reference controls. No knowledge of data centers is needed.
2. **[Register](https://github.com/agentic-datacenter/agentic-datacenter/issues/new?template=gate-registration.yml):** three fields, nothing to install. Your system is named only if you tick the box.
3. **Keep testing:** copy [one workflow](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/ci/agentic-datacenter.yml) into your repository and set one line.

After Season 1, seasons of four weeks follow one another, so registration is always open. Season 1 runs on the frozen `benchmark-v1.9`, every later season on `benchmark-v1.10`, and [the calendar](bench/PUBLIC_TEST.md#seasons) gives each deadline. A system that decides nothing, and only finds, records or verifies, takes part too: [which way in](guides/which-way-in.md).

Running it to develop, test, evaluate or benchmark your system is free under the [Business Source License 1.1](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/LICENSE). The examples, the wire format and the rule for signed mandates are MIT, and your adapter and your system stay yours. A scenario file you write for the library is CC-BY-4.0, with your name in its header.

## Where to start

- **[Explore the demo](demo/result-report.md):** the newest published result, REMORA on `benchmark-v1.7` beside no control and limits only, which counts for no season, with the commands to make it again. A [development run of three scenarios](demo/development-run.md) shows the same figures for a short run, with the [demonstration](demo/three-scenarios.html) behind it.
- **[Bring your datacenter](guides/bring-your-own-datacenter.md):** check what fits your facility, and get one report for an operator with `facility report`. Operators also start from the [operator guide](guides/operators.md).
- **[Bring your equipment](guides/equipment.md):** use and contribute equipment models, each with its source and rights. Makers: [contribute one datasheet](guides/bring-your-own-equipment.md), by email or a short form; no code needed.
- **[Bring your grid requirements](guides/bring-your-grid-requirements.md):** system operators, regulators and researchers share one public document or link, by email or a two-field form, and get an executable requirements profile back.
- **[Bring your agent](guides/bring-your-own-agent.md):** a language model as the agent, through Anthropic, OpenAI, Gemini, Grok or any OpenAI-compatible endpoint. Optional; runs use the scripted agents unless you name a model. An agent of your own served over HTTP is planned.
- **[Check evidence](guides/verify-evidence.md):** a system that decides nothing and checks records others made is tested on evidence bundles whose verdict is known. No gate is needed.
- **[Propose a scenario](guides/propose-a-scenario.md):** say in words what should be tested, or write the file and try it.
- **[Bring your governance](guides/bring-your-own-gate.md):** test your own safety control, then enter the [public test](bench/PUBLIC_TEST.md) ([how the benchmark works](bench/HOW-IT-WORKS.md)). Maintainers: [what you get](guides/for-governance-maintainers.md), and a workflow that keeps testing your system as this project grows.

**External evidence:** ADC is listed as a [community TRACE external evidence source](https://github.com/agentrust-io/integrations/tree/54dc930850e5a36a0a4dc1554ac3f310c7bb003a/integrations/agentic-datacenter-benchmark). [Cite a published benchmark result in a TRACE Trust Record](guides/bring-your-own-gate.md#cite-a-benchmark-result-in-trace).

Agentic-Datacenter never connects to real equipment, and makes no claim of IEC 62443 certification.

## What else is here

- **Design.** The [design document](design/SDD-ADC-001.md) is what the implementation followed. Decisions made since are recorded as ADRs; where they and the code differ from it, they are what holds.
- **Reference.** Generated from the code on every build: the [module registry](reference/modules.md), the [wiring of the generic profile](reference/wiring.md), the [requirement-to-test matrix](reference/requirements.md), the [command line](reference/cli.md) and the [profile schema](reference/profile_schema.md).
- **Module specs.** One per plant module, under `design/modules/`, linked from the module registry.
