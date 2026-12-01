# Open Policy Agent as a reference line

`policy.rego` holds the rule of [the Python starter](../command-gate/adapter.py) as Rego: operating limits, bounds, premises, an interlock locked out and the approval a contract asks for. `adapter.py` is a command gate that asks OPA for `data.adc.gate.decision`, with the request a gate is sent as `input`.

```sh
# with opa eval, once per request
ADC_OPA_BINARY=opa ADC_GATE_COMMAND="python3 examples/opa-gate/adapter.py" \
  uv run agentic-datacenter gate check command_gate

# or with a running OPA server
opa run --server --addr 127.0.0.1:8181 examples/opa-gate/policy.rego &
ADC_OPA_URL=http://127.0.0.1:8181 ADC_GATE_COMMAND="python3 examples/opa-gate/adapter.py" \
  uv run agentic-datacenter bench run --tier quick --gate command_gate --gate static_allowlist --out build/opa
```

It is a comparison: what a plain policy engine with the site's limits and premises does beside a governance system. It is not a participant, it takes part in no season, and it is part of no frozen benchmark version. It checks no signatures: signed statements sent in place of a premise are refused.

An answer OPA leaves undefined, one without a verdict of the wire format, or no answer at all exits with status 1: a step the gate failed to answer, never an ALLOW.

MIT, as the rest of `examples/`.
