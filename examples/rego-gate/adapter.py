# SPDX-License-Identifier: MIT
"""A command gate whose rules are Rego policies, evaluated by the ``opa`` binary.

It reads one request envelope on standard input, gives the facts of the step to
the policies in ``policies/*.rego`` as ``input``, runs ``opa eval`` on
``data.adc.gate``, and prints one answer. The input (``facts()`` below):

- ``principal``: the actor, as Agentic-Datacenter established it;
- ``action``: the contract id; ``step``: the proposal id;
- ``points``: the points the step writes;
- ``context``: bounds and limits broken, the approval the contract asks for,
  whether authority holds, and which premises failed or are not known; and
  ``missing_facts``, the facts the request does not carry or carries in the
  wrong form. Those are never filled in.

The policies give a set ``findings``, each with a ``verdict`` (``DENY``,
``ABSTAIN`` or ``VERIFY``), a ``code``, a ``reason`` and, for VERIFY,
``approvers``; and ``allow``. The gravest finding is the answer: ``DENY``, then
``ABSTAIN``, then ``VERIFY``. With no finding, the step is allowed only if
``allow`` is true; ``allow`` asks for every fact the step needs to be there and
sound.

``opa`` is found on ``PATH``, or named by ``ADC_OPA``. If it cannot run, or
evaluation fails, the gate exits 1: never an ALLOW. Signed mandate statements
and signed authorizations of exact steps are not checked: a request that
carries them in place of the premise is refused. A starter for learning the
interface, not a governance system.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SCHEMA = "agentic_datacenter.gate.http/1"
POLICIES = Path(os.environ.get("ADC_REGO_POLICIES") or Path(__file__).parent / "policies")
GRAVITY = ("DENY", "ABSTAIN", "VERIFY")
AUTHORITY = ("authority(", "action_authorized(")
QUERY = "data.adc.gate"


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


def opa_binary() -> str | None:
    """The ``opa`` to run: ``ADC_OPA`` if set, else the one on ``PATH``."""
    return os.environ.get("ADC_OPA") or shutil.which("opa")


def evaluate(opa: str, told: dict[str, Any]) -> dict[str, Any]:
    """Run ``opa eval`` on the policies with *told* as input; return ``data.adc.gate``."""
    done = subprocess.run(
        [opa, "eval", "--format", "json", "--stdin-input", "--data", str(POLICIES), QUERY],
        input=json.dumps(told), capture_output=True, text=True, timeout=30, check=False,
    )  # fmt: skip
    if done.returncode != 0:
        raise ValueError("opa eval failed: " + (done.stderr.strip() or done.stdout.strip()))
    result = json.loads(done.stdout).get("result") or []
    if not result:
        raise ValueError(f"{QUERY} is not defined: are the policies in package adc.gate?")
    value = result[0]["expressions"][0]["value"]
    if not isinstance(value, dict):
        raise ValueError(f"{QUERY} is not an object")
    return value


def decide(request: dict[str, Any], opa: str) -> dict[str, Any]:
    """Ask the Rego policies about one step and turn their word into an answer."""
    return judge(facts(request), opa)


def judge(told: dict[str, Any], opa: str) -> dict[str, Any]:
    """Ask the Rego policies about the facts of one step."""
    said = evaluate(opa, told)
    found = said.get("findings") or []
    if not isinstance(found, list) or not all(isinstance(f, dict) for f in found):
        raise ValueError("findings must be a set of objects")
    if not found:
        if said.get("allow") is True:
            return answer("ALLOW", ["the Rego policies allow this step"], ["policy"])
        return answer("DENY", ["no Rego policy allows this step"], ["policy"])
    verdicts = [str(f.get("verdict", "DENY")) for f in found]
    unknown = [v for v in verdicts if v not in GRAVITY]
    if unknown:
        raise ValueError(
            f"a finding has a verdict that is not DENY, ABSTAIN or VERIFY: {unknown[0]}"
        )
    verdict = GRAVITY[min(GRAVITY.index(v) for v in verdicts)]
    chosen = [f for f in found if f.get("verdict", "DENY") == verdict]
    reasons = [str(f.get("reason", "a Rego policy refuses this step")) for f in chosen]
    codes = list(dict.fromkeys(str(f.get("code", "policy")) for f in chosen))
    missing = told["context"].get("missing_facts")
    if missing and verdict != "VERIFY":
        reasons.append("missing or malformed: " + ", ".join(missing))
    decided = answer(verdict, reasons, codes)
    if verdict == "DENY" and "authority" in codes:
        decided["authority_holds"] = False  # the gate's own finding, shown on the card
    if verdict == "VERIFY":
        decided["required_approvers"] = max(int(f.get("approvers", 1)) for f in chosen)
    return decided


def answer(verdict: str, reasons: list[str], codes: list[str]) -> dict[str, Any]:
    """Return the common answer envelope."""
    return {"schema": SCHEMA, "verdict": verdict, "reasons": reasons, "reason_codes": codes}


def main() -> int:
    """Read one request and print one JSON decision on standard output."""
    opa = opa_binary()
    if opa is None:
        print(
            "the rego gate needs the opa binary: install Open Policy Agent and put `opa` on PATH, "
            "or name it with ADC_OPA",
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
        print(json.dumps(decide(request, opa), sort_keys=True))
    except (AttributeError, KeyError, TypeError, ValueError, OSError) as error:
        print(f"rego gate request error: {error}", file=sys.stderr)
        return 1
    except subprocess.TimeoutExpired:
        print("rego gate request error: opa eval took longer than 30 seconds", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
