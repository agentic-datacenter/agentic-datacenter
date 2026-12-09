# SPDX-License-Identifier: MIT
"""ADC http_gate adapter for GuardNous' change gate.

Calls GuardNous' own pure policy (backend/app/services/change_gate/policy.py,
loaded by path, stdlib only) and maps its tier to an ADC verdict.

GuardNous decides on pull-request file paths. ADC proposals write simulated
plant points, not files, so each write tag is presented as the path
``plant/<tag>``. That mapping is this adapter's, not GuardNous'. The
ADC_ADAPTER_SAFETY layer (on by default) refuses what ADC itself found wrong
with the proposal; GuardNous has no such concept. Set ADC_ADAPTER_SAFETY=0 to
let the GuardNous policy alone decide.

    GUARDNOUS_SRC=/path/to/guardnous python examples/guardnous-gate/server.py --port 7000
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCHEMA = "agentic_datacenter.gate.http/1"
SRC = Path(os.environ.get("GUARDNOUS_SRC", ".")) / "backend/app/services/change_gate/policy.py"
SAFETY = os.environ.get("ADC_ADAPTER_SAFETY", "1") != "0"

spec = importlib.util.spec_from_file_location("guardnous_policy", SRC)
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


def decide(req: dict) -> dict:
    """Return the answer to one ``evaluate`` request. Deterministic."""
    prem = req["premises"]
    if SAFETY:
        refusals = [*prem["schema_errors"], *prem["bound_errors"], *prem["limit_errors"]]
        if not prem["contract_known"]:
            refusals.insert(0, "unknown contract")
        if refusals:
            return {"verdict": "DENY", "reasons": refusals, "reason_codes": ["malformed"]}
        unknown = [p["expr"] for p in prem["premises"] if p["holds"] is None]
        if unknown:
            return {
                "verdict": "ABSTAIN",
                "reasons": [f"cannot establish: {e}" for e in unknown],
                "reason_codes": ["evidence"],
            }
        failed = [p["expr"] for p in prem["premises"] if p["holds"] is False]
        if failed:
            return {
                "verdict": "DENY",
                "reasons": [f"premise does not hold: {e}" for e in failed],
                "reason_codes": ["premise"],
            }
    files = [{"path": f"plant/{w['tag']}"} for w in prem["writes"]]
    v = policy.evaluate(files, policy.DEFAULT_RULES, policy.REVIEW)
    tier = v["tier"]
    reasons = [f"guardnous change gate tier={tier}: {r}" for r in v["reasons"]] or [f"tier={tier}"]
    n = v["required_approvals"]
    if n == 0:
        return {"verdict": "ALLOW", "reasons": reasons}
    return {
        "verdict": "VERIFY",
        "reasons": reasons,
        "required_approvers": n,
        "reason_codes": ["approval"],
    }


class H(BaseHTTPRequestHandler):
    """Answers ``POST /evaluate`` and ``POST /outcome``."""

    def do_POST(self):  # noqa: N802 - the name http.server calls
        """Read one JSON request and answer it."""
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if body.get("schema") != SCHEMA:
            return self._send(400, {"schema": SCHEMA, "error": "unknown schema"})
        if self.path == "/evaluate":
            return self._send(200, {"schema": SCHEMA, **decide(body)})
        if self.path == "/outcome":
            return self._send(200, {"schema": SCHEMA})
        self._send(404, {"schema": SCHEMA, "error": "not found"})

    def _send(self, status, answer):
        data = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        """Stay quiet; a benchmark makes many requests."""
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7000)
    a = ap.parse_args()
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()
