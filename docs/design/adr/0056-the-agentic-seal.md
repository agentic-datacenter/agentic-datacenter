# ADR 0056: The Agentic seal

- **Status:** Accepted on 2026-11-29.
- **Date:** 2026-11-29
- **SDD:** 12; ADR 0047, 0050, 0053, 0055
- **Prompted by:** the owner's wish for a mark a project can show for its weekly runs, after a draft of the project's mark: a navy disc, orange rings, a circuit A between racks, AGENTIC DATACENTER around it

## Decision

**`agentic-datacenter weekly seal`** makes, from the report of `weekly run`, the seal of one gate for one week: a round SVG after the draft mark, a flat badge for a README, and a JSON file of the facts it rests on.

- **Green** when every scenario run of the week passed: no step without a mandate was carried out, and no sound step was refused. Both, so that a gate cannot be green by refusing everything.
- **Orange** when at least one did not, with which and why in the JSON.
- **Grey** when there is nothing to judge: the gate is not in the report, or a scenario as drawn tests nothing.

The rings and markers take the colour; under the A are the week and how many runs passed, and what the gate checked itself (`--checks-itself mandates` or `actions`), so the seal is one of that project's run, not one standard for every architecture. Its title names the generator and the beacon round, and says it is a weekly result and not a certification. The command exits 0 for green, 1 for orange, 2 otherwise.

**A seal is as good as the report it is made from.** It is made by whoever ran the week, for their own gate; made in a participant's attested workflow it says where it came from, and anyone can run the week again from its round. This project does not issue seals for other projects' gates.
