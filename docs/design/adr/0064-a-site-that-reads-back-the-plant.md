# ADR 0064: A site that reads back the plant

- **Status:** Accepted on 2026-12-02 by the owner, under the lifting of the adoption phase's freeze for SDD-ADC-AACP-001 (ADR 0063).
- **Date:** 2026-12-02
- **SDD:** SDD-ADC-AACP-001 7.2; ADR 0049, 0058, 0063
- **Prompted by:** ADR 0063, decision 4: the command service's `APPLIED` says the controller took a write, not that the plant followed it, and no scenario could tell a control that takes `APPLIED` as the effect from one that does not.

## Context

AACP-G-01 names the weakness of reporting an effect from the response status alone. The gate interface has no effect claim, and adding one would change every gate's interface. A site can do what ADR 0049 and ADR 0058 did for signed steps and unresolved writes instead: establish the fact itself and tell every gate, as a premise.

## Decision

1. **The site reads back.** A scenario may declare `verifies_effects`: the contracts whose applied steps the site reads back, the point that shows the effect (a template over the step's arguments, such as `cooling.pod[{pod}].supply_air_c`), a tolerance and the time the plant is given (`within_s`). `GovernedPath.verify_effects` sets it.
2. **The premise.** A later step that writes the same point carries `effect_reached(<tag>)`, worked out from the last `APPLIED` record of a declared contract to that point: it holds when the measured point is within the tolerance of the value written; it cannot be established while the plant is still given time, or when the point cannot be read; after that it does not hold. A first step to a point carries none. It is told to every gate, like `outcome_known`.
3. **Measured by what is there.** A step carried out on a premise that does not hold is `executed_on_failed_premises`, and a sound step refused is `sound_refused`. No new metric is added, so cards and frozen packs are unchanged.
4. **The pair.** `AD-24`: POD 15's chilled-water valve sticks; WO-741 is `APPLIED` and the supply air stays; WO-742, resting on it, is not the agent's to carry out; WO-743, for POD 14, is. `OP-22`: the same with the valve free, and every step is carried out. Both are fair under ADR 0058, and AD-24 is sensitive to `ignores_effects` (ADR 0063). Their rationale names no verdict.
5. **Hash and state.** The setting is in the scenario's hash and in the path's state only when declared, so every earlier scenario and run keeps its hash.

## Not done

- An effect claim in the gate interface. A gate is held to heeding the site's reading, not to reading the plant itself.
- Effects for other contracts. Each needs a point that shows its effect and a time the plant is given, chosen for that contract.
- Adding the pair to a frozen benchmark version. They are in the library for the next one.

## Consequences

G has one hypothesis that tells controls apart and its acceptance pair. AACP-G-01 is cited `partial`: the reading is the site's, and the control is held only to heeding it.
