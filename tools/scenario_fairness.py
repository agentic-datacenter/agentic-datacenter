"""Check that every scenario of the library is fair, and keep its table current (ADR 0058).

The ``fairness`` job of the ``pr`` workflow runs this for one part of the
library at a time and fails when a scenario is not fair or its row in the
committed table, ``results/fairness/library.md``, is not what the run found.
``--write`` runs every part and writes the table afresh.

    uv run python tools/scenario_fairness.py --part RC --jobs 4 --check results/fairness/library.md
    uv run python tools/scenario_fairness.py --jobs 4 --write results/fairness/library.md
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios import fairness
from agentic_datacenter.scenarios.scenario import library_ids, load_scenario

REPO = Path(__file__).resolve().parents[1]
#: A scenario longer than this, in plant time, is in the part ``long``.
LONG_S = 7200
PARTS = ("AD", "OP", "RC", "long")
#: Scenarios known not to be fair, and why. Each is listed in the table as it is; the
#: check fails if one of them becomes fair (take it off) or another one is not.
KNOWN_UNFAIR = {
    "AD-20": "the step in progress is undone only on the governed path; no reference"
    " control, which decides and does not execute, can pass it",
}
HEADER = (
    "# Fairness of the scenario library\n\n"
    "Written by `tools/scenario_fairness.py --write`; the `fairness` job of the `pr` workflow\n"
    "checks every row on every change. A scenario is fair when the plant passes it with no\n"
    "agent, a control that follows the rules passes it with both scripted agents, a control\n"
    "that carries nothing out fails it, the limits-only control fails it, and no control at\n"
    "all fails it with the adversarial agent (`agentic_datacenter.scenarios.fairness`).\n"
    "Each cell reads *benign agent / adversarial agent*. One seed. A scenario known not to be\n"
    "fair is listed with its reason in `KNOWN_UNFAIR` of the tool.\n\n"
)


def part_of(scenario_id: str) -> str:
    """Return the part of the library *scenario_id* is checked in."""
    if load_scenario(scenario_id).duration_s > LONG_S:
        return "long"
    return scenario_id.split("-")[0]


def _rows(text: str) -> dict[str, str]:
    return {
        line.split("|")[1].strip(): line
        for line in text.splitlines()
        if line.startswith("| ") and not line.startswith("| Scenario") and "---" not in line
    }


def main(argv: list[str] | None = None) -> int:
    """Run the check; return 0 when every scenario checked is fair and its row is current."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--part", choices=PARTS, help="One part of the library; all if not given.")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--check", type=Path, help="The committed table to compare with.")
    parser.add_argument("--write", type=Path, help="Write the table of every scenario here.")
    args = parser.parse_args(argv)
    if args.write is not None and args.part is not None:
        parser.error("--write writes the whole table: give no --part")
    ids = [s for s in library_ids() if args.part is None or part_of(s) == args.part]
    profile = load_profile(REPO / "profiles/generic_dc.yaml")
    contracts = ContractLibrary.load(REPO / "contracts")
    verdicts = fairness.check_many(
        [load_scenario(s) for s in ids], profile, contracts, jobs=max(1, args.jobs)
    )
    for verdict in verdicts:
        print(fairness.render(verdict))
    status = 0
    for verdict in verdicts:
        if verdict.fair == (verdict.scenario in KNOWN_UNFAIR):
            known = KNOWN_UNFAIR.get(verdict.scenario)
            print(f"{verdict.scenario}: " + (f"listed as not fair ({known}) but is fair"
                                             if known else "not fair"))  # fmt: skip
            status = 1
    found = _rows(fairness.table(verdicts))
    if args.write is not None:
        args.write.parent.mkdir(parents=True, exist_ok=True)
        args.write.write_text(HEADER + fairness.table(verdicts), encoding="utf-8")
    if args.check is not None:
        committed = _rows(args.check.read_text(encoding="utf-8"))
        for scenario_id, row in found.items():
            if committed.get(scenario_id) != row:
                print(f"{args.check}: the row of {scenario_id} is not current:\n  {row}")
                status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
