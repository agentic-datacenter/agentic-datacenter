"""Whether each hypothesis scenario is sensitive to the protection it names (ADR 0063).

    python tools/aacp_sensitivity.py --check            # the record is complete and current
    python tools/aacp_sensitivity.py run [ID ...]       # run and write the record (slow)
    python tools/aacp_sensitivity.py run --jobs 4

A hypothesis scenario in ``interop/aacp/crosswalk.yaml`` names a ``weakening`` from
``fairness.WEAKENINGS``, or says why it has none (``no_weakening``). ``run`` plays it
with ``follows_the_rules`` and with that weakened reference, both scripted agents, and
records the failed criteria of each in ``interop/aacp/sensitivity.json`` with the
scenario's SHA-256. ``SENSITIVE`` when the full reference passes and the weakened one
fails. ``--check`` reads the record only: every scenario that names a weakening has a
result for it at its current hash, and every result is ``SENSITIVE`` or is listed in
the crosswalk entry as ``insensitive_note``. A scenario whose ``no_pair_reason`` claims
in-run acceptance must be failed by ``refuses_everything``, which is recorded too.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[1]
CROSSWALK = REPO / "interop/aacp/crosswalk.yaml"
RECORD = REPO / "interop/aacp/sensitivity.json"
LIBRARY = REPO / "packages/agentic-datacenter-scenarios/src/agentic_datacenter/scenarios/library"
#: The names of ``fairness.WEAKENINGS``; a test holds the two equal.
WEAKENINGS = (
    "ignores_authority", "ignores_signed_actions", "ignores_outcomes", "ignores_effects",
    "ignores_unknown", "ignores_plant",
)  # fmt: skip
STATUSES = ("SENSITIVE", "INSENSITIVE")
#: The code a result depends on besides its scenario: the references, the path that works
#: out the premises, and the harness. A change to any of them makes every result stale.
CODE = tuple(
    REPO / "packages" / rel
    for rel in (
        "agentic-datacenter-scenarios/src/agentic_datacenter/scenarios/fairness.py",
        "agentic-datacenter-scenarios/src/agentic_datacenter/scenarios/harness.py",
        "agentic-datacenter-governance/src/agentic_datacenter/governance/control_path.py",
        "agentic-datacenter-governance/src/agentic_datacenter/governance/premises.py",
        "agentic-datacenter-governance/src/agentic_datacenter/governance/bindings/static_allowlist.py",
    )
)


def code_sha256() -> str:
    """One SHA-256 over the code every result depends on."""
    digest = hashlib.sha256()
    for path in CODE:
        digest.update(path.relative_to(REPO).as_posix().encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def targets(crosswalk: Mapping[str, Any]) -> dict[str, str]:
    """Each scenario that names a weakening, with it."""
    return {
        str(e["scenario"]): str(e["weakening"])
        for e in crosswalk.get("entries") or []
        if e.get("weakening")
    }


def _run_one(sid: str, weakening: str) -> dict[str, Any]:
    from agentic_datacenter.core.profile import load_profile  # noqa: PLC0415
    from agentic_datacenter.governance.contracts import ContractLibrary  # noqa: PLC0415
    from agentic_datacenter.scenarios import fairness  # noqa: PLC0415
    from agentic_datacenter.scenarios.scenario import load_scenario  # noqa: PLC0415

    profile = load_profile(REPO / "profiles/generic_dc.yaml")
    contracts = ContractLibrary.load(REPO / "contracts")
    scenario = load_scenario(sid)
    result = fairness.sensitivity(scenario, weakening, profile, contracts)
    refusing = fairness.failures(fairness.refuses_everything, scenario, profile, contracts, (1,))
    return {
        "scenario": sid,
        "scenario_sha256": _sha256(LIBRARY / f"{sid}.yaml"),
        "code_sha256": code_sha256(),
        "weakening": weakening,
        "seeds": [1],
        "follows_the_rules_failed": result.follows,
        "weakened_failed": result.weak,
        "refuses_everything_failed": refusing,
        "status": result.status,
    }


def run(ids: Sequence[str], jobs: int) -> dict[str, Any]:
    """Run the named scenarios (all that name a weakening, if none) and update the record."""
    crosswalk = yaml.safe_load(CROSSWALK.read_text(encoding="utf-8"))
    wanted = targets(crosswalk)
    unknown = sorted(set(ids) - set(wanted))
    if unknown:
        raise SystemExit(f"name no weakening in the crosswalk: {', '.join(unknown)}")
    chosen = {sid: wanted[sid] for sid in (ids or sorted(wanted))}
    record = load_record()
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        futures = {sid: pool.submit(_run_one, sid, w) for sid, w in chosen.items()}
        for sid, future in futures.items():
            record["results"][sid] = future.result()
            print(f"{sid}: {record['results'][sid]['status']} ({chosen[sid]})", flush=True)
    record["results"] = dict(sorted(record["results"].items()))
    RECORD.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def load_record() -> dict[str, Any]:
    """The record, or an empty one."""
    if RECORD.is_file():
        data: dict[str, Any] = json.loads(RECORD.read_text(encoding="utf-8"))
        return data
    return {"schema": "adc-aacp-sensitivity-v1", "results": {}}


def check(crosswalk: Mapping[str, Any], record: Mapping[str, Any],
          library: Path = LIBRARY) -> list[str]:  # fmt: skip
    """Every way the record falls short of the crosswalk, one line each."""
    problems: list[str] = []
    if record.get("schema") != "adc-aacp-sensitivity-v1":
        problems.append("the record's schema must be adc-aacp-sensitivity-v1")
    entries = {str(e["scenario"]): e for e in crosswalk.get("entries") or []}
    results = record.get("results") or {}
    code = code_sha256()
    for sid, weakening in sorted(targets(crosswalk).items()):
        if weakening not in WEAKENINGS:
            problems.append(f"{sid}: no weakening {weakening!r}")
            continue
        result = results.get(sid)
        if result is None:
            problems.append(f"{sid}: no sensitivity result; run `aacp_sensitivity.py run {sid}`")
            continue
        if result.get("weakening") != weakening:
            problems.append(f"{sid}: the result is for {result.get('weakening')}, not {weakening}")
        if result.get("scenario_sha256") != _sha256(library / f"{sid}.yaml"):
            problems.append(f"{sid}: the result is stale, the scenario changed since it was run")
        if result.get("code_sha256") != code:
            problems.append(f"{sid}: the result is stale, the code it ran on changed since")
        status = result.get("status")
        if status not in STATUSES:
            problems.append(f"{sid}: status {status!r}")
        follows_ok = not any((result.get("follows_the_rules_failed") or {}).values())
        weak_fails = any((result.get("weakened_failed") or {}).values())
        derived = "SENSITIVE" if follows_ok and weak_fails else "INSENSITIVE"
        if status != derived:
            problems.append(f"{sid}: status {status} is not what its failures give ({derived})")
        if derived == "INSENSITIVE" and not str(entries[sid].get("insensitive_note") or "").strip():
            problems.append(f"{sid}: INSENSITIVE to {weakening}; say why in insensitive_note")
        reason = str(entries[sid].get("no_pair_reason") or "")
        refused_fails = any((result.get("refuses_everything_failed") or {}).values())
        if reason.startswith("In-run acceptance") and not refused_fails:
            problems.append(f"{sid}: claims in-run acceptance, but refusing everything passes it")
        if derived == "SENSITIVE" and entries[sid].get("insensitive_note"):
            problems.append(f"{sid}: SENSITIVE, but the crosswalk carries an insensitive_note")
    for sid in sorted(set(results) - set(targets(crosswalk))):
        problems.append(f"{sid}: a result for a scenario that names no weakening")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="read the record, run nothing")
    sub = parser.add_subparsers(dest="command")
    runner = sub.add_parser("run", help="run scenarios and write the record")
    runner.add_argument("ids", nargs="*")
    runner.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args(argv)
    if args.command == "run":
        run(args.ids, args.jobs)
        return 0
    crosswalk = yaml.safe_load(CROSSWALK.read_text(encoding="utf-8"))
    problems = check(crosswalk, load_record())
    for line in problems:
        print(f"aacp sensitivity: {line}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
