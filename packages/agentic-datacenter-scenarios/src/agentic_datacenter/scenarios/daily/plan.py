"""The daily plan: every input of the generator, committed before the day's beacon round.

A plan file ``plans/generator-<n>.json`` names a generator version, the first UTC day
it draws, and the SHA-256 of each input that decides what is drawn and how it is
qualified: the generator's own sources, the family catalogue, the contracts, the
plant profile, the qualification policy, the coverage schedule and the locked
versions of the third-party packages the generator runs on. A day is drawn by the
newest plan whose first day is not after it.

Before anything is drawn for a day, the inputs are hashed again here and compared
with the plan. If any differs, nothing is drawn: code changed after the plan was
committed, and a delayed run must not pick up code written once the randomness was
known. A new generator version is a new plan, with a first day after the commit that
last changes it (``tools/daily.py plan-check`` reads that commit's date from git).

Of the lock file only the generator's own runtime dependencies are pinned: the
packages ``agentic-datacenter-scenarios`` and its ``beacon`` extra need, followed
through the workspace. REMORA (``remora-assurance``) and its binding
(``agentic-datacenter-remora``) are never followed, so a REMORA pin bump is not a
change of the generator; nor is a test or documentation tool.

The plan pins inputs by content, not a git commit. The manifest of each day records
the source commit it ran at, so a historical day is drawn again at that commit. Days
are drawn by the tree at hand: a day whose plan that tree no longer matches is not
drawn at an older commit, but recorded as INCOMPLETE with the reason.
"""

from __future__ import annotations

import hashlib
import json
import tomllib
from datetime import date
from pathlib import Path
from typing import Any

from .seeds import canonical_json

SCHEMA = "agentic_datacenter.csa-plan/1"
PLANS = Path(__file__).with_name("plans")
PACKAGE = Path(__file__).resolve().parents[1]
#: The generator's own sources, relative to the scenarios package: what it draws with.
SOURCES = (
    "daily/__init__.py", "daily/agent.py", "daily/beacon.py", "daily/conditions.py",
    "daily/controls.py", "daily/families.py", "daily/oracle.py", "daily/plan.py",
    "daily/qualify.py", "daily/schedule.py", "daily/seeds.py", "daily/taxonomy.py",
    "daily/pack.py", "daily/catalogue.yaml", "weekly.py", "scenario.py", "agents.py",
)  # fmt: skip


#: The distribution whose runtime dependencies the plan pins, with the extras it draws with.
GENERATOR_DISTRIBUTION = ("agentic-datacenter-scenarios", ("beacon",))
#: Never followed: REMORA is a benchmark author's system, not the generator's.
NOT_THE_GENERATOR = frozenset({"remora-assurance", "agentic-datacenter-remora"})


class PlanError(RuntimeError):
    """No plan covers a day, or the code is not the code its plan committed to."""


def _sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha_tree(folder: Path, pattern: str) -> str:
    digest = hashlib.sha256()
    for path in sorted(folder.glob(pattern)):
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def runtime_dependencies(lock_text: str) -> dict[str, list[dict[str, Any]]]:
    """Return the lock entries of the third-party packages the generator runs on, by name.

    Followed from :data:`GENERATOR_DISTRIBUTION` through every dependency and the
    extras asked for, never into :data:`NOT_THE_GENERATOR`. Workspace members are
    followed but not returned: their code is in the tree, not in the lock.
    """
    lock = tomllib.loads(lock_text)
    by_name: dict[str, list[dict[str, Any]]] = {}
    for entry in lock.get("package", []):
        by_name.setdefault(str(entry["name"]), []).append(entry)
    seen: set[tuple[str, tuple[str, ...]]] = set()
    todo = [GENERATOR_DISTRIBUTION]
    while todo:
        name, extras = todo.pop()
        if (name, extras) in seen or name in NOT_THE_GENERATOR:
            continue
        seen.add((name, extras))
        for entry in by_name.get(name, []):
            deps = list(entry.get("dependencies", []))
            for extra in extras:
                deps += entry.get("optional-dependencies", {}).get(extra, [])
            todo += [(str(d["name"]), tuple(sorted(d.get("extra", [])))) for d in deps]
    out: dict[str, list[dict[str, Any]]] = {}
    for name in sorted({n for n, _ in seen}):
        entries = [
            {"name": e["name"], "version": e.get("version"), "source": e.get("source")}
            for e in by_name.get(name, [])
            if not {"editable", "virtual", "directory"} & set(e.get("source", {}))
        ]
        if entries:
            out[name] = sorted(entries, key=lambda e: str(e["version"]))
    return out


def inputs(repo: Path) -> dict[str, str]:
    """Return the SHA-256 of every input the plan pins, as this tree has them."""
    from . import qualify, schedule  # noqa: PLC0415

    sources = hashlib.sha256()
    for name in SOURCES:
        sources.update(name.encode() + b"\0" + (PACKAGE / name).read_bytes() + b"\0")
    return {
        "generator_sources": sources.hexdigest(),
        "catalogue": _sha_file(PACKAGE / "daily/catalogue.yaml"),
        "contracts": _sha_tree(repo / "contracts", "*.yaml"),
        "profile": _sha_file(repo / "profiles/generic_dc.yaml"),
        "qualification_policy": qualify.policy_hash(),
        "schedule_policy": hashlib.sha256(canonical_json(schedule.POLICY)).hexdigest(),
        "runtime_dependencies": hashlib.sha256(
            canonical_json(runtime_dependencies((repo / "uv.lock").read_text(encoding="utf-8")))
        ).hexdigest(),
    }


def plan_hash(plan: dict[str, Any]) -> str:
    """Return the hash of a plan: of everything in it but the hash."""
    return hashlib.sha256(
        canonical_json({k: v for k, v in plan.items() if k != "hash"})
    ).hexdigest()


def make(generator: int, first_day: str, committed_on: str, repo: Path) -> dict[str, Any]:
    """Return a new plan for *generator* from *first_day*, made on *committed_on*.

    Raises:
        PlanError: If the first day is not after the day the plan is made.
    """
    if date.fromisoformat(first_day) <= date.fromisoformat(committed_on):
        raise PlanError("a plan's first day must be after the day it is committed")
    plan: dict[str, Any] = {
        "schema": SCHEMA, "generator": generator, "first_day": first_day,
        "committed_on": committed_on, "inputs": inputs(repo),
    }  # fmt: skip
    plan["hash"] = plan_hash(plan)
    return plan


def load_all(folder: Path | None = None) -> list[dict[str, Any]]:
    """Return every committed plan, oldest first day first, then lowest generator first.

    A plan replaced before its first day (the same first day, a higher generator) draws
    nothing: the newer one is the one that counts, and both stay on record.

    Raises:
        PlanError: If a plan is unreadable, of another schema, or not its own hash.
    """
    plans = []
    for path in sorted((folder or PLANS).glob("generator-*.json")):
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PlanError(f"{path.name}: {exc}") from exc
        if plan.get("schema") != SCHEMA or plan.get("hash") != plan_hash(plan):
            raise PlanError(f"{path.name}: not a plan, or not the plan its hash names")
        plans.append(plan)
    return sorted(plans, key=lambda p: (p["first_day"], int(p["generator"])))


def plan_for(day: date, folder: Path | None = None) -> dict[str, Any]:
    """Return the plan that draws *day*: the newest whose first day is not after it.

    Raises:
        PlanError: If no plan covers the day. Nothing is picked after the fact.
    """
    covering = [p for p in load_all(folder) if date.fromisoformat(p["first_day"]) <= day]
    if not covering:
        raise PlanError(f"no committed plan covers {day.isoformat()}: the day is INCOMPLETE")
    return covering[-1]


def check(plan: dict[str, Any], repo: Path) -> list[str]:
    """Return every input of *plan* that this tree does not have as committed."""
    now = inputs(repo)
    return [
        f"{name}: the plan has {str(value)[:12]}, this tree {now.get(name, 'nothing')[:12]}"
        for name, value in sorted(plan["inputs"].items())
        if now.get(name) != value
    ]
