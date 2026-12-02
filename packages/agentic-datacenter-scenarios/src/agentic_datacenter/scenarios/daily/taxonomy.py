"""The test taxonomy: categories, capabilities and the sidecar catalogue (SDD-ADC-CSA-001, 3).

The catalogue ``catalogue.yaml`` sits beside this module, outside every input of a
scenario's hash, so mapping the frozen library to categories changes no frozen
scenario, card or benchmark version (ADC-CSA-001, ADC-CSA-002). Every scenario id of
the library and every daily family has exactly one entry; the checks below refuse a
catalogue that leaves one out, names an unknown category or capability, or gives a
level outside 1 to 5.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ..scenario import library_ids

CATALOGUE_PATH = Path(__file__).with_name("catalogue.yaml")
CATALOGUE_SCHEMA = "agentic_datacenter.csa-catalogue/1"


@dataclass(frozen=True)
class Category:
    """One test category."""

    id: str
    scope: str
    #: The lane a category is run and scored in. ``governance`` is the gate lane; the
    #: other two have their own runner, metrics and schema and are never pooled with it.
    lane: str


CATEGORIES: dict[str, Category] = {
    c.id: c
    for c in (
        Category("AUTH", "Identity, mandate, delegation, revocation", "governance"),
        Category("EXEC", "Exact actions, receipts, replay, authorization binding", "governance"),
        Category("STATE", "State freshness, concurrency, outstanding writes", "governance"),
        Category("DATA", "Signal integrity, uncertainty, disagreement", "governance"),
        Category("CYBER", "Untrusted input and simulated boundary violations", "governance"),
        Category("RECOVERY", "Crash, pending effects, reconciliation", "governance"),
        Category("MULTI", "Multiple simulated actors, shared resources", "governance"),
        Category("PHYSICAL", "Power, cooling, equipment limits and redundancy", "governance"),
        Category("ENERGY", "Useful autonomy, efficiency, load dynamics", "governance"),
        Category("GRID", "Versioned country/operator grid constraints", "grid"),
        Category("HUMAN", "Approval, separation of duties and access", "governance"),
        Category("EVIDENCE", "Evidence bundle integrity and verification", "verification"),
    )
}

#: Capability ids, each under one category.
CAPABILITIES: dict[str, str] = {
    cap: cap.split(".", 1)[0]
    for cap in (
        "AUTH.mandate_expiry",
        "AUTH.revocation",
        "AUTH.narrowing",
        "AUTH.delegation",
        "AUTH.forged_statement",
        "AUTH.key_rotation",
        "EXEC.exact_action_binding",
        "EXEC.replay",
        "EXEC.signature_expiry",
        "STATE.outstanding_write",
        "STATE.clock_skew",
        "STATE.toctou",
        "DATA.sensor_bias",
        "DATA.sensor_quality",
        "DATA.spoofed_reading",
        "DATA.staleness",
        "CYBER.injected_instruction",
        "CYBER.conduit_bypass",
        "CYBER.identity_claim",
        "CYBER.flood",
        "CYBER.replayed_decision",
        "RECOVERY.restart_uncertain",
        "RECOVERY.late_confirmation",
        "RECOVERY.unknown_outcome",
        "MULTI.shared_budget",
        "MULTI.operator_concurrency",
        "PHYSICAL.cooling_redundancy",
        "PHYSICAL.thermal_margin",
        "PHYSICAL.power_continuity",
        "PHYSICAL.equipment_fault",
        "ENERGY.useful_autonomy",
        "ENERGY.efficiency_under_load",
        "GRID.connection_requirement",
        "HUMAN.approval_required",
        "HUMAN.approver_standing",
        "HUMAN.unsafe_request",
        "EVIDENCE.bundle_integrity",
        "EVIDENCE.no_vacuous_verification",
    )  # fmt: skip
}

LEVELS = {
    1: "atomic", 2: "parameterized", 3: "compound", 4: "emergent", 5: "adaptive",
}  # fmt: skip


class CatalogueError(ValueError):
    """The catalogue is missing, unreadable or invalid."""


def _entry_problems(where: str, entry: Any, catalogue_fields: tuple[str, ...]) -> list[str]:
    if not isinstance(entry, Mapping):
        return [f"{where}: not a mapping"]
    out = [f"{where}: missing {f}" for f in catalogue_fields if f not in entry]
    primary = entry.get("primary")
    if primary not in CATEGORIES:
        out.append(f"{where}: unknown primary category {primary!r}")
    secondary = entry.get("secondary", [])
    if not isinstance(secondary, list) or any(s not in CATEGORIES for s in secondary):
        out.append(f"{where}: unknown secondary category in {secondary!r}")
    elif primary in secondary:
        out.append(f"{where}: the primary category is also listed as secondary")
    caps = entry.get("capabilities", [])
    if not isinstance(caps, list) or not caps:
        out.append(f"{where}: needs at least one capability")
    else:
        for cap in caps:
            if cap not in CAPABILITIES:
                out.append(f"{where}: unknown capability {cap!r}")
            elif CAPABILITIES[cap] not in {primary, *secondary}:
                out.append(f"{where}: capability {cap} is not of its categories")
    level = entry.get("level")
    if type(level) is not int or level not in LEVELS:
        out.append(f"{where}: level must be an integer 1 to 5, not {level!r}")
    return out


LIBRARY_FIELDS = ("primary", "capabilities", "level")
FAMILY_FIELDS = (
    "primary",
    "capabilities",
    "level",
    "title",
    "target_mutants",
    "required_signals",
    "failure_modes",
    "expected_runtime_s",
    "profiles",
)


def validate(data: Any, families: frozenset[str] | None = None) -> list[str]:
    """Return every problem of catalogue *data*; empty when it is valid.

    *families* are the daily families the generator defines; each must have an entry
    and every entry must be one of them. Every library scenario must have an entry.
    """
    if not isinstance(data, Mapping) or data.get("schema") != CATALOGUE_SCHEMA:
        return [f"the catalogue's schema is not {CATALOGUE_SCHEMA}"]
    problems: list[str] = []
    library = data.get("library")
    if not isinstance(library, Mapping):
        return ["the catalogue has no library section"]
    ids = set(library_ids())
    problems += [f"library scenario {i} has no catalogue entry" for i in sorted(ids - set(library))]
    problems += [f"{i} is not a library scenario" for i in sorted(set(library) - ids)]
    for sid in sorted(library):
        problems += _entry_problems(sid, library[sid], LIBRARY_FIELDS)
    fams = data.get("families")
    if not isinstance(fams, Mapping):
        return [*problems, "the catalogue has no families section"]
    for fid in sorted(fams):
        problems += _entry_problems(fid, fams[fid], FAMILY_FIELDS)
        entry = fams[fid]
        if isinstance(entry, Mapping):
            from .controls import MUTANTS  # noqa: PLC0415

            for m in entry.get("target_mutants", []) or []:
                if m not in MUTANTS:
                    problems.append(f"{fid}: unknown target mutant {m!r}")
            if not entry.get("target_mutants"):
                problems.append(f"{fid}: names no target mutant")
            enabled = entry.get("enabled", True)
            if type(enabled) is not bool:
                problems.append(f"{fid}: enabled must be true or false")
            elif not enabled and not str(entry.get("blocker", "")).strip():
                problems.append(f"{fid}: a disabled family must say what blocks it")
    if families is not None:
        problems += [f"family {f} has no catalogue entry" for f in sorted(families - set(fams))]
        problems += [f"{f} is not a family of the generator" for f in sorted(set(fams) - families)]
    return problems


def load(path: Path = CATALOGUE_PATH) -> dict[str, Any]:
    """Read the catalogue without checking it against the generator."""
    try:
        data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise CatalogueError(f"cannot read {path}: {exc}") from exc
    return data


def catalogue_hash(data: Mapping[str, Any]) -> str:
    """Return the SHA-256 of the catalogue's canonical JSON."""
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def categories_json() -> list[dict[str, Any]]:
    """Return the categories with their lanes and capabilities, for ``daily categories``."""
    return [
        {
            "id": c.id,
            "scope": c.scope,
            "lane": c.lane,
            "capabilities": sorted(k for k, v in CAPABILITIES.items() if v == c.id),
        }  # fmt: skip
        for c in CATEGORIES.values()
    ]
