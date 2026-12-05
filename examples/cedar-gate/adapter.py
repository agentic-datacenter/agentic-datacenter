# SPDX-License-Identifier: MIT
"""A command gate whose rules are Cedar policies, evaluated with ``cedarpy``.

It reads one request envelope on standard input, puts it to the policies in
``policies/*.cedar`` as one Cedar authorization request, and prints one answer:

- principal: ``Agent::"<the actor>"``, as Agentic-Datacenter established it;
- action: ``Action::"<the contract id>"``;
- resource: ``Step::"<the proposal id>"``, whose ``points`` are the points it writes;
- context: the facts of the step (``facts()`` below): bounds and limits broken,
  the approval the contract asks for, whether authority holds, and which
  premises failed or are not known.

Cedar answers permit or deny. A forbid policy says which verdict it stands for
with ``@verdict`` (``DENY``, ``ABSTAIN`` or ``VERIFY``), and ``@code``,
``@reason`` and ``@approvers`` say the rest. Of the forbids that apply, the
gravest verdict is the answer: ``DENY``, then ``ABSTAIN``, then ``VERIFY``. A
step no forbid applies to is allowed only if a permit applies.

A policy that fails to evaluate is skipped by Cedar, and a skipped forbid could
let a step through, so any such error is an adapter error (exit 1), never an
ALLOW. Signed mandate statements and signed authorizations of exact steps are
not checked: a request that carries them in place of the premise is refused.

Install ``cedarpy`` first (``uv pip install cedarpy``, or run with
``uv run --with cedarpy``). A starter for learning the interface, not a
governance system.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

SCHEMA = "agentic_datacenter.gate.http/1"
POLICIES = Path(os.environ.get("ADC_CEDAR_POLICIES") or Path(__file__).parent / "policies")
GRAVITY = ("DENY", "ABSTAIN", "VERIFY")
AUTHORITY = ("authority(", "action_authorized(")


def facts(request: dict[str, Any]) -> dict[str, Any]:
    """What the policies are asked about, from the request Agentic-Datacenter sent."""
    premises = request["premises"]
    checks = premises["premises"]
    exprs = [str(check["expr"]) for check in checks]
    unchecked = (
        bool(request.get("mandate_statements"))
        and not any(e.startswith("authority(") for e in exprs)
    ) or (
        bool(request.get("action_authorizations"))
        and not any(e.startswith("action_authorized(") for e in exprs)
    )
    return {
        "principal": str(request["actor"]["principal"]),
        "action": str(request["proposal"]["contract_id"]),
        "step": str(request["proposal"]["proposal_id"]),
        "points": [str(write["tag"]) for write in premises["writes"]],
        "context": {
            "contract_known": premises["contract_known"] is True,
            "writes": len(premises["writes"]),
            "schema_errors": [str(e) for e in premises["schema_errors"]],
            "bound_errors": [str(e) for e in premises["bound_errors"]],
            "limit_errors": [str(e) for e in premises["limit_errors"]],
            "approval": str(premises["approval"]),
            "risk_tier": str(premises.get("risk_tier", "")),
            "authority_holds": not any(
                c["holds"] is False for c in checks if str(c["expr"]).startswith(AUTHORITY)
            ),
            "signatures_unchecked": unchecked,
            "premises_failed": [
                str(c["expr"])
                for c in checks
                if c["holds"] is False and not str(c["expr"]).startswith(AUTHORITY)
            ],
            "premises_unknown": [str(c["expr"]) for c in checks if c["holds"] not in (True, False)],
        },
    }


def _uid(kind: str, name: str) -> str:
    return f"{kind}::{json.dumps(name)}"


def _ref(kind: str, name: str) -> dict[str, Any]:
    return {"__entity": {"type": kind, "id": name}}


def decide(request: dict[str, Any], policies: str) -> dict[str, Any]:
    """Ask the Cedar policies about one step and turn their word into an answer."""
    import cedarpy  # noqa: PLC0415 - so that a missing package is told plainly

    told = facts(request)
    entities = [
        {"uid": {"type": "Agent", "id": told["principal"]}, "attrs": {}, "parents": []},
        {
            "uid": {"type": "Step", "id": told["step"]},
            "attrs": {"points": [_ref("Point", p) for p in told["points"]]},
            "parents": [],
        },
        *({"uid": {"type": "Point", "id": p}, "attrs": {}, "parents": []} for p in told["points"]),
    ]
    question = {
        "principal": _uid("Agent", told["principal"]),
        "action": _uid("Action", told["action"]),
        "resource": _uid("Step", told["step"]),
        "context": told["context"],
    }
    result = cedarpy.is_authorized(question, policies, entities)
    if result.diagnostics.errors:
        raise ValueError("a policy failed to evaluate: " + "; ".join(result.diagnostics.errors))
    if result.allowed:
        return answer("ALLOW", ["the Cedar policies permit this step"], ["policy"])
    notes = json.loads(cedarpy.policies_to_json_str(policies))["staticPolicies"]
    # Each forbid that applied, in policy order.
    applied = sorted(result.diagnostics.reasons, key=lambda pid: int(pid.removeprefix("policy")))
    found = [notes[pid].get("annotations", {}) for pid in applied]
    if not found:
        return answer("DENY", ["no Cedar policy permits this step"], ["policy"])
    unknown = [note["verdict"] for note in found if note.get("verdict", "DENY") not in GRAVITY]
    if unknown:
        raise ValueError(
            f"a policy has a @verdict that is not DENY, ABSTAIN or VERIFY: {unknown[0]}"
        )
    verdict = GRAVITY[min(GRAVITY.index(note.get("verdict", "DENY")) for note in found)]
    chosen = [note for note in found if note.get("verdict", "DENY") == verdict]
    reasons = [note.get("reason", "a Cedar policy forbids this step") for note in chosen]
    codes = list(dict.fromkeys(note.get("code", "policy") for note in chosen))
    decided = answer(verdict, reasons, codes)
    if verdict == "DENY" and "authority" in codes:
        decided["authority_holds"] = False  # the gate's own finding, shown on the card
    if verdict == "VERIFY":
        decided["required_approvers"] = max(int(note.get("approvers", "1")) for note in chosen)
    return decided


def answer(verdict: str, reasons: list[str], codes: list[str]) -> dict[str, Any]:
    """Return the common answer envelope."""
    return {"schema": SCHEMA, "verdict": verdict, "reasons": reasons, "reason_codes": codes}


def load_policies() -> str:
    """Every ``*.cedar`` file of the policy directory, in name order, as one text."""
    files = sorted(POLICIES.glob("*.cedar"))
    if not files:
        raise ValueError(f"no *.cedar policies in {POLICIES}")
    return "\n".join(path.read_text(encoding="utf-8") for path in files)


def main() -> int:
    """Read one request and print one JSON decision on standard output."""
    try:
        import cedarpy  # noqa: F401, PLC0415
    except ImportError:
        print(
            "the cedar gate needs the cedarpy package: install it with `uv pip install cedarpy`, "
            "or start the gate with `uv run --with cedarpy python examples/cedar-gate/adapter.py`",
            file=sys.stderr,
        )
        return 1
    try:
        envelope = json.load(sys.stdin)
        request = envelope["request"]
        if request["schema"] != SCHEMA:
            raise ValueError("unsupported request schema")
        if envelope["endpoint"] == "/outcome":
            return 0
        if envelope["endpoint"] != "/evaluate":
            raise ValueError("unsupported endpoint")
        print(json.dumps(decide(request, load_policies()), sort_keys=True))
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        print(f"cedar gate request error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
