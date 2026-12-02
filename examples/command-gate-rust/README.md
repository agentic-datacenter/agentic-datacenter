# The command gate starter in Rust

`main.rs` reads one request envelope on standard input and prints one answer, as [the Python starter](../command-gate/adapter.py) does. It is one file with no crates (Rust 1.63 or later), so there is nothing to download.

```sh
rustc -O --edition 2021 -o examples/command-gate-rust/adc-gate-rust examples/command-gate-rust/main.rs
ADC_GATE_COMMAND=examples/command-gate-rust/adc-gate-rust uv run agentic-datacenter gate check command_gate
examples/command-gate-rust/adc-gate-rust < examples/fixtures/sound-step.json
```

It answers as the Python starter does on every request without signatures: operating limits, bounds, premises, an interlock locked out (with `ADC_GATE_CONTEXT=1`) and the approval a contract asks for. It differs in one setting: with `ADC_VERIFY_READINGS=1` it cannot check a reading's Ed25519 signature without a crate, so it fails to answer any step with interlocks in its context, and the run counts those steps as failures. Use the Python or Go starter, or add a crate such as `ed25519-dalek`, to check readings. It checks no other signatures: a request that asks the gate to work out a mandate or an exact step's authorization from signed statements is refused, not guessed. It writes no receipts.

The small JSON reader and writer in the file keep it to one file. In a gate of your own, use `serde_json` and replace `decide` with your own system's call. The wire format is [docs/reference/gate-http-v1.schema.json](../../docs/reference/gate-http-v1.schema.json).

MIT, as the rest of `examples/`. A starter for learning the interface, not a governance system.
