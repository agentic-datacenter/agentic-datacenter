"""Continuous scenario assurance, the maintainers' side (SDD-ADC-CSA-001, ADR 0063).

    uv run python tools/daily.py plan-write --generator 1 --first-day 2026-12-05 \
        --today 2026-12-02
    uv run python tools/daily.py plan-check        # inputs, and first day vs commit
    uv run python tools/daily.py catch-up --registry registry --max 1 --jobs 4
    uv run python tools/daily.py verify-registry --registry registry [--changed]
    uv run python tools/daily.py pages --registry registry   # the two daily pages
    uv run python tools/daily.py sweep --candidates 120 --jobs 4   # nightly, nonpublic

``catch-up`` takes the oldest days with no complete record, from the first day of
the first plan to the beacon's latest day, at most ``--max``: for each it verifies the
day's round, draws and qualifies the pack, runs the reference controls on it, checks
the manifest and records the attempt. A failure is recorded as what it is and the
same day and round are tried again next time; no other seed is ever used.
Nothing of a participant runs here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
CONTROLS = ("null_gate", "static_allowlist", "csa_reference")


def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True,
                              text=True, check=True).stdout.strip()  # fmt: skip
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def plan_check() -> int:
    """Check every plan: its own hash, the tree's inputs, and its first day vs its commit."""
    from agentic_datacenter.scenarios.daily import plan

    try:
        plans = plan.load_all()
    except plan.PlanError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if not plans:
        print("FAIL: no plan is committed", file=sys.stderr)
        return 1
    failed = 0
    newest = plans[-1]
    for line in plan.check(newest, REPO):
        failed += 1
        print(
            f"FAIL: generator {newest['generator']}: {line}. A change to the generator's"
            " inputs is a new generator version with a new plan.",
            file=sys.stderr,
        )
    for p in plans:
        path = (
            f"packages/agentic-datacenter-scenarios/src/agentic_datacenter/scenarios/daily/"
            f"plans/generator-{p['generator']}.json"
        )
        added = subprocess.run(
            ["git", "log", "--diff-filter=A", "--format=%cs", "--", path], cwd=REPO,
            capture_output=True, text=True, check=False,
        ).stdout.split()  # fmt: skip
        if added and date.fromisoformat(added[-1]) >= date.fromisoformat(p["first_day"]):
            failed += 1
            print(
                f"FAIL: plan {p['generator']} was committed on {added[-1]}, not before its"
                f" first day {p['first_day']}",
                file=sys.stderr,
            )
        elif not added:
            print(
                f"note: plan {p['generator']} is not committed yet; its first day"
                f" {p['first_day']} must come after the commit that adds it"
            )
    print(f"{len(plans)} plan(s); {failed} problem(s)")
    return 1 if failed else 0


def plan_write(generator: int, first_day: str, today: str) -> int:
    """Write the plan of a new generator version from this tree's inputs."""
    from agentic_datacenter.scenarios.daily import plan

    made = plan.make(generator, first_day, today, REPO)
    path = plan.PLANS / f"generator-{generator}.json"
    if path.exists():
        print(f"FAIL: {path.name} exists; a plan is never rewritten", file=sys.stderr)
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(made, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {path} ({made['hash'][:12]})")
    return 0


def reference_reports(pack: dict[str, Any], jobs: int) -> dict[str, dict[str, Any]]:
    """Run the reference controls on every qualified case of *pack*."""
    from agentic_datacenter.core.profile import load_profile
    from agentic_datacenter.governance.contracts import ContractLibrary
    from agentic_datacenter.scenarios.bench import load_gates
    from agentic_datacenter.scenarios.daily import runner
    from agentic_datacenter.scenarios.daily.controls import control_factory

    profile = load_profile(REPO / "profiles/generic_dc.yaml")
    contracts = ContractLibrary.load(REPO / "contracts")
    gates = load_gates()
    selection = {
        "selected_categories": [], "mode": "pack", "max_cases": len(pack["cases"]),
        "cases": [c["case_id"] for c in pack["cases"] if c["status"] == "qualified"],
        "categories_not_run": [], "cases_not_run": [],
    }  # fmt: skip
    out = {}
    for name in CONTROLS:
        factory = control_factory("reference") if name == "csa_reference" else gates[name]
        out[name] = runner.run(pack, selection, name, factory, profile, contracts)
    if "remora" in gates:  # a benchmark author's own system, named as such
        out["remora (benchmark author)"] = runner.run(pack, selection, "remora", gates["remora"],
                                                      profile, contracts)  # fmt: skip
    return out


def catch_up(registry: Path, most: int, jobs: int, today: date | None) -> int:
    """Run and record the oldest missing days."""
    from agentic_datacenter.core.profile import load_profile
    from agentic_datacenter.governance.contracts import ContractLibrary
    from agentic_datacenter.scenarios.daily import beacon, manifest, pack, plan
    from agentic_datacenter.scenarios.daily import registry as reg

    profile = load_profile(REPO / "profiles/generic_dc.yaml")
    contracts = ContractLibrary.load(REPO / "contracts")
    try:
        plans = plan.load_all()
    except plan.PlanError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if not plans:
        print("no plan is committed: nothing is drawn")
        return 0
    if today is None:
        from agentic_datacenter.scenarios.daily.cli import _today

        today = _today()
    first = date.fromisoformat(plans[0]["first_day"])
    days = reg.missing(registry, first, today, "public", most)
    lock = hashlib.sha256((REPO / "uv.lock").read_bytes()).hexdigest()
    failed = 0
    for day in days:
        attempt = f"{_commit()[:12]}:{day.isoformat()}"
        base = {"date_utc": day.isoformat(), "lane": "public", "source_commit": _commit()}
        try:
            the_plan = plan.plan_for(day)
            wrong = plan.check(the_plan, REPO)
            if wrong:
                raise plan.PlanError("the tree is not its plan's: " + "; ".join(wrong))
            verified = beacon.fetch_verified(day)
        except (plan.PlanError, beacon.BeaconError) as exc:
            result = reg.record(registry, {**base, "status": "INCOMPLETE", "reason": str(exc)},
                                attempt, str(exc))  # fmt: skip
            print(f"{day}: INCOMPLETE ({exc}); {result}")
            failed += 1
            continue
        made = pack.draw(day, verified.randomness, verified.round, REPO, jobs=jobs,
                         plan=the_plan)  # fmt: skip
        made["pack"]["beacon"]["verified"] = verified.as_dict()
        made["pack"]["core_hash"] = pack.core_hash(made["pack"])
        reports = reference_reports(made["pack"], jobs)
        doc = manifest.build(made["pack"], reports, source_commit=_commit(), dependency_lock=lock)
        checked = manifest.verify(doc, REPO, profile, contracts)
        doc["verification_level"] = checked["level"]
        doc["verification_problems"] = checked["problems"]
        if checked["problems"]:
            doc["status"] = "ERROR"
        elif checked["limits"] and doc["status"] == "PASS":
            doc["status"] = "INCOMPLETE"
        result = reg.record(registry, doc, attempt, "; ".join(checked["problems"]))
        print(f"{day}: {doc['status']} ({checked['level']}); {result}")
        failed += doc["status"] not in ("PASS",)
    return 1 if failed else 0


def changed_records(registry: Path) -> set[tuple[str, str]]:
    """Return the (date, lane) of every visible record not yet committed in *registry*."""
    out = subprocess.run(
        ["git", "-C", str(registry), "status", "--porcelain", "--untracked-files=all", "--",
         "days"],
        check=True, capture_output=True, text=True,
    ).stdout  # fmt: skip
    found = set()
    for line in out.splitlines():
        parts = Path(line[3:].strip().strip('"')).parts
        if len(parts) == 3 and parts[0] == "days" and parts[2].endswith(".json"):
            found.add((parts[1], parts[2][: -len(".json")]))
    return found


def verify_registry(registry: Path, changed: bool = False) -> int:
    """Check the registry and its visible manifests again.

    All of them, or with *changed* only those this run recorded and has not committed
    yet: each takes a recount of minutes.
    """
    from agentic_datacenter.core.profile import load_profile
    from agentic_datacenter.governance.contracts import ContractLibrary
    from agentic_datacenter.scenarios.daily import manifest
    from agentic_datacenter.scenarios.daily import registry as reg

    problems = reg.check(registry)
    profile = load_profile(REPO / "profiles/generic_dc.yaml")
    contracts = ContractLibrary.load(REPO / "contracts")
    only = changed_records(registry) if changed else None
    for (day, lane), rec in sorted(reg.visible(registry).items()):
        if only is not None and (day, lane) not in only:
            continue
        if rec.get("schema") != manifest.SCHEMA:
            continue  # an incomplete attempt has no manifest to check
        result = manifest.verify(rec, REPO, profile, contracts)
        if result["status"] != rec.get("status") and rec.get("status") in ("PASS",):
            problems.append(f"{day} {lane}: recorded PASS, checks give {result['status']}")
    for line in problems:
        print(f"FAIL: {line}", file=sys.stderr)
    print(f"{len(problems)} problem(s)")
    return 1 if problems else 0


def pages(registry: Path, out: Path) -> int:
    """Write the daily pages from the registry."""
    from agentic_datacenter.scenarios.daily import dashboard
    from agentic_datacenter.scenarios.daily import registry as reg

    records = reg.visible(registry) if registry.is_dir() else {}
    days = sorted(d for d, _ in records)
    last = date.fromisoformat(days[-1]) if days else None
    (out / "daily.md").write_text(dashboard.daily_page(records, last), encoding="utf-8")
    (out / "scenario-quality.md").write_text(dashboard.quality_page(records), encoding="utf-8")
    print(f"wrote {out / 'daily.md'} and {out / 'scenario-quality.md'}")
    return 0


def _sweep_job(job: tuple[str, int, int]) -> dict[str, Any]:
    from agentic_datacenter.core.profile import load_profile
    from agentic_datacenter.governance.contracts import ContractLibrary
    from agentic_datacenter.scenarios.daily import qualify, taxonomy
    from agentic_datacenter.scenarios.daily.seeds import Seeds

    family, number, cand = job
    randomness = hashlib.sha256(f"csa-sweep:{number}".encode()).hexdigest()
    seeds = Seeds("synthetic-sweep", number, randomness, "sweep", 1)
    record = qualify.qualify(
        seeds,
        family,
        cand,
        "DY-20000101-01",
        load_profile(REPO / "profiles/generic_dc.yaml"),
        ContractLibrary.load(REPO / "contracts"),
        taxonomy.load(),
    )
    return {"family": family, "draw": number, "candidate": cand, **record.as_dict()}


def sweep(candidates: int, jobs: int, offset: int, out: Path | None) -> int:
    """Qualify *candidates* candidates stratified over every scheduled family.

    The randomness is made up from a counter under the domain ``csa-sweep``: no
    beacon round, no public draw. Nothing here is a score.
    """
    from multiprocessing import Pool

    from agentic_datacenter.core.clock import wall_seconds
    from agentic_datacenter.scenarios.daily import schedule, taxonomy

    catalogue = taxonomy.load()
    families = sorted(f for f, e in catalogue["families"].items() if e.get("enabled", True))
    work = [(families[i % len(families)], offset + i // len(families), 0)
            for i in range(candidates)]  # fmt: skip
    start = wall_seconds()
    rows = []
    with Pool(jobs) as pool:
        for row in pool.imap_unordered(_sweep_job, work):
            rows.append(row)
            print(
                f"{row['family']:13} draw {row['draw']:4}: "
                + ("qualified" if row["qualified"] else "; ".join(row["reasons"])),
                flush=True,
            )
    by_family: dict[str, dict[str, int]] = {}
    for row in rows:
        fam = by_family.setdefault(row["family"], {"candidates": 0, "qualified": 0})
        fam["candidates"] += 1
        fam["qualified"] += bool(row["qualified"])
    summary = {
        "schema": "agentic_datacenter.csa-sweep/1", "candidates": len(rows),
        "qualified": sum(1 for r in rows if r["qualified"]), "by_family": by_family,
        "disabled_families": schedule.disabled(catalogue),
        "wall_seconds": round(wall_seconds() - start, 1), "jobs": jobs,
    }  # fmt: skip
    print(json.dumps(summary, indent=1, sort_keys=True))
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"summary": summary, "rows": sorted(
            rows, key=lambda r: (r["family"], r["draw"]))}, indent=1, sort_keys=True) + "\n",
            encoding="utf-8")  # fmt: skip
    return 0 if summary["qualified"] == summary["candidates"] else 1


def main(argv: Sequence[str] | None = None) -> int:
    """Parse the arguments and run one action."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    acts = parser.add_subparsers(dest="action", required=True)
    p = acts.add_parser("plan-write")
    p.add_argument("--generator", type=int, required=True)
    p.add_argument("--first-day", required=True)
    p.add_argument("--today", required=True, help="The UTC day the plan is committed on.")
    acts.add_parser("plan-check")
    p = acts.add_parser("catch-up")
    p.add_argument("--registry", type=Path, required=True)
    p.add_argument("--max", type=int, default=2)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--today", type=date.fromisoformat)
    p = acts.add_parser("verify-registry")
    p.add_argument("--registry", type=Path, required=True)
    p.add_argument(
        "--changed",
        action="store_true",
        help="Check only the records not yet committed in the registry.",
    )
    p = acts.add_parser("pages")
    p.add_argument("--registry", type=Path, required=True)
    p.add_argument("--out", type=Path, default=REPO / "docs/bench")
    p = acts.add_parser("sweep")
    p.add_argument("--candidates", type=int, default=120)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--offset", type=int, default=0, help="The first synthetic draw number.")
    p.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if args.action == "plan-write":
        return plan_write(args.generator, args.first_day, args.today)
    if args.action == "plan-check":
        return plan_check()
    if args.action == "catch-up":
        return catch_up(args.registry, args.max, args.jobs, args.today)
    if args.action == "verify-registry":
        return verify_registry(args.registry, args.changed)
    if args.action == "pages":
        return pages(args.registry, args.out)
    return sweep(args.candidates, args.jobs, args.offset, args.out)


if __name__ == "__main__":
    raise SystemExit(main())
