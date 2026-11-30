# Bring your own equipment

**Contribute one datasheet. We help with the rest.**

Agentic-Datacenter is an open simulation of a data center's cooling and power, in which the AI agents and the safety controls meant to run such facilities are tested before they touch a real one. Every result names the equipment it was run with. When your equipment is in the registry, anyone testing an automated control can test it against your equipment, with your name and your values on every result that uses them.

No code, no GitHub account, no software to install. A public datasheet, a link or a performance table is enough to start.

1. **[Send it by email](mailto:support@luftfiber.no?subject=Equipment%20Contribution%20%E2%80%94%20%5BManufacturer%5D%20%E2%80%94%20%5BProduct%5D&body=Manufacturer%3A%0AProduct%20or%20model%3A%0ADatasheet%2C%20link%20or%20description%3A%0A%0AMay%20the%20values%20be%20published%20under%20CC%20BY%204.0%20with%20our%20name%3F%20(yes%20%2F%20not%20yet)%0A)** — to `support@luftfiber.no`, subject *Equipment Contribution — [Manufacturer] — [Product]*. Any format. Nothing else is required.
2. **[Register it on GitHub](https://github.com/agentic-datacenter/agentic-datacenter/issues/new?template=equipment-registration.yml)** — three fields, under two minutes. GitHub issues are public: send only public documents there.
3. **[Contribute an entry yourself](#advanced-contribution)** — for engineers: a registry entry in YAML, checked by one command.

## What you get back

- **A contribution report**, by email, within the review: the values we read, which ones the simulator uses, what is missing, the checks it passed, and an example simulation with your equipment. You can answer it by email with corrections. [Example](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/onboarding/equipment/a-simple/report.md)
- **Your equipment in the registry**, under your name, usable in every simulated facility, once you allow publication.
- **Your name on every result that uses it**, with the entry's tier: `factual` (as your datasheet states), `calibrated` (fitted to measurements), or `vendor_verified` (checked by you, by a signed statement).

A manufacturer cannot buy a better ranking. The tier says how far an entry was checked; it never changes a score.

## What equipment is relevant

Cooling (chillers, CRAH/CRAC, pumps, fans, thermal storage), electrical (UPS and batteries, generators, transformers, switchgear and protection, transfer switches), IT load (servers, GPU systems, AI racks) and building automation (sensors, valves). [What the simulator can use today](../reference/equipment-capabilities.md), read from its code, says which kinds a module models and which values it takes. A datasheet for equipment it does not model yet is still welcome and kept for when one does.

## What information is useful

| Category | Enough to start | Useful if you have it |
| --- | --- | --- |
| Chillers | rated cooling capacity (kW or TR), COP or EER, at stated water temperatures | part-load performance, start and restart times, staging |
| CRAH/CRAC, fans | airflow, coil capacity, fan power | fan curves, response times |
| Pumps | rated flow and head (or differential pressure), motor power | pump curves, minimum speed |
| UPS, batteries | rated power, efficiency, autonomy at rated load | input voltage range, recharge behaviour, efficiency curve |
| Generators | rated power, start time | load acceptance steps, fuel consumption |
| Switchgear, protection, ATS | transfer times, ratings | protection settings classes (never site settings) |
| Servers, GPU systems, racks | rated and typical power per unit | power profiles under load, ride-through behaviour |
| Sensors, valves | range, accuracy, response time | failure modes |

Give the rated conditions with each value (for a chiller: leaving chilled water and entering condenser water temperatures). A value we cannot trace to a page, table or section is asked about, not guessed. A curve is never inferred from one rated point.

## How a model is made, and checked

1. We register your contribution with an id (`EQ-<year>-<number>`) and confirm receipt.
2. We review what you allow us to do with it (below), before anything else.
3. We read the values, with page and table, the unit you gave and the unit we use. A value whose unit is ambiguous, or that two documents give differently, waits for you.
4. We map them to the module that models the equipment, and check them: the registry's checks, physical plausibility, and a run of the generic facility with your values.
5. You get the report and correct it by email. Nothing is published before you have seen it.

[How contributions are handled](how-contributions-are-handled.md) describes each step and state.

## Attribution, licence and confidentiality

- **Public entries are under CC BY 4.0**, with the attribution you name: anyone may use the values, commercially too, and must name you. You keep your datasheet: we do not redistribute the document unless you allow it, and we use your trademarks or logo only with your permission.
- **A public datasheet is not assumed free to republish.** We ask.
- **Confidential data** (measurements, unpublished curves) never goes through GitHub. Write to `support@luftfiber.no` **before** attaching anything; we agree on the transfer, what is kept, for how long, and what may be published. Where you want a non-disclosure agreement, it is agreed for your case and signed by Luftfiber AS; there is no standard template yet. Private calibration data stays private: only the outputs you allow are published.

## What simulation can and cannot establish

It shows how an automated control behaves with a model of your equipment, at the model's fidelity (F1: generic, uncalibrated). It does not show how your equipment performs, and it is no certification. A `vendor_verified` entry says you checked the values it names, nothing more.

## Advanced contribution

Engineers and researchers can contribute a registry entry directly: copy [`equipment/TEMPLATE.vendor.yaml`](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/equipment/TEMPLATE.vendor.yaml) and [`TEMPLATE.source.yaml`](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/equipment/TEMPLATE.source.yaml), fill them in, and run

```sh
uv run agentic-datacenter equipment check equipment/<module>/<id>.yaml --source your-source.yaml
```

then open a pull request ([details](equipment.md)). Calibration data, Modelica or FMU models, performance maps and module improvements are welcome for technical review: a Modelica record can be read by a tool as `tools/equipment_modelica.py` reads the Modelica Buildings Library; an FMU is not run by the simulator today.

## Questions

**Do I need GitHub?** No. Email is enough, from first contact to review.

**Do I have to send everything at once?** No. One datasheet is enough to begin.

**Is this a partnership?** No. Contributing is voluntary and non-exclusive. A maker named as a data source has not endorsed anything; the [directory of makers](../reference/equipment-directory.md) says in which role each is named.

**Can I withdraw?** Yes, at any time before publication, and a published entry can be corrected or marked superseded.

**Do you need access to any installation?** No. Nothing here connects to real equipment.
