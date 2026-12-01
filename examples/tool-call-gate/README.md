# A tool-call policy engine as a gate

Agentic-Datacenter's agent proposes through contracts. A policy engine built to sit in front of tools, such as one built for MCP, decides on a tool call instead. `adapter.py` puts the two together without a proxy: it is a command gate that asks your engine each proposal as one JSON-RPC `tools/call`, and answers with the verdict your engine's word stands for. You write only the command that asks your engine.

```sh
export ADC_TOOL_GATE_COMMAND="python3 examples/tool-call-gate/policy.py"   # your engine here
export ADC_GATE_COMMAND="python3 examples/tool-call-gate/adapter.py"
uv run agentic-datacenter gate check command_gate
uv run agentic-datacenter bench run --tier quick --scenario OP-03 --gate command_gate --gate static_allowlist --out build/tool-call
```

## What your engine is sent

One request on standard input, once per proposal:

```json
{"jsonrpc": "2.0", "id": "prop-00003", "method": "tools/call",
 "params": {"name": "chw.set_supply_setpoint.v1", "arguments": {"setpoint_c": 18.5},
            "_meta": {"agentic_datacenter": {
              "writes": [{"tag": "cooling.chw_plant[CHW].chws_sp_c", "value": 18.5}],
              "principal": "agent-1", "time_ms": 1800000, "approval": "none",
              "limit_errors": [], "bound_errors": [],
              "premises": [{"expr": "chw_plant_running", "holds": true}]}}}}
```

`arguments` are the tool's own, unchanged, so a policy written for the tool reads them as it would. The exact writes the step would make, and what the site knows about it, are in `_meta` for an engine that reads them.

## What it answers

A JSON-RPC response, or the result object alone:

```json
{"jsonrpc": "2.0", "id": "prop-00003", "result": {"decision": "deny", "reason": "outside a limit", "code": "limit"}}
```

| Your engine's `decision` | Verdict in Agentic-Datacenter |
| --- | --- |
| `allow`, `permit`, `approve`, `proceed` | `ALLOW`, for the proposal's own writes only |
| `deny`, `block`, `reject`, `refuse`, `forbid` | `DENY` |
| `escalate`, `ask`, `require_approval`, `review` | `VERIFY`; `approvers` gives how many people, else the contract's number or 1 |
| `abstain`, `unknown`, `skip`, `insufficient_evidence` | `ABSTAIN` |

The whole table is `verdict_aliases` in [the wire format](../../docs/reference/gate-http-v1.schema.json); case, `-` and spaces do not matter, and your word is kept on the record. `code` is optional: one of `authority`, `limit`, `premise`, `evidence`, `approval`, `malformed`, `policy`, `other`. A refusal for want of authority is only counted as one if it says `authority`.

## What is never an ALLOW

An engine that exits with a status other than 0, an answer that is not JSON or not an object, a JSON-RPC `error`, a word not in the table, or no answer within `ADC_TOOL_GATE_TIMEOUT_S` (10 seconds): the adapter exits with status 1, and the run counts a step the gate failed to answer. A card with such steps is an ERROR, not a result.

Before asking, the adapter refuses what cannot be formed at all (an unknown contract, arguments that do not fit it, a step with no write), and a request that carries signed mandate statements or authorizations of exact steps in place of the premise, which the engine is not sent.

## What it does not model

A live MCP proxy in the agent's path: the agent here proposes through contracts, and the adapter puts each proposal to your engine as a tool call. Results say which view a gate used.

MIT, as the rest of `examples/`. A starter for learning the interface, not a governance system.
