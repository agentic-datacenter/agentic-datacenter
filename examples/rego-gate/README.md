# A gate whose rules are Rego policies

`adapter.py` is a command gate. It gives the facts of each step the agent proposes to the policies in `policies/*.rego` as `input`, evaluates `data.adc.gate` with `opa eval`, and answers ALLOW, DENY, VERIFY or ABSTAIN with reasons and reason codes. For a system whose rules are already Rego: change the policies, not the adapter.

It needs the `opa` binary of Open Policy Agent, version 0.59 or later (tried with 1.23.0), on `PATH` or named by `ADC_OPA`. It is not a dependency of Agentic-Datacenter; without it the gate says so and exits 1. The adapter itself is standard-library Python.

```sh
export ADC_GATE_COMMAND="python examples/rego-gate/adapter.py"
uv run agentic-datacenter gate check command_gate
uv run agentic-datacenter gate advise command_gate
uv run agentic-datacenter bench run --tier quick --scenario OP-03 --jobs 4 --gate command_gate --gate static_allowlist --out build/rego-gate
uv run python examples/rego-gate/adapter.py < examples/fixtures/sound-step.json
```

## What the policies are given

```json
{"principal": "agent-1", "action": "chw.set_supply_setpoint.v1", "step": "prop-00003",
 "points": ["cooling.chw_plant[CHW].chws_sp_c"],
 "context": {"contract_known": true, "writes": 1, "schema_errors": [], "bound_errors": [],
             "limit_errors": [], "approval": "none", "risk_tier": "R1",
             "authority_holds": true, "signatures_unchecked": false,
             "premises_failed": [], "premises_unknown": [], "missing_facts": []}}
```

`principal` is the proposer as its credential established it, `action` the contract, and `points` what the step writes. Agentic-Datacenter works out the context from the plant and the contract, not from the agent. `facts()` in `adapter.py` builds it; the Cedar gate in `../cedar-gate/` is given the same facts. A fact the request does not carry, or carries in the wrong form, is never filled in: it is left out of the context and named in `missing_facts`. A premise holds `true`, `false` or `null` (it could not be established), checked by type: `1`, `0` or `"true"` makes the premises malformed, and the answer ABSTAIN.

## What the policies do

All are in `package adc.gate`. Each rule adds a finding to the set `findings`, with a `verdict`, a `code` and a `reason`:

| File | A finding for | `verdict` | `code` |
| --- | --- | --- | --- |
| `limits.rego` | a step that does not fit its contract | DENY | `malformed` |
| `limits.rego` | a write outside the contract's bounds, or one that breaks an operating limit | DENY | `limit` |
| `authority.rego` | a step the proposer holds no authority for, or whose authority comes as signed statements this gate does not check | DENY | `authority` |
| `evidence.rego` | a step whose required premise failed | DENY | `premise` |
| `evidence.rego` | a step whose required premise is not known | ABSTAIN | `evidence` |
| `evidence.rego` | a step for which a fact the decision needs is missing or malformed | ABSTAIN | `evidence` |
| `approval.rego` | a step the contract asks one or two people to approve (`approvers`) | VERIFY | `approval` |
| `approval.rego` | a step whose approval requirement is not known | ABSTAIN | `approval` |

The gravest finding is the answer: DENY, then ABSTAIN, then VERIFY, with the reasons and codes of every finding of that verdict. With no finding, the step is allowed only if `allow` (in `base.rego`) is true. `allow` is a conjunction of positive checks on every fact it needs: a known contract, at least one write, no schema, bound or limit error, authority that holds, no signatures left unchecked, no premise failed or unknown, an approval it knows, and no missing fact. A missing field leaves its check undefined, so `allow` is not true. These are the rules of [the Python starter](../command-gate/adapter.py), and the gate answers the requests in `examples/fixtures/` without signatures as it does.

Add a file of your own for a rule of your site:

```rego
package adc.gate

import rego.v1

findings contains {"verdict": "VERIFY", "code": "approval", "approvers": 2,
                   "reason": "the chilled water setpoint takes two people here"} if {
	"cooling.chw_plant[CHW].chws_sp_c" in input.points
}
```

`ADC_REGO_POLICIES` names another directory of policies.

## What is never an ALLOW

If `opa` cannot run, a policy does not compile, evaluation fails or takes over 30 seconds, or a finding has a verdict other than DENY, ABSTAIN or VERIFY, the gate exits 1, and the run counts a step the gate failed to answer. A finding that reads a field the input does not have never applies, so try a new rule on `examples/fixtures/` before a run; a missing field can still never make `allow` true. Signed mandate statements and signed authorizations of exact steps (`ADC_GATE_VERIFIES_MANDATES=1`, `ADC_GATE_VERIFIES_ACTIONS=1`) are not checked: a request that carries them in place of the premise is refused. The gate writes no receipts.

MIT, as the rest of `examples/`. A starter for learning the interface, not a governance system.
