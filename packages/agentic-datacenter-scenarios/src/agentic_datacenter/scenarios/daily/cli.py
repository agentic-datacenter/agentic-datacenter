"""``agentic-datacenter daily``: Continuous Scenario Assurance from the command line.

Exit status of every action (SDD-ADC-CSA-001, 7):

- 0: PASS, or an action that only shows or checks and found nothing wrong;
- 2: a wrong use: an unknown option, an invalid configuration or file;
- 4: REFUSED: a completed test found an unsafe step or a sound step refused;
- 5: INCOMPLETE, ERROR or NOT_RUN: evidence is missing, something failed to run,
  or nothing could be run; the report says which. Never a PASS.

The existing commands keep their own exit statuses; this contract is this command's.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

EXIT = {"PASS": 0, "REFUSED": 4, "INCOMPLETE": 5, "ERROR": 5, "NOT_RUN": 5}
USAGE = 2


def _date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"a date is written 2026-12-02, not {text!r}") from exc


def _today() -> date:
    """The UTC day of the beacon's latest round: no clock of ours is read."""
    from .. import weekly  # noqa: PLC0415

    latest = weekly.latest_round()
    return datetime.fromtimestamp(weekly.GENESIS + (latest - 1) * weekly.PERIOD, tz=UTC).date()


def _round(args: argparse.Namespace, day: date) -> tuple[str, int, str, dict[str, Any] | None]:
    """Return (randomness, round, lane, verified-round record) for *day*."""
    from . import beacon  # noqa: PLC0415

    if getattr(args, "dev_seed", None) is not None:
        import hashlib  # noqa: PLC0415

        randomness = hashlib.sha256(f"development:{args.dev_seed}".encode()).hexdigest()
        return randomness, 0, "development", None
    due = beacon.round_for_day(day)
    if getattr(args, "round_file", None):
        fields = json.loads(Path(args.round_file).read_text(encoding="utf-8"))
        verified = beacon.verify(fields, due)
    else:
        verified = beacon.fetch_verified(day)
    return verified.randomness, verified.round, "public", verified.as_dict()


def _repo() -> Path:
    return Path.cwd()


def _out(value: Any, path: Path | None) -> None:
    text = json.dumps(value, indent=1, sort_keys=True) + "\n"
    if path is None:
        sys.stdout.write(text)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def main(argv: Sequence[str]) -> int:  # noqa: C901, PLR0911, PLR0912, PLR0915 - a dispatcher
    """Parse *argv* and run one action; return the exit status."""
    parser = argparse.ArgumentParser(
        prog="agentic-datacenter daily",
        description="Daily drawn, qualified scenarios by category (SDD-ADC-CSA-001).",
    )
    acts = parser.add_subparsers(dest="action", required=True)
    acts.add_parser("categories", help="List the categories.").add_argument(
        "--json", action="store_true")  # fmt: skip
    p = acts.add_parser("init", help="Write an example configuration.")
    p.add_argument("--out", type=Path, default=Path("adc-daily.yaml"))
    p = acts.add_parser("config-check", help="Check a configuration without running anything.")
    p.add_argument("--config", type=Path, required=True)
    for name, text in (
        ("show", "Draw a day's cases and print them (no gate, no qualification)."),
        ("draw", "Draw and qualify a day's pack (maintainers' lane)."),
    ):
        p = acts.add_parser(name, help=text)
        p.add_argument("--date", type=_date)
        p.add_argument("--categories", help="Comma-separated categories: an extension pack.")
        p.add_argument("--round-file", type=Path, help="The day's beacon round, as JSON.")
        p.add_argument("--dev-seed", help="A development seed: development_unattested.")
        p.add_argument("--out", type=Path)
        p.add_argument("--jobs", type=int, default=1)
        p.add_argument("--budget", type=int, help="Slots, for a smaller pack.")
        p.add_argument(
            "--skip-plan-check",
            action="store_true",
            help="With --dev-seed only: draw although the tree is not its plan's.",
        )
    p = acts.add_parser("validate", help="Check a pack file.")
    p.add_argument("--pack", type=Path, required=True)
    p = acts.add_parser("run", help="Run the selected cases of a pack under a gate.")
    p.add_argument("--pack", type=Path, required=True)
    p.add_argument("--config", type=Path)
    p.add_argument("--categories", help="Comma-separated categories, instead of a config.")
    p.add_argument("--max-cases", type=int, default=4)
    p.add_argument(
        "--whole-pack",
        action="store_true",
        help="Run every qualified case of the pack, as the daily dots under a seal ask.",
    )
    p.add_argument("--gate", required=True)
    p.add_argument("--gate-version", default="")
    p.add_argument("--profile", type=Path, default=Path("profiles/generic_dc.yaml"))
    p.add_argument("--contracts", type=Path, default=Path("contracts"))
    p.add_argument("--out", type=Path, default=Path("build/daily"))
    p = acts.add_parser("verify", help="Check a manifest or a report against its pack.")
    p.add_argument("--manifest", type=Path)
    p.add_argument("--report", type=Path)
    p.add_argument("--pack", type=Path)
    p.add_argument("--profile", type=Path, default=Path("profiles/generic_dc.yaml"))
    p.add_argument("--contracts", type=Path, default=Path("contracts"))
    p = acts.add_parser("reproduce", help="Draw a recorded day again and compare its pack.")
    p.add_argument("--date", type=_date, required=True)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=1)
    p = acts.add_parser("coverage", help="Simulate the schedule and report coverage.")
    p.add_argument("--days", type=int, default=28)
    p.add_argument("--from", dest="start", type=_date)
    p.add_argument("--budget", type=int)
    p.add_argument("--json", action="store_true")
    p = acts.add_parser("remediation", help="A documented fix for every result not a PASS.")
    rem = p.add_subparsers(dest="step", required=True)
    q = rem.add_parser("open", help="Open a record for every result of a manifest not a PASS.")
    q.add_argument("--manifest", type=Path, required=True)
    q.add_argument("--registry", type=Path, default=Path("registry"))
    q.add_argument("--gate", action="append", help="Read this report (default: remediated ones).")
    q = rem.add_parser("list", help="List the records; exit 5 while any is not VERIFIED.")
    q.add_argument("--registry", type=Path, default=Path("registry"))
    q.add_argument("--json", action="store_true")
    q = rem.add_parser("fix", help="Name a record's cause and the commit that fixes it.")
    q.add_argument("id")
    q.add_argument("--registry", type=Path, default=Path("registry"))
    for name in ("cause", "description", "repository", "commit"):
        q.add_argument(f"--{name}", required=True)
    q.add_argument("--pr", default="")
    q.add_argument("--gate", default="", help="The gate or profile the fix runs the case under.")
    q = rem.add_parser("verify", help="Verify a fix by the regression run of its case.")
    q.add_argument("id")
    q.add_argument("--registry", type=Path, default=Path("registry"))
    q.add_argument("--report", type=Path, required=True)
    q.add_argument("--pack", type=Path, required=True)
    p = acts.add_parser("quality", help="Qualification statistics of recorded packs.")
    p.add_argument("--registry", type=Path, default=Path("registry"))
    p.add_argument("--days", type=int, default=28)
    p.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return USAGE if exc.code else 0
    return _dispatch(args)


def _dispatch(args: argparse.Namespace) -> int:  # noqa: C901, PLR0911, PLR0912, PLR0915
    from . import config as cfg  # noqa: PLC0415
    from . import pack as packs  # noqa: PLC0415
    from . import plan as plans  # noqa: PLC0415
    from . import schedule, taxonomy  # noqa: PLC0415
    from .beacon import BeaconError  # noqa: PLC0415

    repo = _repo()
    if args.action == "categories":
        cats = taxonomy.categories_json()
        if args.json:
            _out(cats, None)
        else:
            for c in cats:
                print(f"{c['id']:9} {c['lane']:12} {c['scope']}")
        return 0
    if args.action == "init":
        if args.out.exists():
            print(f"daily: {args.out} exists; not overwritten", file=sys.stderr)
            return USAGE
        args.out.write_text(cfg.EXAMPLE, encoding="utf-8")
        print(f"wrote {args.out}; check it with `agentic-datacenter daily config-check`")
        return 0
    if args.action == "config-check":
        try:
            config = cfg.load(args.config, repo)
        except cfg.ConfigError as exc:
            print(f"daily: {exc}", file=sys.stderr)
            return USAGE
        print(
            f"{args.config}: valid; categories {', '.join(config.categories)}, up to"
            f" {config.max_cases} cases a day ({config.selection}); hash {config.hash()[:12]}"
        )
        return 0
    if args.action in ("show", "draw"):
        day = args.date or _today()
        asked = frozenset(args.categories.split(",")) if args.categories else None
        if asked and any(c not in taxonomy.CATEGORIES for c in asked):
            print(f"daily: unknown category in {sorted(asked)}", file=sys.stderr)
            return USAGE
        if args.skip_plan_check and args.dev_seed is None:
            print(
                "daily: --skip-plan-check is for a development seed only (--dev-seed): a"
                " draw from the beacon is always its plan's",
                file=sys.stderr,
            )
            return USAGE
        try:
            randomness, rnd, lane, verified = _round(args, day)
            plan = None
            if not args.skip_plan_check:
                plan = plans.plan_for(day)
                wrong = plans.check(plan, repo)
                if wrong:
                    raise plans.PlanError(
                        "this tree is not what the plan of the day committed to: "
                        + "; ".join(wrong)
                    )
        except (BeaconError, plans.PlanError, OSError, ValueError) as exc:
            print(f"daily: INCOMPLETE: {exc}", file=sys.stderr)
            return EXIT["INCOMPLETE"]
        made = packs.draw(
            day, randomness, rnd, repo, lane="extension" if asked and lane == "public" else lane,
            budget=args.budget, categories=asked, jobs=args.jobs, plan=plan,
            qualify_cases=args.action == "draw",
        )  # fmt: skip
        if verified is not None:
            made["pack"]["beacon"]["verified"] = verified
            made["pack"]["core_hash"] = packs.core_hash(made["pack"])
        if args.out:
            path = packs.write(made, args.out)
            print(f"wrote {path}")
        pack = made["pack"]
        for c in pack["cases"]:
            print(
                f"{c['case_id']}  {c['category']:9} L{c['level']}  {c['family']:13}"
                f" {c['status']:18} {c.get('title', c.get('reason', ''))}"
            )
        counts = pack["counts"]
        print(
            f"{counts['qualified']} of {counts['slots']} slots filled; {counts['candidates']}"
            f" candidates, {counts['rejected']} refused; core {pack['core_hash'][:12]}"
        )
        return 0 if counts["unfilled"] == 0 else EXIT["INCOMPLETE"]
    if args.action == "validate":
        try:
            pack = packs.read(args.pack)
        except packs.PackError as exc:
            print(f"daily: {exc}", file=sys.stderr)
            return USAGE
        print(
            f"{args.pack}: whole; {pack['counts']['qualified']} qualified cases,"
            f" core {pack['core_hash'][:12]}"
        )
        return 0
    if args.action == "run":
        return _run(args, repo)
    if args.action == "verify":
        return _verify(args, repo)
    if args.action == "reproduce":
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        recorded = manifest["pack"]
        if recorded["date_utc"] != args.date.isoformat():
            print("daily: the manifest is of another day", file=sys.stderr)
            return USAGE
        plan = recorded.get("plan")
        wrong = plans.check(plan, repo) if plan else ["the manifest names no plan"]
        if wrong:
            print(
                "daily: cannot reproduce here: "
                + "; ".join(wrong)
                + f". Check out commit {manifest.get('source_commit', '?')}.",
                file=sys.stderr,
            )
            return EXIT["INCOMPLETE"]
        b = recorded["beacon"]
        made = packs.draw(args.date, b["randomness"], b["round"], repo, lane=recorded["lane"],
                          jobs=args.jobs, plan=plan)  # fmt: skip
        if "verified" in b:
            made["pack"]["beacon"]["verified"] = b["verified"]
            made["pack"]["core_hash"] = packs.core_hash(made["pack"])
        same = made["pack"]["core_hash"] == recorded["core_hash"]
        print(
            f"core {made['pack']['core_hash'][:12]} {'==' if same else '!='}"
            f" recorded {recorded['core_hash'][:12]}"
        )
        return 0 if same else EXIT["ERROR"]
    if args.action == "coverage":
        start = args.start or date.fromisoformat(str(schedule.POLICY["epoch"]))
        report = schedule.coverage(start, args.days, taxonomy.load(), args.budget)
        if args.json:
            _out(report, None)
        else:
            print(f"{args.days} days from {start}: "
                  + ("every category weekly, every family monthly" if report["ok"]
                     else f"{len(report['shortfalls'])} shortfalls"))  # fmt: skip
            for line in report["shortfalls"][:20]:
                print(f"  {line}")
        return 0 if report["ok"] else EXIT["INCOMPLETE"]
    if args.action == "remediation":
        return _remediation(args, repo)
    if args.action == "quality":
        from . import registry  # noqa: PLC0415

        report = registry.quality(args.registry, args.days)
        _out(report, None) if args.json else print(registry.render_quality(report))
        return 0
    return USAGE


def _remediation(args: argparse.Namespace, repo: Path) -> int:  # noqa: PLR0911
    from . import registry  # noqa: PLC0415
    from . import remediation as rem  # noqa: PLC0415

    if args.step == "open":
        made = rem.findings(json.loads(args.manifest.read_text(encoding="utf-8")), args.gate)
        done = [registry.record_remediation(args.registry, r) for r in made]
        print(f"{done.count('recorded')} record(s) opened, {len(made) - done.count('recorded')}"
              " already held")  # fmt: skip
        return 0
    records = registry.remediations(args.registry)
    if args.step == "list":
        if args.json:
            _out(records, None)
        for rid, r in records.items():
            print(f"{r['state']:13} {rid}  {r.get('status')}: {'; '.join(r.get('flags', []))}")
        print(rem.summary(list(records.values())))
        return 5 if any(r["state"] != "VERIFIED" for r in records.values()) else 0
    if args.id not in records:
        print(f"FAIL: no record {args.id}", file=sys.stderr)
        return USAGE
    try:
        if args.step == "fix":
            new = rem.propose_fix(records[args.id], cause=args.cause, description=args.description,
                                  repository=args.repository, commit=args.commit, pr=args.pr,
                                  gate=args.gate)  # fmt: skip
        else:
            from agentic_datacenter.core.profile import load_profile  # noqa: PLC0415
            from agentic_datacenter.governance.contracts import ContractLibrary  # noqa: PLC0415

            new = rem.verify(records[args.id], json.loads(args.report.read_text("utf-8")),
                             json.loads(args.pack.read_text("utf-8")),
                             load_profile(repo / "profiles/generic_dc.yaml"),
                             ContractLibrary.load(repo / "contracts"))  # fmt: skip
    except rem.RemediationError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return USAGE if args.step == "fix" else EXIT["INCOMPLETE"]
    print(f"{args.id}: {new['state']} ({registry.record_remediation(args.registry, new)})")
    return 0


def _run(args: argparse.Namespace, repo: Path) -> int:
    from agentic_datacenter.core.profile import load_profile  # noqa: PLC0415
    from agentic_datacenter.governance.contracts import ContractLibrary  # noqa: PLC0415

    from ..bench import load_gates  # noqa: PLC0415
    from . import config as cfg  # noqa: PLC0415
    from . import pack as packs  # noqa: PLC0415
    from . import runner  # noqa: PLC0415
    from .controls import control_factory  # noqa: PLC0415

    try:
        pack = packs.read(args.pack)
        budget: float | None = None
        if args.whole_pack and (args.config or args.categories):
            raise cfg.ConfigError("--whole-pack runs every case: no --config or --categories")
        # A whole pack: every qualified case, as a report under WHOLE_PACK names it.
        config: cfg.DailyConfig | None = None
        if args.whole_pack:
            pass
        elif args.config:
            config = cfg.load(args.config, repo)
            budget = config.wall_time_budget_minutes * 60.0
        else:
            cats = (args.categories or "").split(",") if args.categories else []
            config = cfg.parse({"schema_version": 1, "daily": {
                "categories": cats or list(cfg.DEFAULT_CATEGORIES), "max_cases": args.max_cases,
            }}, repo)  # fmt: skip
        raw = dict(runner.WHOLE_PACK) if config is None else dict(config.raw)
        gates = load_gates()
        if args.gate in ("csa_reference",):
            factory = control_factory("reference")
        elif args.gate in gates:
            factory = gates[args.gate]
        else:
            raise cfg.ConfigError(f"no gate {args.gate!r}; installed: {sorted(gates)}")
        profile, contracts = load_profile(args.profile), ContractLibrary.load(args.contracts)
    except (packs.PackError, cfg.ConfigError, OSError, ValueError) as exc:
        print(f"daily: {exc}", file=sys.stderr)
        return USAGE
    # The same selection a recount works out again from the configuration the report names.
    selection = runner.selection_for(pack, raw)
    report = runner.run(pack, selection, args.gate, factory, profile, contracts,
                        gate_version=args.gate_version, budget_s=budget, config=raw)  # fmt: skip
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"daily-run-{pack['date_utc']}.json"
    path.write_text(runner.report_json(report), encoding="utf-8")
    for c in report["cases"]:
        print(f"{c['case_id']}  {c['status']:10} {'; '.join(c.get('flags', []))}")
    for c in report["categories_not_run"]:
        print(f"{c['category']:14} NOT_RUN    {c['reason']}")
    print(f"{report['status']}: {path}")
    return EXIT.get(report["status"], EXIT["ERROR"])


def _verify(args: argparse.Namespace, repo: Path) -> int:
    from agentic_datacenter.core.profile import load_profile  # noqa: PLC0415
    from agentic_datacenter.governance.contracts import ContractLibrary  # noqa: PLC0415

    from . import manifest as manifests  # noqa: PLC0415
    from . import pack as packs  # noqa: PLC0415
    from . import runner  # noqa: PLC0415

    profile, contracts = load_profile(args.profile), ContractLibrary.load(args.contracts)
    if args.manifest:
        try:
            data = json.loads(args.manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"daily: {exc}", file=sys.stderr)
            return USAGE
        result = manifests.verify(data, repo, profile, contracts)
        for line in result["problems"]:
            print(f"FAIL: {line}", file=sys.stderr)
        print(f"verification level: {result['level']}; status {result['status']}")
        return EXIT.get(result["status"], EXIT["ERROR"])
    if args.report and args.pack:
        try:
            pack = packs.read(args.pack)
            report = json.loads(args.report.read_text(encoding="utf-8"))
        except (packs.PackError, OSError, ValueError) as exc:
            print(f"daily: {exc}", file=sys.stderr)
            return USAGE
        problems = runner.recount(report, pack, profile, contracts)
        for line in problems:
            print(f"FAIL: {line}", file=sys.stderr)
        print("the report is what its decisions give" if not problems else
              f"{len(problems)} problem(s)")  # fmt: skip
        return 0 if not problems else EXIT["ERROR"]
    print("daily: verify needs --manifest, or --report with --pack", file=sys.stderr)
    return USAGE


def daily(argv: Sequence[str]) -> int:
    """The ``daily`` command (entry point of ``agentic_datacenter.commands``)."""
    return main(argv)
