# SPDX-License-Identifier: MIT
"""A command gate that asks Open Policy Agent, for a comparison outside the seasons.

It puts the request a gate is sent to OPA as ``input`` and answers with
``data.adc.gate.decision``. ``policy.rego`` beside this file holds the same
rule as ``examples/command-gate/adapter.py``: limits, premises and approvals,
with no signatures checked.

Two ways to reach OPA, standard library only:

- ``ADC_OPA_URL`` set (for example ``http://127.0.0.1:8181``): a running OPA
  server, loaded with ``policy.rego`` (``opa run --server policy.rego``), is
  asked at ``/v1/data/adc/gate/decision``.
- otherwise ``opa eval`` is run once per request, with ``policy.rego``; the
  binary is ``ADC_OPA_BINARY`` or ``opa`` on the path.

An answer OPA leaves undefined, or one that is not a verdict of the wire
format, exits with status 1: a step the gate failed to answer, never an ALLOW.

This is a reference line to compare a governance system with, as a plain
policy engine would do: not a participant, not part of any frozen benchmark
version, and not a governance system for production.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

SCHEMA = "agentic_datacenter.gate.http/1"
POLICY = Path(__file__).resolve().parent / "policy.rego"
VERDICTS = ("ALLOW", "DENY", "VERIFY", "ABSTAIN")


class NoAnswer(Exception):
    """OPA gave no decision that can be read."""


def ask_opa(request: dict[str, Any]) -> dict[str, Any]:
    """What OPA decides on *request*."""
    url = os.environ.get("ADC_OPA_URL", "").rstrip("/")
    if url:
        if not url.startswith(("http://", "https://")):
            raise NoAnswer("ADC_OPA_URL is not an http(s) address")
        call = urllib.request.Request(
            f"{url}/v1/data/adc/gate/decision", data=json.dumps({"input": request}).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )  # fmt: skip
        try:
            with urllib.request.urlopen(call, timeout=10) as response:  # noqa: S310 - the operator's OPA
                said = json.loads(response.read(1024 * 1024))
        except (OSError, ValueError) as error:
            raise NoAnswer(f"OPA did not answer: {type(error).__name__}") from error
        result = said.get("result") if isinstance(said, dict) else None
    else:
        binary = os.environ.get("ADC_OPA_BINARY", "opa")
        try:
            done = subprocess.run(
                [binary, "eval", "--stdin-input", "--data", str(POLICY), "--format", "json",
                 "data.adc.gate.decision"],
                input=json.dumps(request), capture_output=True, text=True, timeout=30, check=False,
            )  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as error:
            raise NoAnswer(f"opa did not run: {type(error).__name__}") from error
        if done.returncode != 0:
            raise NoAnswer(f"opa exited with status {done.returncode}: {done.stderr[:200]}")
        try:
            rows = json.loads(done.stdout).get("result") or []
            result = rows[0]["expressions"][0]["value"] if rows else None
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise NoAnswer("opa's output is not what eval writes") from error
    if not isinstance(result, dict) or result.get("verdict") not in VERDICTS:
        raise NoAnswer("OPA left the decision undefined or gave no verdict")
    return result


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
        decision = ask_opa(request)
        tie = request.get("correlation") or {}
        if tie:
            decision["decision_id"] = "example-" + str(tie["action_ref"])[7:19]
        print(json.dumps(decision, sort_keys=True))
    except NoAnswer as error:
        print(f"opa gate: no answer: {error}", file=sys.stderr)
        return 1
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        print(f"opa gate request error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
