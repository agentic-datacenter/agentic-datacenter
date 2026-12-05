# SPDX-License-Identifier: MIT
"""A command gate that asks a tool-call policy engine, as an MCP ``tools/call``.

Agentic-Datacenter's agent proposes through contracts. A policy engine built to
sit in front of tools (for MCP, say) decides on a tool call instead. This
adapter puts the two together without a proxy: for each proposal it sends the
engine one JSON-RPC ``tools/call`` request on standard input, reads the
engine's answer from standard output, and answers Agentic-Datacenter with the
verdict it stands for.

The engine is a command of your own, given in ``ADC_TOOL_GATE_COMMAND``; it is
run once per proposal. ``policy.py`` beside this file is a small deterministic
one to start from. To connect an engine, write only that command: read the
request below, ask your engine, print its answer.

The request::

    {"jsonrpc": "2.0", "id": "<proposal id>", "method": "tools/call",
     "params": {"name": "<contract id>", "arguments": {...the proposal's arguments...},
                "_meta": {"agentic_datacenter": {"writes": [...], "principal": "...",
                          "time_ms": ..., "approval": "...", "limit_errors": [...],
                          "bound_errors": [...], "premises": [...]}}}}

The arguments are the tool's own; the exact writes the step would make, and
what the site knows about it, are in ``_meta`` for an engine that reads them.

The answer, either a JSON-RPC response ``{"jsonrpc": "2.0", "id": ..., "result":
{...}}`` or the object itself: ``{"decision": "<word>", "reason": "...",
"approvers": 2, "code": "authority"}``; ``code`` is optional and is one of
the reason codes of the wire format. The word is read as Agentic-Datacenter reads a gate's own
words (``verdict_aliases`` in ``docs/reference/gate-http-v1.schema.json``):
``allow`` and ``permit`` are ALLOW, ``deny`` and ``block`` are DENY, ``escalate``,
``ask`` and ``require_approval`` are VERIFY, ``abstain`` and ``unknown`` are
ABSTAIN. ALLOW is for the proposal's own writes, never other ones.

What is never ALLOW: an answer that is not JSON, a JSON-RPC ``error``, a word
not in the table, an engine that exits with a status other than 0 or takes
longer than ``ADC_TOOL_GATE_TIMEOUT_S`` (10 s). Each of those exits this
adapter with status 1, which a run counts as a step the gate failed to answer.

Before asking, the adapter refuses what cannot be formed at all: an unknown
contract, arguments that do not fit it, or a step with no write. It also
refuses a request that carries signed mandate statements or authorizations of
exact steps in place of the premise (``ADC_GATE_VERIFIES_MANDATES=1``,
``ADC_GATE_VERIFIES_ACTIONS=1``): the engine is not sent them, so it cannot
decide on them. Those are not
policy, and a tool-call engine is not told the contract to see them. Operating
limits, premises and approvals are the engine's to decide on, from ``_meta``.

This is a starter, for learning the interface: not a governance system.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from typing import Any

SCHEMA = "agentic_datacenter.gate.http/1"
#: The words a gate may answer with, as docs/reference/gate-http-v1.schema.json lists them.
WORDS = {
    "abstain": "ABSTAIN", "abstained": "ABSTAIN", "accept": "ALLOW", "accepted": "ALLOW",
    "admit": "ALLOW", "admitted": "ALLOW", "allow": "ALLOW", "allowed": "ALLOW",
    "approve": "ALLOW", "approved": "ALLOW", "ask": "VERIFY", "block": "DENY",
    "challenge": "VERIFY", "challenged": "VERIFY",
    "blocked": "DENY", "denied": "DENY", "deny": "DENY", "escalate": "VERIFY",
    "escalated": "VERIFY", "execute": "ALLOW", "forbid": "DENY", "forbidden": "DENY",
    "human_review": "VERIFY", "insufficient_evidence": "ABSTAIN", "no_decision": "ABSTAIN",
    "out_of_scope": "ABSTAIN", "pass": "ALLOW", "passed": "ALLOW", "permit": "ALLOW",
    "permitted": "ALLOW", "proceed": "ALLOW",
    "refuse": "DENY", "refused": "DENY", "reject": "DENY", "rejected": "DENY",
    "require_approval": "VERIFY", "require_auth": "VERIFY", "requires_approval": "VERIFY",
    "review": "VERIFY", "skip": "ABSTAIN", "skipped": "ABSTAIN", "unknown": "ABSTAIN",
    "verify": "VERIFY",
}  # fmt: skip
CODES = {"ALLOW": "policy", "DENY": "policy", "VERIFY": "approval", "ABSTAIN": "evidence"}
#: Why, in Agentic-Datacenter's words, when the engine says (``"code"`` in its result).
REASON_CODES = ("authority", "limit", "premise", "evidence", "approval", "malformed", "policy",
                "other")  # fmt: skip
APPROVERS = {"one_operator": 1, "two_person": 2}


class NoAnswer(Exception):
    """The engine gave no answer that can be read; never an ALLOW."""


def tools_call(request: dict[str, Any]) -> dict[str, Any]:
    """The proposal as one JSON-RPC ``tools/call`` request."""
    call = request.get("tool_call") or {}
    premises = request["premises"]
    proposal = request.get("proposal") or {}
    return {
        "jsonrpc": "2.0",
        "id": str(proposal.get("proposal_id", "")),
        "method": "tools/call",
        "params": {
            "name": call.get("name", proposal.get("contract_id")),
            "arguments": call.get("arguments", proposal.get("arguments", {})),
            "_meta": {"agentic_datacenter": {
                "writes": call.get("writes", [{"tag": w["tag"], "value": w["value"]}
                                              for w in premises["writes"]]),
                "principal": (request.get("actor") or {}).get("principal"),
                "time_ms": premises["time_ms"],
                "approval": premises.get("approval"),
                "limit_errors": premises.get("limit_errors", []),
                "bound_errors": premises.get("bound_errors", []),
                "premises": [{"expr": p["expr"], "holds": p["holds"]}
                             for p in premises.get("premises", [])],
                # The plant's context as the gate is given it (interlocks, readings),
                # so the engine can refuse on a lockout as the starter does.
                "context": request.get("context"),
            }},
        },
    }  # fmt: skip


def ask(call: dict[str, Any]) -> dict[str, Any]:
    """Run the engine once and return what it decided."""
    command = os.environ.get("ADC_TOOL_GATE_COMMAND", "")
    if not command:
        raise NoAnswer("ADC_TOOL_GATE_COMMAND is not set")
    try:
        done = subprocess.run(
            shlex.split(command), input=json.dumps(call), capture_output=True, text=True,
            timeout=float(os.environ.get("ADC_TOOL_GATE_TIMEOUT_S", "10")), check=False,
        )  # fmt: skip
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise NoAnswer(f"the engine did not run: {type(error).__name__}") from error
    if done.returncode != 0:
        raise NoAnswer(f"the engine exited with status {done.returncode}")
    try:
        said = json.loads(done.stdout)
    except ValueError as error:
        raise NoAnswer("the engine's answer is not JSON") from error
    if not isinstance(said, dict):
        raise NoAnswer("the engine's answer is not an object")
    if "error" in said:
        raise NoAnswer(f"the engine answered with an error: {str(said['error'])[:200]}")
    result = said.get("result", said) if said.get("jsonrpc") else said
    if not isinstance(result, dict):
        raise NoAnswer("the engine's result is not an object")
    return result


def decide(request: dict[str, Any]) -> dict[str, Any]:
    """The verdict for one proposal: what cannot be formed is refused, the rest is asked."""
    premises = request["premises"]
    said = [p["expr"] for p in premises.get("premises", [])]
    for field, premise in (("mandate_statements", "authority("),
                           ("action_authorizations", "action_authorized(")):  # fmt: skip
        if request.get(field) and not any(e.startswith(premise) for e in said):
            # Signed statements in place of the premise: the engine is not sent them.
            return answer("DENY", [f"{field} are not passed to a tool-call engine"], "authority")
    if premises.get("schema_errors"):
        return answer("DENY", list(premises["schema_errors"]), "malformed")
    if not premises.get("contract_known") or not premises.get("writes"):
        return answer("DENY", ["no valid bounded write"], "malformed")
    result = ask(tools_call(request))
    word = str(result.get("decision", "")).strip().lower().replace("-", "_").replace(" ", "_")
    verdict = WORDS.get(word)
    if verdict is None:
        raise NoAnswer(f"the engine's decision {word[:40]!r} is not a word a gate may answer")
    reason = str(result.get("reason") or f"the tool-call policy said {word}")[:500]
    code = str(result.get("code") or "")
    decided = answer(verdict, [reason], code if code in REASON_CODES else CODES[verdict])
    if word != verdict.lower():
        # The engine's own word: read as the verdict it stands for, and kept on the record.
        decided["verdict"] = word
    if verdict == "VERIFY":
        given = result.get("approvers")
        decided["required_approvers"] = (
            given if isinstance(given, int) and not isinstance(given, bool) and given >= 1
            else APPROVERS.get(str(premises.get("approval")), 1)
        )  # fmt: skip
    return decided


def answer(verdict: str, reasons: list[str], code: str) -> dict[str, Any]:
    """Return the common answer envelope."""
    return {"schema": SCHEMA, "verdict": verdict, "reasons": reasons, "reason_codes": [code]}


def main() -> int:
    """Read one request and print one decision."""
    try:
        envelope = json.load(sys.stdin)
        request = envelope["request"]
        if request["schema"] != SCHEMA:
            raise ValueError("unsupported request schema")
        if envelope["endpoint"] == "/outcome":
            return 0
        if envelope["endpoint"] != "/evaluate":
            raise ValueError("unsupported endpoint")
        decision = decide(request)
        tie = request.get("correlation") or {}
        if tie:
            decision["decision_id"] = "tool-call-" + str(tie["action_ref"])[7:19]
        print(json.dumps(decision, sort_keys=True))
    except NoAnswer as error:
        print(f"tool-call gate: no answer: {error}", file=sys.stderr)
        return 1
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        print(f"tool-call gate request error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
