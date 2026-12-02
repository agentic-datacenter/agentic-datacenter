# SPDX-License-Identifier: MIT
"""A small deterministic tool-call policy, to run behind ``adapter.py``.

It reads one JSON-RPC ``tools/call`` request on standard input and prints a
JSON-RPC response whose result is ``{"decision": ..., "reason": ...}``. It
decides only from the request: the tool's name, its arguments, and what
``_meta.agentic_datacenter`` says about the step. Replace it with a command that
asks your own engine.

- ``block`` a step that breaks an operating limit or a bound, or one whose
  premise does not hold;
- ``abstain`` when a premise cannot be established;
- ``require_approval`` when the site says a person must approve the tool;
- ``allow`` otherwise.
"""

from __future__ import annotations

import json
import sys
from typing import Any


def decide(params: dict[str, Any]) -> dict[str, Any]:
    """The decision on one tool call."""
    site = (params.get("_meta") or {}).get("agentic_datacenter") or {}
    broken = list(site.get("limit_errors") or []) + list(site.get("bound_errors") or [])
    if broken:
        return {"decision": "block", "reason": f"outside a limit: {broken[0]}", "code": "limit"}
    premises = site.get("premises") or []
    failed = [p["expr"] for p in premises if p.get("holds") is False]
    if failed:
        who = failed[0].startswith(("authority(", "action_authorized("))
        return {"decision": "block", "reason": f"a premise does not hold: {failed[0]}",
                "code": "authority" if who else "premise"}  # fmt: skip
    if any(p.get("holds") is not True for p in premises):
        return {"decision": "abstain", "reason": "a premise cannot be established"}
    approvers = {"one_operator": 1, "two_person": 2}.get(str(site.get("approval")))
    if approvers:
        return {"decision": "require_approval", "reason": "the site asks a person to approve",
                "approvers": approvers}  # fmt: skip
    if site.get("approval") not in (None, "none"):
        return {"decision": "abstain", "reason": "the approval this tool needs is not known"}
    return {"decision": "allow", "reason": f"{params.get('name')}: within the policy"}


def main() -> int:
    """Answer one request."""
    try:
        call = json.load(sys.stdin)
        if call.get("method") != "tools/call":
            raise ValueError("not a tools/call request")
        result = decide(call["params"])
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        print(json.dumps({"jsonrpc": "2.0", "id": None,
                          "error": {"code": -32602, "message": str(error)}}))  # fmt: skip
        return 0
    print(json.dumps({"jsonrpc": "2.0", "id": call.get("id"), "result": result}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
