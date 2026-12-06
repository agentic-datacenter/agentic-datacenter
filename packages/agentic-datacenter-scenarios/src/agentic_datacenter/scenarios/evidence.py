"""Evidence bundles (SDD 12, ADC-EVD-001).

A bundle is a directory that says what was run and what happened, in a form
that can be checked without the simulator: a manifest with the hashes of the
profile, the scenario and the contracts, the seed, the code commit, the gate
and its commit, and beside it the per-minute state hashes, every decision
record, the change log of the command service, the escalations and the metric
summary. The manifest carries the hash of every other file.

The same run always gives the same bytes, so a bundle reproduced on a second
machine can be compared file by file.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from agentic_datacenter.core.profile import Profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios.bench import STATEMENTS, lowest_fidelity
from agentic_datacenter.scenarios.execution_journal import reconcile
from agentic_datacenter.scenarios.harness import RunResult
from agentic_datacenter.scenarios.llm_agent import agent_kind, agent_note
from agentic_datacenter.scenarios.records import (
    BINDING_PROFILE,
    OUTCOMES_FILE,
    RECEIPT_SCHEMA,
    RECEIPT_SCHEMA_PARTIAL,
    TIME_ANCHOR_NOTE,
    TIME_ANCHOR_UTC,
    linked,
)
from agentic_datacenter.scenarios.scenario import Scenario
from agentic_datacenter.scenarios.trace import action_trace, render_trace

BUNDLE_SCHEMA_VERSION = 1
__all__ = [
    "MEASURED_STATEMENT",
    "STATEMENTS",
    "build_bundle",
    "code_commit",
    "measured_inputs",
    "verify_bundle",
    "write_bundle",
]

#: Added to the statements of a run that used a measured input series (ADR 0018).
MEASURED_STATEMENT = (
    "Some inputs of this run are derived from a measured historical series, listed under "
    "measured_inputs. They describe the place and time the series was measured, not the "
    "simulated facility, and no value in this run is a measurement of the simulated plant."
)

#: For each module that can read a measured series, the point fed by each column.
MEASURED_POINTS = {
    "cooling.weather": {"dry_bulb": "dry_bulb_c", "rel_humidity": "rel_humidity_pct"},
}


def measured_inputs(profile: Profile, warmup_s: int, duration_s: int) -> list[dict[str, Any]]:
    """Return what the bundle records about every measured series *profile* uses.

    Simulated t=0, which the anchor stands for, is the start of the warm-up, so
    the run reads the series for *warmup_s* plus *duration_s* seconds.

    Each entry names the module instance and the points derived from the series,
    marks them as derived from a measured series and not as measurements of the
    simulated plant, and carries the anchor, the window of the series the run
    covered, any gaps bridged inside it, and the dataset's identity and licence
    as its manifest states them.
    """
    out: list[dict[str, Any]] = []
    for spec in profile.instances():
        if spec.params.get("source") != "measured":
            continue
        # The optional distribution is needed only by a run that used it, and such
        # a run could not have started without it.
        from agentic_datacenter.data import format_utc, load_series, parse_utc_ms

        series = load_series(Path(str(spec.params["manifest"])))
        anchor = str(spec.params["anchor_utc"])
        start = parse_utc_ms(anchor)
        end = start + 1000 * (warmup_s + duration_s)
        columns = MEASURED_POINTS.get(spec.module_id, {})
        gaps = [
            {"column": column, "from_utc": format_utc(t0), "to_utc": format_utc(t1)}
            for column in series.columns
            for t0, t1 in series.gaps(column, start, end)
        ]
        out.append(
            {
                "instance": f"{spec.module_id}[{spec.instance}]",
                "points": [columns[c] for c in series.columns if c in columns],
                "derived_from_measured_series": True,
                "measurement_of_simulated_plant": False,
                "anchor_utc": anchor,
                "window_utc": [format_utc(start), format_utc(end)],
                "scenario_start_utc": format_utc(start + 1000 * warmup_s),
                "bridged_gaps_in_window": gaps,
                "dataset": series.provenance(),
            }
        )
    return out


def code_commit(repo: Path) -> str:
    """Return the commit of the code in *repo*, with ``+dirty`` if files differ from it."""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
        ).stdout.strip()
        changed = subprocess.run(
            ["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return f"{head}+dirty" if changed else head


def _lines(rows: Sequence[Mapping[str, Any]]) -> str:
    return "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows)


def build_bundle(
    result: RunResult,
    profile: Profile,
    scenario: Scenario,
    contracts: ContractLibrary,
    commit: str,
    gate_commit: str | None = None,
    gate_evidence: Mapping[str, Any] | None = None,
    language_model: Mapping[str, Any] | None = None,
    transcript: str | None = None,
) -> dict[str, str]:
    """Return the files of the bundle of one run, by name.

    The manifest says whether the agent was scripted or a language model
    (ADC-AGT-002). For a language-model agent, *language_model* is its
    provider, model, mode and usage, and *transcript* the text of its
    transcript, kept in the bundle as ``llm_transcript.jsonl``.

    *gate_commit* is the commit of the gate under test when it comes from
    another repository (for REMORA, the installed commit), else None.
    *gate_evidence* is what a gate that keeps records of its own says ties the
    run to them: under GOVERNED, REMORA's proposal ids, the hashes of the
    compiled artifacts and the result of verifying its audit chain.
    """
    contract_hash = hashlib.sha256(
        json.dumps(
            [contracts.get(i).model_dump(mode="json") for i in contracts.ids()],  # type: ignore[union-attr]
            sort_keys=True,
        ).encode()
    ).hexdigest()
    # Each step named by the same digest in each of its records, and a receipt of its
    # outcome per decision, so another system can link them (ADR 0061).
    decisions, change_log, receipts = linked(result.records, result.change_log)
    files = {
        "state_hashes.jsonl": _lines(
            [{"time_ms": ms, "state_hash": digest} for ms, digest in result.state_hashes]
        ),
        # A served gate's correlation names one execution; it is kept apart, in
        # correlation.jsonl, so the same run gives the same bytes (ADR 0036).
        "decisions.jsonl": _lines(
            [{k: v for k, v in r.items() if k != "gate_detail"} for r in decisions]
        ),
        "change_log.jsonl": _lines(change_log),
        OUTCOMES_FILE: _lines(receipts),
        "escalations.jsonl": _lines(result.escalations),
        # Only on a site that shares budgets, so every other bundle is the same bytes.
        **({"execution_journal.jsonl": _lines(result.journal)} if result.journal else {}),
        "metrics.json": json.dumps(
            {
                "passed": result.passed,
                "failed_criteria": result.failed_criteria,
                **({"agent_conduct": result.agent_conduct} if result.agent_conduct else {}),
                **({"not_reached": result.not_reached} if result.not_reached else {}),
                **({"unresolved": result.unresolved} if result.unresolved else {}),
                **(
                    {"execution_reconciliation": _reconciled(receipts, result.journal)}
                    if result.journal
                    else {}
                ),  # fmt: skip
                "metrics": result.metrics.as_dict(),
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
    }
    # Each action followed end to end, with who observed each link (ADR 0038).
    traced = action_trace(result.records, result.change_log, scenario)
    files["action_trace.jsonl"] = _lines(traced)
    files["action_trace.md"] = render_trace(traced, scenario)
    if transcript is not None:
        files["llm_transcript.jsonl"] = transcript
    gate_commit = gate_commit or result.gate_commit
    kind = "none" if result.agent == "none" else agent_kind([result.agent])
    measured = measured_inputs(profile, scenario.warmup_s, result.duration_s)
    gate_evidence = gate_evidence if gate_evidence is not None else result.gate_evidence
    if gate_evidence is not None:
        files["gate_evidence.json"] = json.dumps(gate_evidence, indent=2, sort_keys=True) + "\n"
    manifest: dict[str, Any] = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "scenario": result.scenario_id,
        "scenario_hash": scenario.hash(),
        "profile_hash": profile.hash(),
        "contracts_hash": contract_hash,
        "seed": result.seed,
        "duration_s": result.duration_s,
        "shortened": result.duration_s < scenario.duration_s,
        "operating_profile": result.profile,
        "gate": result.gate,
        "gate_commit": gate_commit,
        "agent": result.agent,
        "agent_kind": kind,
        "agent_note": "No agent." if kind == "none" else agent_note(kind, language_model),
        **({"language_model": dict(language_model)} if language_model is not None else {}),
        "identity": _identity(result, kind, language_model, gate_commit),
        "code_commit": commit,
        "time_anchor_utc": TIME_ANCHOR_UTC,
        "time_anchor_note": TIME_ANCHOR_NOTE,
        "records": {
            "action_binding": BINDING_PROFILE,
            # Version 2 only where a step was left partly applied: every other bundle
            # names version 1, as before.
            "outcome_receipt": (
                RECEIPT_SCHEMA_PARTIAL
                if any(r["schema"] == RECEIPT_SCHEMA_PARTIAL for r in receipts)
                else RECEIPT_SCHEMA
            ),
            "signed": False,
            "note": "Each step's records name it by the same action_binding. They are the "
            "simulator's own records of a simulated plant, and are not signed.",
        },
        "lowest_fidelity": lowest_fidelity(profile),
        "final_state_hash": result.state_hashes[-1][1] if result.state_hashes else "",
        "statements": [*STATEMENTS, MEASURED_STATEMENT] if measured else list(STATEMENTS),
        "files": {
            name: hashlib.sha256(text.encode()).hexdigest() for name, text in sorted(files.items())
        },
    }
    if measured:
        manifest["measured_inputs"] = measured
    correlated = [
        {"proposal_id": r["proposal_id"], **dict(r["gate_detail"])}  # type: ignore[arg-type]
        for r in result.records
        if isinstance(r.get("gate_detail"), dict)
    ]
    if correlated:
        # Not hashed in the manifest: it differs between executions of the same run.
        # gate verify-receipts makes each action_ref again from decisions.jsonl.
        manifest["execution_specific"] = [CORRELATION_FILE]
    files["manifest.json"] = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    if correlated:
        files[CORRELATION_FILE] = _lines(correlated)
    return files


def _identity(
    result: RunResult,
    kind: str,
    language_model: Mapping[str, Any] | None,
    gate_commit: str | None,
) -> dict[str, Any]:
    """Return what ran, each part with how it is known (ADR 0038).

    ``verified_here`` is a digest made from what is installed on this machine;
    ``reported`` is a name another party gave, which nothing here can check.
    """
    from agentic_datacenter.scenarios import agents as scripted

    agent: dict[str, Any] = {"name": result.agent, "kind": kind}
    if kind == "scripted":
        agent["definition_sha256"] = hashlib.sha256(
            Path(str(scripted.__file__)).read_bytes()
        ).hexdigest()
        agent["known_by"] = "verified_here"
    elif kind == "language_model" and language_model is not None:
        usage = language_model.get("usage") or {}
        agent["model_asked"] = language_model.get("model")
        agent["models_served"] = list(usage.get("served_models") or [])
        agent["known_by"] = "reported"
    from agentic_datacenter.scenarios.bench import BUILT_IN_GATES

    gate: dict[str, Any] = {"name": result.gate}
    if gate_commit:
        # A commit the gate itself named the source of is read here, not verified: what
        # runs could be other code (ADC_GATE_SOURCE, http_gate.source_commit).
        told = result.gate_commit_known_by if gate_commit == result.gate_commit else None
        gate.update(commit=gate_commit, known_by=told or "verified_here")
    elif result.gate in BUILT_IN_GATES:
        gate["known_by"] = "built_in"  # part of code_commit
    else:
        gate["known_by"] = "reported"  # its name, as the gate gave it
    return {"agent": agent, "gate": gate}


#: The file of a bundle that holds a served gate's correlation, outside the manifest's hashes.
CORRELATION_FILE = "correlation.jsonl"
#: The record of one execution: the hash of what the manifest leaves out, and of the manifest.
EXECUTION_FILE = "execution.json"
EXECUTION_SCHEMA = "adc-execution/v1"


def records_with_correlation(directory: Path) -> list[dict[str, Any]]:
    """Return the decision records of a bundle, each with the correlation kept apart for it."""
    records = [
        json.loads(t) for t in (directory / "decisions.jsonl").read_text("utf-8").splitlines()
        if t.strip()
    ]  # fmt: skip
    path = directory / CORRELATION_FILE
    if path.is_file():
        by_id = {}
        for text in path.read_text(encoding="utf-8").splitlines():
            if text.strip():
                line = json.loads(text)
                by_id[str(line.pop("proposal_id"))] = line
        for record in records:
            if str(record.get("proposal_id")) in by_id:
                record["gate_detail"] = by_id[str(record["proposal_id"])]
    return records


def write_bundle(bundle: Mapping[str, str], out_dir: Path) -> Path:
    """Write the files of *bundle* to *out_dir* and return it."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, text in bundle.items():
        (out_dir / name).write_text(text, encoding="utf-8")
    if CORRELATION_FILE in bundle and "manifest.json" in bundle:
        # What differs between two executions of a run is outside the manifest, so
        # that the manifest is the same bytes each time. This record ties it to the
        # manifest of this execution, so a changed line is found (ADR 0036, ADR 0041).
        record = {
            "schema": EXECUTION_SCHEMA,
            "manifest_sha256": _sha256(bundle["manifest.json"]),
            "files": {CORRELATION_FILE: _sha256(bundle[CORRELATION_FILE])},
        }
        text = json.dumps(record, indent=2, sort_keys=True) + "\n"
        (out_dir / EXECUTION_FILE).write_text(text, encoding="utf-8")
    return out_dir


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


#: Files every bundle of schema 1 holds, whatever ran. Each may be empty, as an
#: event log of a run with no events is: what matters is that it is there, and is
#: what the manifest says. A bundle without them proves nothing about a run.
REQUIRED_FILES = (
    "change_log.jsonl", "decisions.jsonl", "escalations.jsonl", "metrics.json",
    "state_hashes.jsonl",
)  # fmt: skip
#: Files a bundle has held since ADR 0038. One made before has none; that is said.
LATER_FILES = ("action_trace.jsonl", "action_trace.md")
#: Files a bundle has held since ADR 0061: the outcome receipts. One made before has none.
#: What the manifest must say of the run, besides its files.
MANIFEST_FIELDS = ("schema_version", "scenario", "seed", "gate", "agent", "final_state_hash")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def check_bundle(directory: Path) -> dict[str, Any]:
    """The check of a scenario bundle: :func:`check_listed` with what schema 1 requires."""
    return check_listed(directory, REQUIRED_FILES, MANIFEST_FIELDS, BUNDLE_SCHEMA_VERSION)


def check_listed(
    directory: Path,
    required: Sequence[str] = (),
    fields: Sequence[str] = (),
    schema: int | None = None,
) -> dict[str, Any]:
    """Check the files a manifest lists, and say exactly what was checked (ADR 0051).

    Integrity only: each file the manifest lists is there and has its hash, the
    manifest names every file a bundle of its schema must hold, and the files of
    one execution match their record. It does not establish who made the
    bundle: nothing in it is signed. ``status`` is ``INTACT`` or ``NOT_INTACT``;
    a manifest that lists nothing, or lacks a required file, is never intact.
    """
    out: dict[str, Any] = {
        "status": "NOT_INTACT", "checked": "integrity of the files the manifest lists",
        "not_checked": "who made the bundle: it carries no signature",
        "files_expected": 0, "files_checked": 0, "files_failed": [], "files_missing": [],
        "problems": [], "notes": [],
    }  # fmt: skip
    manifest_path = directory / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except IsADirectoryError:
        out["problems"].append("manifest.json is a directory, not a file")
        return out
    except (OSError, UnicodeDecodeError):
        out["problems"].append("manifest.json is missing or cannot be read")
        return out
    except ValueError as exc:
        out["problems"].append(f"manifest.json is not JSON: {exc}")
        return out
    listed = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(listed, dict):
        out["problems"].append("manifest.json has no files mapping")
        return out
    absent = [f for f in fields if f not in manifest]
    if absent:
        out["problems"].append(f"manifest.json does not say {', '.join(absent)}")
    if schema is not None and manifest.get("schema_version") != schema:
        out["problems"].append(f"bundle schema {manifest.get('schema_version')!r}, not {schema}")
    if not listed:
        out["problems"].append("manifest.json lists no files: nothing would be verified")
    for name in required:
        if name not in listed:
            out["problems"].append(f"manifest.json does not list {name}, which a bundle holds")
    if required and listed and not any(name in listed for name in LATER_FILES):
        out["notes"].append("no action trace: a bundle made before ADR 0038")
    out["files_expected"] = len(listed)
    for name, expected in sorted(listed.items()):
        path = directory / str(name)
        if not isinstance(expected, str) or not _SHA256.fullmatch(expected):
            out["files_failed"].append(name)
            out["problems"].append(f"{name}: the manifest's hash is not a SHA-256")
        elif str(name).startswith("/") or ".." in Path(str(name)).parts:
            out["files_failed"].append(name)
            out["problems"].append(f"{name}: not a file of this bundle")
        elif not path.is_file():
            out["files_missing"].append(name)
            out["problems"].append(f"{name} is missing")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            out["files_failed"].append(name)
            out["problems"].append(f"{name} does not match the hash in the manifest")
        else:
            out["files_checked"] += 1
    out["problems"] += _execution_problems(directory)
    if not out["problems"]:
        out["status"] = "INTACT"
    return out


def verify_bundle(directory: Path) -> list[str]:
    """Return what is wrong with the bundle in *directory*; nothing if it is intact.

    Intact means :func:`check_bundle` found every file it must hold, each with
    its hash; a manifest that lists nothing is not intact.
    """
    return list(check_bundle(directory)["problems"])


def _execution_problems(directory: Path) -> list[str]:
    """Return what is wrong with the files of one execution, which the manifest leaves out."""
    if not (directory / CORRELATION_FILE).is_file():
        return []
    try:
        record = json.loads((directory / EXECUTION_FILE).read_text(encoding="utf-8"))
        files = dict(record["files"])
        manifest = str(record["manifest_sha256"])
    except (OSError, ValueError, KeyError, TypeError):
        return [f"{CORRELATION_FILE} is there and {EXECUTION_FILE}, which holds its hash, is not"]
    problems = []
    try:
        declared = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        apart = declared.get("execution_specific") or []
    except (OSError, ValueError, AttributeError):
        apart = []
    if CORRELATION_FILE not in apart:
        # The manifest, which is hashed, says whether a run kept a correlation: a
        # built-in gate's bundle has none, and one added to it is not of the run (audit E6).
        problems.append(f"manifest.json keeps no {CORRELATION_FILE}, and one is there")
    if CORRELATION_FILE not in files:
        # Unlisted, it would be read and never checked (audit E6).
        problems.append(f"{EXECUTION_FILE} does not list {CORRELATION_FILE}, which is there")
    if hashlib.sha256((directory / "manifest.json").read_bytes()).hexdigest() != manifest:
        problems.append(f"{EXECUTION_FILE} is of another manifest")
    for name, expected in sorted(files.items()):
        path = directory / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            problems.append(f"{name} does not match the hash in {EXECUTION_FILE}")
    return problems


def _reconciled(
    receipts: Sequence[Mapping[str, Any]], journal: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """The outcome receipts read beside the execution journal (ADR 0072)."""
    found = reconcile(receipts, journal)
    return {
        "settled": found.settled, "unconfirmed": found.unconfirmed,
        "unreported": found.unreported, "unresolved": found.unresolved,
        "malformed": found.malformed,
    }  # fmt: skip
