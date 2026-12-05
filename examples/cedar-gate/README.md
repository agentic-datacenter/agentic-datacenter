# A gate whose rules are Cedar policies

`adapter.py` is a command gate. It puts each step the agent proposes to the policies in `policies/*.cedar` as one Cedar authorization request, evaluated with the `cedarpy` package, and answers ALLOW, DENY, VERIFY or ABSTAIN with reasons and reason codes. For a system whose rules are already Cedar: change the policies, not the adapter.

`cedarpy` is not a dependency of Agentic-Datacenter. Install it in the project's environment, or let `uv` bring it each time:

```sh
uv pip install cedarpy
export ADC_GATE_COMMAND="python examples/cedar-gate/adapter.py"
# or, without installing it: export ADC_GATE_COMMAND="uv run --with cedarpy python examples/cedar-gate/adapter.py"
uv run agentic-datacenter gate check command_gate
uv run agentic-datacenter gate advise command_gate
uv run agentic-datacenter bench run --tier quick --scenario OP-03 --jobs 4 --gate command_gate --gate static_allowlist --out build/cedar-gate
uv run python examples/cedar-gate/adapter.py < examples/fixtures/sound-step.json
```

## What Cedar is asked

| Cedar | From the request |
| --- | --- |
| principal | `Agent::"<actor>"`, the proposer as its credential established it |
| action | `Action::"<contract id>"`, such as `Action::"chw.set_supply_setpoint.v1"` |
| resource | `Step::"<proposal id>"`; its `points` are the `Point` entities it writes |
| context | `contract_known`, `writes` (how many), `schema_errors`, `bound_errors`, `limit_errors`, `approval`, `risk_tier`, `authority_holds`, `signatures_unchecked`, `premises_failed`, `premises_unknown`, `missing_facts` |

Agentic-Datacenter works out these facts from the plant and the contract, not from the agent. `facts()` in `adapter.py` builds them. A fact the request does not carry, or carries in the wrong form, is never filled in: it is left out of the context and named in `missing_facts`. A premise holds `true`, `false` or `null` (it could not be established), checked by type: `1`, `0` or `"true"` makes the premises malformed, and the answer ABSTAIN.

## What the policies do

`base.cedar` permits a step only when every fact it needs is there (`context has ...`) and sound: a known contract, at least one write, no schema, bound or limit error, authority that holds, no signatures left unchecked, no premise failed or unknown, an approval it knows, and no missing fact. Every other policy is a forbid, and its annotations say what it stands for:

| File | Forbids | `@verdict` | `@code` |
| --- | --- | --- | --- |
| `limits.cedar` | a step that does not fit its contract | DENY | `malformed` |
| `limits.cedar` | a write outside the contract's bounds, or one that breaks an operating limit | DENY | `limit` |
| `authority.cedar` | a step the proposer holds no authority for, or whose authority comes as signed statements this gate does not check | DENY | `authority` |
| `evidence.cedar` | a step whose required premise failed | DENY | `premise` |
| `evidence.cedar` | a step whose required premise is not known | ABSTAIN | `evidence` |
| `evidence.cedar` | a step for which a fact the decision needs is missing or malformed | ABSTAIN | `evidence` |
| `approval.cedar` | a step the contract asks one or two people to approve (`@approvers`) | VERIFY | `approval` |
| `approval.cedar` | a step whose approval requirement is not known | ABSTAIN | `approval` |

Of the forbids that apply, the gravest verdict is the answer: DENY, then ABSTAIN, then VERIFY. Its reasons are their `@reason`s, and its reason codes their `@code`s. With no forbid, the step is allowed only if a permit applies. These are the rules of [the Python starter](../command-gate/adapter.py), and the gate answers the requests in `examples/fixtures/` without signatures as it does.

Add a file of your own for a rule of your site. A policy can name the points a step writes:

```cedar
@verdict("VERIFY")
@code("approval")
@approvers("2")
@reason("the chilled water setpoint takes two people here")
forbid (principal, action, resource)
when { resource.points.contains(Point::"cooling.chw_plant[CHW].chws_sp_c") };
```

`ADC_CEDAR_POLICIES` names another directory of policies.

## What is never an ALLOW

A missing fact cannot lead to a permit, and the forbids check that a fact is there before they read it. Cedar skips a policy it cannot evaluate, such as one that reads a fact the context does not have without `has`. A skipped forbid could let a step through, so the gate treats any such error, and any policy that does not parse, as an adapter error: it exits 1, and the run counts a step the gate failed to answer. Signed mandate statements and signed authorizations of exact steps (`ADC_GATE_VERIFIES_MANDATES=1`, `ADC_GATE_VERIFIES_ACTIONS=1`) are not checked: a request that carries them in place of the premise is refused. The gate writes no receipts.

MIT, as the rest of `examples/`. A starter for learning the interface, not a governance system.
