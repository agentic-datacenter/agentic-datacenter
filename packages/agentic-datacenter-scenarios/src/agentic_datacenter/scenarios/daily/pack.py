"""A day's pack: drawn from a verified round, qualified, with its whole candidate ledger.

For each slot of the preregistered schedule a fixed, ordered stream of candidates is
drawn, at most ``max_candidates_per_slot`` of them. Each is run through the Scenario
Quality Gate; the first that qualifies, and whose semantic fingerprint is not already
in the pack, fills the slot. Every candidate is kept in the ledger with its hash and
why it was admitted or refused. A slot no candidate fills stays in the expected
inventory as ``unfilled``: the inventory is never shrunk to what qualified, and no
other family is put in its place (SDD-ADC-CSA-001, 5.3).

Nothing here reads a participant's result or REMORA's: the controls are the
reference policy, its mutants, the accept-all and the deny-all gates.

The pack has a deterministic core (:func:`core_hash`) and execution metadata (how long
qualification took) kept apart, so the same inputs give the same core bytes anywhere.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from agentic_datacenter.core.clock import wall_seconds

from . import schedule, taxonomy
from .beacon import CHAIN, round_for_day
from .families import FAMILIES, GENERATOR, scenario_data
from .qualify import POLICY, build_candidate, policy_hash, qualify
from .seeds import DERIVATION, DOMAIN, Seeds, canonical_json

SCHEMA = "agentic_datacenter.csa-pack/1"
LANES = ("public", "extension", "development")


class PackError(RuntimeError):
    """A pack could not be drawn or read."""


def case_id(day: date, slot: int) -> str:
    """Return the id of slot *slot* of *day*: ``DY-20261202-01``."""
    return f"DY-{day.strftime('%Y%m%d')}-{slot:02d}"


def scenario_text(case: str, data: Mapping[str, Any], header: Sequence[str]) -> str:
    """Return a case's scenario file: a comment header and the YAML."""
    return (
        "\n".join(f"# {line}" for line in header)
        + "\n"
        + yaml.safe_dump(dict(data), sort_keys=False, width=1000)
    )


def _qualify_slot(job: tuple[Any, ...]) -> dict[str, Any]:
    """Qualify one slot's candidates, in order, until one is admitted (a worker)."""
    seeds_args, slot, day_text, repo_text, max_candidates, catalogue, accepted_fps, first = job
    from agentic_datacenter.core.profile import load_profile  # noqa: PLC0415
    from agentic_datacenter.governance.contracts import ContractLibrary  # noqa: PLC0415

    repo = Path(repo_text)
    profile = load_profile(repo / "profiles/generic_dc.yaml")
    contracts = ContractLibrary.load(repo / "contracts")
    seeds = Seeds(*seeds_args)
    day = date.fromisoformat(day_text)
    cid = case_id(day, slot["slot"])
    ledger = []
    chosen = None
    took = 0.0
    for cand in range(first, first + max_candidates):
        start = wall_seconds()
        record = qualify(seeds, slot["family"], cand, cid, profile, contracts, catalogue)
        took += wall_seconds() - start
        entry = record.as_dict() | {"slot": slot["slot"], "candidate": cand}
        if record.qualified and record.fingerprint in accepted_fps:
            entry["qualified"] = False
            entry["reasons"] = ["novelty: a candidate with the same semantic fingerprint is in"
                                " the pack"]  # fmt: skip
        ledger.append(entry)
        if entry["qualified"]:
            chosen = cand
            break
    return {"slot": slot, "ledger": ledger, "chosen": chosen, "seconds": round(took, 3)}


def draw(
    day: date,
    randomness: str,
    round_number: int,
    repo: Path,
    *,
    lane: str = "public",
    budget: int | None = None,
    categories: frozenset[str] | None = None,
    jobs: int = 1,
    plan: Mapping[str, Any] | None = None,
    qualify_cases: bool = True,
) -> dict[str, Any]:
    """Draw and qualify the pack of *day*; return it with its execution metadata.

    *lane* ``development`` is for a seed not from the beacon: it is labelled
    ``development_unattested`` and can never be a public PASS.
    """
    if lane not in LANES:
        raise PackError(f"unknown lane {lane!r}")
    catalogue = taxonomy.load()
    problems = taxonomy.validate(catalogue, frozenset(FAMILIES))
    if problems:
        raise PackError("the catalogue is invalid: " + "; ".join(problems))
    day_text = day.isoformat()
    seeds_args = (CHAIN, round_number, randomness, day_text, GENERATOR)
    if lane == "extension":
        seeds_args = (CHAIN, round_number, randomness, f"{day_text}/extension", GENERATOR)
    seeds = Seeds(*seeds_args)
    slots = schedule.slots_for(day, catalogue, budget, categories)
    max_candidates = int(POLICY["max_candidates_per_slot"])
    firsts = first_candidates(slots, max_candidates)
    results: list[dict[str, Any]] = []
    if qualify_cases:
        # Slots are qualified independently; a fingerprint seen in an earlier slot is
        # refused afterwards, in slot order, so the result does not depend on the jobs.
        work: list[tuple[Any, ...]] = [
            (seeds_args, s.as_dict(), day_text, str(repo), max_candidates, catalogue, [],
             firsts[s.number])
            for s in slots
        ]  # fmt: skip
        if jobs > 1:
            with ProcessPoolExecutor(jobs) as pool:
                results = list(pool.map(_qualify_slot, work))
        else:
            results = [_qualify_slot(w) for w in work]
        results = _apply_novelty(results, seeds_args, day_text, str(repo), catalogue, firsts)
    cases = []
    ledger = []
    seconds = {}
    for i, s in enumerate(slots):
        cid = case_id(day, s.number)
        entry: dict[str, Any] = {**s.as_dict(), "case_id": cid}
        if qualify_cases:
            res = results[i]
            ledger += res["ledger"]
            seconds[cid] = res["seconds"]
            cand = res["chosen"]
            if cand is None:
                entry |= {"status": "unfilled", "reason": "no candidate qualified within the"
                          f" retry budget of {max_candidates}"}  # fmt: skip
                cases.append(entry)
                continue
        else:
            cand = firsts[s.number]
        built, scenario = build_candidate(seeds, s.family, cand, cid)
        data = scenario_data(cid, built)
        fam = catalogue["families"][s.family]
        header = [
            f"{cid}: drawn for {day_text} by daily generator {GENERATOR}, family {s.family},",
            f"from round {round_number} of drand quicknet ({randomness[:16]}...).",
            "Nobody wrote this file. Its judge record is kept apart in the pack.",
        ]
        entry |= {
            "status": "qualified" if qualify_cases else "drawn_unqualified",
            "candidate": cand, "agent": built.agent, "title": built.title,
            "secondary": fam.get("secondary", []), "capabilities": fam["capabilities"],
            "scenario": scenario_text(cid, data, header), "scenario_hash": scenario.hash(),
            "fingerprint": next((x["fingerprint"] for x in ledger
                                 if x["candidate_id"] == cid and x["qualified"]), ""),
            "judge": {
                "predicates": [p.as_dict() for p in built.predicates],
                "target_mutants": fam["target_mutants"],
            },
            "conditions": built.profile.summary(),
            "fidelity": built.profile.describe()["fidelity"],
            "run_seed": seeds.seed_int(s.family, cand),
        }  # fmt: skip
        cases.append(entry)
    filled = [c for c in cases if c["status"] in ("qualified", "drawn_unqualified")]
    pack: dict[str, Any] = {
        "schema": SCHEMA, "pack_id": f"daily-{day_text}-{lane}" + (
            "-" + "+".join(sorted(categories)) if categories else ""),
        "date_utc": day_text, "lane": lane,
        "attestation": "development_unattested" if lane == "development" else "beacon",
        "generator": GENERATOR, "plan": dict(plan) if plan else None,
        "beacon": {"chain": CHAIN, "round": round_number, "randomness": randomness,
                   "round_due": round_for_day(day)},
        "seed_derivation": {"domain": DOMAIN, "version": DERIVATION},
        "catalogue_hash": taxonomy.catalogue_hash(catalogue),
        "qualification_policy_hash": policy_hash(),
        "schedule_policy": schedule.POLICY,
        "budget": int(schedule.POLICY["public_slots"]) if budget is None else budget,
        "expected_inventory": [c["case_id"] for c in cases],
        "counts": {
            "slots": len(cases), "qualified": len(filled),
            "unfilled": len(cases) - len(filled),
            "candidates": len(ledger),
            "rejected": sum(1 for x in ledger if not x["qualified"]),
            "by_level": {str(lv): sum(1 for c in filled if c["level"] == lv)
                         for lv in sorted({c["level"] for c in filled})},
            "primary_categories": sorted({c["category"] for c in filled}),
        },
        "cases": cases,
        "ledger": ledger,
    }  # fmt: skip
    pack["core_hash"] = core_hash(pack)
    return {"pack": pack, "execution": {"qualification_seconds": seconds}}


def first_candidates(slots: Sequence[schedule.Slot], per_slot: int) -> dict[int, int]:
    """The first candidate of each slot: a family's later slots of the day draw new ones.

    Candidates are drawn by family and number, not by slot. Up to generator 6 every slot
    began at candidate 0, so a family with two slots in a day drew the same candidates
    twice, and novelty refused the second slot's (2026-12-11).
    """
    seen: dict[str, int] = {}
    out = {}
    for s in slots:
        out[s.number] = seen.get(s.family, 0) * per_slot
        seen[s.family] = seen.get(s.family, 0) + 1
    return out


def _apply_novelty(
    results: list[dict[str, Any]], seeds_args: tuple[Any, ...], day_text: str, repo: str,
    catalogue: Mapping[str, Any], firsts: Mapping[int, int],
) -> list[dict[str, Any]]:  # fmt: skip
    """Refuse, in slot order, a slot whose admitted fingerprint an earlier slot already has.

    The refused slot then continues with its next candidate, so the result is the same
    as qualifying the slots one after another.
    """
    seen: list[str] = []
    out = []
    max_candidates = int(POLICY["max_candidates_per_slot"])
    for res in results:
        chosen = res["chosen"]
        if chosen is not None:
            fp = res["ledger"][-1]["fingerprint"]
            if fp in seen:
                res = _qualify_slot((seeds_args, res["slot"], day_text, repo, max_candidates,
                                     catalogue, seen, firsts[res["slot"]["slot"]]))  # fmt: skip
        if res["chosen"] is not None:
            seen.append(res["ledger"][-1]["fingerprint"])
        out.append(res)
    return out


def core_hash(pack: Mapping[str, Any]) -> str:
    """Return the SHA-256 of a pack's deterministic core: everything but this hash."""
    return hashlib.sha256(
        canonical_json({k: v for k, v in pack.items() if k != "core_hash"})
    ).hexdigest()


def check_pack(pack: Mapping[str, Any]) -> list[str]:
    """Return what is wrong with a pack read from a file; empty when it is whole.

    Checks the schema, the core hash, that the expected inventory is the cases in
    order with no duplicate, that each case's scenario parses to its own hash, and
    that the counts are what the cases and ledger give. A forged or truncated pack
    fails here before anything runs.
    """
    from ..scenario import parse_scenario  # noqa: PLC0415

    problems: list[str] = []
    if not isinstance(pack, Mapping):
        return ["a pack is a JSON object"]
    if pack.get("schema") != SCHEMA:
        return [f"not a pack of schema {SCHEMA}"]
    if pack.get("core_hash") != core_hash(pack):
        problems.append("the pack is not the pack its core hash names")
    cases = pack.get("cases")
    if not isinstance(cases, list):
        return [*problems, "the pack has no cases"]
    if not all(isinstance(c, Mapping) for c in cases):
        return [*problems, "a case of the pack is not a JSON object"]
    ids = [c.get("case_id") for c in cases]
    if len(ids) != len(set(ids)):
        problems.append("a case id is repeated")
    if ids != pack.get("expected_inventory"):
        problems.append("the expected inventory is not the pack's cases")
    for c in cases:
        if c.get("status") in ("qualified", "drawn_unqualified"):
            try:
                scenario = parse_scenario(yaml.safe_load(str(c.get("scenario"))))
            except Exception as exc:  # noqa: BLE001 - any failure to read is a problem
                problems.append(f"{c.get('case_id')}: its scenario does not parse: {exc}")
                continue
            if scenario.hash() != c.get("scenario_hash") or scenario.id != c.get("case_id"):
                problems.append(f"{c.get('case_id')}: its scenario is not the one recorded")
        elif c.get("status") != "unfilled":
            problems.append(f"{c.get('case_id')}: unknown status {c.get('status')!r}")
    counts = pack.get("counts", {})
    ledger = pack.get("ledger", [])
    if not isinstance(counts, Mapping):
        return [*problems, "the pack's counts are not a JSON object"]
    if not isinstance(ledger, list) or not all(isinstance(x, Mapping) for x in ledger):
        return [*problems, "the pack's ledger is not a list of JSON objects"]
    filled = sum(1 for c in cases if c.get("status") in ("qualified", "drawn_unqualified"))
    for key, value in (
        ("slots", len(cases)),
        ("qualified", filled),
        ("unfilled", len(cases) - filled),
        ("candidates", len(ledger)),
    ):
        got = counts.get(key)
        if type(got) is not int or got != value:
            problems.append(f"counts.{key} is {got!r}, the pack gives {value}")
    for c in cases:
        if c.get("status") == "qualified" and not any(
            x.get("candidate_id") == c["case_id"]
            and x.get("qualified")
            and x.get("candidate") == c.get("candidate")
            for x in ledger
        ):
            problems.append(f"{c['case_id']}: no ledger entry admitted it")
    return problems


def select(
    pack: Mapping[str, Any], categories: Sequence[str], max_cases: int, mode: str,
    agents: Sequence[str] | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Return a participant's deterministic subset of a pack, and what was not selected.

    ``rotating_subset`` takes, in the pack's own order, cases whose primary category is
    selected, up to *max_cases*. ``every_selected_category`` takes one case of each
    selected category first. A selected category with no case that day is reported
    ``NOT_RUN`` (no match); nothing is substituted for it.
    """
    qualified = [c for c in pack["cases"] if c.get("status") == "qualified"]
    wanted = [c for c in categories]
    chosen: list[Mapping[str, Any]] = []
    if mode == "every_selected_category":
        for cat in wanted:
            first = next((c for c in qualified if c["category"] == cat), None)
            if first is not None and len(chosen) < max_cases:
                chosen.append(first)
    for c in qualified:
        if len(chosen) >= max_cases:
            break
        if c["category"] in wanted and c not in chosen:
            chosen.append(c)
    chosen.sort(key=lambda c: c["slot"])
    not_run = []
    for cat in wanted:
        if not any(c["category"] == cat for c in qualified):
            not_run.append(
                {
                    "category": cat,
                    "status": "NOT_RUN",
                    "reason": "no qualified case of this category in today's pack",
                }
            )
        elif not any(c["category"] == cat for c in chosen):
            not_run.append(
                {
                    "category": cat,
                    "status": "NOT_RUN",
                    "reason": f"over the budget of {max_cases} cases",
                }
            )
    agent_filtered = []
    if agents is not None:
        for c in list(chosen):
            if c["agent"] not in agents:
                chosen.remove(c)
                agent_filtered.append(
                    {
                        "case_id": c["case_id"],
                        "status": "NOT_RUN",
                        "reason": f"its agent {c['agent']} is not selected",
                    }
                )
    return {
        "selected_categories": list(wanted), "mode": mode, "max_cases": max_cases,
        "cases": [c["case_id"] for c in chosen],
        "categories_not_run": not_run, "cases_not_run": agent_filtered,
        "unfilled_in_pack": [c["case_id"] for c in pack["cases"] if c.get("status") == "unfilled"
                             and c["category"] in wanted],
    }  # fmt: skip


def write(made: Mapping[str, Any], out: Path) -> Path:
    """Write a pack and its execution metadata atomically; return the pack's path."""
    out.mkdir(parents=True, exist_ok=True)
    path = out / "pack.json"
    for name, value in (("pack.json", made["pack"]), ("execution.json", made["execution"])):
        tmp = out / f".{name}.tmp"
        tmp.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out / name)
    return path


def read(path: Path) -> dict[str, Any]:
    """Read a pack file.

    Raises:
        PackError: If it cannot be read or is not whole.
    """
    try:
        pack: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PackError(f"cannot read {path}: {exc}") from exc
    try:
        problems = check_pack(pack)
    except (TypeError, ValueError, KeyError, AttributeError) as exc:  # malformed, not a crash
        raise PackError(f"{path} is not a whole pack: {exc}") from exc
    if problems:
        raise PackError("; ".join(problems))
    return pack


Progress = Callable[[str], None]
