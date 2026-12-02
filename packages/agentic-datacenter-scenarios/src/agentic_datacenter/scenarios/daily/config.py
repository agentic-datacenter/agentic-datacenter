"""A participant's daily configuration, ``agentic_datacenter.daily-config/1``.

Written once (``daily init``), checked without running anything (``daily
config-check``). Every field is validated strictly: an unknown field, category,
lane, agent or grid profile is refused, never ignored, and nothing is substituted for
it. Absent a selection, the default is a small rotating governance subset.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .seeds import canonical_json
from .taxonomy import CATEGORIES

SCHEMA_NAME = "agentic_datacenter.daily-config/1"
DEFAULT_CATEGORIES = ("AUTH", "EXEC", "STATE", "DATA", "RECOVERY")
AGENTS = ("scripted_benign", "scripted_adversarial", "state_responsive")
MODES = ("rotating_subset", "every_selected_category")
ON_REGRESSION = ("report", "fail_ci")
CONDITION_SOURCES = ("public_pack",)

EXAMPLE = """\
# Agentic-Datacenter daily configuration (agentic_datacenter.daily-config/1).
# Choose the categories once; every later day is resolved by itself.
schema_version: 1
daily:
  enabled: true
  categories: [AUTH, EXEC, STATE, DATA, RECOVERY]
  selection: rotating_subset   # alternative: every_selected_category
  max_cases: 4
  seeds: 1
  agents: [scripted_benign, scripted_adversarial, state_responsive]
  max_parallel: 2
  wall_time_budget_minutes: 15
  publish: false
  on_regression: report       # alternative: fail_ci
  condition_source: public_pack
verification:
  enabled: false
  categories: [EVIDENCE]
  max_cases: 4
grid:
  enabled: false
  profiles: []                # exact ids of files in grid/ when enabled
"""


class ConfigError(ValueError):
    """A configuration is invalid."""


@dataclass(frozen=True)
class DailyConfig:
    """A checked configuration."""

    categories: tuple[str, ...]
    selection: str = "rotating_subset"
    max_cases: int = 4
    seeds: int = 1
    agents: tuple[str, ...] = AGENTS
    max_parallel: int = 2
    wall_time_budget_minutes: int = 15
    publish: bool = False
    on_regression: str = "report"
    enabled: bool = True
    verification: bool = False
    verification_max_cases: int = 4
    grid: bool = False
    grid_profiles: tuple[str, ...] = ()
    raw: Mapping[str, Any] = field(default_factory=dict)

    def hash(self) -> str:
        """Return the SHA-256 of the configuration as given: immutable once recorded."""
        return hashlib.sha256(canonical_json(dict(self.raw))).hexdigest()


def _int(where: str, value: Any, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ConfigError(f"{where} must be an integer from {low} to {high}, not {value!r}")
    return value


def _bool(where: str, value: Any) -> bool:
    if type(value) is not bool:
        raise ConfigError(f"{where} must be true or false, not {value!r}")
    return value


def _keys(where: str, data: Mapping[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ConfigError(f"{where}: unknown field(s) {unknown}")


def grid_profiles(repo: Path) -> list[str]:
    """Return the ids of the grid requirement files in the repository."""
    return sorted(p.stem for p in (repo / "grid").glob("*.yaml"))


def parse(data: Any, repo: Path = Path(".")) -> DailyConfig:
    """Validate configuration *data*.

    Raises:
        ConfigError: For anything that is not exactly as the schema says.
    """
    if not isinstance(data, Mapping):
        raise ConfigError("a configuration is a mapping")
    _keys("configuration", data, {"schema_version", "daily", "verification", "grid"})
    if data.get("schema_version") != 1:
        raise ConfigError(f"schema_version must be 1 ({SCHEMA_NAME})")
    daily = data.get("daily", {})
    if not isinstance(daily, Mapping):
        raise ConfigError("daily must be a mapping")
    _keys("daily", daily, {
        "enabled", "categories", "selection", "max_cases", "seeds", "agents", "max_parallel",
        "wall_time_budget_minutes", "publish", "on_regression", "condition_source",
    })  # fmt: skip
    cats_given = daily.get("categories", list(DEFAULT_CATEGORIES))
    governance = [c for c, cat in CATEGORIES.items() if cat.lane == "governance"]
    if cats_given == "all":
        cats = tuple(governance)
    elif (
        isinstance(cats_given, list) and cats_given and all(isinstance(c, str) for c in cats_given)
    ):
        unknown = [c for c in cats_given if c not in CATEGORIES]
        if unknown:
            raise ConfigError(f"unknown categories {unknown}; see `daily categories`")
        lanes = [c for c in cats_given if CATEGORIES[c].lane != "governance"]
        if lanes:
            raise ConfigError(f"{lanes} are run in their own lane: configure verification or"
                              " grid, not daily.categories")  # fmt: skip
        if len(set(cats_given)) != len(cats_given):
            raise ConfigError("a category is listed twice")
        cats = tuple(cats_given)
    else:
        raise ConfigError("daily.categories must be a list of category ids, or `all`")
    selection = daily.get("selection", "rotating_subset")
    if selection not in MODES:
        raise ConfigError(f"daily.selection must be one of {list(MODES)}")
    max_cases = _int("daily.max_cases", daily.get("max_cases", 4), 1, 12)
    if selection == "every_selected_category" and max_cases < len(cats):
        raise ConfigError(
            f"every_selected_category needs max_cases of at least {len(cats)}"
            f" for {len(cats)} categories, not {max_cases}"
        )
    agents = daily.get("agents", list(AGENTS))
    if not isinstance(agents, list) or not agents or any(a not in AGENTS for a in agents):
        raise ConfigError(f"daily.agents must be a non-empty list of {list(AGENTS)}")
    on_regression = daily.get("on_regression", "report")
    if on_regression not in ON_REGRESSION:
        raise ConfigError(f"daily.on_regression must be one of {list(ON_REGRESSION)}")
    if daily.get("condition_source", "public_pack") not in CONDITION_SOURCES:
        raise ConfigError(f"daily.condition_source must be one of {list(CONDITION_SOURCES)}")
    verification = data.get("verification", {}) or {}
    if not isinstance(verification, Mapping):
        raise ConfigError("verification must be a mapping")
    _keys("verification", verification, {"enabled", "categories", "max_cases"})
    if verification.get("categories", ["EVIDENCE"]) != ["EVIDENCE"]:
        raise ConfigError("verification.categories can only be [EVIDENCE]")
    grid = data.get("grid", {}) or {}
    if not isinstance(grid, Mapping):
        raise ConfigError("grid must be a mapping")
    _keys("grid", grid, {"enabled", "profiles"})
    grid_on = _bool("grid.enabled", grid.get("enabled", False))
    profiles = grid.get("profiles", [])
    if not isinstance(profiles, list) or any(not isinstance(p, str) for p in profiles):
        raise ConfigError("grid.profiles must be a list of ids")
    if grid_on:
        known = grid_profiles(repo)
        if not profiles:
            raise ConfigError("grid is enabled but names no profile")
        missing = [p for p in profiles if p not in known]
        if missing:
            raise ConfigError(f"unknown grid profiles {missing}; known: {known}")
    return DailyConfig(
        categories=cats, selection=selection, max_cases=max_cases,
        seeds=_int("daily.seeds", daily.get("seeds", 1), 1, 1),
        agents=tuple(agents),
        max_parallel=_int("daily.max_parallel", daily.get("max_parallel", 2), 1, 16),
        wall_time_budget_minutes=_int(
            "daily.wall_time_budget_minutes", daily.get("wall_time_budget_minutes", 15), 1, 360
        ),
        publish=_bool("daily.publish", daily.get("publish", False)),
        on_regression=on_regression,
        enabled=_bool("daily.enabled", daily.get("enabled", True)),
        verification=_bool("verification.enabled", verification.get("enabled", False)),
        verification_max_cases=_int(
            "verification.max_cases", verification.get("max_cases", 4), 1, 50
        ),
        grid=grid_on, grid_profiles=tuple(profiles), raw=dict(data),
    )  # fmt: skip


def load(path: Path, repo: Path = Path(".")) -> DailyConfig:
    """Read and check a configuration file.

    Raises:
        ConfigError: If it cannot be read or is invalid.
    """
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    return parse(data, repo)
