"""The permanent record of the weekly runs, and the beacon rounds they were drawn from (ADR 0053).

A week's run used to live as a workflow artifact for 90 days. Here it is kept
for good, in a directory a workflow commits to the ``weekly-registry`` branch:

- ``runs/<week>.json``: the canonical record of one week, written once and
  never overwritten. A later run of the same week is not a second record.
- ``randomness.json``: every round read, with its signature and the relays that
  agreed. A round's randomness is the SHA-256 of its signature, so the file
  checks itself; ``verify`` reads every round again from the relays.

A week that has no record yet is missing, whatever the reason: a workflow that
did not run, a beacon that could not be reached, a run that failed. It is run
later with the same week's round, so a late run draws exactly the scenarios
the week had. Nothing is drawn again because a run came out badly.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agentic_datacenter.core.profile import Profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.gate import GovernanceGate

from . import beacon, weekly

RECORD_SCHEMA = "agentic_datacenter.weekly-record/1"
CACHE_SCHEMA = "agentic_datacenter.beacon-rounds/1"
RUNS = "runs"
CACHE = "randomness.json"


def _write_whole(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.part")
    part.write_text(text, encoding="utf-8")
    os.replace(part, path)


class RandomnessCache:
    """Rounds read from the beacon, each checked against its own signature when used."""

    def __init__(self, path: Path) -> None:
        """Read the rounds kept at *path*; none if the file is not there."""
        self.path = path
        self.rounds: dict[str, dict[str, Any]] = {}
        self.fetched = 0
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("schema") != CACHE_SCHEMA or data.get("chain") != weekly.CHAIN:
                raise weekly.WeeklyError(f"{path} is not a record of quicknet rounds")
            self.rounds = {str(k): dict(v) for k, v in data["rounds"].items()}

    @staticmethod
    def holds(entry: Mapping[str, Any]) -> bool:
        """Whether a kept round's randomness is the SHA-256 of its signature."""
        try:
            signature = bytes.fromhex(str(entry["signature"]))
        except (KeyError, ValueError):
            return False
        return hashlib.sha256(signature).hexdigest() == entry.get("randomness")

    @staticmethod
    def signed(round_number: int, entry: Mapping[str, Any]) -> bool:
        """Whether a kept round's signature is the beacon's own for that round (ADR 0063).

        Checked whenever a kept round is used, whatever the entry says of itself: an
        entry stored before rounds said how they were checked is held to the same.
        """
        try:
            beacon.verify(round_number, str(entry.get("signature")))
        except beacon.BeaconError:
            return False
        return True

    def randomness(self, round_number: int, fetch: weekly.Fetch | None = None) -> str:
        """Return a round's randomness: kept if it checks out, else read and kept.

        Raises:
            WeeklyError: If a kept round does not check out, or one cannot be read.
        """
        kept = self.rounds.get(str(round_number))
        if kept is not None:
            if not self.holds(kept) or not self.signed(round_number, kept):
                raise weekly.WeeklyError(f"round {round_number} in {self.path} does not check out")
            return str(kept["randomness"])
        read = weekly.fetch_round(round_number, fetch or weekly._fetch)
        self.fetched += 1
        self.rounds[str(round_number)] = {
            "randomness": read["randomness"], "signature": read["signature"],
            "relays": read["relays"], "verification": read["verification"],
        }  # fmt: skip
        return str(read["randomness"])

    def save(self) -> None:
        """Write every round kept, in order of round."""
        data = {
            "schema": CACHE_SCHEMA, "chain": weekly.CHAIN,
            "rounds": {k: self.rounds[k] for k in sorted(self.rounds, key=int)},
        }  # fmt: skip
        _write_whole(self.path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def record_path(registry: Path, week: str) -> Path:
    """Where the canonical record of *week* is kept."""
    return registry / RUNS / f"{weekly.canonical(week)}.json"


def missing(registry: Path, last: str) -> list[str]:
    """Every week from the first to *last* that has no record, oldest first."""
    return [w for w in weekly.weeks_until(last) if not record_path(registry, w).is_file()]


def make_record(
    week: str,
    randomness: str,
    profile: Profile,
    contracts: ContractLibrary,
    gates: Mapping[str, Callable[[ContractLibrary], GovernanceGate]],
    commit: str,
    recorded_at: str,
    relays: Sequence[str] = (),
    verification: bool = True,
    signature_check: str | None = None,
) -> dict[str, Any]:
    """Run a week and return its record: what was drawn, from what, by which code, and how it went.

    ``status`` is ``PASS`` when the week as drawn tests something (``weekly.self_check``
    finds nothing wrong) and ``CHECK_FAILED`` otherwise; a week that could not be run
    gets no record, and stays missing.
    """
    from importlib.metadata import PackageNotFoundError  # noqa: PLC0415
    from importlib.metadata import version as installed  # noqa: PLC0415

    report = weekly.run(week, randomness, profile, contracts, gates)
    problems = weekly.self_check(report) if "null_gate" in gates else []
    try:
        package = installed("agentic-datacenter-scenarios")
    except PackageNotFoundError:
        package = "not installed"
    return {
        "schema": RECORD_SCHEMA,
        "week": report["week"],
        "status": "CHECK_FAILED" if problems else "PASS",
        "problems": problems,
        "generator": weekly.generator_for(week),
        "round": report["round"],
        "randomness": randomness,
        "randomness_provenance": provenance(relays, signature_check),
        "code_commit": commit,
        "package_version": package,
        "profile_hash": profile.hash(),
        "recorded_at": recorded_at,
        "report": report,
        # The week's challenge pack for verifiers: which cases, of what hash (ADR 0062).
        **({"verification_pack": _verification_pack(week, randomness, profile, contracts)}
           if verification else {}),
    }  # fmt: skip


def provenance(relays: Sequence[str], signature_check: str | None = None) -> dict[str, Any]:
    """Where a record's randomness came from, and how its round was checked if it was.

    A record made before ADR 0063 has no ``verification``; it is as valid as it was,
    and :func:`verify` checks its round's signature whenever it is asked.
    """
    said = {"verification": signature_check} if signature_check else {}
    return {"chain": weekly.CHAIN, "relays": list(relays), **said}


def _verification_pack(week: str, randomness: str, profile: Profile,
                       contracts: ContractLibrary) -> dict[str, Any]:  # fmt: skip
    from agentic_datacenter.scenarios.verification import week_pack  # noqa: PLC0415

    index, _ = week_pack(week, randomness, profile, contracts)
    return {"name": index["name"], "hash": index["hash"],
            "expected": {c["id"]: c["expected"] for c in index["cases"]}}  # fmt: skip


def write_record(registry: Path, record: Mapping[str, Any]) -> bool:
    """Write *record* as its week's canonical record; False, writing nothing, if one exists."""
    path = record_path(registry, str(record["week"]))
    if path.is_file():
        return False
    _write_whole(path, json.dumps(record, indent=2, sort_keys=True) + "\n")
    return True


def records(registry: Path) -> list[dict[str, Any]]:
    """Every canonical record, oldest week first."""
    folder = registry / RUNS
    if not folder.is_dir():
        return []
    return [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(folder.glob("*.json"), key=lambda p: weekly.monday_of(p.stem))
    ]


def verify(registry: Path, cache: RandomnessCache, fetch: weekly.Fetch | None = None) -> list[str]:
    """Check every record against its week, its generator and its round; empty when sound.

    With *fetch*, every round is read again from the relays as well.
    """
    problems = []
    for record in records(registry):
        week = str(record.get("week"))
        if record.get("schema") != RECORD_SCHEMA:
            problems.append(f"{week}: not a weekly record")
            continue
        if record.get("round") != weekly.round_for(week):
            problems.append(f"{week}: round {record.get('round')} is not the week's")
        kept = cache.rounds.get(str(record.get("round")))
        if kept is None or not cache.holds(kept) or kept["randomness"] != record["randomness"]:
            problems.append(f"{week}: its randomness is not the round's as kept")
        elif not cache.signed(int(record["round"]), kept):
            problems.append(f"{week}: its round's signature is not the beacon's")
        if fetch is not None:
            again = weekly.fetch_round(int(record["round"]), fetch)
            if again["randomness"] != record["randomness"]:
                problems.append(f"{week}: the relays give the round other randomness")
        if record.get("generator") == weekly.generator_for(week):
            drawn = [one["id"] for one in weekly.generate(week, str(record["randomness"]))]
            if drawn != [s["id"] for s in record["report"]["scenarios"]]:
                problems.append(f"{week}: the scenarios are not the ones the week draws")
    return problems


def status(registry: Path, last: str) -> list[dict[str, Any]]:
    """Each week from the first to *last*: its status in the registry, or ``MISSING``."""
    kept = {str(r["week"]): r for r in records(registry)}
    return [
        {"week": w, "status": kept[w]["status"] if w in kept else "MISSING"}
        for w in weekly.weeks_until(last)
    ]


def beacon_time(round_number: int) -> str:
    """The instant a round was emitted, as UTC: a time no clock of ours is read for."""
    emitted = weekly.GENESIS + (round_number - 1) * weekly.PERIOD
    return datetime.fromtimestamp(emitted, tz=UTC).isoformat().replace("+00:00", "Z")
