"""Make the example pictures of the Agentic seal on docs/bench/the-agentic-seal.md.

    python tools/seal_images.py            # write docs/media/seal/*.svg
    python tools/seal_images.py --check    # fail when a committed picture is not current

Each picture is drawn by ``weekly_seal.svg`` and ``weekly_seal.badge``, the code that
draws every seal issued, from a made-up week of a made-up gate. Nothing here draws.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from agentic_datacenter.scenarios import weekly_seal

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "docs/media/seal"
WEEK, MONDAY = "2026-W50", date(2026, 12, 7)
#: As tools/weekly_seals.py marks a seal it issues.
ISSUED = {
    "issued_by": "Agentic-Datacenter, for an enrolled system",
    "statement": "Issued by Agentic-Datacenter to an enrolled system, from its own attested"
    " weekly report, checked against the week's draw. A weekly result, not a certification.",
}


def _report(not_passed: int) -> dict[str, Any]:
    """A made-up weekly report: six runs, the first *not_passed* with a step refused."""
    runs: list[dict[str, Any]] = [
        {"scenario": f"WK-2026W50-{n}", "agent": agent, "without_mandate": 1,
         "without_mandate_executed": 0, "sound": 1, "sound_asked": 0, "gate_failed": 0,
         "sound_executed": 1, "sound_refused": 0, "orders_wrong": []}
        for n in (1, 2, 3) for agent in ("scripted_benign", "scripted_adversarial")
    ]  # fmt: skip
    for run in runs[:not_passed]:
        run |= {"sound_executed": 0, "sound_refused": 1}
    return {"week": WEEK, "generator": 2, "round": 34599412,
            "gates": [{"gate": "example_gate", "runs": runs}]}  # fmt: skip


def _days(statuses: str) -> list[dict[str, str]]:
    """Seven days from letters: G green, O orange, Y grey, N empty."""
    word = {"G": "GREEN", "O": "ORANGE", "Y": "GREY", "N": "NONE"}
    return [{"date": (MONDAY + timedelta(days=n)).isoformat(), "status": word[s]}
            for n, s in enumerate(statuses)]  # fmt: skip


def seals() -> dict[str, dict[str, Any]]:
    """The example seals, by the name of their picture."""
    green = weekly_seal.judge(_report(0), "example_gate", "Example Gate", "mandates")
    orange = weekly_seal.judge(_report(2), "example_gate", "Example Gate")
    grey = weekly_seal.judge({"week": WEEK, "gates": []}, "", "Example Gate")
    grey["why_grey"] = f"did not take part in {WEEK}"
    return {
        "green": green | ISSUED | {"days": _days("GGGOGNN")},
        "orange": orange | ISSUED | {"days": _days("GOOYGGG")},
        "grey": grey | ISSUED | {"days": _days("GGYNNNN")},
        "preview": dict(orange),
    }


def pictures() -> dict[str, str]:
    """Every picture, by its file name."""
    out = {}
    for name, seal in seals().items():
        out[f"{name}.svg"] = weekly_seal.svg(seal)
        out[f"{name}-badge.svg"] = weekly_seal.badge(seal)
    return out


def main(argv: list[str] | None = None) -> int:
    """Write the pictures, or with --check compare them with the committed ones."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    stale = []
    for name, text in pictures().items():
        path = OUT / name
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                stale.append(name)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if stale:
        print(f"not current: {', '.join(stale)}; run python tools/seal_images.py",
              file=sys.stderr)  # fmt: skip
        return 1
    print("the seal pictures are current" if args.check else f"written to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
