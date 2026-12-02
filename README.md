# Agentic-Datacenter

**Test autonomous operations before they reach production.**

Simulate infrastructure. Evaluate decisions. Measure consequences.

<p align="center">
  <a href="docs/demo/result-report.md"><img src="docs/media/buttons/demo.svg" alt="Explore the demo: view a simulated result" width="320" height="52"></a>
</p>

<p align="center">
  <a href="docs/guides/bring-your-own-datacenter.md"><img src="docs/media/buttons/datacenter.svg" alt="Bring your datacenter: check your facility" width="280" height="58"></a>
  <a href="equipment/README.md"><img src="docs/media/buttons/equipment.svg" alt="Bring your equipment: use and contribute models" width="280" height="58"></a>
</p>
<p align="center">
  <a href="docs/guides/bring-your-own-agent.md"><img src="docs/media/buttons/agent.svg" alt="Bring your agent: a language model as the agent, optional" width="280" height="58"></a>
  <a href="docs/guides/bring-your-own-gate.md"><img src="docs/media/buttons/governance.svg" alt="Bring your governance: test your safety controls" width="280" height="58"></a>
</p>

<p align="center">
  <a href="docs/media/agentic_datacenter_visual.mp4"><img src="docs/media/agentic_datacenter_visual.webp" alt="Illustrative rendered modular data center, with cooling, power and IT infrastructure" width="100%"></a>
</p>
<p align="center"><sub>Illustrative facility · <a href="docs/media/agentic_datacenter_visual.mp4">View video</a></sub></p>

Text links: [Explore the demo](docs/demo/result-report.md) · [Bring your datacenter](docs/guides/bring-your-own-datacenter.md) · [Bring your equipment](equipment/README.md) (makers: [contribute one datasheet](docs/guides/bring-your-own-equipment.md), by email or a form) · Grid actors: [share your requirements](docs/guides/bring-your-grid-requirements.md) · [Bring your agent](docs/guides/bring-your-own-agent.md) · [Bring your governance](docs/guides/bring-your-own-gate.md)

## What you can discover

See how an AI agent's decisions affect temperatures, IT load, energy and human approvals, and replay every blocked command as if it had run. In the newest published result on `benchmark-v1.7` (every scenario at full length, 3 seeds, attested), the control under test carried out 0 of 1473 steps without a mandate and let no harmful step through; with no control, 696 of 912 steps without a mandate were carried out and harm came to 14 % of the adversarial agent's scenarios. [Read the report](docs/demo/result-report.md).

## How it fits together

<p align="center">
  <img src="docs/media/how-it-fits.svg" alt="An AI agent proposes an action under a contract. The control path puts it to the control under test, which allows it, denies it or asks a person. An allowed action is written through the site network to the simulated plant. The judge replays every decision the other way, measures both on the plant's true state, and writes the result card." width="880">
</p>

The control is the part you bring. Everything else is the same for everyone.

## Try it locally

Requires Git and [uv](https://docs.astral.sh/uv/) with Python 3.12 or later ([how to install uv](https://docs.astral.sh/uv/getting-started/installation/)). Or [open it in GitHub Codespaces](https://codespaces.new/agentic-datacenter/agentic-datacenter).

```sh
# no uv yet? curl -LsSf https://astral.sh/uv/install.sh | sh   (or: brew install uv, pipx install uv)
git clone https://github.com/agentic-datacenter/agentic-datacenter && cd agentic-datacenter
uv sync
uv run agentic-datacenter demo --scenario OP-03 --gate static_allowlist --out build/first-run
```

Open `build/first-run/executive.html` for the result on one page, or `build/first-run/index.html` to see the chiller trip play out, decision by decision, with and without the built-in safety control. The first install downloads dependencies. The simulator needs no API key.

For a facility report, follow the [operator quickstart](docs/guides/bring-your-own-datacenter.md#try-the-example). To see what the grid sees of a facility through a voltage dip, against what a system operator has proposed, see [connection requirements](docs/guides/grid-requirements.md); it is optional and no part of the benchmark.

## Participate

[Your first half hour with a governance system](docs/guides/first-half-hour.md) · [How long a test takes](docs/bench/TIERS.md) · [How the benchmark works](docs/bench/HOW-IT-WORKS.md) · [Enrolled systems](docs/bench/participants.md) · [Public benchmark](docs/bench/PUBLIC_TEST.md) · [New scenarios every week](docs/bench/WEEKLY.md) · [Propose a scenario](docs/guides/propose-a-scenario.md) · [Test a verifier](docs/guides/verify-evidence.md) · [Grid connection requirements](docs/guides/grid-requirements.md) · [Register a gate](https://github.com/agentic-datacenter/agentic-datacenter/issues/new?template=gate-registration.yml) · [Contribute measured data](docs/calibration/contribute-data.md) · [Contributing](CONTRIBUTING.md)

Registration is always open. Public tests use frozen versions, and results on a facility of your own are never ranked as benchmark results. See [fairness](docs/bench/FAIRNESS.md) and [release checks](docs/guides/release-gate.md).

## Documentation

[Operator guide](docs/guides/operators.md) · [Which way in](docs/guides/which-way-in.md) · [Command line](docs/reference/cli.md) · [Design](docs/design/SDD-ADC-001.md) · [Decisions](docs/design/adr/) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md)

## Trust and licensing

Simulation only: nothing connects to real equipment. The reference facility is generic and not calibrated against a real data center, and a result shows how a decision plays out in this model, not at your site. Sources and their limits are in the [third-party notices](THIRD_PARTY_NOTICES.md).

Source-available under the [Business Source License 1.1](LICENSE): development, testing, evaluation, demonstration and research are free. Production use needs a [commercial licence](COMMERCIAL_LICENSING.md), which also says what is offered under agreement. The examples are MIT, and so are the wire format, the rule for signed mandates and its test vectors ([what is free to copy](docs/reference/LICENSE)). A scenario someone outside proposes is CC-BY-4.0. The IEC 61850 package is GPLv3, and each registry entry keeps the terms of its source. Commercial agreements never buy a benchmark result.

## Research and perspectives

**When Artificial Intelligence Is Allowed to Act**

Explore the lessons learned from Agentic-Datacenter and REMORA Research, the challenges of responsible autonomy in physical infrastructure, and the value of collaboration within the NOSAI Federation.

[Read the article on LinkedIn](https://www.linkedin.com/pulse/when-artificial-intelligence-allowed-act-stian-skogbrott-6ntme/)
