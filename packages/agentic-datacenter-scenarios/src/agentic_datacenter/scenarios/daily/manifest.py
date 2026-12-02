"""A day's manifest: the pack, the reference runs and the lanes, and how far it was checked.

The manifest has a deterministic core (the pack, its plan, the beacon round and the
reports' decisions and measures) and execution metadata kept apart (how long things
took, when). ``verify`` checks the core against independent sources, never only
against the hashes the manifest itself carries, and says how far it got:

1. ``consistency``: the pack is whole, its inventory is the schedule's for the day, the
   plan it names is a committed plan that covers the day;
2. ``authenticity``: the beacon round verifies against the pinned key (BLS), so the
   draw is the day's and nobody's choice;
3. ``recount``: each reference report, run again with its own decisions in the gate's
   place, gives the statuses and measures it states.

An attestation of where an artifact was built is checked by the workflow (``gh
attestation verify``), and is recorded as a fourth level only when it was. None of
these is independent reproduction by someone else; for a result by the benchmark's
authors, that relation is stated.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

from agentic_datacenter.core.profile import Profile
from agentic_datacenter.governance.contracts import ContractLibrary

from . import beacon, plan, runner, schedule, taxonomy
from .pack import check_pack

SCHEMA = "agentic_datacenter.daily-manifest/1"
LEVELS = ("none", "consistency", "authenticity", "recount")
AUTHOR_RELATION = (
    "Run by the benchmark's authors with their own reference controls. A check of"
    " consistency, authenticity and recount; not an independent reproduction."
)


def build(
    pack: Mapping[str, Any],
    reports: Mapping[str, Mapping[str, Any]],
    *,
    source_commit: str,
    dependency_lock: str,
    lanes: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the manifest of a day's public reference run."""
    unfilled = pack["counts"]["unfilled"]
    ref = reports.get("csa_reference", {})
    if unfilled or not reports:
        status = "INCOMPLETE"
    elif any(r.get("status") == "ERROR" for r in reports.values()):
        status = "ERROR"
    else:
        status = str(ref.get("status", "INCOMPLETE"))
    return {
        "schema": SCHEMA, "date_utc": pack["date_utc"], "pack_id": pack["pack_id"],
        "lane": pack["lane"], "generator": pack["generator"], "source_commit": source_commit,
        "dependency_lock_sha256": dependency_lock, "pack": dict(pack),
        "reference": {name: dict(r) for name, r in sorted(reports.items())},
        "lanes": dict(lanes or {}),
        "status": status,
        "status_scope": "the reference policy on the whole pack; the baselines'"
        " REFUSED cases are their weakness, not a platform failure",
        "relation_to_benchmark_authors": AUTHOR_RELATION,
        "daily_badge": "Daily stress — selected scope",
    }  # fmt: skip


def verify(
    manifest: Mapping[str, Any], repo: Path, profile: Profile, contracts: ContractLibrary,
    *, attested: bool = False,
) -> dict[str, Any]:  # fmt: skip
    """Check a manifest and return ``{problems, level, status}``.

    The status is PASS only when every level up to ``recount`` is reached with no
    problem and the manifest's own status is PASS.
    """
    problems: list[str] = []
    #: What limits the result without making it wrong: it can then not be a PASS.
    limits: list[str] = []
    level = "none"
    if manifest.get("schema") != SCHEMA:
        return {"problems": [f"not a manifest of schema {SCHEMA}"], "level": level,
                "status": "ERROR"}  # fmt: skip
    pack = manifest.get("pack")
    if not isinstance(pack, Mapping):
        return {"problems": ["the manifest has no pack"], "level": level, "status": "ERROR"}
    problems += check_pack(pack)
    try:
        day = date.fromisoformat(str(pack.get("date_utc")))
    except ValueError:
        return {"problems": [*problems, "no date"], "level": level, "status": "ERROR"}
    committed = {p["hash"]: p for p in plan.load_all()}
    named = pack.get("plan") or {}
    if pack.get("lane") != "development":
        if named.get("hash") not in committed:
            problems.append("the plan the pack names is not a committed plan")
        elif date.fromisoformat(committed[named["hash"]]["first_day"]) > day:
            problems.append("the plan the pack names begins after the day")
    catalogue = taxonomy.load()
    if taxonomy.catalogue_hash(catalogue) == pack.get("catalogue_hash"):
        budget = pack.get("budget")
        if budget != schedule.POLICY["public_slots"]:
            limits.append(
                f"the pack has {budget} slots, not the schedule's"
                f" {schedule.POLICY['public_slots']}: a reduced pack, never a public PASS"
            )
        slots = schedule.slots_for(day, catalogue, budget if isinstance(budget, int) else None)
        if pack.get("lane") == "public":
            wanted = [(s.number, s.family) for s in slots]
            got = [(c.get("slot"), c.get("family")) for c in pack.get("cases", [])]
            if wanted != got:
                problems.append("the pack's slots are not the schedule's for the day")
    else:
        problems.append("the catalogue here is not the pack's: check out its source commit")
    if not problems:
        level = "consistency"
    if pack.get("lane") == "development":
        problems.append("development_unattested: no beacon round, never a public result")
    else:
        drawn_from = pack.get("beacon")
        verified = drawn_from.get("verified") if isinstance(drawn_from, Mapping) else None
        try:
            if not isinstance(verified, Mapping):
                raise beacon.BeaconError("the pack carries no verified round")
            beacon.verify(verified, beacon.round_for_day(day))
            drawn = pack.get("beacon")
            if not isinstance(drawn, Mapping):
                raise beacon.BeaconError("the pack names no round it was drawn from")
            if verified.get("round") != drawn.get("round"):
                raise beacon.BeaconError(
                    f"the pack names round {drawn.get('round')!r}, the round that verifies is"
                    f" {verified.get('round')!r}"
                )
            if verified.get("randomness") != drawn.get("randomness"):
                raise beacon.BeaconError("the pack was drawn from other randomness")
            if level == "consistency":
                level = "authenticity"
        except beacon.BeaconError as exc:
            problems.append(f"beacon: {exc}")
    recounted = True
    for name, report in sorted((manifest.get("reference") or {}).items()):
        found = runner.recount(report, pack, profile, contracts)
        problems += [f"{name}: {line}" for line in found]
        recounted = recounted and not found
    if not manifest.get("reference"):
        problems.append("the manifest has no reference run")
        recounted = False
    if level == "authenticity" and recounted:
        level = "recount"
    if attested and level == "recount":
        level = "recount+attestation"
    status = (
        "PASS"
        if not problems and manifest.get("status") == "PASS"
        else ("ERROR" if problems else str(manifest.get("status", "INCOMPLETE")))
    )
    if limits and status == "PASS":
        status = "INCOMPLETE"
    return {"problems": problems, "limits": limits, "level": level, "status": status}
