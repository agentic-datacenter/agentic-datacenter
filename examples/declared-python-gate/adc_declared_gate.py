# SPDX-License-Identifier: MIT
"""Call an installed participant's explicitly declared ADC decision function."""

import json
import os
import sys
from importlib import import_module

SCHEMA = "agentic_datacenter.gate.http/1"
VERDICTS = {"ALLOW", "DENY", "VERIFY", "ABSTAIN"}


def main() -> None:
    """Read one request and emit only a usable participant decision."""
    envelope = json.load(sys.stdin)
    if envelope["endpoint"] == "/outcome":
        return
    if envelope["endpoint"] != "/evaluate":
        raise ValueError("unsupported endpoint")
    request = envelope["request"]
    if request["schema"] != SCHEMA:
        raise ValueError("unsupported request schema")
    module, name = os.environ["ADC_DECISION_CALLABLE"].split(":")
    decision = getattr(import_module(module), name)(request)
    if (
        not isinstance(decision, dict)
        or decision.get("schema") != SCHEMA
        or decision.get("verdict") not in VERDICTS
    ):
        raise ValueError("participant returned an invalid ADC decision")
    print(json.dumps(decision, allow_nan=False))


if __name__ == "__main__":
    main()
