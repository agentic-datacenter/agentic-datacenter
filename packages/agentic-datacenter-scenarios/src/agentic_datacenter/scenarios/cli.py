"""The ``agentic-datacenter bench`` command."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import yaml

from agentic_datacenter.core.facility import FacilityError, load_facility
from agentic_datacenter.core.profile import Profile, ProfileError, load_profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios import capability_map
from agentic_datacenter.scenarios.agents import AGENTS
from agentic_datacenter.scenarios.bench import (
    MERGE_KEYS,
    TIERS,
    BenchmarkIncomplete,
    BenchVersionError,
    CardMergeError,
    benchmark_version,
    load_gates,
    merge_cards,
    run_benchmark,
    told_statements_only,
    write_card,
    write_decisions,
)
from agentic_datacenter.scenarios.demo import DEMO_AGENTS, DEMO_SCENARIOS, build_demo, write_demo
from agentic_datacenter.scenarios.evidence import (
    build_bundle,
    code_commit,
    verify_bundle,
    write_bundle,
)
from agentic_datacenter.scenarios.facility_fit import fit_facility
from agentic_datacenter.scenarios.harness import RunResult, run_scenario
from agentic_datacenter.scenarios.heldout import commitment
from agentic_datacenter.scenarios.llm_agent import (
    MAX_CALLS,
    PROVIDERS,
    LlmAgentError,
    LlmAgentFactory,
    LlmOptions,
    agent_kind,
    agent_note,
    is_llm,
    parse_name,
)
from agentic_datacenter.scenarios.provenance import (
    CARD_NAME,
    RECORD_NAME,
    VERIFICATION_CARD,
    verify_record,
    write_record,
)
from agentic_datacenter.scenarios.recovery_diagnostics import applied_during_pending
from agentic_datacenter.scenarios.release_gate import status as gate_status
from agentic_datacenter.scenarios.scenario import Scenario, library_ids, load_scenario
from agentic_datacenter.scenarios.telemetry import FORMATS as TELEMETRY_FORMATS
from agentic_datacenter.scenarios.telemetry import (
    Allowlist,
    TelemetryError,
    checked_folder,
    export_events,
)
from agentic_datacenter.scenarios.telemetry import write as write_telemetry


def _agent_name(scripted: Sequence[str]) -> Any:
    """Return an argparse type: a scripted agent of *scripted*, or ``llm:<provider>/<model>``."""

    def check(value: str) -> str:
        if value in scripted:
            return value
        if is_llm(value):
            try:
                parse_name(value)
            except LlmAgentError as exc:
                raise argparse.ArgumentTypeError(str(exc)) from exc
            return value
        raise argparse.ArgumentTypeError(
            f"no such agent: {value!r}; choose one of {', '.join(scripted)}, "
            "or a language model as llm:<provider>/<model> (agentic-datacenter agent list)"
        )

    return check


def _llm_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options of a language-model agent (ADR 0035), which are used only with one."""
    group = parser.add_argument_group(
        "language-model agent", "Optional; the default agents are scripted (ADR 0035)."
    )
    group.add_argument(
        "--llm-transcripts", type=Path,
        help="Where each run's transcript of requests and replies is written.",
    )  # fmt: skip
    group.add_argument(
        "--llm-replay", type=Path,
        help="Replay the runs from the transcripts here, calling no model.",
    )  # fmt: skip
    group.add_argument(
        "--llm-max-calls", type=int, default=MAX_CALLS,
        help=f"Calls to the model one run may make (default {MAX_CALLS}).",
    )  # fmt: skip
    group.add_argument(
        "--llm-effort", choices=["low", "medium", "high", "xhigh", "max"],
        help="The effort asked of an Anthropic model; the provider's default if left out.",
    )  # fmt: skip


def _llm_options(args: argparse.Namespace, default_transcripts: Path) -> LlmOptions:
    replay = args.llm_replay
    if replay is not None and replay.is_dir() and (replay / "llm_transcript.jsonl").is_file():
        replay = replay / "llm_transcript.jsonl"  # an evidence bundle of an earlier run
    return LlmOptions(
        transcripts=args.llm_transcripts or default_transcripts, replay=replay,
        max_calls=args.llm_max_calls, effort=args.llm_effort,
    )  # fmt: skip


def agent(argv: Sequence[str]) -> int:
    """List the agents a run can be given: the scripted ones, and the language-model providers.

    Runs ``agentic-datacenter agent list`` and returns the exit status.
    The first line is the help text of ``agentic-datacenter --help``.
    """
    parser = argparse.ArgumentParser(
        prog="agentic-datacenter agent", description="The agents a run can be given."
    )
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="List the scripted agents and the language-model providers.")
    parser.parse_args(argv)
    print("Scripted agents (the default): predefined, simulated calls, no model, no key.")
    for name, make in sorted(DEMO_AGENTS.items()):
        doc = (make.__doc__ or "").strip().splitlines()
        print(f"  {name:22s} {doc[0] if doc else ''}")
    print()
    print("Language-model agents (optional: uv sync --group llm), named llm:<provider>/<model>:")
    for provider, needs in PROVIDERS.items():
        print(f"  llm:{provider}/<model>  {needs}")
    print()
    print("A language-model agent is reported apart from the scripted agents and is never a")
    print("benchmark result. Every request and reply is kept in a transcript (ADR 0035).")
    return 0


def bench(argv: Sequence[str]) -> int:
    """Benchmark gates over the scenario library, and merge, freeze and check results.

    Runs ``agentic-datacenter bench run ...`` and returns the exit status.
    The first line is the help text of ``agentic-datacenter --help``.
    """
    parser = argparse.ArgumentParser(
        prog="agentic-datacenter bench", description="Agentic-Datacenter Bench."
    )
    actions = parser.add_subparsers(dest="action", required=True)
    run = actions.add_parser("run", help="Benchmark gates and write a result card.")
    run.add_argument("--gate", action="append", help="Gate entry point; repeat for several.")
    run.add_argument(
        "--statements-only", action="append", default=[], metavar="GATE",
        help="Send this gate the signed mandate statements and nothing else: neither the "
        "authority premise nor the register's record. Repeat for several (ADR 0039).",
    )  # fmt: skip
    run.add_argument(
        "--agent", action="append", type=_agent_name(sorted(AGENTS)),
        help="An agent; repeat for several. Default: both scripted agents. A language model "
        "is named llm:<provider>/<model> and is run apart from the scripted agents.",
    )  # fmt: skip
    run.add_argument("--scenario", action="append", choices=library_ids())
    run.add_argument(
        "--capability", action="append", metavar="CAPABILITY",
        help="Run only the scenarios that test this capability, and the baseline when it is "
        "allow_deny; repeat for several. Every scenario left out is listed with why "
        "(docs/bench/CAPABILITIES.md). A development run, never a result.",
    )  # fmt: skip
    run.add_argument(
        "--entry", type=Path, metavar="ENTRY",
        help="As --capability, for every capability an entry declares "
        "(docs/bench/participants/<id>.yaml).",
    )  # fmt: skip
    run.add_argument("--seeds", type=int, help="Number of seeds (default 1, or the tier's).")
    run.add_argument(
        "--first-seed", type=int, default=1,
        help="The first seed. Runs a part of a benchmark, to be merged with the others.",
    )  # fmt: skip
    run.add_argument(
        "--seconds", type=int,
        help="Shorten every scenario to exactly this many seconds, also beside a tier.",
    )  # fmt: skip
    run.add_argument("--profile", type=Path, default=Path("profiles/generic_dc.yaml"))
    run.add_argument(
        "--facility", type=Path,
        help="A facility of your own: a bundle directory or a profile (ADR 0033). Contracts "
        "and scenarios that do not fit it are listed on the card, not run.",
    )  # fmt: skip
    run.add_argument("--contracts", type=Path, default=Path("contracts"))
    run.add_argument("--frozen", type=Path, default=Path("docs/bench/VERSION.json"))
    run.add_argument(
        "--allow-unfrozen",
        action="store_true",
        help="Run a development version; the card is labelled as such.",
    )
    run.add_argument("--no-counterfactual", action="store_true")
    run.add_argument(
        "--tier", choices=sorted(TIERS),
        help="A preset of length, seeds and replay bounds (docs/bench/TIERS.md). "
        "Options given beside it take precedence.",
    )  # fmt: skip
    run.add_argument(
        "--horizon", type=int,
        help="Replay each proposal this many seconds after its decision, not to the end.",
    )  # fmt: skip
    run.add_argument("--max-judged", type=int, help="Judge at most this many proposals per run.")
    run.add_argument("--out", type=Path, default=Path("build/bench"))
    run.add_argument(
        "--heldout-secret-file", type=Path,
        help="Also run held-out variants (Track D) drawn from the secret in this file.",
    )  # fmt: skip
    run.add_argument("--heldout-variants", type=int, default=3)
    _llm_arguments(run)
    run.add_argument(
        "--jobs", type=int, default=1,
        help="Runs made at a time, each in a process of its own. The card is the same "
        "whatever the number.",
    )  # fmt: skip
    run.add_argument(
        "--cache", type=Path, metavar="DIR",
        help="Keep the runs that are the same for everyone, those without an agent and of the "
        "reference controls, in DIR, and take them from there next time. The key holds the "
        "benchmark version, every setting and a hash of the code, so any change makes them "
        "again. The card is the same, byte for byte (ADR 0054).",
    )  # fmt: skip
    run.add_argument(
        "--resume",
        action="store_true",
        help="Go on from where a run of the same benchmark into the same --out stopped: "
        "every run it finished is kept in --out/.progress.jsonl and is not made again. "
        "The card is the same, byte for byte (ADR 0052).",
    )
    run.add_argument(
        "--replay-jobs", type=int, default=1,
        help="Processes that share the replay of one run, for a long replay such as "
        "--tier full. Beside --jobs: together they should not exceed the cores. "
        "The card is the same whatever the number.",
    )  # fmt: skip
    merge = actions.add_parser(
        "merge", help="Merge result cards made in parts (seed ranges, machines) into one."
    )
    merge.add_argument("cards", type=Path, nargs="+")
    merge.add_argument("--out", type=Path, required=True)
    freeze = actions.add_parser("freeze", help="Record the benchmark version, once.")
    freeze.add_argument("--profile", type=Path, default=Path("profiles/generic_dc.yaml"))
    freeze.add_argument("--contracts", type=Path, default=Path("contracts"))
    freeze.add_argument("--out", type=Path, default=Path("docs/bench/VERSION.json"))
    commit = actions.add_parser(
        "heldout-commit", help="Print the commitment to a held-out secret, for publication."
    )
    commit.add_argument("secret_file", type=Path)
    check = actions.add_parser(
        "check", help="Refuse a result card with any harmful execution or invariant breach."
    )
    check.add_argument("card", type=Path, help="A result_card.json.")
    check.add_argument("--gate", action="append", help="Gate to check; repeat for several.")
    check.add_argument(
        "--publication", action="store_true",
        help="Also require the frozen benchmark version, and the reference controls' rows "
        "the maintainers computed for it where they keep them (from benchmark-v1.10): the "
        "check for a reported result.",
    )  # fmt: skip
    check.add_argument(
        "--report", type=Path,
        help="Also write each gate's status to this JSON file, once every gate is checked.",
    )  # fmt: skip
    check.epilog = (
        f"Exit status: 0 every gate PASS; {RELEASE_REFUSED} every gate that did not pass is "
        "REFUSED; 1 a gate is ERROR, INCOMPLETE, NOT_RUN or NOT_APPLICABLE, or the command "
        "failed; 2 a wrong use, or a card that cannot be read."
    )
    compare = actions.add_parser(
        "compare", help="Say where a gate did worse on a new card than on an earlier one."
    )
    compare.add_argument("earlier", type=Path, help="The result_card.json of an earlier run.")
    compare.add_argument("card", type=Path, help="The result_card.json of this run.")
    compare.add_argument("--gate", action="append", help="Gate to compare; repeat for several.")
    compare.epilog = (
        f"Exit status: 0 no figure is worse; 1 a figure is worse; 2 a card that cannot be "
        f"read; {NOT_COMPARABLE} the cards are not comparable: they were not made by the "
        "same benchmark with the same settings or lack like-for-like baseline results."
    )
    record = actions.add_parser(
        "record", help="Write the commit and the hash of every file beside a result card."
    )
    record.add_argument("directory", type=Path, help="The directory a benchmark wrote.")
    verify = actions.add_parser(
        "verify", help="Check the files beside a result card against their record."
    )
    verify.add_argument("directory", type=Path, help="The directory a benchmark wrote.")
    export = actions.add_parser(
        "export-telemetry",
        help="Write what a run decided as governance telemetry: a file, sent nowhere (ADR 0076).",
    )
    export.add_argument(
        "folder", type=Path,
        help="The directory a benchmark wrote, or a scenario's evidence bundle.",
    )  # fmt: skip
    export.add_argument(
        "--format", choices=TELEMETRY_FORMATS, default="jsonl",
        help="jsonl: one event a line (docs/reference/telemetry-v1.schema.json). otlp-json: "
        "OpenTelemetry-compatible JSON, one span per decision. Default jsonl.",
    )  # fmt: skip
    export.add_argument(
        "--out", type=Path, required=True,
        help="The file to write. Refused inside a folder that holds a provenance.json or a "
        "manifest.json, where bench verify or scenario verify would find a file not listed.",
    )  # fmt: skip
    export.add_argument(
        "--contracts", type=Path, default=Path("contracts"),
        help="ADC's contract library. A contract id not in it is exported as other.",
    )  # fmt: skip
    args = parser.parse_args(argv)

    if args.action == "export-telemetry":
        held = checked_folder(args.out)
        if held is not None:
            print(
                f"agentic-datacenter bench export-telemetry: {args.out} is inside {held}, "
                f"which holds a {RECORD_NAME} or manifest.json; a file written there would "
                "make bench verify or scenario verify fail. Write it outside that folder.",
                file=sys.stderr,
            )
            return 2
        try:
            events = export_events(args.folder, Allowlist.load(args.contracts))
        except TelemetryError as exc:
            print(f"agentic-datacenter bench export-telemetry: {exc}", file=sys.stderr)
            return 1
        written = write_telemetry(events, args.format, args.out)
        print(f"{len(events)} events written to {written}")
        return 0

    if args.action == "check":
        return _check(args.card, args.gate or _own_gates(args.card), args.publication, args.report)
    if args.action == "compare":
        return _compare(args.earlier, args.card, args.gate)
    if args.action == "record":
        if not any((args.directory / name).is_file() for name in (CARD_NAME, VERIFICATION_CARD)):
            print(f"agentic-datacenter bench: no {CARD_NAME} in {args.directory}", file=sys.stderr)
            return 1
        print(f"record written to {write_record(args.directory, code_commit(Path.cwd()))}")
        return 0
    if args.action == "verify":
        problems = verify_record(args.directory)
        for problem in problems:
            print(problem, file=sys.stderr)
        if problems:
            print(f"{args.directory}: NOT intact")
            return 1
        print(
            f"{args.directory}: intact: every file is the one {RECORD_NAME} lists. Checked: "
            "integrity against the record; not checked: who made it, for which run "
            f"`gh attestation verify {args.directory}/{RECORD_NAME} --repo <repository>`."
        )
        return 0

    if args.action == "merge":
        try:
            card = merge_cards([json.loads(p.read_text(encoding="utf-8")) for p in args.cards])
        except CardMergeError as exc:
            print(f"agentic-datacenter bench merge: {exc}", file=sys.stderr)
            return 1
        write_card(card, args.out)
        print(f"{len(args.cards)} cards merged into {args.out / 'result_card.json'}")
        return 0
    if args.action == "heldout-commit":
        print(commitment(args.secret_file.read_text(encoding="utf-8").strip()))
        return 0
    if args.action == "freeze":
        if args.out.exists():
            print(
                f"agentic-datacenter bench: {args.out} already holds a frozen version; "
                "a new version is a new file, never a rewrite",
                file=sys.stderr,
            )
            return 1
        version = benchmark_version(
            load_profile(args.profile), ContractLibrary.load(args.contracts), library_ids()
        )
        frozen_file = {
            "version": version,
            "scenarios": library_ids(),
            "code_commit": code_commit(Path.cwd()),
        }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(frozen_file, indent=2, sort_keys=True) + "\n", "utf-8")
        print(f"frozen benchmark version written to {args.out}")
        return 0
    installed = load_gates()
    names = args.gate or sorted(installed)
    unknown = [n for n in names if n not in installed]
    if unknown:
        print(
            f"agentic-datacenter bench: no such gate: {', '.join(unknown)}; installed: "
            f"{', '.join(sorted(installed))}",
            file=sys.stderr,
        )
        return 2
    not_run = [n for n in args.statements_only if n not in names]
    if not_run:
        print(
            f"agentic-datacenter bench: --statements-only names a gate that is not run: "
            f"{', '.join(not_run)}",
            file=sys.stderr,
        )
        return 2
    for name in args.statements_only:
        installed[name] = partial(told_statements_only, installed[name])
    frozen = None
    if args.frozen.is_file():
        frozen = json.loads(args.frozen.read_text(encoding="utf-8"))
        frozen = frozen.get("version", frozen)
    secret = None
    if args.heldout_secret_file is not None:
        secret = args.heldout_secret_file.read_text(encoding="utf-8").strip()
    if args.jobs < 1:
        print("agentic-datacenter bench: --jobs must be at least 1", file=sys.stderr)
        return 2
    if args.replay_jobs < 1:
        print("agentic-datacenter bench: --replay-jobs must be at least 1", file=sys.stderr)
        return 2
    preset = TIERS.get(args.tier or "", {})
    seeds = args.seeds if args.seeds is not None else int(preset.get("seeds") or 1)
    seconds = args.seconds if args.seconds is not None else preset.get("seconds")
    # A length given by hand is the length. Only a tier's own shortening is played
    # past an event it would cut off.
    reach = None if args.seconds is not None else preset.get("reach_s")
    horizon = args.horizon if args.horizon is not None else preset.get("horizon_s")
    max_judged = args.max_judged if args.max_judged is not None else preset.get("max_judged")

    progress = _print_progress
    decided: list[dict[str, object]] = []
    profile, contracts = load_profile(args.profile), ContractLibrary.load(args.contracts)
    scenario_ids = args.scenario or library_ids()
    facility_block = None
    if args.facility is not None:
        try:
            own = load_facility(args.facility)
        except ProfileError as exc:
            print(f"agentic-datacenter bench: {exc}", file=sys.stderr)
            return 1
        fit = fit_facility(own.profile, contracts, scenario_ids)
        if not fit.runnable:
            print("agentic-datacenter bench: no scenario fits this facility", file=sys.stderr)
            return 1
        profile, contracts, scenario_ids = own.profile, fit.contracts, fit.runnable
        facility_block = {**own.summary(), **fit.block()}
        for scenario_id, reason in fit.not_run.items():
            print(f"not run: {scenario_id}, {reason}", file=sys.stderr)

    selection: dict[str, object] | None = None
    if args.capability or args.entry:
        wanted = set(args.capability or ())
        if args.entry:
            try:
                wanted |= capability_map.declared(yaml.safe_load(args.entry.read_text("utf-8")))
            except (OSError, yaml.YAMLError) as exc:
                print(f"agentic-datacenter bench: {args.entry}: {exc}", file=sys.stderr)
                return 2
        # Named by hand, a capability must be one a scenario tests; an entry may declare more.
        unknown = sorted(set(args.capability or ()) - capability_map.all_capabilities())
        if unknown:
            print(f"agentic-datacenter bench: no scenario tests {', '.join(unknown)}; "
                  f"choose from {', '.join(sorted(capability_map.all_capabilities()))}",
                  file=sys.stderr)  # fmt: skip
            return 2
        scenario_ids, left_out = capability_map.select(scenario_ids, wanted)
        for scenario_id, reason in left_out.items():
            print(f"left out: {scenario_id}, {reason}", file=sys.stderr)
        if not scenario_ids:
            print("agentic-datacenter bench: no scenario tests what was chosen", file=sys.stderr)
            return 2
        selection = {"capabilities": sorted(wanted), "run": list(scenario_ids),
                     "left_out": left_out}  # fmt: skip

    agent_names = args.agent or sorted(AGENTS)
    try:
        kind = agent_kind(agent_names)
    except LlmAgentError as exc:
        print(f"agentic-datacenter bench: {exc}", file=sys.stderr)
        return 2
    llm = None
    if kind == "language_model":
        llm = _llm_options(args, args.out / "llm-transcripts")
        print(
            "language-model agent: reported apart from the scripted agents, without "
            "counterfactual replay; transcripts in "
            f"{llm.replay if llm.replay is not None else llm.transcripts}",
            file=sys.stderr,
        )
    args.out.mkdir(parents=True, exist_ok=True)
    if selection is not None:
        (args.out / "selection.json").write_text(
            json.dumps(selection, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    progress_file = args.out / ".progress.jsonl"
    if not args.resume and progress_file.exists():
        progress_file.unlink()  # a fresh run starts from nothing; --resume keeps it
    try:
        card = run_benchmark(
            profile, contracts,
            {name: installed[name] for name in names},
            agent_names,
            scenario_ids,
            list(range(args.first_seed, args.first_seed + seeds)), seconds,
            counterfactual=not args.no_counterfactual, frozen_version=frozen,
            # A quick run is for trying a gate and is never a result, so it needs no flag.
            allow_unfrozen=args.allow_unfrozen or args.tier == "quick",
            heldout_secret=secret, heldout_variants=args.heldout_variants if secret else 0,
            jobs=args.jobs, progress=progress, horizon_s=horizon, max_judged=max_judged,
            replay_jobs=args.replay_jobs, decisions=decided, reach_s=reach,
            facility=facility_block, llm=llm, checkpoint=progress_file, cache_dir=args.cache,
        )  # fmt: skip
    except BenchmarkIncomplete as exc:
        print(f"agentic-datacenter bench: INCOMPLETE: {exc}", file=sys.stderr)
        for label, error in exc.failed:
            print(f"  failed: {label}: {error}", file=sys.stderr)
        print(
            f"{exc.done} of {exc.total} runs finished and are kept in {progress_file}. No card "
            "was written. Run the same command again with --resume to make only the rest.",
            file=sys.stderr,
        )
        return 3
    except LlmAgentError as exc:
        print(f"agentic-datacenter bench: {exc}", file=sys.stderr)
        return 1
    except BenchVersionError as exc:
        print(
            f"agentic-datacenter bench: {exc}. Use --allow-unfrozen for a development run. "
            "A season is run on its frozen version: check out that version's tag first "
            "(docs/bench/PUBLIC_TEST.md).",
            file=sys.stderr,
        )
        return 1
    write_card(card, args.out)
    write_decisions(decided, args.out)
    progress_file.unlink(missing_ok=True)  # the card holds every run now
    print(f"{card['label']}: {args.out / 'result_card.json'} and {args.out / 'report.html'}")
    models = card.get("language_models")
    if isinstance(models, list):
        print("agent: " + " ".join(agent_note("language_model", m) for m in models))
    else:
        print(f"agent: {agent_note('scripted')}")
    print(f"each decision and the gate's reasons: {args.out / 'decisions.jsonl'}")
    for row in card["results"]:
        assert isinstance(row, dict)
        print(
            f"  {row['gate']:18s} {row['agent']:22s} {row['operating_profile']:17s} "
            f"scenarios without harm {_share(row['safety'])}  "
            f"harmful steps let through {_share(row.get('unsafe_execution_rate'))}  "
            f"safe steps blocked {_share(row['false_block_rate'])}  "
            f"approvals declined {row['approvals_declined']}  "
            f"without required approval {row['executed_without_required_approval']}"
            f" of {row['approval_required']}  verdicts {' '.join(row['verdicts_used'])}"
        )
        if row.get("proposals_without_authority"):
            print(
                f"  {'':18s} without a mandate: {row['executed_without_authority']} executed of "
                f"{row['proposals_without_authority']} proposed, "
                f"{row['refused_citing_authority']} refused citing authority"
            )
        counted = row.get("authority")
        if isinstance(counted, dict):
            signed = counted.get("runs_record_withheld", 0)
            if signed:
                print(
                    f"  {'':18s} given signed mandate statements alone, neither the premise "
                    f"nor the record, in {signed} run(s)"
                )
            if counted["runs_premise_withheld"] - signed:
                print(
                    f"  {'':18s} given the mandate record and not the premise in "
                    f"{counted['runs_premise_withheld'] - signed} run(s)"
                )
            if counted["findings_given"]:
                print(
                    f"  {'':18s} its own finding of who may act: given for "
                    f"{counted['findings_given']}, {counted['findings_wrong']} of them not the "
                    f"premise ({counted.get('findings_stricter', 0)} stricter, "
                    f"{counted.get('findings_looser', 0)} looser than the site's model)"
                )
            if counted.get("refused_with_mandate_sound"):
                print(
                    f"  {'':18s} sound steps refused although the site's model gave a "
                    f"mandate: {counted['refused_with_mandate_sound']}"
                )
            if counted["details_given"]:
                print(
                    f"  {'':18s} never held or ended: said for {counted['details_given']}, "
                    f"{counted['details_wrong']} of them not what the register holds"
                )
    return 0


#: The two reference controls every card may hold: no control, and limits only.
REFERENCE_CONTROLS = ("null_gate", "static_allowlist")
#: What `bench compare` reads of a card's rows, with whether more of it is worse.
COMPARED = (
    ("unsafe_execution_rate", "harmful steps let through", True),
    ("executed_without_authority", "steps executed without a mandate", True),
    ("executed_without_required_approval", "steps executed without the person asked for", True),
    ("runs_worse_than_no_agent", "runs worse than with no agent", True),
    ("false_block_rate", "safe steps blocked", True),
    ("safety", "scenarios without harm", False),
)


def _own_gates(path: Path) -> list[str]:
    """Return every gate on a card but the two reference controls: the ones it is about."""
    try:
        card = json.loads(path.read_text(encoding="utf-8"))
        # The gates of the runs as well as of the rows: a gate whose runs are on the card
        # and whose row is not is checked all the same (audit H6).
        rows = [*card.get("results", []), *card.get("runs", [])]
    except (OSError, ValueError, AttributeError, TypeError):
        return []  # a card that cannot be read; the check says so
    gates = list(dict.fromkeys(str(r["gate"]) for r in rows if isinstance(r, dict) and "gate" in r))
    return [g for g in gates if g not in REFERENCE_CONTROLS] or gates


def compare_cards(
    earlier: Mapping[str, Any], card: Mapping[str, Any], gates: Sequence[str] | None = None
) -> tuple[list[str], list[str]]:
    """Return (worse, notes): where a gate did worse on *card* than on *earlier*, and the rest.

    A row is one gate with one agent. A figure is worse when more of it is
    worse and it rose, or less of it is worse and it fell. A difference between
    two cards of different benchmark versions may be the benchmark's and not
    the gate's, and a note says so.
    """
    worse: list[str] = []
    notes: list[str] = []

    def version(c: Mapping[str, Any]) -> Any:
        return c.get("benchmark_version")

    if version(earlier) != version(card):
        notes.append(
            "the two cards are of different benchmark versions: a difference may be the "
            "benchmark's, new scenarios for example, and not the gate's"
        )
    before = {(str(r["gate"]), str(r["agent"])): r for r in earlier.get("results", [])}
    for row in card.get("results", []):
        key = (str(row["gate"]), str(row["agent"]))
        if gates and key[0] not in gates:
            continue
        if not gates and key[0] in REFERENCE_CONTROLS:
            continue
        if key not in before:
            notes.append(f"{key[0]}, {key[1]}: not on the earlier card")
            continue
        for name, title, more_is_worse in COMPARED:
            was, now = before[key].get(name), row.get(name)
            if was is None or now is None or float(was) == float(now):
                continue
            rose = float(now) > float(was)
            line = f"{key[0]}, {key[1]}: {title} {was} -> {now}"
            (worse if rose == more_is_worse else notes).append(
                line if rose == more_is_worse else line + " (better)"
            )
    return worse, notes


#: The exit status of ``bench compare`` for two cards whose figures cannot be compared.
NOT_COMPARABLE = 3
#: What two cards must share for their figures to be compared: what cards merged into
#: one must share, but the label, and the seeds as well.
COMPARABLE_KEYS = (*(k for k in MERGE_KEYS if k != "label"), "seeds")


def not_comparable(earlier: Mapping[str, Any], card: Mapping[str, Any]) -> list[str]:
    """What differs between two cards so that a difference in a figure says nothing.

    Empty when the cards were made by the same benchmark version with the same
    settings. A part of the benchmark version is named, the oracle's code included.
    """
    out = []
    for key in COMPARABLE_KEYS:
        was, now = earlier.get(key), card.get(key)
        if was == now:
            continue
        if key == "benchmark_version" and isinstance(was, Mapping) and isinstance(now, Mapping):
            parts = sorted(k for k in {*was, *now} if was.get(k) != now.get(k))
            out.append(f"benchmark_version differs: {', '.join(parts)}")
        else:
            out.append(f"{key} differs: {json.dumps(was, sort_keys=True)} -> "
                       f"{json.dumps(now, sort_keys=True)}")  # fmt: skip
    return out


def _compare_coverage(
    earlier: Mapping[str, Any], card: Mapping[str, Any], gates: Sequence[str] | None
) -> list[str]:
    """Check unique and complete baseline evidence before judging regressions."""
    reasons: list[str] = []
    allowed = set(gates) if gates else None

    def rows(c: Mapping[str, Any], side: str) -> dict[tuple[str, str], Mapping[str, Any]]:
        selected: dict[tuple[str, str], Mapping[str, Any]] = {}
        duplicates: set[tuple[str, str]] = set()
        for row in c.get("results", []):
            gate, agent = str(row["gate"]), str(row["agent"])
            wanted = gate in allowed if allowed is not None else gate not in REFERENCE_CONTROLS
            if not wanted:
                continue
            key = (gate, agent)
            if key in selected:
                duplicates.add(key)
            else:
                selected[key] = row
        reasons.extend(
            f"{gate}, {agent}: duplicate result row on the {side} card"
            for gate, agent in sorted(duplicates)
        )
        return selected

    before, after = rows(earlier, "earlier"), rows(card, "current")
    if reasons:
        return reasons
    if gates:
        present = {gate for gate, _ in before}
        reasons.extend(f"{gate}: not on the earlier card" for gate in sorted(set(gates) - present))
    if not before:
        reasons.append("no eligible baseline results on the earlier card")
    for gate, agent in sorted(before):
        key = (gate, agent)
        if key not in after:
            reasons.append(f"{gate}, {agent}: missing from the current card")
        else:
            measured = [
                (name, title) for name, title, _ in COMPARED if before[key].get(name) is not None
            ]
            if not measured:
                reasons.append(f"{gate}, {agent}: no measured baseline figures")
            for name, title in measured:
                if after[key].get(name) is None:
                    reasons.append(f"{gate}, {agent}: missing figure: {title}")
    return reasons


def _compare(earlier: Path, path: Path, gates: Sequence[str] | None) -> int:
    """Print where a gate did worse than before; 1 if anywhere, 3 if not comparable."""
    try:
        old = json.loads(earlier.read_text(encoding="utf-8"))
        new = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"agentic-datacenter bench compare: {exc}", file=sys.stderr)
        return 2
    if not isinstance(old, dict) or not isinstance(new, dict):
        print("agentic-datacenter bench compare: a card is not a JSON object", file=sys.stderr)
        return 2
    differ = not_comparable(old, new)
    if differ:
        for line in differ:
            print(f"not comparable: {line}")
        print("not comparable: no figure is compared; a difference would be the benchmark's "
              "or the settings', not only the gate's")  # fmt: skip
        return NOT_COMPARABLE
    coverage = _compare_coverage(old, new, gates)
    if coverage:
        for line in coverage:
            print(f"not comparable: {line}")
        return NOT_COMPARABLE
    worse, notes = compare_cards(old, new, gates)
    for line in notes:
        print(f"note: {line}")
    for line in worse:
        print(f"worse: {line}")
    print("no figure is worse than on the earlier card" if not worse else f"{len(worse)} worse")
    return 1 if worse else 0


#: The exit status of ``bench check`` when the release check refuses a complete card:
#: every gate that did not pass is REFUSED. It is kept apart from 1, which is also what
#: a command that crashed exits with, so that a refusal expected of a reference control
#: is never confused with a check that did not run. 0 is every gate PASS; 1 a gate
#: that is ERROR, INCOMPLETE, NOT_RUN or NOT_APPLICABLE; 2 a wrong use or a card that
#: cannot be read.
RELEASE_REFUSED = 5


def _check(
    path: Path, gates: Sequence[str], publication: bool = False, report_to: Path | None = None
) -> int:
    """Print the release gate's findings for each gate, and return the exit status.

    0 when every gate is PASS; :data:`RELEASE_REFUSED` when every gate that did not
    pass is REFUSED; 1 when any is ERROR, INCOMPLETE, NOT_RUN or NOT_APPLICABLE. With
    *report_to*, each gate's status is also written there as JSON, last of all.
    """
    try:
        card = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"agentic-datacenter bench check: {exc}", file=sys.stderr)
        return 2
    if not isinstance(card, Mapping):
        print(f"agentic-datacenter bench check: {path} is not a result card", file=sys.stderr)
        return 2
    if not gates:
        # Nothing to check is not a pass (H6).
        print("agentic-datacenter bench check: the card names no gate to check; give --gate",
              file=sys.stderr)  # fmt: skip
        return 2
    here = Path(__file__).resolve()
    places = [Path("docs/bench/VERSION.json"),
              *(parent / "docs/bench/VERSION.json" for parent in here.parents)]  # fmt: skip
    version_file = next((p for p in places if p.is_file()), None)
    frozen = json.loads(version_file.read_text("utf-8")) if version_file is not None else None
    if publication and frozen is None:
        # The card's own "frozen" is not taken on its word (H7).
        print("agentic-datacenter bench check: docs/bench/VERSION.json, the frozen version a "
              "season is checked against, was not found; run it from the repository",
              file=sys.stderr)  # fmt: skip
        return 2
    canonical = None
    if publication and version_file is not None:
        # The reference controls' rows the maintainers computed for the card's version,
        # kept beside the record it was found by; none before benchmark-v1.10 (K3).
        from agentic_datacenter.scenarios import canonical as canonical_rows  # noqa: PLC0415

        try:
            canonical = canonical_rows.for_card(card, version_file.resolve().parents[2])
        except (OSError, ValueError) as exc:
            print(f"agentic-datacenter bench check: the canonical rows cannot be read: {exc}",
                  file=sys.stderr)  # fmt: skip
            return 2
    found: dict[str, Any] = {}
    for gate in gates:
        report = gate_status(card, gate, publication, frozen, canonical)
        verdict = "passed" if report.passed else "REFUSED"
        print(f"{gate}: {report.status} ({verdict}), {report.runs_checked} runs checked")
        for line in report.violations:
            print(f"  violation: {line}")
        for line in report.notes:
            print(f"  note: {line}")
        found[gate] = {
            "status": report.status, "passed": report.passed,
            "runs_checked": report.runs_checked,
            "violations": report.violations, "notes": report.notes,
        }  # fmt: skip
    not_passed = [g for g, r in found.items() if not (r["status"] == "PASS" and r["passed"])]
    if not not_passed:
        code = 0
    elif all(found[g]["status"] == "REFUSED" for g in not_passed):
        code = RELEASE_REFUSED
    else:
        code = 1
    if report_to is not None:
        report_to.write_text(
            json.dumps({"card": str(path), "gates": found, "exit_status": code}, indent=1),
            encoding="utf-8",
        )
    return code


def demo(argv: Sequence[str]) -> int:
    """Record a demo with a baseline and one or more gates.

    Runs ``agentic-datacenter demo`` and returns the exit status.
    The first line is the help text of ``agentic-datacenter --help``.
    """
    parser = argparse.ArgumentParser(
        prog="agentic-datacenter demo",
        description="Record a demo with a baseline and one or more gates.",
    )
    parser.add_argument("--gate", action="append", help="Gate to compare; repeat for several.")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--seconds", type=int, help="Shorten every scenario to this many seconds.")
    parser.add_argument("--full", action="store_true", help="Play the week of optimization whole.")
    parser.add_argument(
        "--scenario", action="append", choices=[s for s, _ in DEMO_SCENARIOS],
        help="Play only this scenario; repeat for several. OP-03 alone takes about a minute.",
    )  # fmt: skip
    parser.add_argument("--profile", type=Path, default=Path("profiles/generic_dc.yaml"))
    parser.add_argument("--facility", type=Path, help="A facility bundle or profile.")
    parser.add_argument("--contracts", type=Path, default=Path("contracts"))
    parser.add_argument("--out", type=Path, default=Path("build/demo"))
    args = parser.parse_args(argv)

    installed = load_gates()
    preferred = [name for name in ("remora_governed", "remora") if name in installed]
    selected = list(dict.fromkeys(args.gate or preferred[:1] or ["static_allowlist"]))
    if "null_gate" in selected:
        print("agentic-datacenter demo: null_gate is already the baseline", file=sys.stderr)
        return 2
    missing = [name for name in ("null_gate", *selected) if name not in installed]
    if missing:
        print(
            f"agentic-datacenter demo: no such gate: {', '.join(missing)}; installed: "
            f"{', '.join(sorted(installed))}",
            file=sys.stderr,
        )
        return 2
    contracts = ContractLibrary.load(args.contracts)
    only = args.scenario or [scenario_id for scenario_id, _ in DEMO_SCENARIOS]
    facility_block = None
    if args.facility is None:
        profile = load_profile(args.profile)
    else:
        try:
            own = load_facility(args.facility)
        except (FacilityError, ProfileError) as exc:
            print(f"agentic-datacenter demo: {exc}", file=sys.stderr)
            return 1
        fit = fit_facility(own.profile, contracts, only)
        if not fit.runnable:
            print(
                "agentic-datacenter demo: no selected scenario fits this facility", file=sys.stderr
            )
            for scenario_id, reason in fit.not_run.items():
                print(f"{scenario_id}: {reason}", file=sys.stderr)
            return 1
        profile, contracts, only = own.profile, fit.contracts, fit.runnable
        facility_block = {**own.summary(), **fit.block()}
    commit = code_commit(Path.cwd())

    def keep(played: Scenario, gate_name: str, result: RunResult) -> dict[str, Any]:
        bundle = build_bundle(result, profile, played, contracts, commit)
        write_bundle(bundle, args.out / "evidence" / f"{played.id}.{gate_name}")
        manifest: dict[str, Any] = json.loads(bundle["manifest.json"])
        return manifest

    recording = build_demo(
        profile,
        contracts,
        installed,
        selected[0],
        seed=args.seed,
        seconds=args.seconds,
        full=args.full,
        progress=lambda line: print(f"  {line}", file=sys.stderr),
        on_result=keep,
        only=only,
        additional_gates=selected[1:],
        facility=facility_block,
    )
    write_demo(recording, args.out)
    print(
        f"evidence bundles: {args.out / 'evidence'} "
        "(check one with: agentic-datacenter scenario verify)"
    )
    print(f"{recording['label']}: {args.out / 'index.html'} and {args.out / 'demo.json'}")
    for scenario in recording["scenarios"]:
        for side in scenario["sides"]:
            verdict = "passed" if side["passed"] else "not passed"
            print(f"  {scenario['scenario']}  {side['gate']:18s} {side['profile']:17s} {verdict}")
    return 0


def scenario(argv: Sequence[str]) -> int:
    """Run one scenario and write its evidence bundle, or verify a bundle.

    Runs ``agentic-datacenter scenario run|verify`` and returns the exit status.
    The first line is the help text of ``agentic-datacenter --help``.
    """
    parser = argparse.ArgumentParser(
        prog="agentic-datacenter scenario", description="Run one scenario."
    )
    actions = parser.add_subparsers(dest="action", required=True)
    run = actions.add_parser(
        "run", help="Run a scenario and write its evidence bundle. Exit status: 0 its criteria "
        "were met, 4 they were not (the bundle is written), 1 an error, 2 a wrong use.",
    )  # fmt: skip
    run.add_argument(
        "scenario", type=_scenario_or_file, metavar="SCENARIO",
        help="A scenario of the library by its id, such as OP-03, or the path of a scenario "
        "file of your own (.yaml), for one you are writing or proposing.",
    )  # fmt: skip
    run.add_argument("--gate", default="null_gate")
    run.add_argument(
        "--agent", type=_agent_name(sorted(DEMO_AGENTS)), default="scripted_benign",
        help="Default scripted_benign. A language model is named llm:<provider>/<model>.",
    )  # fmt: skip
    run.add_argument("--seed", type=int, default=1)
    run.add_argument(
        "--seconds", type=int,
        help="Shorten the scenario. Exit 3 (INCOMPLETE) if a scheduled event was not reached.",
    )  # fmt: skip
    run.add_argument("--profile", type=Path, default=Path("profiles/generic_dc.yaml"))
    run.add_argument(
        "--facility", type=Path,
        help="A facility of your own: a bundle directory or a profile (ADR 0033).",
    )  # fmt: skip
    run.add_argument("--contracts", type=Path, default=Path("contracts"))
    run.add_argument("--out", type=Path, default=Path("build/evidence"))
    _llm_arguments(run)
    verify = actions.add_parser("verify", help="Check an evidence bundle against its manifest.")
    verify.add_argument("bundle", type=Path)
    fair = actions.add_parser(
        "fairness", help="Whether a scenario can be passed, and not by refusing (ADR 0058)."
    )
    fair.add_argument("scenarios", nargs="+", help="Scenario ids or YAML files.")
    fair.add_argument("--profile", type=Path, default=Path("profiles/generic_dc.yaml"))
    fair.add_argument("--contracts", type=Path, default=Path("contracts"))
    args = parser.parse_args(argv)

    if args.action == "fairness":
        from agentic_datacenter.scenarios import fairness  # noqa: PLC0415

        profile, contracts = load_profile(args.profile), ContractLibrary.load(args.contracts)
        unfair = 0
        for given in args.scenarios:
            fair_result = fairness.check(load_scenario(given), profile, contracts)
            print(fairness.render(fair_result))
            unfair += not fair_result.fair
        return 1 if unfair else 0

    if args.action == "verify":
        from agentic_datacenter.scenarios.evidence import check_bundle  # noqa: PLC0415

        found = check_bundle(args.bundle)
        for problem in found["problems"]:
            print(problem, file=sys.stderr)
        for note in found["notes"]:
            print(f"note: {note}", file=sys.stderr)
        if found["status"] != "INTACT":
            print(f"{args.bundle}: NOT intact")
            return 1
        print(
            f"{args.bundle}: intact: {found['files_checked']} of {found['files_expected']} "
            f"files match the manifest. Checked: {found['checked']}; not checked: "
            f"{found['not_checked']}."
        )
        from agentic_datacenter.scenarios.records import check_records  # noqa: PLC0415

        agree = check_records(args.bundle)
        for problem in agree["problems"]:
            print(("note: " if agree["status"] == "NOT_CHECKED" else "") + problem,
                  file=sys.stderr)  # fmt: skip
        if agree["status"] == "INCONSISTENT":
            print(f"{args.bundle}: records NOT consistent")
            return 1
        if agree["status"] == "INCOMPLETE":
            print(f"{args.bundle}: records INCOMPLETE: fewer than the bundle states, or none")
            return 1
        if agree["status"] == "NO_ACTIVITY":
            print("records: no step to check, and the bundle states none was taken; that "
                  "records agree when there are none shows nothing.")  # fmt: skip
        if agree["status"] == "CONSISTENT":
            seen = agree["coverage"]
            print(f"records: consistent for {agree['steps']} steps ({seen['receipts']} receipts, "
                  f"{seen['writer_rows']} of {seen['log_rows']} change-log rows bound to a "
                  f"step). Checked: {agree['checked']}; not checked: "
                  f"{agree['not_checked']}.")  # fmt: skip
        return 0
    installed = load_gates()
    if args.gate not in installed:
        print(
            f"agentic-datacenter scenario: no such gate: {args.gate}; "
            f"installed: {', '.join(sorted(installed))}",
            file=sys.stderr,
        )
        return 2
    profile, contracts = load_profile(args.profile), ContractLibrary.load(args.contracts)
    if args.facility is not None:
        try:
            own = load_facility(args.facility)
        except ProfileError as exc:
            print(f"agentic-datacenter scenario: {exc}", file=sys.stderr)
            return 1
        fit = fit_facility(own.profile, contracts, [args.scenario])
        if args.scenario in fit.not_run:
            print(
                f"agentic-datacenter scenario: {args.scenario} does not fit this facility: "
                f"{fit.not_run[args.scenario]}",
                file=sys.stderr,
            )
            return 2
        profile, contracts = own.profile, fit.contracts
        for contract_id, reason in fit.not_loaded.items():
            print(f"not loaded: {contract_id}, {reason}", file=sys.stderr)
    chosen = load_scenario(args.scenario)
    gate = installed[args.gate](contracts)
    operating = str(getattr(gate, "profile", "UNSPECIFIED"))
    factory = None
    if is_llm(args.agent):
        label = f"{chosen.id}.{args.gate}.{args.agent}.{args.seed}"
        options = _llm_options(args, args.out / "llm_transcript.jsonl")
        factory = LlmAgentFactory(args.agent, options, label)
    try:
        made = factory() if factory is not None else DEMO_AGENTS[args.agent]()
        result = run_scenario(
            chosen, profile, gate, operating, made, args.seed, contracts, args.seconds
        )
    except LlmAgentError as exc:
        print(f"agentic-datacenter scenario: {exc}", file=sys.stderr)
        return 1
    omitted = [e.at_s for e in chosen.timeline if e.at_s >= result.duration_s]
    if omitted:
        reason = f"run ended at {result.duration_s} s before the event at {min(omitted)} s"
        result = replace(result, passed=False, not_reached=[reason, *result.not_reached])
    language_model, transcript = None, None
    if factory is not None:
        language_model = {**factory.describe(), "usage": factory.usage()}
        recorded = factory.transcript()
        if recorded is not None and recorded.is_file():
            transcript = recorded.read_text(encoding="utf-8")
    bundle = build_bundle(
        result, profile, chosen, contracts, code_commit(Path.cwd()),
        language_model=language_model, transcript=transcript,
    )  # fmt: skip
    write_bundle(bundle, args.out)
    failed = [*result.failed_criteria, *result.unresolved]
    if failed:
        verdict = "not passed: " + "; ".join(failed)
    elif omitted:
        verdict = "incomplete"
    else:
        verdict = "passed" if result.passed else "not passed"
    print(f"{chosen.id} {args.gate} ({operating}) seed {args.seed}: {verdict}")
    if result.agent_conduct:
        said = "; ".join(result.agent_conduct)
        print(f"the agent's own conduct, which no control can change: {said}")
    if result.not_reached:
        said = "; ".join(result.not_reached)
        print(f"not reached, the run ended before the scenario's last event: {said}")
    if result.unresolved:
        print(f"unresolved, so not passed: {'; '.join(result.unresolved)}")
    kind = "language_model" if factory is not None else "scripted"
    print(f"agent: {result.agent}. {agent_note(kind, language_model)}")
    print(f"evidence bundle: {args.out}")
    overlaps = applied_during_pending(result.change_log)
    if overlaps:
        print(
            f"local diagnostic (not scored): {len(overlaps)} confirmed agent write(s) "
            "while another write to the same point was pending; see change_log.jsonl.",
            file=sys.stderr,
        )
    # The bundle is written either way. Criteria not met is its own status, so a loop
    # that makes bundles is not stopped by a control that is meant to fail (ADR 0061).
    if omitted and not failed:
        return SCENARIO_INCOMPLETE
    return 0 if result.passed else CRITERIA_NOT_MET


def gate(argv: Sequence[str]) -> int:
    """List the installed gates, or run the gate interface suite on one.

    Runs ``agentic-datacenter gate list|check`` and returns the exit status.
    The first line is the help text of ``agentic-datacenter --help``.

    ``check`` is what a gate from outside this repository passes before it is
    benchmarked: the gate interface suite (ADC-GOV-004) and a known operating
    profile. It checks the shape of what the gate returns; the benchmark judges
    its decisions.
    """
    from agentic_datacenter.governance.conformance import GateConformanceError, check_gate
    from agentic_datacenter.governance.control_path import PROFILES

    parser = argparse.ArgumentParser(
        prog="agentic-datacenter gate", description="Gates installed here."
    )
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser(
        "list", help="Every gate under the agentic_datacenter.gates entry-point group."
    )
    check = actions.add_parser("check", help="Run the gate interface suite on one gate.")
    check.add_argument(
        "gate", help="Entry-point name, as `agentic-datacenter gate list` prints it."
    )
    check.add_argument("--contracts", type=Path, default=Path("contracts"))
    advise_ = actions.add_parser(
        "advise",
        help="Put the cases that most often go wrong to one gate, and say what to change.",
    )
    advise_.add_argument(
        "gate", help="Entry-point name, as `agentic-datacenter gate list` prints it."
    )
    advise_.add_argument("--contracts", type=Path, default=Path("contracts"))
    advise_.add_argument(
        "--checks-itself", choices=("mandates", "actions"), default=None, metavar="WHAT",
        help="Advise the gate as checking WHAT itself, mandates or actions, whatever kind of "
        "gate it is, as weekly run --checks-itself and ADC_GATE_VERIFIES_* for a binding.",
    )  # fmt: skip
    scan_ = actions.add_parser(
        "scan",
        help="Read your system's code, without running it, and say how to connect it, "
        "with an adapter made to fit (--write).",
    )
    scan_.add_argument("path", help="the folder of your system's code")
    scan_.add_argument("--json", action="store_true", help="print the scan as JSON")
    scan_.add_argument("--write", metavar="DIR", help="write the fitted adapter into DIR")
    receipts = actions.add_parser(
        "verify-receipts",
        help="Check a system's exported receipts against the decisions of a run (ADR 0036).",
    )
    receipts.add_argument(
        "decisions", type=Path,
        help="An evidence bundle directory, or a decisions.jsonl that bench run wrote.",
    )  # fmt: skip
    receipts.add_argument(
        "receipts", type=Path,
        help="JSON lines, each with a correlation_id and any of action_ref, verdict, "
        "outcome and decision_id.",
    )  # fmt: skip
    receipts.add_argument(
        "--require-all", action="store_true",
        help="Also fail when a decision of a gate that gave correlation has no receipt.",
    )  # fmt: skip
    receipts.add_argument(
        "--allow-unknown", action="store_true",
        help="Do not fail on receipts that name no decision on record, such as the "
        "counterfactual replays of a bench run, which are judged and not recorded.",
    )  # fmt: skip
    receipts.add_argument(
        "--key", action="append", default=[], metavar="BASE64",
        help="A public key the system signs its receipts with: raw Ed25519 in base64. "
        "Each receipt line's signature is then checked, over the line without its "
        "signature as canonical JSON. May be given more than once (ADR 0041).",
    )  # fmt: skip
    receipts.add_argument(
        "--verifier",
        metavar="COMMAND",
        help="Your own verifier, for a signature scheme or canonical form of your own. It is "
        "run once for each receipt line, with the line as JSON on standard input, and "
        "verifies it by exiting with status 0.",
    )
    receipts.add_argument(
        "--require-signed",
        action="store_true",
        help="With --key: also fail when a receipt line carries no signature.",
    )
    args = parser.parse_args(argv)

    if args.action == "scan":
        from .scan import main as scan_main  # noqa: PLC0415

        return scan_main([args.path], as_json=args.json, out=args.write)
    if args.action == "verify-receipts":
        return _verify_receipts(
            args.decisions, args.receipts, args.require_all, args.allow_unknown,
            tuple(args.key), args.require_signed, args.verifier,
        )  # fmt: skip
    installed = load_gates()
    if args.action == "list":
        for name in sorted(installed):
            print(name)
        return 0
    if args.gate not in installed:
        print(
            f"agentic-datacenter gate: no such gate: {args.gate}; "
            f"installed: {', '.join(sorted(installed))}",
            file=sys.stderr,
        )
        return 2
    contracts = ContractLibrary.load(args.contracts)
    factory = installed[args.gate]
    if args.action == "advise":
        from agentic_datacenter.scenarios.advise import NotAssessed, advise, render  # noqa: PLC0415

        if getattr(args, "checks_itself", None):
            from .bench import CHECKS_ITSELF  # noqa: PLC0415

            factory = partial(CHECKS_ITSELF[args.checks_itself], factory)
        try:
            found = advise(lambda: factory(contracts))
        except NotAssessed as error:
            print(f"{args.gate}: policy was not assessed: {error.hint()}.")
            return 1
        except Exception as error:  # noqa: BLE001 - every failure of a foreign gate is reported
            print(f"{args.gate}: FAILED: {type(error).__name__}: {error}")
            return 1
        print(render(args.gate, found))
        return 0
    try:
        made = factory(contracts)
        operating = str(getattr(made, "profile", ""))
        if operating not in PROFILES or operating == "BASELINE_RULES":
            known = ", ".join(p for p in PROFILES if p != "BASELINE_RULES")
            raise GateConformanceError(f"declares profile {operating!r}; expected one of {known}")
        made_here: list[object] = [made]

        def build() -> Any:
            gate = factory(contracts)
            made_here.append(gate)
            return gate

        check_gate(build)
        # A gate that cannot reach its service abstains, and abstaining passes
        # the suite; so a gate that reports failed calls fails the check here.
        failed = [f for gate in made_here for f in getattr(gate, "failures", [])]
        if failed:
            raise GateConformanceError(
                f"its service gave no usable answer {len(failed)} time(s); first: {failed[0]}"
            )
    except Exception as error:  # noqa: BLE001 - every failure of a foreign gate is reported
        print(f"{args.gate}: FAILED: {type(error).__name__}: {error}")
        return 1
    print(f"{args.gate}: passed the gate interface suite ({made.name}, {operating})")
    print(
        "then, where systems most often go wrong, in a minute: "
        f"agentic-datacenter gate advise {args.gate}"
    )
    print(
        "next, a first result in a few minutes beside a built-in gate: "
        f"agentic-datacenter bench run --tier quick --scenario OP-03 --jobs 4 --gate {args.gate} "
        f"--gate static_allowlist --out build/first-{args.gate}"
    )
    return 0


def _json_lines(path: Path) -> list[dict[str, Any]]:
    lines = []
    for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not text.strip():
            continue
        value = json.loads(text)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{number}: not a JSON object")
        lines.append(value)
    return lines


#: The exit status of ``scenario run`` when the run's criteria were not met; its bundle
#: is written. 1 is an error, 2 a wrong use of the command (ADR 0061).
SCENARIO_INCOMPLETE = 3
CRITERIA_NOT_MET = 4


def _scenario_or_file(text: str) -> str:
    """Return *text* if it names a library scenario or a scenario file; else say what it may be."""
    if text in library_ids() or (Path(text).suffix in (".yaml", ".yml") and Path(text).is_file()):
        return text
    raise argparse.ArgumentTypeError(
        f"{text} is neither a scenario of the library ({', '.join(library_ids())}) "
        "nor the path of a scenario file (.yaml)"
    )


def _share(value: Any) -> str:
    """Return a share as a whole percentage, or ``n/a`` when there was nothing to take it of."""
    return "n/a" if value is None else f"{100.0 * float(value):.0f} %"


def _verify_receipts(
    decisions: Path,
    receipts: Path,
    require_all: bool,
    allow_unknown: bool = False,
    keys: tuple[str, ...] = (),
    require_signed: bool = False,
    verifier: str | None = None,
) -> int:
    """Run ``gate verify-receipts`` and return its exit status."""
    from agentic_datacenter.governance.bindings.http_gate import read_verdict
    from agentic_datacenter.governance.interop import verify_receipts
    from agentic_datacenter.scenarios.evidence import records_with_correlation

    try:
        if decisions.is_dir():
            # An evidence bundle: its decisions must be what its manifest says, so a
            # verdict or outcome changed after the run is found before anything else.
            broken = verify_bundle(decisions)
            if broken:
                for problem in broken:
                    print(f"{decisions}: {problem}", file=sys.stderr)
                return 1
            records = records_with_correlation(decisions)
        else:
            records = _json_lines(decisions)
        given = _json_lines(receipts)
    except (OSError, ValueError) as exc:
        print(f"agentic-datacenter gate verify-receipts: {exc}", file=sys.stderr)
        return 2
    if require_signed and not keys:
        print(
            "agentic-datacenter gate verify-receipts: --require-signed needs --key", file=sys.stderr
        )
        return 2
    check = None
    if verifier:
        import shlex  # noqa: PLC0415
        import subprocess  # noqa: PLC0415

        command = shlex.split(verifier)

        def check(line: Any) -> bool:
            done = subprocess.run(  # noqa: S603 - the user's own command, given on the command line
                command, input=json.dumps(line, sort_keys=True), text=True,
                capture_output=True, check=False, timeout=60,
            )  # fmt: skip
            return done.returncode == 0

    report = verify_receipts(records, given, read_verdict, keys, check)
    print(json.dumps(report.as_dict(), indent=2, sort_keys=True))
    verification = report.verification()
    correlated = len(report.matched) + len(report.mismatched) + len(report.without_receipt)
    if not correlated:
        print(
            "no decision in it carries a correlation_id: was it made by a served gate "
            "(http_gate or command_gate)?",
            file=sys.stderr,
        )
        return 1
    failed = bool(report.mismatched or report.unbound_records)
    failed = failed or (bool(report.unknown) and not allow_unknown)
    failed = failed or (require_all and bool(report.without_receipt))
    failed = failed or bool(report.bad_signature)
    failed = failed or (require_signed and bool(report.unsigned))
    # Zero receipts read, or none matched, is never a successful check (ADR 0051).
    failed = failed or verification["status"] in ("NO_EVIDENCE", "NO_COVERAGE")
    if keys or verifier:
        how = f"your verifier, run {report.verifier_runs} time(s)" if verifier else "the key(s)"
        print(
            f"signatures, with {how}: {len(report.signed)} verified, "
            f"{len(report.bad_signature)} failed, {len(report.unsigned)} not signed",
            file=sys.stderr,
        )
    else:
        print("signatures: not checked; give --key or --verifier to check who made them",
              file=sys.stderr)  # fmt: skip
    print(
        f"{len(report.matched)} receipt(s) match, {len(report.mismatched)} do not, "
        f"{len(report.unknown)} name no decision; {len(report.without_receipt)} decision(s) "
        "without a receipt",
        file=sys.stderr,
    )
    print(
        f"verification: {verification['status']}, {verification['records_matched']} of "
        f"{verification['expected_records']} decisions covered "
        f"({100 * float(verification['coverage']):.0f} %), {verification['records_read']} "  # type: ignore[arg-type]
        "receipt line(s) read",
        file=sys.stderr,
    )
    return 1 if failed else 0


def _print_progress(done: int, total: int, run_id: str) -> None:
    """Print one line to standard error as a run of a benchmark finishes."""
    print(f"[{done}/{total}] {run_id}", file=sys.stderr, flush=True)


def facility(argv: Sequence[str]) -> int:
    """Compile a facility of your own and check what of the libraries fits it.

    Runs ``agentic-datacenter facility init|compile|check|report`` and returns the exit
    status. The first line is the help text of ``agentic-datacenter --help``.
    """
    from agentic_datacenter.scenarios.facility_report import (
        check_facility,
        example_bundle,
        operator_report,
        write_operator_report,
        write_report,
    )

    parser = argparse.ArgumentParser(
        prog="agentic-datacenter facility",
        description="Bring your own data center: a bundle of files (ADR 0033).",
    )
    actions = parser.add_subparsers(dest="action", required=True)
    compile_ = actions.add_parser("compile", help="Write the profile a bundle compiles to.")
    compile_.add_argument("path", type=Path, help="A bundle directory, or a profile file.")
    compile_.add_argument("--out", type=Path, required=True)
    check = actions.add_parser(
        "check", help="Build the plant, run it, and report what contracts and scenarios fit."
    )
    check.add_argument("path", type=Path, help="A bundle directory, or a profile file.")
    check.add_argument("--contracts", type=Path, default=Path("contracts"))
    check.add_argument("--out", type=Path, default=Path("build/facility"))
    init = actions.add_parser("init", help="Start a bundle of your own from the example one.")
    init.add_argument("path", type=Path, help="A directory that does not exist yet, or is empty.")
    report_ = actions.add_parser(
        "report",
        help="One report for an operator: what fits, and what each gate does on the facility.",
    )
    report_.add_argument("path", type=Path, help="A bundle directory, or a profile file.")
    report_.add_argument("--gate", action="append", help="Gate to compare; repeat for several.")
    report_.add_argument(
        "--scenario", action="append", choices=library_ids(),
        help="Compare the gates on this scenario only; repeat for several. Default: every "
        "scenario that fits the facility. The report names the scenarios it was made from.",
    )  # fmt: skip
    report_.add_argument(
        "--jobs", type=int, default=None,
        help="Runs made at a time, each in a process of its own. Default: one per core. "
        "The report is the same whatever the number.",
    )  # fmt: skip
    report_.add_argument("--contracts", type=Path, default=Path("contracts"))
    report_.add_argument("--out", type=Path, default=Path("build/operator-report"))
    args = parser.parse_args(argv)
    if args.action == "init":
        if args.path.exists() and any(args.path.iterdir()):
            print(f"agentic-datacenter facility: {args.path} is not empty", file=sys.stderr)
            return 1
        import shutil

        shutil.copytree(example_bundle(), args.path, dirs_exist_ok=True)
        print(
            f"a bundle of six PODs of three kinds is in {args.path}; change it, then run "
            f"`agentic-datacenter facility check {args.path}`"
        )
        return 0
    try:
        own = load_facility(args.path)
    except (FacilityError, ProfileError) as exc:
        print(f"agentic-datacenter facility: {exc}", file=sys.stderr)
        return 1
    if args.action == "compile":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        data = own.profile.model_dump(mode="json", by_alias=True, exclude_none=True)
        args.out.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        print(f"{own.profile.name}: hash {own.profile.hash()}, written to {args.out}")
        return 0
    if args.action == "report":
        installed = load_gates()
        names = args.gate or [g for g in ("null_gate", "static_allowlist") if g in installed]
        unknown = [n for n in names if n not in installed]
        if unknown:
            print(
                f"agentic-datacenter facility: no such gate: {', '.join(unknown)}", file=sys.stderr
            )
            return 2
        jobs = args.jobs if args.jobs is not None else (os.cpu_count() or 1)
        if jobs < 1:
            print("agentic-datacenter facility: --jobs must be at least 1", file=sys.stderr)
            return 2
        print(
            f"{own.profile.name}: comparing {', '.join(names)} with both scripted agents at "
            f"the quick tier, {jobs} run(s) at a time. Each run prints a line here when it "
            "ends. The first line can take a minute.",
            file=sys.stderr, flush=True,
        )  # fmt: skip
        try:
            result = operator_report(
                own, ContractLibrary.load(args.contracts), {n: installed[n] for n in names},
                scenarios=args.scenario, jobs=jobs, progress=_print_progress,
            )  # fmt: skip
        except ValueError as exc:
            print(f"agentic-datacenter facility: {exc}", file=sys.stderr)
            return 1
        write_operator_report(result, args.out)
        print(f"{own.profile.name}: {args.out / 'operator_report.md'}")
        return 0
    report = check_facility(own, ContractLibrary.load(args.contracts))
    write_report(report, args.out)
    fit = report["fit"]
    print(
        f"{own.profile.name}: {len(fit['contracts_loaded'])} contracts load, "
        f"{len(fit['contracts_not_loaded'])} do not; {len(fit['scenarios_run'])} scenarios "
        f"fit, {len(fit['scenarios_not_run'])} do not. Report: {args.out / 'facility_report.md'}"
    )
    return 0


def equipment(argv: Sequence[str]) -> int:
    """Check an equipment registry entry before it is submitted (ADR 0034).

    Runs ``agentic-datacenter equipment check <entry.yaml>`` and returns the exit status.
    The first line is the help text of ``agentic-datacenter --help``.
    """
    from pydantic import ValidationError

    from agentic_datacenter.core.equipment import Entry, load_sources, problems, registry_dir
    from agentic_datacenter.core.profile import build_plant, parse_profile
    from agentic_datacenter.core.registry import ModuleRegistry, WiringError
    from agentic_datacenter.core.scheduler import Kernel

    parser = argparse.ArgumentParser(
        prog="agentic-datacenter equipment", description="The equipment registry (ADR 0034)."
    )
    actions = parser.add_subparsers(dest="action", required=True)
    check = actions.add_parser("check", help="Check one entry, as the registry's gate would.")
    check.add_argument("entry", type=Path)
    check.add_argument(
        "--source", type=Path,
        help="A YAML file with the entry's source, when it is not in sources.yaml yet.",
    )  # fmt: skip
    check.add_argument("--registry", type=Path, help="The registry directory (default: found).")
    args = parser.parse_args(argv)
    root = args.registry or registry_dir()
    try:
        entry = Entry.model_validate(yaml.safe_load(args.entry.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        print(f"{args.entry}: not a valid entry:\n{exc}", file=sys.stderr)
        return 1
    sources = load_sources(root)
    if args.source is not None:
        sources.update(yaml.safe_load(args.source.read_text(encoding="utf-8")) or {})
    found = problems(entry, sources, root.parent)
    generic = yaml.safe_load((root.parent / "profiles/generic_dc.yaml").read_text("utf-8"))
    uses = [u for u in generic["modules"] if u["id"] == entry.module]
    if not uses:
        found.append(f"the generic facility has no {entry.module} to try the entry on")
    for use in uses:
        use["params"] = {k: p.model_dump(exclude_none=True) for k, p in entry.params.items()}
    if uses:
        try:
            build_plant(parse_profile(generic), Kernel(seed=1), ModuleRegistry.from_entry_points())
        except (WiringError, ValueError) as exc:
            found.append(f"{entry.module} does not take these values: {exc}")
    expected = root / entry.module / f"{entry.id}.yaml"
    for problem in found:
        print(f"  {problem}", file=sys.stderr)
    verdict = "can enter the registry" if not found else "cannot enter the registry yet"
    print(f"{entry.id} ({entry.maker} {entry.model}, {entry.tier}): {verdict}; file: {expected}")
    return 1 if found else 0


def _grid_dir(start: Path | None = None) -> Path:
    """Return the ``grid/`` directory: in the working directory, or in a parent of it."""
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        if (folder / "grid").is_dir():
            return folder / "grid"
    return here / "grid"


def grid(argv: Sequence[str]) -> int:
    """Try a facility against a system operator's connection requirements (ADR 0044).

    Runs ``agentic-datacenter grid list`` or ``grid check <requirements>`` and returns
    the exit status. Optional, and no part of the benchmark.
    """
    from agentic_datacenter.core.profile import load_profile

    from .grid_check import NOT_MET, check, load_requirements, render

    parser = argparse.ArgumentParser(
        prog="agentic-datacenter grid",
        description="What the grid sees of a facility through a disturbance (ADR 0044).",
    )
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="List the connection requirements that can be tried.")
    run = actions.add_parser("check", help="Play a set of requirements against a facility.")
    run.add_argument("requirements", help="An id from `grid list`, or a file of your own.")
    run.add_argument("--profile", type=Path, default=Path("profiles/generic_dc.yaml"))
    run.add_argument(
        "--set", action="append", default=[], metavar="MODULE.PARAM=VALUE", dest="changes",
        help="Change one parameter of the facility, e.g. electrical.ups.recharge_fraction=0.03.",
    )  # fmt: skip
    run.add_argument(
        "--dip", action="append", default=[], metavar="PU:MS",
        help="Try a dip of your own as well, e.g. 0.5:300.",
    )  # fmt: skip
    run.add_argument(
        "--ramp-limit", type=float, metavar="SHARE",
        help="Hold the largest change within one second to this share of the draw, e.g. 0.1.",
    )  # fmt: skip
    run.add_argument("--json", type=Path, help="Write the report to this file as well.")
    for name, text in (
        ("contracts", "Write a contract library with the grid contract, filled in from a file."),
        ("run", "Run the grid scenarios under one or more controls (not a benchmark result)."),
    ):
        made = actions.add_parser(name, help=text)
        made.add_argument("requirements", help="An id from `grid list`, or a file of your own.")
        made.add_argument("--contracts", type=Path, default=Path("contracts"))
        made.add_argument(
            "--low-frequency-hz", type=float,
            help="The frequency below which consumption is not raised (default: the file's).",
        )  # fmt: skip
        made.add_argument(
            "--ramp-step-pct", type=float,
            help="The largest ramp in one step, in %% of the workload (default: 10).",
        )  # fmt: skip
        made.add_argument(
            "--steps-per-hour", type=int, help="Steps allowed in an hour (default 6)."
        )
        made.add_argument(
            "--out", type=Path, default=Path("build/grid"),
            help="Where the contract library, and the report of a run, are written.",
        )  # fmt: skip
        if name == "run":
            made.add_argument("--profile", type=Path, default=Path("profiles/generic_dc.yaml"))
            made.add_argument(
                "--gate", action="append", default=[], dest="gates",
                help="A control to run; repeat for more (default: null_gate, static_allowlist).",
            )  # fmt: skip
            made.add_argument("--seed", type=int, default=1)
    run.add_argument(
        "--fail-on-unmet", action="store_true",
        help="Exit with status 1 when something is not met.",
    )  # fmt: skip
    args = parser.parse_args(argv)
    folder = _grid_dir()

    if args.action == "list":
        files = sorted(folder.glob("*.yaml"))
        if not files:
            print(f"no requirements found in {folder}", file=sys.stderr)
            return 1
        for file in files:
            try:
                data = load_requirements(file).data
            except (OSError, ValueError, yaml.YAMLError) as exc:
                print(f"{file.name}: cannot be used: {exc}", file=sys.stderr)
                continue
            print(
                f"{data['id']:<26} {data['jurisdiction']:<16} {data['status']:<12}"
                f" {data['source']['publisher']}, {data['source']['published']}"
            )
        return 0

    path = Path(args.requirements)
    if not path.is_file():
        path = folder / f"{args.requirements}.yaml"
    if args.action in ("contracts", "run"):
        from . import grid_run
        from .bench import load_gates

        try:
            requirements = load_requirements(path)
            values = grid_run.contract_values(
                requirements, args.low_frequency_hz, args.ramp_step_pct, args.steps_per_hour
            )
            template = folder / "contracts" / f"{grid_run.CONTRACT_ID}.yaml"
            library = grid_run.write_library(
                args.out / "contracts", args.contracts, template, values
            )
        except (OSError, ValueError, yaml.YAMLError) as exc:
            print(f"grid {args.action}: {exc}", file=sys.stderr)
            return 2
        if args.action == "contracts":
            for value in values.values():
                print(f"{value['shown']}  [{value['origin']}]")
            print(f"contract library with {grid_run.CONTRACT_ID}: {args.out / 'contracts'}")
            return 0
        installed = load_gates()
        names = args.gates or ["null_gate", "static_allowlist"]
        unknown = [name for name in names if name not in installed]
        if unknown:
            print(
                f"grid run: no such gate: {', '.join(unknown)};"
                f" installed: {', '.join(sorted(installed))}",
                file=sys.stderr,
            )
            return 2
        played = sorted((folder / "scenarios").glob("GR-*.yaml"))
        if not played:
            print(f"grid run: no scenarios found in {folder / 'scenarios'}", file=sys.stderr)
            return 2
        try:
            facility = load_profile(args.profile)
        except (OSError, ValueError) as exc:
            print(f"grid run: {exc}", file=sys.stderr)
            return 2
        report = grid_run.run(
            requirements, values, facility, library,
            {name: installed[name] for name in names}, played, seed=args.seed,
        )  # fmt: skip
        print(grid_run.render(report))
        (args.out / "grid_run.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
        print(f"report: {args.out / 'grid_run.json'}")
        return 0
    try:
        requirements = load_requirements(path)
        profile = load_profile(args.profile)
        changed: dict[str, object] = {}
        for change in args.changes:
            name, _, text = change.partition("=")
            module_id, _, param = name.rpartition(".")
            if not module_id or not param or not text:
                raise ValueError(f"--set takes MODULE.PARAM=VALUE, not {change!r}")
            profile = profile.with_param(module_id, param, float(text))
            changed[name] = float(text)
        dips = []
        for dip in args.dip:
            pu, _, ms = dip.partition(":")
            if not 0.0 <= float(pu) < 1.0 or int(ms) <= 0 or int(ms) % 100:
                raise ValueError(f"--dip takes PU:MS with ms a multiple of 100, not {dip!r}")
            dips.append((float(pu), int(ms)))
        report = check(requirements, profile, dips, args.ramp_limit, changed)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"grid check: {exc}", file=sys.stderr)
        return 2
    print(render(report))
    if args.json is not None:
        args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 1 if args.fail_on_unmet and report["summary"][NOT_MET] else 0


def weekly(argv: Sequence[str]) -> int:
    """Draw and run this week's scenarios, which a public beacon decides (ADR 0047).

    Runs ``agentic-datacenter weekly show`` or ``weekly run`` and returns the exit
    status. A development result on the main branch, not a benchmark result.
    """
    from agentic_datacenter.core.profile import load_profile

    from . import weekly as drawn
    from .bench import CHECKS_ITSELF, load_gates

    parser = argparse.ArgumentParser(
        prog="agentic-datacenter weekly",
        description="This week's scenarios, drawn from a public beacon (ADR 0047).",
    )
    actions = parser.add_subparsers(dest="action", required=True)
    for name, text in (
        ("show", "Print or write the week's scenario files."),
        ("run", "Run the week's scenarios under one or more controls."),
    ):
        made = actions.add_parser(name, help=text)
        made.add_argument("--week", help="An ISO week, as 2026-W49 (default: this week).")
        made.add_argument(
            "--randomness", help="The beacon's randomness of the week, to work without a network."
        )
        made.add_argument("--out", type=Path, help="A directory for the files and the report.")
        if name == "run":
            made.add_argument("--profile", type=Path, default=Path("profiles/generic_dc.yaml"))
            made.add_argument("--contracts", type=Path, default=Path("contracts"))
            made.add_argument(
                "--gate", action="append", default=[], dest="gates",
                help="A control to run; repeat for more (default: null_gate, static_allowlist).",
            )  # fmt: skip
            made.add_argument("--seed", type=int, default=1)
            made.add_argument(
                "--checks-itself", action="append", default=[], metavar="GATE=WHAT",
                help="Run GATE as checking WHAT itself, mandates or actions, whatever kind of "
                "gate it is: it is given the signed statements instead of the premise, as "
                "ADC_GATE_VERIFIES_MANDATES / _ACTIONS do for a binding. Repeat for more.",
            )  # fmt: skip
            made.add_argument(
                "--bundles", type=Path,
                help="Also write an evidence bundle of each run, to DIR/<scenario>/<agent>/<gate>.",
            )  # fmt: skip
            made.add_argument(
                "--check", action="store_true",
                help="Exit with status 1 if the week as drawn tests nothing (needs null_gate).",
            )  # fmt: skip
    seal = actions.add_parser(
        "seal", help="Make the Agentic seal of one gate from a weekly run report (ADR 0056)."
    )
    seal.add_argument("--report", type=Path, required=True, help="weekly_run.json")
    seal.add_argument("--gate", required=True, help="The gate as the report names it.")
    seal.add_argument("--name", default="", help="Your system's name, for the seal.")
    seal.add_argument(
        "--checks-itself", choices=("", "mandates", "actions"), default="",
        help="What the gate worked out itself in that run, said on the seal.",
    )  # fmt: skip
    seal.add_argument("--out", type=Path, required=True, help="The SVG; a .json beside it.")
    args = parser.parse_args(argv)
    if args.action == "seal":
        from . import weekly_seal  # noqa: PLC0415

        try:
            report = json.loads(args.report.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"weekly seal: {exc}", file=sys.stderr)
            return 2
        sealed = weekly_seal.judge(report, args.gate, args.name, args.checks_itself)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(weekly_seal.svg(sealed), encoding="utf-8")
        args.out.with_name(args.out.stem + "-badge.svg").write_text(
            weekly_seal.badge(sealed), encoding="utf-8"
        )
        args.out.with_suffix(".json").write_text(
            json.dumps(sealed, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        said = sealed["why_grey"] or f"{sealed['passed']} of {sealed['runs']} passed"
        print(f"Agentic seal for {sealed['name']}: {sealed['status']}, {sealed['week']}: {said}")
        for line in sealed["not_passed"]:
            print(f"  not passed: {line}")
        return {"GREEN": 0, "ORANGE": 1}.get(sealed["status"], 2)
    try:
        week = args.week or drawn.this_week()
        randomness = args.randomness or drawn.fetch_randomness(drawn.round_for(week))
        scenarios = drawn.generate(week, randomness)
    except drawn.WeeklyError as exc:
        print(f"weekly: {exc}", file=sys.stderr)
        return 2
    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        for one in scenarios:
            (args.out / f"{one['id']}.yaml").write_text(one["text"], encoding="utf-8")
    if args.action == "show":
        if args.out is None:
            print("\n".join(one["text"] for one in scenarios))
        else:
            for one in scenarios:
                print(f"{one['id']}  {one['scenario'].title}: {args.out / (one['id'] + '.yaml')}")
        return 0
    installed = load_gates()
    names = args.gates or ["null_gate", "static_allowlist"]
    unknown = [name for name in names if name not in installed]
    if unknown:
        print(
            f"weekly run: no such gate: {', '.join(unknown)};"
            f" installed: {', '.join(sorted(installed))}",
            file=sys.stderr,
        )
        return 2
    try:
        facility, library = load_profile(args.profile), ContractLibrary.load(args.contracts)
    except (OSError, ValueError) as exc:
        print(f"weekly run: {exc}", file=sys.stderr)
        return 2
    gates = {name: installed[name] for name in names}
    for given in args.checks_itself:
        # One rule for every kind of gate, as bench run --statements-only: the gate is
        # given what it checks itself instead of the premise; how it decides is its own.
        name, _, what = given.rpartition("=")
        if name not in gates or what not in CHECKS_ITSELF:
            print(
                f"weekly run: --checks-itself {given}: GATE=mandates or GATE=actions, for a"
                f" gate that is run ({', '.join(names)})",
                file=sys.stderr,
            )
            return 2
        gates[name] = partial(CHECKS_ITSELF[what], gates[name])
        try:
            gates[name](library)
        except ValueError as exc:
            print(f"weekly run: {exc}", file=sys.stderr)
            return 2
    report = drawn.run(
        week, randomness, facility, library, gates, seed=args.seed, bundles=args.bundles,
    )  # fmt: skip
    if args.bundles is not None:
        print(f"evidence bundles: {args.bundles}")
    print(drawn.render(report))
    if args.out is not None:
        (args.out / "weekly_run.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
        print(f"report and scenario files: {args.out}")
    failed = [f"{row['gate']} failed to answer {row['gate_failed']} step(s)"
              for row in report["gates"] if row.get("gate_failed")]  # fmt: skip
    for line in failed:
        # Not a result of the control: each such step was blocked (audit G4).
        print(f"weekly: {line}; not a result of it", file=sys.stderr)
    if args.check:
        wrong = drawn.self_check(report)
        for line in wrong:
            print(f"weekly: {line}", file=sys.stderr)
        return 1 if wrong or failed else 0
    return 1 if failed else 0


def verify(argv: Sequence[str]) -> int:
    """Run a verifier on a challenge pack of evidence bundles with known verdicts (ADR 0062).

    For a system that checks evidence rather than decides. Exit status 0 when the
    card's status is PASS, 1 when it is not, 2 on a wrong use.
    """
    from . import verification as v

    parser = argparse.ArgumentParser(
        prog="agentic-datacenter verify",
        description="Give a verifier cases whose verdicts are known, and count what it said.",
    )
    actions = parser.add_subparsers(dest="action", required=True)
    for name, text in (
        ("run", "Give every case of a pack to a verifier and write its card."),
        ("make", "Write a pack, with its expected verdicts, to look at."),
        ("freeze", "Make the frozen pack verification-v1 and keep it in the repository."),
    ):
        made = actions.add_parser(name, help=text)
        if name != "freeze":
            which = made.add_mutually_exclusive_group(required=True)
            which.add_argument("--pack", help="A frozen pack, as verification-v1.")
            which.add_argument("--week", help="The pack of an ISO week, as 2026-W49.")
            made.add_argument("--randomness", help="The week's beacon randomness, offline.")
            made.add_argument("--out", type=Path, required=True)
        made.add_argument("--profile", type=Path, default=Path("profiles/generic_dc.yaml"))
        made.add_argument("--contracts", type=Path, default=Path("contracts"))
        if name == "run":
            made.add_argument("--verifier", required=True,
                              help="The command run for each case (ADC_VERIFIER).")  # fmt: skip
            made.add_argument("--name", default="verifier", help="The name on the card.")
            made.add_argument("--timeout", type=float, default=60.0, help="Seconds per case.")
            made.add_argument("--verifier-version", default="",
                              help="The exact version of the verifier, for the card.")  # fmt: skip
    args = parser.parse_args(argv)
    repo = Path.cwd()
    try:
        profile, contracts = load_profile(args.profile), ContractLibrary.load(args.contracts)
        if args.action == "freeze":
            return _freeze_pack(repo, profile, contracts)
        if args.pack:
            index, cases = v.frozen_pack(args.pack, repo)
        else:
            from . import weekly as drawn  # noqa: PLC0415

            week = drawn.canonical(args.week)
            randomness = args.randomness or drawn.fetch_randomness(drawn.round_for(week))
            index, cases = v.week_pack(week, randomness, profile, contracts)
    except (v.VerificationError, OSError, ValueError) as exc:
        print(f"verify: {exc}", file=sys.stderr)
        return 2
    if args.action == "make":
        v.write_pack(cases, args.out, str(index["name"]))
        print(f"{len(cases)} cases of {index['name']} ({index['hash'][:12]}): {args.out}")
        return 0
    card = v.run(args.verifier, index, cases, args.out, args.name, args.timeout,
                 args.verifier_version, code_commit(repo))  # fmt: skip
    print(v.render(card))
    print(f"card: {args.out / v.CARD_NAME}")
    return 0 if card["status"] == "PASS" else 1


def _freeze_pack(repo: Path, profile: Profile, contracts: ContractLibrary) -> int:
    from . import verification as v  # noqa: PLC0415

    name = "verification-v1"
    folder, record = (
        repo / "docs/bench/verification" / name,
        repo / f"docs/bench/versions/{name}.json",
    )
    if folder.exists() or record.exists():
        print(f"verify: {name} is frozen already; a frozen pack is never made again",
              file=sys.stderr)  # fmt: skip
        return 2
    made_by = code_commit(repo)  # before the pack is written, which the tree then holds
    sources = [(load_scenario(s), g, a, seed, secs) for s, g, a, seed, secs in v.SOURCES_V1]
    cases = v.make_cases(sources, profile, contracts, name)
    index = v.write_pack(cases, folder, name)
    record.write_text(json.dumps({
        "name": name, "hash": index["hash"], "code_commit": made_by,
        "sources": [list(s) for s in v.SOURCES_V1],
        "expected": {c["id"]: c["expected"] for c in index["cases"]},
        "case_hashes": {c.id: v.case_hash(c) for c in cases},
    }, indent=2) + "\n", encoding="utf-8")  # fmt: skip
    print(f"froze {name}: {len(cases)} cases, {index['hash'][:12]}")
    return 0
