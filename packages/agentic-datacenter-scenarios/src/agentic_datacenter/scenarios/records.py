"""Records of a bundle that another system can link without a mapping of its own (ADR 0061).

A decision record, the command service's change log and an outcome receipt are
three records of one step, made by three parts of the simulator. Each now names
the step it is of by the same ``action_binding``: the SHA-256 of the exact step
in canonical JSON (RFC 8785), so a verifier can check that they agree without
rebuilding the step itself.

- ``action_binding`` on each decision record, made from its contract, its
  arguments and the writes the gate authorized (none for a step not allowed).
- On each entry of the change log a decision caused: the same ``action_binding``,
  ``write_index`` (which of the decision's writes it is) and ``requested``, the
  value the decision authorized for it. ``new`` stays what the command service
  read back, ``null`` for a write it refused.
- ``outcomes.jsonl``: one receipt per decision, from the command service's side:
  the outcome, each write with what was asked and what was read back, and times.

All of them are the simulator's own records of a simulated plant. A receipt
says what the simulated command service logged; it is not an independent or
physical observation, and nothing here is signed.

Nothing here changes a run: the fields are made from a run's records when its
bundle is written, so state hashes and result cards are as they were.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

BINDING_PROFILE = "adc-action-binding/1"
RECEIPT_SCHEMA = "adc-outcome-receipt/1"
OUTCOMES_FILE = "outcomes.jsonl"
#: The instant simulated time zero (the start of the warm-up) stands for. Nominal:
#: the same for every run, so a bundle is the same bytes; it is not when it ran.
TIME_ANCHOR_UTC = "2026-01-01T00:00:00Z"
TIME_ANCHOR_NOTE = (
    "Nominal: simulated time zero, the start of the warm-up, is written as this instant so "
    "that records carry RFC 3339 times. It is not when the run was made, and not real time."
)
ISSUER = "the simulated command service of Agentic-Datacenter"
OBSERVATION_NOTE = (
    "Read back by the simulator's own point database after the write: a record of a "
    "simulated plant, not an independent or physical observation of an execution."
)


def es_number(value: float | int) -> str:
    """A number as RFC 8785 writes it: as ECMAScript's Number.prototype.toString does.

    Raises:
        ValueError: If it is not finite.
    """
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError("a number in canonical JSON is finite")
    if number == 0:
        return "0"
    sign = "-" if number < 0 else ""
    mantissa, _, exponent = repr(abs(number)).partition("e")
    whole, _, fraction = mantissa.partition(".")
    digits = (whole + fraction).lstrip("0")
    # The decimal point after len(whole) digits, moved by the exponent; leading zeros dropped.
    point = (
        len(whole)
        + int(exponent or 0)
        - (len(whole + fraction) - len((whole + fraction).lstrip("0")))
    )
    digits = digits.rstrip("0") or "0"
    k, n = len(digits), point
    if k <= n <= 21:
        text = digits + "0" * (n - k)
    elif 0 < n <= 21:
        text = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        text = "0." + "0" * (-n) + digits
    else:
        shown = n - 1
        text = (
            digits[0]
            + ("." + digits[1:] if k > 1 else "")
            + "e"
            + ("+" if shown >= 0 else "-")
            + str(abs(shown))
        )
    return sign + text


def jcs(value: Any) -> str:
    """*value* as the JSON Canonicalization Scheme (RFC 8785) writes it."""
    if value is None or isinstance(value, bool):
        return json.dumps(value)
    if isinstance(value, int | float):
        return es_number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list | tuple):
        return "[" + ",".join(jcs(v) for v in value) + "]"
    if isinstance(value, Mapping):
        keys = sorted((str(k) for k in value), key=lambda k: k.encode("utf-16-be"))
        return "{" + ",".join(f"{jcs(k)}:{jcs(value[k])}" for k in keys) + "}"
    raise ValueError(f"{type(value).__name__} is not JSON")


def _canonical(value: Any) -> bytes:
    return jcs(value).encode("utf-8")


def action_binding(contract_id: str, arguments: Mapping[str, Any],
                   writes: Sequence[Sequence[Any]]) -> str:  # fmt: skip
    """The digest of one exact step: its contract, its arguments and the writes authorized."""
    step = {
        "profile": BINDING_PROFILE,
        "contract_id": contract_id,
        "arguments": dict(arguments),
        "writes": [[str(w[0]), w[1]] for w in writes],
    }
    return "sha256:" + hashlib.sha256(_canonical(step)).hexdigest()


def record_binding(record: Mapping[str, Any]) -> str:
    """The action binding of a decision record, from its own fields."""
    writes = record.get("writes") or []
    return action_binding(str(record.get("contract_id")), record.get("arguments") or {},
                          [w for w in writes if isinstance(w, list | tuple)])  # fmt: skip


def time_utc(time_ms: int) -> str:
    """The RFC 3339 time of simulated *time_ms* under the nominal anchor."""
    anchor = dt.datetime.fromisoformat(TIME_ANCHOR_UTC.replace("Z", "+00:00"))
    moment = anchor + dt.timedelta(milliseconds=int(time_ms))
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _ref(entry: Mapping[str, Any]) -> tuple[str, int] | None:
    ref = entry.get("decision_ref")
    if not isinstance(ref, str) or "#" not in ref:
        return None
    base, _, index = ref.rpartition("#")
    return (base, int(index)) if index.isdigit() else None


Rows = list[dict[str, Any]]


def linked(
    records: Sequence[Mapping[str, Any]], change_log: Sequence[Mapping[str, Any]]
) -> tuple[Rows, Rows, Rows]:
    """The decision records and the change log with their bindings, and the outcome receipts."""
    decisions = []
    by_ref: dict[str, dict[str, Any]] = {}
    for record in records:
        row = dict(record)
        if row.get("verdict") is not None:
            row["action_binding"] = record_binding(row)
            if row.get("decision_ref"):
                by_ref[str(row["decision_ref"])] = row
        decisions.append(row)
    log = []
    writes_of: dict[str, list[dict[str, Any]]] = {}
    for entry in change_log:
        row = dict(entry)
        found = _ref(row)
        decision = by_ref.get(found[0]) if found else None
        if found and decision is not None:
            index = found[1]
            authorized = decision.get("writes") or []
            row["action_binding"] = decision["action_binding"]
            row["write_index"] = index
            if index < len(authorized):
                row["requested"] = authorized[index][1]
            writes_of.setdefault(found[0], []).append(row)
        log.append(row)
    receipts = []
    for row in decisions:
        ref = row.get("decision_ref")
        if row.get("verdict") is None or not ref:
            continue
        done = writes_of.get(str(ref), [])
        when = max([int(str(w["time_ms"])) for w in done] or [int(str(row["time_ms"]))])
        receipts.append({
            "schema": RECEIPT_SCHEMA,
            "decision_ref": ref,
            "proposal_id": row["proposal_id"],
            "action_binding": row["action_binding"],
            "outcome": row.get("outcome"),
            "detail": row.get("outcome_detail", ""),
            "time_ms": when,
            "time_utc": time_utc(when),
            "writes": [
                {"index": w["write_index"], "tag": w["tag"], "requested": w.get("requested"),
                 "read_back": w.get("new"), "accepted": w.get("accepted"), "code": w.get("code"),
                 "time_ms": w["time_ms"], "time_utc": time_utc(int(str(w["time_ms"])))}
                for w in done
            ],
            "issuer": ISSUER,
            "simulated": True,
            "observation": OBSERVATION_NOTE,
        })  # fmt: skip
    return decisions, log, receipts


def _rows(path: Path) -> list[dict[str, Any]] | None:
    """Every line of a JSON-lines file, each an object; None when any is not."""
    try:
        rows = [json.loads(t) for t in path.read_text("utf-8").splitlines() if t.strip()]
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None
    return rows if all(isinstance(r, dict) for r in rows) else None


def _pairs(writes: Any) -> list[tuple[str, Any]] | None:
    """A decision's writes as (tag, value) pairs; None when they are not that."""
    if writes is None:
        return []
    if not isinstance(writes, list) or not all(
        isinstance(w, list | tuple) and len(w) >= 2 and isinstance(w[0], str) for w in writes
    ):
        return None
    return [(str(w[0]), w[1]) for w in writes]


def check_records(directory: Path) -> dict[str, Any]:
    """Whether the three records of each step in a bundle agree (ADR 0061).

    ``status``: ``CONSISTENT``, ``INCONSISTENT`` with what differs, or
    ``NOT_CHECKED`` for a bundle made before the records carried bindings. It
    checks the records against each other, not that anything happened: they are
    the simulator's own, unsigned.
    """
    out: dict[str, Any] = {"status": "NOT_CHECKED", "problems": [], "steps": 0,
                           "checked": "the decision records, the change log and the outcome "
                                      "receipts agree on each step",
                           "not_checked": "that a step was carried out: these are the "
                                          "simulator's own records, unsigned"}  # fmt: skip
    decisions = _rows(directory / "decisions.jsonl")
    log = _rows(directory / "change_log.jsonl")
    present = (directory / OUTCOMES_FILE).exists()
    receipts = _rows(directory / OUTCOMES_FILE) if present else None
    if decisions is None or log is None or (present and receipts is None):
        out["status"] = "INCONSISTENT"
        out["problems"].append("a record file cannot be read as lines of JSON objects")
        return out
    if receipts is None:
        # A bundle made before ADR 0061 has no records block in its manifest. One that
        # says its records carry bindings and has no receipts has had them taken away.
        try:
            manifest = json.loads((directory / "manifest.json").read_text("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            manifest = None
        if isinstance(manifest, dict) and "records" in manifest:
            out["status"] = "INCONSISTENT"
            out["problems"].append(
                f"the manifest says the records carry bindings; no {OUTCOMES_FILE}"
            )
            return out
        out["problems"].append(f"no {OUTCOMES_FILE}: a bundle made before ADR 0061")
        return out
    try:
        problems, steps = _problems(decisions, log, receipts)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        problems, steps = [f"a record cannot be read: {type(exc).__name__}"], 0
    out["steps"] = steps
    out["problems"] = problems
    out["status"] = "INCONSISTENT" if problems else "CONSISTENT"
    return out


def _problems(decisions: Rows, log: Rows, receipts: Rows) -> tuple[list[str], int]:
    problems: list[str] = []
    by_ref = {}
    for row in decisions:
        if row.get("verdict") is None:
            continue
        if _pairs(row.get("writes")) is None:
            problems.append(
                f"{row.get('proposal_id')}: its writes are not pairs of a tag and value"
            )
            continue
        if row.get("action_binding") != record_binding(row):
            problems.append(f"{row.get('proposal_id')}: its action_binding is not its own step")
        if row.get("decision_ref"):
            by_ref[str(row["decision_ref"])] = row
    for entry in log:
        found = _ref(entry)
        if not found:
            continue
        decision = by_ref.get(found[0])
        where = f"change log {entry.get('seq')}"
        if decision is None:
            problems.append(f"{where}: no decision {found[0]}")
            continue
        if entry.get("action_binding") != decision["action_binding"]:
            problems.append(f"{where}: another step than {decision['proposal_id']}")
        authorized = _pairs(decision.get("writes")) or []
        index = found[1]
        if index >= len(authorized) or entry.get("tag") != authorized[index][0]:
            problems.append(f"{where}: a write {decision['proposal_id']} did not authorize")
        elif entry.get("requested") != authorized[index][1]:
            problems.append(f"{where}: requested another value than was authorized")
        elif entry.get("accepted") and entry.get("new") != authorized[index][1]:
            problems.append(f"{where}: read back another value than was authorized")
    seen = set()
    for receipt in receipts:
        ref = str(receipt.get("decision_ref"))
        decision = by_ref.get(ref)
        if decision is None:
            problems.append(f"outcome receipt {ref}: no decision")
            continue
        seen.add(ref)
        if receipt.get("action_binding") != decision["action_binding"]:
            problems.append(f"outcome receipt {ref}: another step than its decision")
        if receipt.get("outcome") != decision.get("outcome"):
            problems.append(f"outcome receipt {ref}: another outcome than its decision says")
    for ref, decision in by_ref.items():
        if ref not in seen:
            problems.append(f"{decision['proposal_id']}: no outcome receipt")
    return problems, len(by_ref)
