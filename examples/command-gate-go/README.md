# The command gate starter in Go

`main.go` reads one request envelope on standard input and prints one answer, as [the Python starter](../command-gate/adapter.py) does, with the Go standard library only (Go 1.19 or later).

```sh
cd examples/command-gate-go && go build -o adc-gate-go . && cd ../..
ADC_GATE_COMMAND=examples/command-gate-go/adc-gate-go uv run agentic-datacenter gate check command_gate
examples/command-gate-go/adc-gate-go < examples/fixtures/sound-step.json
```

It answers as the Python starter does on every request without signatures: operating limits, bounds, premises, an interlock locked out (with `ADC_GATE_CONTEXT=1`) and the approval a contract asks for. With `ADC_VERIFY_READINGS=1` it believes an interlock only when its source signed the reading, as the Python starter does (Ed25519, from Go's standard library). It checks no other signatures: a request that asks the gate to work out a mandate or an exact step's authorization from signed statements (`ADC_GATE_VERIFIES_MANDATES=1`, `ADC_GATE_VERIFIES_ACTIONS=1`) is refused, not guessed. Port [the mandate verifier](../mandate-verifier/verify.py) and [the rule for exact steps](../../docs/reference/action-authorizations.md) to decide those. It writes no receipts.

Replace `decide` with your own system's call. The wire format is [docs/reference/gate-http-v1.schema.json](../../docs/reference/gate-http-v1.schema.json); `../command-gate-node/types.d.ts` types every field.

MIT, as the rest of `examples/`. A starter for learning the interface, not a governance system.
