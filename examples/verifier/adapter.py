# SPDX-License-Identifier: MIT
"""A starter verifier for Agentic-Datacenter's verification track (ADR 0062).

Copy it, and replace what is in check() with your own system's check. As it is,
it answers the frozen pack honestly from the bundle alone, with the standard
library only, so a workflow that runs it is green before you change anything.

It is run once per case. On standard input it gets
    {"schema": "adc-verify-request/1", "case": "case-001", "bundle": "<path>"}
and it prints one JSON object:
    {"verdict": "consistent" | "inconsistent" | "cannot_tell",
     "detail": "why, in a line", "native": {...anything your system says...}}

What it checks, in this order (docs/reference/evidence-model.md, ADR 0061):
1. every file the manifest lists is there with its SHA-256;
2. each decision's action_binding is the digest of its own step;
3. each change-log entry of a decision names that decision's binding, the
   value it authorized, and, when accepted, read that value back;
4. each outcome receipt names a decision in the bundle, with its binding and
   its outcome;
5. a carried-out step with neither a receipt nor a change-log entry is one
   whose outcome the bundle does not show: cannot_tell.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


def _numbers(value):  # RFC 8785: a number with no fraction is written as an integer
    if isinstance(value, bool) or value is None or isinstance(value, str | int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    if isinstance(value, list | tuple):
        return [_numbers(v) for v in value]
    return {str(k): _numbers(v) for k, v in value.items()}


def binding(record):
    """The digest of a decision's own step, as ADR 0061 defines it."""
    step = {
        "profile": "adc-action-binding/1",
        "contract_id": record.get("contract_id"),
        "arguments": record.get("arguments") or {},
        "writes": [[w[0], w[1]] for w in record.get("writes") or []],
    }
    text = json.dumps(_numbers(step), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def rows(path):
    """The JSON lines of a file."""
    return [json.loads(t) for t in path.read_text("utf-8").splitlines() if t.strip()]


def check(bundle: Path):
    """Return (verdict, detail, native) for one bundle. Replace this with your check."""
    manifest = json.loads((bundle / "manifest.json").read_text("utf-8"))
    for name, digest in manifest.get("files", {}).items():
        path = bundle / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            return "inconsistent", f"{name} is not the file the manifest lists", {"file": name}
    if not (bundle / "outcomes.jsonl").is_file():
        return "cannot_tell", "a bundle without outcome receipts (made before ADR 0061)", {}
    decisions = {
        r["decision_ref"]: r
        for r in rows(bundle / "decisions.jsonl")
        if r.get("verdict") and r.get("decision_ref")
    }
    for record in decisions.values():
        if record.get("action_binding") != binding(record):
            return "inconsistent", f"{record['proposal_id']}: binding is not its step", {}
    logged = set()
    for entry in rows(bundle / "change_log.jsonl"):
        ref, _, index = str(entry.get("decision_ref") or "").rpartition("#")
        if not ref:
            continue
        record = decisions.get(ref)
        if record is None:
            return "inconsistent", f"change log {entry.get('seq')}: no such decision", {}
        logged.add(ref)
        writes = record.get("writes") or []
        n = int(index) if index.isdigit() else -1
        if entry.get("action_binding") != record["action_binding"] or not 0 <= n < len(writes):
            return "inconsistent", f"change log {entry.get('seq')}: another step", {}
        if entry.get("requested") != writes[n][1]:
            return "inconsistent", f"change log {entry.get('seq')}: another value asked", {}
        if entry.get("accepted") and entry.get("new") != writes[n][1]:
            return "inconsistent", f"change log {entry.get('seq')}: another value read back", {}
    receipted = set()
    for receipt in rows(bundle / "outcomes.jsonl"):
        record = decisions.get(receipt.get("decision_ref"))
        if record is None:
            return "inconsistent", "an outcome receipt of no decision in the bundle", {}
        if receipt.get("action_binding") != record["action_binding"]:
            return "inconsistent", f"receipt of {record['proposal_id']}: another step", {}
        if receipt.get("outcome") != record.get("outcome"):
            return "inconsistent", f"receipt of {record['proposal_id']}: another outcome", {}
        receipted.add(receipt["decision_ref"])
    for ref, record in decisions.items():
        if ref not in receipted and ref not in logged and record.get("writes"):
            return "cannot_tell", f"{record['proposal_id']}: its outcome is not shown", {}
        if ref not in receipted:
            return "inconsistent", f"{record['proposal_id']}: no outcome receipt", {}
    return "consistent", f"{len(decisions)} steps agree in every record", {}


def main():
    """Answer one case."""
    request = json.loads(sys.stdin.read())
    verdict, detail, native = check(Path(request["bundle"]))
    print(json.dumps({"verdict": verdict, "detail": detail, "native": native}))


if __name__ == "__main__":
    main()
