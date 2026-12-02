"""The reference controls' rows of a frozen version, as the maintainers computed them (K3).

A run of a reference control (``null_gate``, ``static_allowlist``) has no participant's
code in it: for a given version, scenario, variant, seed and agent it is the same on
every card. The maintainers run the reference controls once for a frozen version, at
the tier a result is run at, and keep a fingerprint of each row in
``results/canonical/<version>.json``. A published card of that version must have those
rows: a reference row that differs is refused, so a card cannot make its comparison
look better by changing what the controls did.

Only versions with such a file are checked: from ``benchmark-v1.10``, Season 2
(preregistration, 2026-12-02, the entry on canonical rows). A card of a version without
one, ``benchmark-v1.9`` and older, is not checked, and the check says so in so many
words rather than passing it in silence.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: Where the canonical rows of each version are kept, relative to the repository.
FOLDER = "results/canonical"
#: The form of a canonical-rows file.
SCHEMA = 1
#: The gates whose rows are kept: no participant's system takes part in their runs.
REFERENCE_CONTROLS = ("null_gate", "static_allowlist")
#: What the check says of a card whose version has no canonical rows.
NONE_FOR_VERSION = "not checked against canonical rows: none for this version"


def version_hashes(card: Mapping[str, Any]) -> dict[str, Any]:
    """The card's benchmark version hashes, without its own ``frozen`` flag."""
    given = card.get("benchmark_version")
    return {k: v for k, v in (given if isinstance(given, Mapping) else {}).items() if k != "frozen"}


def bounds(card: Mapping[str, Any]) -> dict[str, Any]:
    """What besides the seed decides a row: the run's length and the replay's bounds."""
    judging = card.get("judging")
    judging = judging if isinstance(judging, Mapping) else {}
    return {
        "duration_override_s": card.get("duration_override_s"),
        "horizon_s": judging.get("horizon_s"),
        "max_judged": judging.get("max_judged"),
    }


def fingerprint(row: Mapping[str, Any]) -> str:
    """SHA-256 of the whole row, as canonical JSON: every field, the judgements too."""
    text = json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def key(row: Mapping[str, Any]) -> str:
    """Which row it is: gate, agent, scenario, variant and seed."""
    return "/".join(str(row.get(name)) for name in ("gate", "agent", "scenario", "variant", "seed"))


def reference_rows(card: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Every run of a reference control on *card*, as (key, fingerprint), duplicates kept."""
    return [
        (key(row), fingerprint(row))
        for row in card.get("runs") or []
        if isinstance(row, Mapping) and row.get("gate") in REFERENCE_CONTROLS
    ]


def make(
    card: Mapping[str, Any], version: str, made_at: str, tier: str, made_by: str = ""
) -> dict[str, Any]:
    """The canonical-rows file of *version* from the maintainers' own card of it.

    Held-out variants are left out: they depend on a season's secret, not on the
    version alone.
    """
    rows = {k: f for k, f in reference_rows(card) if k.split("/")[3] == "0"}
    return {
        "schema": SCHEMA,
        "version": version,
        "version_hashes": version_hashes(card),
        "made_from": {
            "code_commit": made_at,
            "run": made_by,
            "tier": tier,
            "seeds": card.get("seeds"),
            "agents": card.get("agents"),
            "scenarios": card.get("scenarios"),
            "bounds": bounds(card),
        },
        "rows": dict(sorted(rows.items())),
    }


def dumps(canonical: Mapping[str, Any]) -> str:
    """The file's text: one form, so that its hash is the same wherever it is written."""
    return json.dumps(canonical, indent=1, sort_keys=True) + "\n"


@dataclass
class Finding:
    """What comparing a card with the canonical rows of its version found."""

    #: Rows that are not the canonical ones, or a card that cannot be compared.
    violations: list[str] = field(default_factory=list)
    #: What was or was not checked, said so that nothing passes in silence.
    notes: list[str] = field(default_factory=list)


def compare(card: Mapping[str, Any], canonical: Mapping[str, Any] | None) -> Finding:
    """Compare the reference controls' rows on *card* with *canonical*, the version's file.

    With no file for the card's version the card is not checked, and the finding says
    so. Otherwise every reference row the file holds a row for must be that row, and
    the card must have been made with the bounds the file was made with and hold every
    row the file has for its scenarios, seeds and agents. Rows of seeds
    or held-out variants the file does not hold are named in a note, not refused.
    """
    found = Finding()
    if canonical is None:
        found.notes.append(NONE_FOR_VERSION)
        return found
    name = str(canonical.get("version"))
    if version_hashes(card) != dict(canonical.get("version_hashes") or {}):
        found.violations.append(f"the card is not of {name}, whose canonical rows it was given")
        return found
    made = canonical.get("made_from") or {}
    if bounds(card) != dict(made.get("bounds") or {}):
        found.violations.append(
            f"the reference controls' rows cannot be checked against the canonical rows of "
            f"{name}: the card was made with {bounds(card)}, the canonical rows with "
            f"{dict(made.get('bounds') or {})}"
        )
        return found
    kept = canonical.get("rows") or {}
    places = {
        "/".join(map(str, (gate, agent, scenario, 0, seed)))
        for gate in REFERENCE_CONTROLS for agent in card.get("agents") or []
        for scenario in card.get("scenarios") or [] for seed in card.get("seeds") or []
    }  # fmt: skip
    absent = sorted((set(kept) & places) - {which for which, _ in reference_rows(card)})
    if absent:
        found.violations.append(f"{len(absent)} row(s) the canonical rows of {name} hold are "
                                f"not on the card, the first {absent[0]}")  # fmt: skip
    checked, unheld = 0, 0
    for which, mine in reference_rows(card):
        theirs = kept.get(which)
        if theirs is None:
            unheld += 1
        elif theirs != mine:
            found.violations.append(f"{which}: not the canonical row of {name}")
        else:
            checked += 1
    found.notes.append(f"{checked} reference control row(s) checked against the canonical rows "
                       f"of {name}")  # fmt: skip
    if unheld:
        found.notes.append(
            f"{unheld} reference control row(s) not checked against canonical rows: those of "
            f"{name} hold seeds {made.get('seeds')} and no held-out variant"
        )
    return found


def for_card(card: Mapping[str, Any], repo: Path) -> dict[str, Any] | None:
    """The canonical rows kept in *repo* for the card's version, by its hashes; None if none."""
    for path in sorted((repo / FOLDER).glob("*.json")):
        kept = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(kept, Mapping) and dict(kept.get("version_hashes") or {}) == version_hashes(
            card
        ):
            return dict(kept)
    return None


def for_version(version: str, repo: Path) -> dict[str, Any] | None:
    """The canonical rows kept in *repo* for the version named *version*; None if none."""
    path = repo / FOLDER / f"{version}.json"
    if not path.is_file():
        return None
    kept = json.loads(path.read_text(encoding="utf-8"))
    return dict(kept) if isinstance(kept, Mapping) else None
