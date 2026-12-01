r"""Keep, once per frozen version, the runs no participant's gate takes part in (audit K3).

    python tools/canonical_rows.py make CARD --version benchmark-v1.9 [--out FILE]
    python tools/canonical_rows.py check CARD [--rows FILE]

The runs without an agent and those of the reference controls (``null_gate``,
``static_allowlist``) are the same on every card of a frozen version, seed for seed:
no participant's code is in them. The maintainers make them once, by their own run of
the version, and keep the fingerprint of each (its end state and its metrics) in
``results/canonical/<version>.json``. ``bench check --publication`` and
``tools/check_results.py`` compare every card with it, so a card made without a run,
or with its reference rows changed, is refused; a card of a version without kept rows
is not published.

To make the rows of a version, run its season with the reference controls on a
maintainer's machine, check out at the version's tag, then keep them:

    uv run agentic-datacenter bench run --tier season --gate null_gate \\
        --gate static_allowlist --out build/canonical
    uv run python tools/canonical_rows.py make build/canonical/result_card.json \\
        --version benchmark-v1.9

A second run made apart should give the same rows (``check``); kept rows are never
made again.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from agentic_datacenter.scenarios.release_gate import canonical_rows, canonical_violations

REPO = Path(__file__).resolve().parents[1]
KEPT = REPO / "results/canonical"


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    actions = parser.add_subparsers(dest="action", required=True)
    make = actions.add_parser("make", help="Keep the reference rows of a maintainers' card.")
    make.add_argument("card", type=Path)
    make.add_argument("--version", required=True, help="The frozen version, as its tag.")
    make.add_argument("--out", type=Path, help="Default: results/canonical/<version>.json.")
    check = actions.add_parser("check", help="Compare a card with the kept rows.")
    check.add_argument("card", type=Path)
    check.add_argument("--rows", type=Path, help="Default: those of the card's version.")
    args = parser.parse_args(argv)
    card = json.loads(args.card.read_text(encoding="utf-8"))
    hashes = {k: v for k, v in (card.get("benchmark_version") or {}).items() if k != "frozen"}
    if args.action == "make":
        record = REPO / "docs/bench/versions" / f"{args.version}.json"
        if not record.is_file() or json.loads(record.read_text("utf-8"))["version"] != hashes:
            print(f"canonical rows: the card is not of {args.version}", file=sys.stderr)
            return 2
        out = args.out or KEPT / f"{args.version}.json"
        if out.exists():
            print(f"canonical rows: {out} is kept already; kept rows are never made again",
                  file=sys.stderr)  # fmt: skip
            return 1
        rows = canonical_rows(card)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({
            "version": args.version,
            "version_hashes": hashes,
            "made_from": {"seeds": card.get("seeds"), "agents": card.get("agents"),
                          "heldout": (card.get("heldout") or {}).get("commitment")},
            "rows": dict(sorted(rows.items())),
        }, indent=1, sort_keys=True) + "\n", encoding="utf-8")  # fmt: skip
        print(f"kept {len(rows)} rows of {args.version}: {out}")
        return 0
    path = args.rows
    if path is None:
        found = [p for p in sorted((REPO / "docs/bench/versions").glob("benchmark-*.json"))
                 if json.loads(p.read_text("utf-8")).get("version") == hashes]  # fmt: skip
        path = KEPT / found[0].name if found else None
    kept = json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else None
    problems = canonical_violations(card, kept)
    for line in problems:
        print(line)
    print("the card's reference rows are the kept ones" if not problems else "")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
