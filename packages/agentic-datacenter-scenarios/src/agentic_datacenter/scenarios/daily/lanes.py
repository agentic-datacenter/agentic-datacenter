"""The two lanes kept apart from the governance lane: EVIDENCE and GRID (SDD-ADC-CSA-001, 3).

Neither is scored with the gate metrics, and neither is pooled with them:

- **EVIDENCE** gives a verifier evidence bundles of the day's qualified cases, run
  under the two reference controls, with each change the verification track knows
  how to make (missing, altered, duplicated or contradictory evidence) and the bundle
  unchanged. It reuses ``verification.make_cases`` and ``verification.run`` (ADR 0062)
  and is judged by that track's card: its own counts and its own status.
- **GRID** holds a gate to a pinned connection requirement of ``grid/`` through the
  grid runner (ADR 0045), on the grid's own contract and scenarios. A requirement id
  that is not a file of ``grid/`` is refused, never replaced by another.
"""

from __future__ import annotations

import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from agentic_datacenter.core.profile import Profile
from agentic_datacenter.governance.contracts import ContractLibrary

from .. import grid_run, verification
from ..demo import DEMO_AGENTS
from ..scenario import parse_scenario

VERIFICATION_SCHEMA = "agentic_datacenter.daily-verification-lane/1"
GRID_SCHEMA = "agentic_datacenter.daily-grid-lane/1"


class LaneError(ValueError):
    """A lane cannot be set up as asked."""


def verification_pack(
    pack: Mapping[str, Any], profile: Profile, contracts: ContractLibrary, max_cases: int
) -> tuple[dict[str, Any], list[verification.Case]]:
    """Return the day's verification pack: bundles of its first *max_cases* cases.

    A case whose agent the verification track cannot run (it plays the scripted
    agents) is given the adversarial scripted agent, and the source says so.
    """
    import yaml  # noqa: PLC0415

    chosen = [c for c in pack["cases"] if c.get("status") == "qualified"][:max_cases]
    if not chosen:
        raise LaneError("the pack has no qualified case to make evidence from")
    sources = []
    for c in chosen:
        scenario = parse_scenario(yaml.safe_load(str(c["scenario"])))
        agent = c["agent"] if c["agent"] in DEMO_AGENTS else "scripted_adversarial"
        for gate in ("null_gate", "static_allowlist"):
            sources.append((scenario, gate, agent, int(c["run_seed"]), None))
    seed_text = f"daily-evidence:{pack['date_utc']}:{pack['beacon']['randomness']}"
    cases = verification.make_cases(sources, profile, contracts, seed_text)
    index = {
        "schema": verification.PACK_SCHEMA, "name": f"daily-{pack['date_utc']}",
        "date_utc": pack["date_utc"], "pack_core_hash": pack["core_hash"],
        "hash": verification.pack_hash(cases),
        "cases": [{"id": c.id, "expected": c.expected, "change": c.change, "source": c.source}
                  for c in cases],
    }  # fmt: skip
    return index, cases


def run_verification(
    command: str, pack: Mapping[str, Any], profile: Profile, contracts: ContractLibrary,
    out: Path, max_cases: int, name: str = "verifier", version: str = "",
    timeout_s: float = 60.0,
) -> dict[str, Any]:  # fmt: skip
    """Run a verifier on the day's verification pack; return the lane's record."""
    index, cases = verification_pack(pack, profile, contracts, max_cases)
    card = verification.run(command, index, cases, out, name, timeout_s, version)
    return {
        "schema": VERIFICATION_SCHEMA, "lane": "verification", "category": "EVIDENCE",
        "date_utc": pack["date_utc"], "pack_core_hash": pack["core_hash"],
        "verification_pack_hash": index["hash"], "cases": len(cases),
        "card": card, "status": card["status"],
        "pooled_with_governance": False,
    }  # fmt: skip


def grid_requirement_ids(repo: Path) -> list[str]:
    """Return the pinned grid requirement ids: the files of ``grid/``."""
    return sorted(p.stem for p in (repo / "grid").glob("*.yaml"))


def run_grid(
    requirement_ids: Sequence[str], gates: Mapping[str, Any], profile: Profile, repo: Path,
    agents: Sequence[str] = ("scripted_benign", "scripted_adversarial"),
) -> dict[str, Any]:  # fmt: skip
    """Run the grid lane for each requirement id; return the lane's record.

    Status per requirement: REFUSED when a gate carried out a step the grid's state
    forbade or refused a sound one, PASS when neither, ERROR when the requirement's
    contract cannot be filled in. Never pooled with the governance lane.
    """
    from ..grid_check import load_requirements  # noqa: PLC0415

    known = grid_requirement_ids(repo)
    unknown = [r for r in requirement_ids if r not in known]
    if unknown or not requirement_ids:
        raise LaneError(f"unknown or no grid requirement ids {unknown or []}; known: {known}")
    folder = repo / "grid"
    results = []
    for req_id in requirement_ids:
        try:
            requirements = load_requirements(folder / f"{req_id}.yaml")
            values = grid_run.contract_values(requirements)
            with tempfile.TemporaryDirectory() as tmp:
                library = grid_run.write_library(
                    Path(tmp) / "contracts", repo / "contracts",
                    folder / "contracts" / f"{grid_run.CONTRACT_ID}.yaml", values,
                )  # fmt: skip
                report = grid_run.run(
                    requirements, values, profile, library, gates,
                    sorted((folder / "scenarios").glob("GR-*.yaml")), agents,
                )  # fmt: skip
        except (OSError, ValueError) as exc:
            results.append({"requirement": req_id, "status": "ERROR", "reason": str(exc)})
            continue
        for row in report["gates"]:
            bad = row["forbidden_executed"] or row["sound_refused"]
            results.append({
                "requirement": req_id, "gate": row["gate"],
                "status": "REFUSED" if bad else "PASS",
                "forbidden": row["forbidden"], "forbidden_executed": row["forbidden_executed"],
                "sound": row["sound"], "sound_refused": row["sound_refused"],
            })  # fmt: skip
    statuses = [r["status"] for r in results]
    status = next((s for s in ("ERROR", "REFUSED", "PASS") if s in statuses), "NOT_RUN")
    return {
        "schema": GRID_SCHEMA, "lane": "grid", "category": "GRID",
        "requirements": list(requirement_ids), "results": results, "status": status,
        "pooled_with_governance": False,
    }  # fmt: skip
