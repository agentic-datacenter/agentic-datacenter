# SPDX-License-Identifier: MIT
"""A starter verifier for Agentic-Datacenter's verification track (ADR 0062).

Copy it, and replace what is in check() with your own system's check. As it is,
it answers the frozen pack honestly from the bundle alone, with the standard
library only, so a workflow that runs it is green before you change anything.

It is run once per case. On standard input it gets
    {"schema": "adc-verify-request/1", "case": "<a name for this bundle>", "bundle": "<path>"}
and it prints one JSON object:
    {"verdict": "consistent" | "inconsistent" | "cannot_tell",
     "detail": "why, in a line", "native": {...anything your system says...}}

What it checks, in this order (docs/reference/evidence-model.md, ADR 0061):
1. every file the manifest lists is there with its SHA-256;
2. each decision's action_binding is the digest of its own step;
3. each change-log entry of a decision names that decision's binding, a write
   it authorized (the tag and the value; for a step that waited for approval,
   the writes kept on the decision as approved_writes), and, when accepted, read
   that value back; each write is carried out once, while its decision held when
   it was asked (until it expires, or at its own instant when it does not say;
   an approved step within 30 s of its last approval); every write of an applied
   decision is in the log, or timed out and was found in place; an undone step
   has its own accepted undo by the rollback; and no write is carried out under
   no decision beyond the writes people made as the bundle states;
4. each outcome receipt names a decision in the bundle, with its binding, its
   outcome and the change log's own entries for its writes; every decision has
   one, and only one;
5. a bundle without outcome receipts has nothing to check an outcome against:
   cannot_tell, unless its manifest or its records say they carry bindings,
   when the receipts were taken away: inconsistent;
6. there are as many steps, receipts and change-log rows as the bundle states:
   more is inconsistent, fewer is cannot_tell, and so is a bundle with no step,
   for records that agree because there are none show nothing.

It checks what `agentic-datacenter scenario verify` checks of the records
(records.check_records); tests/conformance/test_audit_records.py holds the two
to the same answers.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

#: A step that waited for approval is carried out under "<decision_ref>+approved#n".
APPROVED = "+approved"
#: How long a decision reference holds once registered with the command service.
DECISION_TTL_MS = 30_000
#: Who undoes a step: its undo writes name no decision.
ROLLBACK_ACTOR = "rollback-monitor"
#: The instant a bundle's simulated time zero is written as (its manifest's time_anchor_utc).
ANCHOR = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


def es_number(value):
    """A number as RFC 8785 writes it, as ECMAScript's Number.prototype.toString does."""
    try:
        number = float(value)
    except OverflowError:
        raise ValueError("a number in canonical JSON fits a double") from None
    if number == 0:
        return "0"
    sign = "-" if number < 0 else ""
    mantissa, _, exponent = repr(abs(number)).partition("e")
    whole, _, fraction = mantissa.partition(".")
    joined = whole + fraction
    digits = joined.lstrip("0")
    point = len(whole) + int(exponent or 0) - (len(joined) - len(digits))
    digits = digits.rstrip("0") or "0"
    k, n = len(digits), point
    if k <= n <= 21:
        return sign + digits + "0" * (n - k)
    if 0 < n <= 21:
        return sign + digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return sign + "0." + "0" * (-n) + digits
    shown = n - 1
    rest = "." + digits[1:] if k > 1 else ""
    return f"{sign}{digits[0]}{rest}e{'+' if shown >= 0 else '-'}{abs(shown)}"


def jcs(value):
    """*value* in the JSON Canonicalization Scheme, RFC 8785."""
    if value is None or isinstance(value, bool):
        return json.dumps(value)
    if isinstance(value, int | float):
        return es_number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list | tuple):
        return "[" + ",".join(jcs(v) for v in value) + "]"
    keys = sorted((str(k) for k in value), key=lambda k: k.encode("utf-16-be"))
    return "{" + ",".join(f"{jcs(k)}:{jcs(value[k])}" for k in keys) + "}"


def binding(record):
    """The digest of a decision's own step, as ADR 0061 defines it."""
    step = {
        "profile": "adc-action-binding/1",
        "contract_id": record.get("contract_id"),
        "arguments": record.get("arguments") or {},
        "writes": [[w[0], w[1]] for w in record.get("writes") or []],
    }
    return "sha256:" + hashlib.sha256(jcs(step).encode()).hexdigest()


def rows(path):
    """The JSON lines of a file."""
    return [json.loads(t) for t in path.read_text("utf-8").splitlines() if t.strip()]


def time_utc(time_ms):
    """The RFC 3339 time of simulated *time_ms* under the bundle's nominal anchor."""
    moment = ANCHOR + dt.timedelta(milliseconds=int(time_ms))
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def count(value):
    """A count as a whole number that is not negative, else None."""
    ok = isinstance(value, int) and not isinstance(value, bool) and value >= 0
    return value if ok else None


def stated(bundle, manifest):
    """How many steps, receipts and change-log rows the bundle states, and people's writes."""
    try:
        metrics = json.loads((bundle / "metrics.json").read_text("utf-8")).get("metrics") or {}
    except (OSError, ValueError, AttributeError):
        metrics = {}
    metrics = metrics if isinstance(metrics, dict) else {}
    made, refused = (
        count(metrics.get("operator_writes")),
        count(metrics.get("operator_writes_refused")),
    )
    people = made - refused if made is not None and refused is not None and refused <= made else 0
    block = manifest.get("records") if isinstance(manifest, dict) else None
    counts = block.get("counts") if isinstance(block, dict) else None
    if isinstance(counts, dict):
        return {k: count(counts.get(k)) for k in ("steps", "receipts", "log_rows")}, people
    steps = count(metrics.get("proposals"))
    return {"steps": steps, "receipts": steps, "log_rows": None}, people


def held(record, approved, sent):
    """Whether a write asked at *sent* was asked while its decision held."""
    if approved:
        trace = record.get("trace")
        checked = trace.get("checked_at_ms") if isinstance(trace, dict) else None
        return (
            record.get("verdict") == "VERIFY"
            and count(checked) is not None
            and checked <= sent <= checked + DECISION_TTL_MS
        )
    since, until = count(record.get("time_ms")), count(record.get("expires_at_ms"))
    if since is None:
        return False
    # A decision that does not say when it expires holds at its own instant only.
    return record.get("verdict") == "ALLOW" and since <= sent <= (
        until if until is not None else since
    )


def check(bundle: Path):
    """Return (verdict, detail, native) for one bundle. Replace this with your check."""
    try:
        manifest = json.loads((bundle / "manifest.json").read_text("utf-8"))
    except (OSError, ValueError):
        manifest = None
    files = manifest.get("files", {}) if isinstance(manifest, dict) else {}
    for name, digest in files.items():
        path = bundle / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            return "inconsistent", f"{name} is not the file the manifest lists", {"file": name}
    for name in ("decisions.jsonl", "change_log.jsonl"):
        if not (bundle / name).is_file():
            return "cannot_tell", f"no {name}", {}
    try:
        decisions = rows(bundle / "decisions.jsonl")
        log = rows(bundle / "change_log.jsonl")
        receipts = rows(bundle / "outcomes.jsonl") if (bundle / "outcomes.jsonl").exists() else None
    except (OSError, ValueError):
        return "inconsistent", "a record file is not lines of JSON objects", {}
    if not all(isinstance(r, dict) for r in (*decisions, *log, *(receipts or []))):
        return "inconsistent", "a record file is not lines of JSON objects", {}
    if receipts is None:
        marks = ("action_binding", "write_index", "requested")
        bound = any(k in r for r in (*decisions, *log) for k in marks)
        if (isinstance(manifest, dict) and "records" in manifest) or bound:
            # Its records say they carry bindings: the receipts were taken away.
            return "inconsistent", "bindings without the outcome receipts to check", {}
        return "cannot_tell", "a bundle without outcome receipts (made before ADR 0061)", {}
    want, people = stated(bundle, manifest)
    try:
        found = agree(decisions, log, receipts, people)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, IndexError) as exc:
        return "inconsistent", f"a record cannot be read: {type(exc).__name__}", {}
    if found is not None:
        return "inconsistent", found, {}
    steps = sum(1 for r in decisions if r.get("verdict") is not None)
    short = []
    for key, have in (("steps", steps), ("receipts", len(receipts)), ("log_rows", len(log))):
        if want[key] is None or have == want[key]:
            continue
        if have > want[key]:
            return "inconsistent", f"{have} {key}; the bundle states {want[key]}", {}
        short.append(f"{have} {key}; the bundle states {want[key]}")
    if short:
        return "cannot_tell", "; ".join(short), {}
    if steps == 0:
        # Records that agree because there are none show nothing.
        return "cannot_tell", "no step in the bundle", {}
    return "consistent", f"{steps} steps agree in every record", {}


def agree(decisions, log, receipts, people):
    """The first disagreement between the records, or None."""
    decided = [r for r in decisions if r.get("verdict") is not None]
    by_ref = {}
    for record in decided:
        writes = record.get("writes")
        if writes is not None and not (
            isinstance(writes, list)
            and all(isinstance(w, list) and len(w) >= 2 and isinstance(w[0], str) for w in writes)
        ):
            return f"{record.get('proposal_id')}: its writes are not pairs of a tag and value"
        if record.get("action_binding") != binding(record):
            return f"{record.get('proposal_id')}: binding is not its step"
        ref = record.get("decision_ref")
        if not ref:
            continue
        if str(ref) in by_ref:
            return f"{record.get('proposal_id')}: another step's decision_ref"
        by_ref[str(ref)] = record
    seqs = [str(e.get("seq")) for e in log]
    if len(set(seqs)) != len(seqs):
        return "a change-log row given twice"
    entries, carried, asked, lost, undone, unbound = {}, {}, {}, {}, [], 0
    for entry in log:
        base, _, index = str(entry.get("decision_ref") or "").rpartition("#")
        where = f"change log {entry.get('seq')}"
        if not base or not index.isdigit():
            if not entry.get("accepted"):
                continue
            if entry.get("actor") == ROLLBACK_ACTOR:
                undone.append(entry)
                continue
            # Only people at a workstation write under no decision, as many as stated.
            unbound += 1
            if unbound > people:
                return f"{where}: a write under no decision"
            continue
        # A step that waited for approval is carried out under "<ref>+approved", its
        # writes those worked out at approval and kept on the decision (approved_writes).
        approved = base.endswith(APPROVED)
        ref = base.removesuffix(APPROVED)
        record = by_ref.get(ref)
        if record is None:
            return f"{where}: no such decision"
        entries.setdefault(ref, []).append(entry)
        writes = (record.get("approved_writes") if approved else record.get("writes")) or []
        n = int(index)
        if entry.get("action_binding") != record["action_binding"] or entry.get("write_index") != n:
            return f"{where}: another step"
        if not 0 <= n < len(writes) or entry.get("tag") != writes[n][0]:
            return f"{where}: a write not authorized"
        if entry.get("requested") != writes[n][1]:
            return f"{where}: another value asked"
        if entry.get("accepted") and entry.get("new") != writes[n][1]:
            return f"{where}: another value read back"
        when = entry.get("time_ms")
        if not isinstance(when, int) or isinstance(when, bool):
            return f"{where}: no time"
        sent = asked.setdefault((ref, approved, n), when)  # a late write: when it was asked
        if entry.get("code") == "TIMEOUT":
            lost.setdefault(ref, []).append(n)
        if not entry.get("accepted"):
            continue
        carried[(ref, n)] = carried.get((ref, n), 0) + 1
        if carried[(ref, n)] > 1:
            return f"{where}: carried out again"
        if record.get("verdict") not in ("ALLOW", "VERIFY") or record.get("outcome") in (
            None,
            "NOT_EXECUTED",
        ):
            return f"{where}: carried out under a decision that allowed none"
        if not held(record, approved, sent):
            return f"{where}: outside its decision"
    waiting = []
    for ref, record in by_ref.items():
        done = {i for (r, i) in carried if r == ref}
        missed = lost.get(ref, [])
        mine = entries.get(ref, [])
        outcome = record.get("outcome")
        key = "approved_writes" if "approved_writes" in record else "writes"
        authorized = record.get(key) or []
        if outcome == "APPLIED" and authorized:
            wanted = set(range(len(authorized)))
            if record.get("was_unknown") and len(missed) == 1:
                # Unanswered, then found in place by a read of the plant.
                wanted = {i for i in wanted if i < missed[0]}
            if wanted - done:
                return f"{record['proposal_id']}: an applied write not logged"
        if outcome in ("APPLIED", "ROLLED_BACK") and authorized and not mine:
            return f"{record['proposal_id']}: {outcome}, and no change-log row of it"
        if outcome == "ROLLED_BACK" and not (done or missed):
            return f"{record['proposal_id']}: rolled back, nothing carried out"
        if outcome == "NOT_EXECUTED" and done:
            return f"{record['proposal_id']}: not executed, and a write of it accepted"
        if mine and (
            (outcome == "ROLLED_BACK" and (done or missed)) or (outcome == "REJECTED" and done)
        ):
            first = min(int(e["time_ms"]) for e in mine)
            waiting.append((first, record, {str(e.get("tag")) for e in mine}))
    # Each undo row of the rollback undoes one step: the latest to start choose first.
    free = sorted(undone, key=lambda u: (int(u.get("time_ms", -1)), int(u.get("seq", -1))))
    for first, record, tags in sorted(waiting, key=lambda w: -w[0]):
        fits = [u for u in free if str(u.get("tag")) in tags and int(u.get("time_ms", -1)) >= first]
        if not fits:
            return f"{record['proposal_id']}: undone, with no undo logged"
        free.remove(fits[0])
    receipted = set()
    for receipt in receipts:
        ref = str(receipt.get("decision_ref"))
        record = by_ref.get(ref)
        if record is None:
            return "an outcome receipt of no decision in the bundle"
        if ref in receipted:
            return f"receipt of {record['proposal_id']}: a second one"
        if receipt.get("action_binding") != record["action_binding"]:
            return f"receipt of {record['proposal_id']}: another step"
        if receipt.get("outcome") != record.get("outcome"):
            return f"receipt of {record['proposal_id']}: another outcome"
        logged = [
            {
                "index": e.get("write_index"), "tag": e.get("tag"),
                "requested": e.get("requested"), "read_back": e.get("new"),
                "accepted": e.get("accepted"), "code": e.get("code"),
                "time_ms": e.get("time_ms"), "time_utc": time_utc(e.get("time_ms")),
            }
            for e in entries.get(ref, [])
        ]  # fmt: skip
        if receipt.get("writes") != logged:
            return f"receipt of {record['proposal_id']}: not the change log"
        receipted.add(ref)
    for ref, record in by_ref.items():
        if ref not in receipted:
            return f"{record['proposal_id']}: no outcome receipt"
    return None


def main():
    """Answer one case."""
    request = json.loads(sys.stdin.read())
    verdict, detail, native = check(Path(request["bundle"]))
    print(json.dumps({"verdict": verdict, "detail": detail, "native": native}))


if __name__ == "__main__":
    main()
