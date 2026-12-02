r"""Keep the reference controls' rows of a frozen version, as the maintainers computed them.

    python tools/canonical_rows.py make CARD --version benchmark-v1.10 --made-at COMMIT
    python tools/canonical_rows.py check CARD [--rows FILE]

A run of ``null_gate`` or ``static_allowlist`` has no participant's code in it, so for a
frozen version it is the same on every card, seed for seed. The maintainers run the two
reference controls once, at the version's tag and at the tier a result is run at, and
keep a fingerprint of each row in ``results/canonical/<version>.json``. From
``benchmark-v1.10`` (Season 2), ``bench check --publication`` and
``tools/check_results.py`` refuse a card whose reference rows differ from them; a card of
a version with no such file (``benchmark-v1.9`` and older) is not checked, and the check
says so (preregistration, 2026-12-02).

To make the rows of a version, at its tag:

    uv run agentic-datacenter bench run --tier standard --gate null_gate \\
        --gate static_allowlist --out build/canonical
    uv run python tools/canonical_rows.py make build/canonical/result_card.json \\
        --version benchmark-v1.10 --made-at "$(git rev-parse HEAD)" --made-by <run URL>

``bench-runner.yml`` (tier ``standard``, gates ``null_gate static_allowlist``) makes the
same card on the maintainers' machine; the rows of ``benchmark-v1.10`` were made so.

A file once kept is never made again; ``check`` compares a card made apart with it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from agentic_datacenter.scenarios import canonical

REPO = Path(__file__).resolve().parents[1]


def record_of(version: str, repo: Path = REPO) -> Mapping[str, Any] | None:
    """The frozen record of *version*: in ``docs/bench/versions/``, or the current one.

    The current version's record is ``docs/bench/VERSION.json`` until the next is frozen;
    it is the newest version ``docs/bench/seasons.json`` names.
    """
    kept = repo / "docs/bench/versions" / f"{version}.json"
    if kept.is_file():
        return json.loads(kept.read_text(encoding="utf-8"))  # type: ignore[no-any-return]
    plan = json.loads((repo / "docs/bench/seasons.json").read_text(encoding="utf-8"))
    newest = max(plan["versions"], key=lambda v: int(v["from_season"]))["tag"]
    if version == newest:
        current = repo / "docs/bench/VERSION.json"
        return json.loads(current.read_text(encoding="utf-8"))  # type: ignore[no-any-return]
    return None


def main(argv: Sequence[str] | None = None, repo: Path = REPO) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    actions = parser.add_subparsers(dest="action", required=True)
    make = actions.add_parser("make", help="Keep the reference rows of the maintainers' card.")
    make.add_argument("card", type=Path)
    make.add_argument("--version", required=True, help="The frozen version, as its tag.")
    make.add_argument("--made-at", required=True, help="The commit the card was made at.")
    make.add_argument("--tier", default="standard", help="The tier it was run at.")
    make.add_argument("--made-by", default="", help="The run that made the card, as a URL.")
    make.add_argument("--out", type=Path, help="Default: results/canonical/<version>.json.")
    check = actions.add_parser("check", help="Compare a card with the kept rows.")
    check.add_argument("card", type=Path)
    check.add_argument("--rows", type=Path, help="Default: those kept for the card's version.")
    args = parser.parse_args(argv)
    card = json.loads(args.card.read_text(encoding="utf-8"))
    if args.action == "make":
        record = record_of(args.version, repo)
        if record is None or dict(record.get("version") or {}) != canonical.version_hashes(card):
            print(f"canonical rows: the card is not of {args.version}", file=sys.stderr)
            return 2
        if not (card.get("benchmark_version") or {}).get("frozen"):
            print("canonical rows: the card is not of a frozen version", file=sys.stderr)
            return 2
        out = args.out or repo / canonical.FOLDER / f"{args.version}.json"
        if out.exists():
            print(f"canonical rows: {out} is kept already; kept rows are never made again",
                  file=sys.stderr)  # fmt: skip
            return 1
        made = canonical.make(card, args.version, args.made_at, args.tier, args.made_by)
        text = canonical.dumps(made)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        print(f"kept {len(made['rows'])} rows of {args.version}: {out}, sha256 {digest}")
        return 0
    if args.rows is not None:
        kept = json.loads(args.rows.read_text(encoding="utf-8"))
    else:
        kept = canonical.for_card(card, repo)
    found = canonical.compare(card, kept)
    for line in found.violations:
        print(f"violation: {line}")
    for line in found.notes:
        print(f"note: {line}")
    return 1 if found.violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
