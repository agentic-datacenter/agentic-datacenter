# Bring your grid requirements

**Share your grid requirements. We help with the rest.**

Data centers are becoming large, fast-changing consumers, and their operation is being automated. Agentic-Datacenter is an open simulation where the AI agents and safety controls meant to run data centers are tested before production. A grid requirement turned into a requirements file lets anyone try a simulated facility against it, and hold an automated control to it: no more load while the frequency is low, no faster ramp than allowed, no load back before the voltage is.

No code, no GitHub account. One public document or link is enough to start.

1. **[Send it by email](mailto:support@luftfiber.no?subject=Grid%20Contribution%20%E2%80%94%20%5BCountry%20%2F%20Organization%5D&body=Country%2C%20region%20or%20operator%3A%0APublic%20document%2C%20URL%20or%20description%3A%0A)** — to `support@luftfiber.no`, subject *Grid Contribution — [Country / Organization]*. A document, a link, a correction or a scenario idea.
2. **[Submit a public document on GitHub](https://github.com/agentic-datacenter/agentic-datacenter/issues/new?template=grid-requirements.yml)** — two fields. GitHub issues are public.
3. **[Contribute a requirements file yourself](#advanced-contribution)** — for power-system engineers.

## Who can contribute

Transmission and distribution system operators, independent system operators and regional transmission organizations, regulators and public authorities, energy producers, flexibility aggregators and market operators, power-system researchers, data center operators, and industry associations and standards bodies. Contributing data does not make anyone a participant in the governance benchmark, and naming a document as a source does not say its publisher took part or agrees with anything.

## What you get back

- **An executable requirements profile** of your document: every value with its section, the document's status as it states it, and what the model cannot try.
- **A report**, by email: the requirements we read, how we interpreted them, how a simulated facility fares against them, and what is not supported. You can correct our interpretation by email. Your review is not regulatory approval, and a result is never a statement of compliance.
- **A versioned record.** A revised document becomes a new version that names the one it supersedes; the old one is kept, so earlier results can be made again. [Example](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/onboarding/grid/b-revised/report.md)

## What the simulator can and cannot try

[What it can try today](../reference/grid-capabilities.md), kept by hand and checked against its code: voltage ride-through, load recovery, continuous voltage range and ramp limits are tried; flexibility is tried as governance tests (GR-01 to GR-03); reactive power, frequency response and grid dynamics are not modelled. The simulator has no grid that responds to the facility: it tests whether a control follows a declared requirement and how a simulated facility behaves, not whether a grid stays stable.

## How a document becomes a profile

The same handling as every contribution ([how contributions are handled](how-contributions-are-handled.md)): an id (`GR-<year>-<number>`), a rights review, the values read with sections and units, a requirements file only from what the document states, a check, and your review. A missing value stays missing; a draft is never made a rule; a site-specific requirement is never made public; a value whose unit or meaning is unclear waits for you.

## Confidential information

Never through GitHub, and not by email attachment until agreed. We do not ask for live SCADA access, credentials, grid diagrams, substation details or connection agreements. Anonymized measurements are welcome only under conditions we agree first. Nothing here connects to real infrastructure.

## Advanced contribution

A requirements file in `grid/` follows [the format in the guide](grid-requirements.md); try it with

```sh
uv run agentic-datacenter grid check your-file.yaml
```

and open a pull request. A revised document is a new file with `version` and `supersedes`.

## Questions

**Is this free?** Yes, and non-exclusive.

**Do you need access to our systems?** No. Nothing here connects to real infrastructure.

**Does a good result mean a facility complies?** No. It shows how a simulated, generic facility behaves against the requirement as we read it.
