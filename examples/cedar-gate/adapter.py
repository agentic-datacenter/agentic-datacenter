# SPDX-License-Identifier: MIT
"""A command gate whose rules are Cedar policies, evaluated with ``cedarpy``.

It reads one request envelope on standard input, puts it to the policies in
``policies/*.cedar`` as one Cedar authorization request, and prints one answer:

- principal: ``Agent::"<the actor>"``, as Agentic-Datacenter established it;
- action: ``Action::"<the contract id>"``;
- resource: ``Step::"<the proposal id>"``, whose ``points`` are the points it writes;
- context: the facts of the step (``facts()`` below): bounds and limits broken,
  the approval the contract asks for, whether authority holds, and which
  premises failed or are not known; and ``missing_facts``, the facts the request
  does not carry or carries in the wrong form. Those are never filled in.

Cedar answers permit or deny. A forbid policy says which verdict it stands for
with ``@verdict`` (``DENY``, ``ABSTAIN`` or ``VERIFY``), and ``@code``,
``@reason`` and ``@approvers`` say the rest. Of the forbids that apply, the
gravest verdict is the answer: ``DENY``, then ``ABSTAIN``, then ``VERIFY``. A
step no forbid applies to is allowed only if a permit applies; the permit in
``base.cedar`` asks for every fact the step needs to be there and sound.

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


def _strings(value: Any) -> list[str] | None:
    """*value* if it is a list of strings, else None."""
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    return None


def _named(value: Any) -> str | None:
    """*value* if it is a string that is not empty, else None."""
    return value if isinstance(value, str) and value else None


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _holds(check: dict[str, Any]) -> bool:
    """Whether a premise says it holds as the wire format does: true, false or null.

    Checked by type, so that 1, 0 or "true" is malformed, never read as true or false.
    """
    return "holds" in check and (check["holds"] is None or isinstance(check["holds"], bool))


def facts(request: dict[str, Any]) -> dict[str, Any]:
    """What the policies are asked about, from the request Agentic-Datacenter sent.

    A fact that is missing or malformed is never filled in: it is left out of
    the context and named in ``missing_facts``, so no policy can allow on it.
    """
    premises, actor, proposal = (_object(request.get(k)) for k in ("premises", "actor", "proposal"))
    context: dict[str, Any] = {}
    missing: list[str] = []

    def given(name: str, value: Any) -> None:
        if value is None:
            missing.append(name)
        else:
            context[name] = value

    known = premises.get("contract_known")
    given("contract_known", known if isinstance(known, bool) else None)
    writes = premises.get("writes")
    if not (isinstance(writes, list) and all(_named(_object(w).get("tag")) for w in writes)):
        writes = None
    given("writes", None if writes is None else len(writes))
    for name in ("schema_errors", "bound_errors", "limit_errors"):
        given(name, _strings(premises.get(name)))
    given("approval", _named(premises.get("approval")))
    if _named(premises.get("risk_tier")):
        context["risk_tier"] = premises["risk_tier"]
    checks = premises.get("premises")
    if not (
        isinstance(checks, list)
        and all(_named(_object(c).get("expr")) and _holds(c) for c in checks)
    ):
        checks = None
        missing.append("premises")
    exprs = [c["expr"] for c in checks or []]
    context["signatures_unchecked"] = (
        bool(request.get("mandate_statements"))
        and not any(e.startswith("authority(") for e in exprs)
    ) or (
        bool(request.get("action_authorizations"))
        and not any(e.startswith("action_authorized(") for e in exprs)
    )
    if checks is not None:
        context["authority_holds"] = not any(
            c["holds"] is False for c in checks if c["expr"].startswith(AUTHORITY)
        )
        context["premises_failed"] = [
            c["expr"] for c in checks if c["holds"] is False and not c["expr"].startswith(AUTHORITY)
        ]
        context["premises_unknown"] = [c["expr"] for c in checks if c["holds"] is None]
    principal = _named(actor.get("principal"))
    action = _named(proposal.get("contract_id"))
    step = _named(proposal.get("proposal_id"))
    named = (("principal", principal), ("action", action), ("step", step))
    missing += [name for name, value in named if not value]
    context["missing_facts"] = missing
    return {
        "principal": principal or "",
        "action": action or "",
        "step": step or "",
        "points": [w["tag"] for w in writes or []],
        "context": context,
    }


def _uid(kind: str, name: str) -> str:
    return f"{kind}::{json.dumps(name)}"


def _ref(kind: str, name: str) -> dict[str, Any]:
    return {"__entity": {"type": kind, "id": name}}


def decide(request: dict[str, Any], policies: str) -> dict[str, Any]:
    """Ask the Cedar policies about one step and turn their word into an answer."""
    return judge(facts(request), policies)


def judge(told: dict[str, Any], policies: str) -> dict[str, Any]:
    """Ask the Cedar policies about the facts of one step."""
    import cedarpy  # noqa: PLC0415 - so that a missing package is told plainly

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
    missing = told["context"].get("missing_facts")
    if missing and verdict != "VERIFY":
        reasons.append("missing or malformed: " + ", ".join(missing))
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
