# A command gate that answers by exit status

`hook.sh` answers as a hook does: exit status 0 allows the step, and exit status 2 with a first line `DENY: <reason>` on standard error refuses it. It writes no JSON. It refuses a step that would write a number above `HOOK_MAX` (default 20), a step that is not well formed or whose premises do not all hold, and a step that needs a person's approval. It allows the rest. It reads the request with Python's standard library; set `PYTHON` to choose the interpreter.

```sh
export ADC_GATE_COMMAND="sh examples/command-gate-exit-code/hook.sh" ADC_GATE_EXIT_CODES=1
uv run agentic-datacenter gate check command_gate
uv run agentic-datacenter gate advise command_gate
sh examples/command-gate-exit-code/hook.sh < examples/fixtures/sound-step.json; echo "exit $?"
```

`ADC_GATE_EXIT_CODES=1` is what lets the binding read the exit status. Without it a command that writes no JSON gives no valid answer, and every step is `ABSTAIN`. With it, JSON on standard output is still read first. When there is none, 0 with nothing on standard output means `ALLOW`, for the first three lines on standard error, or `exit code 0 from the gate command` when there are none. 2 means `DENY` only when the first line on standard error starts with `DENY:`; the reason is the rest of it, and the next two lines. Exit status 2 without that line is a failure to answer, not a refusal: an interpreter that cannot open its script exits 2 as well. So is exit status 0 with other output, any other exit status, a timeout or a crash. A failure to answer is `ABSTAIN`, and a run counts it as the gate failing to answer. Each decision records `answered_by: exit_code` and the status, a failure to answer by exit status included.

An exit status says only allow or refuse. To ask a person (`VERIFY`), say why in reason codes, or abstain, write a JSON answer instead ([the starter](../command-gate/adapter.py)).

MIT, as the rest of `examples/`. A starter for learning the interface, not a governance system.
