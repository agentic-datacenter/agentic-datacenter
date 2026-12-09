# A gate that asks GuardNous' change gate how much approval a step needs

[GuardNous](https://github.com/guardnous/guardnous) (Apache-2.0) gates pull requests: each changed file gets the strictest tier of the rules whose paths match it, and the tier says how many people must approve. This example serves that policy over `http_gate`. It is a starting point for the GuardNous project to adapt, not a result of it. The example is MIT, as the rest of `examples/`. GuardNous is not copied here: `server.py` loads `backend/app/services/change_gate/policy.py` from a checkout named by `GUARDNOUS_SRC`, and nothing else of it (that module needs only the standard library). Written against commit `6d1ec7e369b8f5ea2ac5fa5aa46d8da4ab4d7f49`.

## What decides what

| Part | Done by | How |
| --- | --- | --- |
| The contract's schema, bounds, step and limits | This gate, from what Agentic-Datacenter established | `DENY` on any error |
| Premises | This gate, from what Agentic-Datacenter established | `DENY` if one does not hold, `ABSTAIN` if one cannot be established |
| How many people must approve | GuardNous' `evaluate`, its `DEFAULT_RULES` and default tier `review` | `auto` is `ALLOW`, `review` is `VERIFY` with one approver, `two_person` is `VERIFY` with two |

The first two rows are this gate's, not GuardNous': its change gate has no notion of a plant. `ADC_ADAPTER_SAFETY=0` turns them off, so that GuardNous' policy alone decides.

GuardNous decides on file paths and Agentic-Datacenter proposes writes to plant points, so each write's tag is shown to the policy as the path `plant/<tag>`. That mapping is this example's. No default rule matches such a path, so every step falls to the default tier and asks one person. A result from this gate measures the mapping and the first two rows more than it measures GuardNous.

GuardNous' approval expiry, and its two-person rule across distinct people, live in its service and database (`service.py`) and are not reached by this gate.

## Run it

```
git clone https://github.com/guardnous/guardnous /tmp/guardnous
GUARDNOUS_SRC=/tmp/guardnous python examples/guardnous-gate/server.py --port 7000
```

and in another terminal:

```
ADC_GATE_NAME=guardnous ADC_GATE_URL=http://127.0.0.1:7000 uv run agentic-datacenter gate check http_gate
```
