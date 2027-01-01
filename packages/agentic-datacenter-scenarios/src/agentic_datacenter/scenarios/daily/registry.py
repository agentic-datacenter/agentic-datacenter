"""The daily registry: append-only, idempotent, and honest about missing days.

Layout of a registry directory (kept on its own branch, as the weekly one):

- ``attempts.jsonl``: one line per attempt, never rewritten: the date, lane, attempt
  id, status, the manifest's core hash and why it failed, if it did.
- ``days/<date>/<lane>.json``: the visible record of a day and lane: the manifest of
  its best attempt. A later verified completion supersedes an earlier failure; a
  failure never replaces a completion; the failure stays in the attempts.
- ``packs/<date>-<lane>.json``: the pack, for anyone to draw again and compare.
- ``remediations.jsonl`` and ``remediations/<id>.json``: every step of every
  remediation record (:mod:`.remediation`), and each record's latest state. A record
  never goes back: a step to an earlier state is kept out.

The same delivery twice changes nothing. A day with no committed plan stays missing;
nothing is picked for it after the fact. A record with ``retry: false`` is an
INCOMPLETE that the same inputs would give again (the tree is not the plan's, or a
slot of the pack stays unfilled under the same plan and round): the
day is settled as INCOMPLETE and not missing, and a later completion still
supersedes it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .seeds import canonical_json

COMPLETE = ("PASS", "REFUSED")


def _attempts(folder: Path) -> list[dict[str, Any]]:
    path = folder / "attempts.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def record(folder: Path, manifest: Mapping[str, Any], attempt: str, reason: str = "") -> str:
    """Record one attempt of a day; return what was done: ``recorded``, ``kept`` or ``duplicate``.

    *attempt* names the attempt (a workflow run id and try); the same attempt id
    with the same manifest is a duplicate delivery and changes nothing.
    """
    day, lane = str(manifest["date_utc"]), str(manifest["lane"])
    core = hashlib.sha256(canonical_json(manifest)).hexdigest()
    status = str(manifest.get("status", "ERROR"))
    for a in _attempts(folder):
        if a["date_utc"] == day and a["lane"] == lane and a["attempt"] == attempt:
            return "duplicate" if a["core"] == core else "kept"
    line = {"date_utc": day, "lane": lane, "attempt": attempt, "status": status, "core": core,
            "reason": reason}  # fmt: skip
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "attempts.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps(line, sort_keys=True) + "\n")
    visible = folder / "days" / day / f"{lane}.json"
    if visible.is_file():
        old = json.loads(visible.read_text(encoding="utf-8"))
        if old.get("status") in COMPLETE and status not in COMPLETE:
            return "kept"
    _atomic(visible, json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    if isinstance(manifest.get("pack"), Mapping):
        _atomic(folder / "packs" / f"{day}-{lane}.json",
                json.dumps(manifest["pack"], indent=1, sort_keys=True) + "\n")  # fmt: skip
    return "recorded"


def visible(folder: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """Return every visible record, by (date, lane)."""
    out = {}
    for path in sorted((folder / "days").glob("*/*.json")):
        out[(path.parent.name, path.stem)] = json.loads(path.read_text(encoding="utf-8"))
    return out


def missing(
    folder: Path, first: date, last: date, lane: str = "public", most: int = 3
) -> list[date]:
    """Return days from *first* to *last* with no complete record, oldest first, at most *most*.

    A day settled as INCOMPLETE (``retry: false``) is not missing.
    """
    have = visible(folder)
    out: list[date] = []
    day = first
    while day <= last and len(out) < most:
        rec = have.get((day.isoformat(), lane))
        settled = rec is not None and rec.get("retry") is False
        if rec is None or (rec.get("status") not in COMPLETE and not settled):
            out.append(day)
        day += timedelta(days=1)
    return out


def record_remediation(folder: Path, rec: Mapping[str, Any]) -> str:
    """Record a step of a remediation record: ``recorded``, ``duplicate`` or ``kept``."""
    from .remediation import STATES  # noqa: PLC0415 - the registry does not need it otherwise

    path = folder / "remediations" / f"{rec['id']}.json"
    if path.is_file():
        old = json.loads(path.read_text(encoding="utf-8"))
        if canonical_json(old) == canonical_json(rec):
            return "duplicate"
        if STATES.index(str(rec["state"])) <= STATES.index(str(old["state"])):
            return "kept"
    line = {"id": rec["id"], "state": rec["state"],
            "core": hashlib.sha256(canonical_json(rec)).hexdigest()}  # fmt: skip
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "remediations.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps(line, sort_keys=True) + "\n")
    _atomic(path, json.dumps(rec, indent=1, sort_keys=True) + "\n")
    return "recorded"


def remediations(folder: Path) -> dict[str, dict[str, Any]]:
    """Return every remediation record's latest state, by id."""
    return {p.stem: json.loads(p.read_text(encoding="utf-8"))
            for p in sorted((folder / "remediations").glob("*.json"))}  # fmt: skip


def check(folder: Path) -> list[str]:
    """Return what is wrong with a registry: duplicate attempts, records without an attempt."""
    problems = []
    from .remediation import check as check_remediation  # noqa: PLC0415

    events = folder / "remediations.jsonl"
    logged = {json.loads(x)["core"] for x in events.read_text(encoding="utf-8").splitlines()
              if x} if events.is_file() else set()  # fmt: skip
    for rid, rec in remediations(folder).items():
        problems += check_remediation(rec)
        if hashlib.sha256(canonical_json(rec)).hexdigest() not in logged:
            problems.append(f"remediation {rid}: the record is no recorded step")
    seen = set()
    attempts = _attempts(folder)
    for a in attempts:
        key = (a["date_utc"], a["lane"], a["attempt"])
        if key in seen:
            problems.append(f"attempt {key} is recorded twice")
        seen.add(key)
    for (day, lane), rec in visible(folder).items():
        core = hashlib.sha256(canonical_json(rec)).hexdigest()
        if not any(a["date_utc"] == day and a["lane"] == lane and a["core"] == core
                   for a in attempts):  # fmt: skip
            problems.append(f"{day} {lane}: the visible record is no recorded attempt")
    return problems


def quality(folder: Path, days: int) -> dict[str, Any]:
    """Return qualification statistics of the newest *days* recorded packs."""
    packs = sorted((folder / "packs").glob("*.json"))[-days:]
    by_family: dict[str, dict[str, int]] = {}
    reasons: dict[str, int] = {}
    for path in packs:
        pack = json.loads(path.read_text(encoding="utf-8"))
        for entry in pack.get("ledger", []):
            fam = by_family.setdefault(entry["family"], {"candidates": 0, "rejected": 0})
            fam["candidates"] += 1
            if not entry["qualified"]:
                fam["rejected"] += 1
                for r in entry["reasons"]:
                    key = r.split(":", 1)[0]
                    reasons[key] = reasons.get(key, 0) + 1
    return {"packs": len(packs), "by_family": dict(sorted(by_family.items())),
            "rejection_reasons": dict(sorted(reasons.items()))}  # fmt: skip


def render_quality(report: Mapping[str, Any]) -> str:
    """Return the statistics as text."""
    lines = [f"{report['packs']} packs"]
    for fam, n in report["by_family"].items():
        lines.append(f"  {fam:13} {n['candidates']:4} candidates, {n['rejected']:4} refused")
    for reason, n in report["rejection_reasons"].items():
        lines.append(f"  refused for {reason}: {n}")
    return "\n".join(lines)
