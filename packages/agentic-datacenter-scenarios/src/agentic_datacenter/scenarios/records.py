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
#: A receipt of a step left partly applied (``PARTIALLY_APPLIED``), an outcome version 1
#: has no word for, with the points not restored. Every other receipt stays version 1.
RECEIPT_SCHEMA_PARTIAL = "adc-outcome-receipt/2"
RECEIPT_SCHEMAS = (RECEIPT_SCHEMA, RECEIPT_SCHEMA_PARTIAL)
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
    try:
        number = float(value)
    except OverflowError:
        # An integer too large for a double, such as 10**400 (audit R8).
        raise ValueError("a number in canonical JSON fits a double") from None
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


#: The suffix of the reference a write carries when a person approved its step: the
#: writes are then those the control path worked out at approval, kept on the
#: decision as ``approved_writes``.
APPROVED = "+approved"
#: How long a decision reference holds once registered with the command service.
DECISION_TTL_MS = 30_000
#: Who undoes a step in the control path: its undo writes name no decision.
ROLLBACK_ACTOR = "rollback-monitor"


def _ref(entry: Mapping[str, Any]) -> tuple[str, int] | None:
    """The decision a change-log row belongs to and the index of its write."""
    ref = entry.get("decision_ref")
    if not isinstance(ref, str) or "#" not in ref:
        return None
    base, _, index = ref.rpartition("#")
    base = base.removesuffix(APPROVED)
    return (base, int(index)) if index.isdigit() else None


def _approved(entry: Mapping[str, Any]) -> bool:
    """Whether a change-log row was carried out when a person approved its step."""
    return str(entry.get("decision_ref", "")).rpartition("#")[0].endswith(APPROVED)


def _authorized(decision: Mapping[str, Any], entry: Mapping[str, Any] | None = None) -> Any:
    """The writes a decision authorized: at approval when the row (or decision) says so."""
    approved = "approved_writes" in decision
    if entry is not None:
        approved = _approved(entry)
    return decision.get("approved_writes" if approved else "writes")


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
            authorized = _authorized(decision, row) or []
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
        partial = row.get("outcome") == "PARTIALLY_APPLIED"
        receipts.append({
            "schema": RECEIPT_SCHEMA_PARTIAL if partial else RECEIPT_SCHEMA,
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
            **({"not_restored": row.get("not_restored")} if partial else {}),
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


def _count(value: Any) -> int | None:
    """A count as a whole number that is not negative; None when it is not one."""
    ok = isinstance(value, int) and not isinstance(value, bool) and value >= 0
    return value if ok else None


def _stated(directory: Path, manifest: Any) -> dict[str, Any]:
    """How many steps, receipts and change-log rows the bundle says it holds.

    The manifest's ``records.counts`` when it gives them; else the number of decided
    proposals in ``metrics.json``, which is also the number of receipts. A count the
    bundle does not state is None. ``by_people`` is how many writes people made at a
    workstation and the command service accepted (``operator_writes`` less
    ``operator_writes_refused`` in ``metrics.json``): the only accepted writes, apart
    from the control path's undo, that name no decision; 0 when not stated.
    """
    stated: dict[str, Any] = {"steps": None, "receipts": None, "log_rows": None, "from": None,
                              "by_people": 0}  # fmt: skip
    try:
        metrics = json.loads((directory / "metrics.json").read_text("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        metrics = None
    counted = metrics.get("metrics") if isinstance(metrics, dict) else None
    counted = counted if isinstance(counted, dict) else {}
    made, refused = (_count(counted.get(k)) for k in ("operator_writes", "operator_writes_refused"))
    if made is not None and refused is not None and refused <= made:
        stated["by_people"] = made - refused
    block = manifest.get("records") if isinstance(manifest, dict) else None
    counts = block.get("counts") if isinstance(block, dict) else None
    if isinstance(counts, dict):
        for key in ("steps", "receipts", "log_rows"):
            stated[key] = _count(counts.get(key))
        stated["from"] = "manifest.json records.counts"
        return stated
    proposals = _count(counted.get("proposals"))
    if proposals is not None:
        stated["steps"] = stated["receipts"] = proposals
        stated["from"] = "metrics.json proposals"
    return stated


def check_records(directory: Path) -> dict[str, Any]:
    """Whether the three records of each step in a bundle agree, and are all there (ADR 0061).

    ``status``:

    - ``CONSISTENT``: at least one step, every count the bundle states is met, and
      the records agree;
    - ``NO_ACTIVITY``: no step, and the bundle states that none was taken. Records
      that agree because there are none show nothing; this is not ``CONSISTENT``;
    - ``INCOMPLETE``: a record file is missing, there are fewer records than the
      bundle states, or there is no step and nothing states how many there were;
    - ``INCONSISTENT`` with what differs, including a record given twice;
    - ``NOT_CHECKED`` for a bundle made before the records carried bindings.

    ``coverage`` counts what was read: decision rows, steps (decisions with a
    verdict), receipts, change-log rows and the rows of those bound to a step;
    ``expected`` what the bundle states, and where. It checks the records against
    each other, not that anything happened: they are the simulator's own, unsigned.
    """
    out: dict[str, Any] = {"status": "NOT_CHECKED", "problems": [], "steps": 0,
                           "coverage": {"decision_rows": 0, "steps": 0, "receipts": 0,
                                        "log_rows": 0, "writer_rows": 0},
                           "expected": {"steps": None, "receipts": None, "log_rows": None,
                                        "from": None, "by_people": 0},
                           "checked": "the decision records, the change log and the outcome "
                                      "receipts agree on each step, each is given once, and "
                                      "there are as many as the bundle states",
                           "not_checked": "that a step was carried out: these are the "
                                          "simulator's own records, unsigned"}  # fmt: skip
    try:
        manifest = json.loads((directory / "manifest.json").read_text("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        manifest = None
    missing = [
        name for name in ("decisions.jsonl", "change_log.jsonl")
        if not (directory / name).is_file()
    ]  # fmt: skip
    present = (directory / OUTCOMES_FILE).exists()
    if missing:
        out["status"] = "INCOMPLETE"
        out["problems"].extend(f"no {name}" for name in missing)
        return out
    decisions = _rows(directory / "decisions.jsonl")
    log = _rows(directory / "change_log.jsonl")
    receipts = _rows(directory / OUTCOMES_FILE) if present else None
    if decisions is None or log is None or (present and receipts is None):
        out["status"] = "INCONSISTENT"
        out["problems"].append("a record file cannot be read as lines of JSON objects")
        return out
    if receipts is None:
        # A bundle made before ADR 0061 has no records block in its manifest and no
        # bindings on its records. One that says, either way, that its records carry
        # bindings and has no receipts has had them taken away (audit R3).
        if isinstance(manifest, dict) and "records" in manifest:
            out["status"] = "INCONSISTENT"
            out["problems"].append(
                f"the manifest says the records carry bindings; no {OUTCOMES_FILE}"
            )
            return out
        marks = ("action_binding", "write_index", "requested")
        bound = [r for r in (*decisions, *log) if any(k in r for k in marks)]
        if bound:
            out["status"] = "INCONSISTENT"
            out["problems"].append(
                f"{len(bound)} records carry bindings; no {OUTCOMES_FILE} to check them against"
            )
            return out
        out["problems"].append(f"no {OUTCOMES_FILE}: a bundle made before ADR 0061")
        return out
    coverage = out["coverage"]
    coverage["decision_rows"] = len(decisions)
    coverage["receipts"] = len(receipts)
    coverage["log_rows"] = len(log)
    expected = _stated(directory, manifest)
    try:
        problems, steps, writer_rows = _problems(decisions, log, receipts, expected["by_people"])
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        problems, steps, writer_rows = [f"a record cannot be read: {type(exc).__name__}"], 0, 0
    coverage["steps"], coverage["writer_rows"] = steps, writer_rows
    out["steps"] = steps
    out["expected"] = expected
    short = []
    for key, have in (("steps", steps), ("receipts", len(receipts)), ("log_rows", len(log))):
        want = expected[key]
        if want is None or have == want:
            continue
        if have > want:
            problems.append(f"{have} {key.replace('_', ' ')}; the bundle states {want}")
        else:
            short.append(f"{have} {key.replace('_', ' ')}; the bundle states {want}")
    out["problems"] = problems + short
    if problems:
        out["status"] = "INCONSISTENT"
    elif short:
        out["status"] = "INCOMPLETE"
    elif steps == 0 and expected["steps"] is None:
        out["status"] = "INCOMPLETE"
        out["problems"].append("no step, and nothing in the bundle states how many were taken")
    elif steps == 0:
        out["status"] = "NO_ACTIVITY"
    else:
        out["status"] = "CONSISTENT"
    return out


def _once(keys: Sequence[str], what: str) -> list[str]:
    """A problem for each key given more than once."""
    seen: dict[str, int] = {}
    for key in keys:
        seen[key] = seen.get(key, 0) + 1
    return [f"{what} {key}: given {n} times" for key, n in seen.items() if n > 1]


def _receipt_writes(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The writes an outcome receipt gives for these change-log rows, as linked() makes them."""
    return [
        {"index": w.get("write_index"), "tag": w.get("tag"), "requested": w.get("requested"),
         "read_back": w.get("new"), "accepted": w.get("accepted"), "code": w.get("code"),
         "time_ms": w.get("time_ms"), "time_utc": time_utc(int(str(w.get("time_ms"))))}
        for w in rows
    ]  # fmt: skip


def _problems(decisions: Rows, log: Rows, receipts: Rows,
              by_people: int = 0) -> tuple[list[str], int, int]:  # fmt: skip
    """What differs between the records, the number of steps, and the rows bound to one."""
    problems: list[str] = []
    by_ref: dict[str, dict[str, Any]] = {}
    decided = [row for row in decisions if row.get("verdict") is not None]
    # One decision is one step: a second step under its ref would be carried out on
    # the first one's receipt (audit R2).
    problems += _once([str(r["decision_ref"]) for r in decided if r.get("decision_ref")],
                      "decision")  # fmt: skip
    for row in decided:
        if _pairs(row.get("writes")) is None:
            problems.append(
                f"{row.get('proposal_id')}: its writes are not pairs of a tag and value"
            )
            continue
        if row.get("action_binding") != record_binding(row):
            problems.append(f"{row.get('proposal_id')}: its action_binding is not its own step")
        if row.get("decision_ref"):
            by_ref.setdefault(str(row["decision_ref"]), row)
    problems += _once([str(e.get("seq")) for e in log], "change log")
    rows_of: dict[str, list[dict[str, Any]]] = {}
    carried: dict[tuple[str, int], int] = {}
    asked: dict[tuple[str, bool, int], int] = {}  # (decision, approved, write) -> when asked
    timed_out: dict[str, list[int]] = {}
    undone: list[dict[str, Any]] = []
    unbound = 0
    for entry in log:
        where = f"change log {entry.get('seq')}"
        found = _ref(entry)
        if not found:
            if not entry.get("accepted"):
                continue
            if entry.get("actor") == ROLLBACK_ACTOR:
                undone.append(entry)
                continue
            # Apart from the control path's undo, only people at a workstation write
            # under no decision, and the bundle states how many such writes there were.
            # Any other, whatever role it names, was carried out on nobody's word.
            unbound += 1
            if unbound > by_people:
                problems.append(f"{where}: a write carried out under no decision")
            continue
        ref, index = found
        approved = _approved(entry)
        decision = by_ref.get(ref)
        if decision is None:
            problems.append(f"{where}: no decision {ref}")
            continue
        rows_of.setdefault(ref, []).append(entry)
        if entry.get("action_binding") != decision["action_binding"]:
            problems.append(f"{where}: another step than {decision['proposal_id']}")
        if entry.get("write_index") != index:
            problems.append(f"{where}: its write_index is not its reference's")
        authorized = _pairs(_authorized(decision, entry)) or []
        if index >= len(authorized) or entry.get("tag") != authorized[index][0]:
            problems.append(f"{where}: a write {decision['proposal_id']} did not authorize")
        elif entry.get("requested") != authorized[index][1]:
            problems.append(f"{where}: requested another value than was authorized")
        elif entry.get("accepted") and entry.get("new") != authorized[index][1]:
            problems.append(f"{where}: read back another value than was authorized")
        when = entry.get("time_ms")
        if not isinstance(when, int) or isinstance(when, bool):
            problems.append(f"{where}: no time")
            continue
        sent = asked.setdefault((ref, approved, index), when)  # its first entry: when asked
        if entry.get("code") == "TIMEOUT":
            timed_out.setdefault(ref, []).append(index)
        if not entry.get("accepted"):
            continue
        # A decision is used once: each of its writes is carried out once, whether
        # directly or when its approval came in (audit R4).
        carried[(ref, index)] = carried.get((ref, index), 0) + 1
        if carried[(ref, index)] > 1:
            problems.append(f"{where}: write {index} of {decision['proposal_id']} carried "
                            "out again")  # fmt: skip
        if decision.get("verdict") not in ("ALLOW", "VERIFY") or decision.get("outcome") in (
            None,
            "NOT_EXECUTED",
        ):
            problems.append(f"{where}: carried out under a decision that let nothing be "
                            "carried out")  # fmt: skip
        if not _held(decision, approved, sent):
            problems.append(f"{where}: carried out outside the time its decision held")
    for ref, decision in by_ref.items():
        done = {i for (r, i) in carried if r == ref}
        problems += _writer_rows(decision, rows_of.get(ref, []), done, timed_out.get(ref, []))
    problems += _undone(by_ref, rows_of, carried, timed_out, undone)
    problems += _once([str(r.get("decision_ref")) for r in receipts], "outcome receipt")
    seen: set[str] = set()
    for receipt in receipts:
        ref = str(receipt.get("decision_ref"))
        decision = by_ref.get(ref)
        if decision is None:
            problems.append(f"outcome receipt {ref}: no decision")
            continue
        if ref in seen:
            continue  # given twice: found above
        seen.add(ref)
        if receipt.get("action_binding") != decision["action_binding"]:
            problems.append(f"outcome receipt {ref}: another step than its decision")
        if receipt.get("outcome") != decision.get("outcome"):
            problems.append(f"outcome receipt {ref}: another outcome than its decision says")
        # Each write the receipt reports is the change log's entry of it, field by field,
        # and every entry of the decision is reported (audit R1).
        if receipt.get("writes") != _receipt_writes(rows_of.get(ref, [])):
            problems.append(f"outcome receipt {ref}: its writes are not the change log's")
    for ref, decision in by_ref.items():
        if ref not in seen:
            problems.append(f"{decision['proposal_id']}: no outcome receipt")
    return problems, len(decided), sum(len(rows) for rows in rows_of.values())


def _held(decision: Mapping[str, Any], approved: bool, sent: int) -> bool:
    """Whether a write asked at *sent* was asked while its decision held (ADR 0058).

    An allowed step from its decision until it expires; a decision that does not say
    when it expires holds at its own instant only, never without end. A step that
    waited for approval within ``DECISION_TTL_MS`` of the check made when its last
    approval came in. A write confirmed late is judged by when it was asked.
    """
    if approved:
        trace = decision.get("trace")
        checked = _count(trace.get("checked_at_ms")) if isinstance(trace, Mapping) else None
        return (
            decision.get("verdict") == "VERIFY"
            and checked is not None
            and checked <= sent <= checked + DECISION_TTL_MS
        )
    since = _count(decision.get("time_ms"))
    until = _count(decision.get("expires_at_ms"))
    if since is None:
        return False
    return decision.get("verdict") == "ALLOW" and since <= sent <= (
        until if until is not None else since
    )


def _writer_rows(decision: Mapping[str, Any], rows: Sequence[Mapping[str, Any]],
                 done: set[int], lost: Sequence[int]) -> list[str]:  # fmt: skip
    """What is missing from the change log for one decision, by its outcome.

    APPLIED: an accepted row for each write it authorized (at approval, for a step
    that waited for one), except for a step whose outcome was first unknown and then
    read from the plant, with one write unanswered: that write and those after it
    need no accepted row, for the later ones were never sent. ROLLED_BACK: at least
    one row. NOT_EXECUTED: no accepted row. Other outcomes may or may not have rows.
    """
    name, outcome = decision.get("proposal_id"), decision.get("outcome")
    authorized = _pairs(_authorized(decision)) or []
    if outcome == "APPLIED" and authorized:
        wanted = set(range(len(authorized)))
        if decision.get("was_unknown") and len(lost) == 1:
            # Unanswered, and later found in place by a read of the plant.
            wanted = {i for i in wanted if i < lost[0]}
        missing = sorted(wanted - done)
        if missing:
            # An executed write taken out of the log (audit R1).
            return [f"{name}: APPLIED, and no accepted change-log row of write {missing[0]}"]
    if outcome in ("APPLIED", "ROLLED_BACK", "PARTIALLY_APPLIED") and authorized and not rows:
        return [f"{name}: {outcome}, and no change-log row of it"]
    if outcome == "ROLLED_BACK" and not (done or lost):
        return [f"{name}: rolled back, and the change log has nothing of it carried out"]
    if outcome == "PARTIALLY_APPLIED" and not (done or lost):
        return [f"{name}: partly applied, and the change log has nothing of it carried out"]
    if outcome == "PARTIALLY_APPLIED" and not decision.get("not_restored"):
        return [f"{name}: partly applied, and its record names no point left"]
    if outcome == "NOT_EXECUTED" and done:
        return [f"{name}: NOT_EXECUTED, and the change log has a write of it accepted"]
    return []


def _undone(by_ref: Mapping[str, Mapping[str, Any]], rows_of: Mapping[str, Rows],
            carried: Mapping[tuple[str, int], int], timed_out: Mapping[str, list[int]],
            undone: Rows) -> list[str]:  # fmt: skip
    """A step rolled back, or rejected after part of it was carried out, without its undo.

    Its undo is an accepted row of the control path's rollback, on a point the step
    wrote, no earlier than the step's first row. Each such row undoes one step only:
    the steps that started last choose first, each the earliest row it can use.
    """
    problems = []
    waiting = []
    for ref, decision in by_ref.items():
        outcome = decision.get("outcome")
        done = any(r == ref for (r, _) in carried)
        mine = rows_of.get(ref, [])
        if mine and ((outcome == "ROLLED_BACK" and (done or timed_out.get(ref)))
                     or (outcome == "REJECTED" and done)):  # fmt: skip
            first = min(int(e["time_ms"]) for e in mine)
            waiting.append((first, decision, {str(e.get("tag")) for e in mine}))
    free = sorted(undone, key=lambda u: (int(u.get("time_ms", -1)), int(u.get("seq", -1))))
    for first, decision, tags in sorted(waiting, key=lambda w: -w[0]):
        fits = [u for u in free if str(u.get("tag")) in tags and int(u.get("time_ms", -1)) >= first]
        use = fits[0] if fits else None
        if use is None:
            problems.append(f"{decision['proposal_id']}: {str(decision['outcome']).lower()}, "
                            "and the change log has no undo of it")  # fmt: skip
        else:
            free.remove(use)
    return problems
