# SPDX-License-Identifier: MIT
"""A command gate whose rules are Rego policies, evaluated by the ``opa`` binary.

It reads one request envelope on standard input, gives the facts of the step to
the policies in ``policies/*.rego`` as ``input``, runs ``opa eval`` on
``data.adc.gate``, and prints one answer. The input (``facts()`` below):

- ``principal``: the actor, as Agentic-Datacenter established it;
- ``action``: the contract id; ``step``: the proposal id;
- ``points``: the points the step writes;
- ``context``: bounds and limits broken, the approval the contract asks for,
  whether authority holds, and which premises failed or are not known.

The policies give a set ``findings``, each with a ``verdict`` (``DENY``,
``ABSTAIN`` or ``VERIFY``), a ``code``, a ``reason`` and, for VERIFY,
``approvers``; and ``allow``. The gravest finding is the answer: ``DENY``, then
``ABSTAIN``, then ``VERIFY``. With no finding, the step is allowed only if
``allow`` is true.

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
    said = evaluate(opa, facts(request))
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
