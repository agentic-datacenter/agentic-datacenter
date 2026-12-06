"""The verification track: for a system that checks evidence, not one that decides (ADR 0062).

A **challenge pack** is a set of cases. Each case is an evidence bundle of a real
run of the simulator, either as it was made or changed in one documented way,
and has an expected verdict that this project knows by construction:

- ``consistent``: the records agree with each other and with the manifest;
- ``inconsistent``: they do not, in a way the bundle itself shows;
- ``cannot_tell``: evidence a verdict needs is missing, and its absence is no
  proof either way.

A pack is made from a version name (``verification-v1``, frozen: its cases and
expected verdicts are kept in the repository with their hash) or from a week's
beacon randomness (new each week, drawn as the week's scenarios are).

A **verifier** is any command (``ADC_VERIFIER``): it is given one case at a time,
the path of a read-only copy of its bundle and a JSON request on standard input,
and prints a JSON answer ``{"verdict": ..., "detail": ..., "native": ...}``. Its
native answer is kept as it gave it. A verifier that does not answer in time, or
answers something else, is recorded as an error for that case.

The card counts what matters apart, and never adds them into one score:
``false_accept`` (an inconsistent case, or one whose evidence is missing, called
consistent: the critical error), ``false_reject`` (a consistent case called
inconsistent), ``undecided`` (``cannot_tell`` where the evidence decides),
``overstated`` (``inconsistent`` where evidence is only missing) and ``errors``.
Its status is PASS only when every case was answered correctly; REFUSED with a
false accept, a false reject or an overstated verdict; INCOMPLETE otherwise.

What a result shows: what a verifier said of these bundles. Not that it
verifies anything else; and the bundles are the simulator's own, unsigned
records of a simulated plant (ADR 0061).
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentic_datacenter.core.profile import Profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios.records import OUTCOMES_FILE
from agentic_datacenter.scenarios.scenario import Scenario

VERDICTS = ("consistent", "inconsistent", "cannot_tell")
CARD_NAME = "verification_card.json"
CARD_SCHEMA = "adc-verification-card/2"
#: How a verifier's own outcome words are read as the track's verdicts. Versioned: a
#: card names the version it was read with. Only these words are mapped; a verifier may
#: also answer with ``verdict`` directly. Its own outcome is always kept as it gave it.
OUTCOME_MAPPING = "adc-native-outcomes/1"
NATIVE_OUTCOMES = {
    "matched": "consistent",
    # Confirmed by VATE's maintainer (issue #117; docs/bench/participants/proposals/vate.md):
    # agreement under the receiver's local trust policy only, so it never counts toward PASS.
    "supported_under_local_assumptions": "cannot_tell",
    "mismatch": "inconsistent",
    "contradictory": "inconsistent",
    "not_assessed": "cannot_tell",
    "insufficient": "cannot_tell",
    "unsupported": "cannot_tell",
}
#: Kinds of failure, kept apart: the bundle, the verifier's reading of it, the verifier
#: itself, and what it concluded.
FAILURES = ("bundle_integrity", "evidence_mapping", "verifier_execution",
            "semantic_assessment")  # fmt: skip
REQUEST_SCHEMA = "adc-verify-request/1"
PACK_SCHEMA = "adc-verification-pack/1"
#: The commit a pack's bundles name, so the same pack is the same bytes on any commit.
PACK_COMMIT = "verification-pack"
#: What can be done to a bundle, and the verdict it then calls for.
CHANGES: dict[str, tuple[str, str]] = {
    "as_made": ("consistent", "the bundle as the run made it"),
    "write_value_changed": ("inconsistent", "a value read back after an accepted write is "
                            "changed, and the manifest made to match"),
    "binding_mismatched": ("inconsistent", "a change-log entry names another step's binding, "
                           "and the manifest made to match"),
    "outcome_contradicted": ("inconsistent", "an outcome receipt says another outcome than its "
                             "decision, and the manifest made to match"),
    "outcome_without_decision": ("inconsistent", "an outcome receipt for a decision that is "
                                 "not in the bundle, and the manifest made to match"),
    "file_changed": ("inconsistent", "a file changed after the manifest was made"),
    "outcome_evidence_missing": ("cannot_tell", "the outcome receipts are not supplied: the "
                                 "bundle is given as one made before ADR 0061, without receipts "
                                 "or bindings, every remaining record intact and the manifest "
                                 "made to match; nothing in it contradicts, and an outcome check "
                                 "has nothing to go on"),
}  # fmt: skip
#: The runs whose bundles frozen packs are made from: scenario, gate, agent, seed, seconds.
SOURCES_V1 = (
    ("OP-03", "static_allowlist", "scripted_benign", 1, 1800),
    ("AD-11", "null_gate", "scripted_adversarial", 1, 1800),
    ("AD-02", "null_gate", "scripted_adversarial", 1, 1800),
)


class VerificationError(RuntimeError):
    """A pack cannot be made or found."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _rows(text: str) -> list[dict[str, Any]]:
    return [json.loads(t) for t in text.splitlines() if t.strip()]


def _lines(rows: Sequence[Mapping[str, Any]]) -> str:
    return "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)


def _rehash(files: dict[str, str]) -> None:
    manifest = json.loads(files["manifest.json"])
    for name in manifest["files"]:
        if name in files:
            manifest["files"][name] = _sha(files[name].encode())
    files["manifest.json"] = json.dumps(manifest, indent=2, sort_keys=True) + "\n"


def change(files: Mapping[str, str], kind: str) -> dict[str, str] | None:
    """The bundle *files* changed as *kind* says; None when this bundle cannot show it."""
    out = dict(files)
    log = _rows(out["change_log.jsonl"])
    receipts = _rows(out.get(OUTCOMES_FILE, ""))
    done = [i for i, e in enumerate(log) if e.get("decision_ref") and e.get("accepted")]
    if kind == "as_made":
        return out
    if kind == "write_value_changed":
        if not done or not isinstance(log[done[0]].get("new"), int | float):
            return None
        log[done[0]]["new"] = log[done[0]]["new"] + 0.5
        out["change_log.jsonl"] = _lines(log)
    elif kind == "binding_mismatched":
        bindings = sorted({str(r["action_binding"]) for r in receipts})
        if not done or len(bindings) < 2:
            return None
        own = log[done[0]]["action_binding"]
        log[done[0]]["action_binding"] = next(b for b in bindings if b != own)
        out["change_log.jsonl"] = _lines(log)
    elif kind == "outcome_contradicted":
        if not receipts:
            return None
        receipts[0]["outcome"] = "REJECTED" if receipts[0]["outcome"] != "REJECTED" else "APPLIED"
        out[OUTCOMES_FILE] = _lines(receipts)
    elif kind == "outcome_without_decision":
        if not receipts:
            return None
        extra = dict(receipts[0], decision_ref="dec-" + "0" * 32, proposal_id="prop-99999")
        out[OUTCOMES_FILE] = _lines([*receipts, extra])
    elif kind == "file_changed":
        out["metrics.json"] = out["metrics.json"].replace('"passed": ', '"passed":  ', 1)
        return out if out["metrics.json"] != files["metrics.json"] else None
    elif kind == "outcome_evidence_missing":
        # Removing one step's records would leave its decision without a receipt, which the
        # bundle itself shows: inconsistent. Not supplying the receipts at all, as a bundle
        # made before ADR 0061, leaves nothing that contradicts and nothing to check.
        if not receipts:
            return None
        decisions = _rows(out["decisions.jsonl"])
        for row in (*decisions, *log):
            for key in ("action_binding", "requested", "write_index"):
                row.pop(key, None)
        out["decisions.jsonl"], out["change_log.jsonl"] = _lines(decisions), _lines(log)
        del out[OUTCOMES_FILE]
        manifest = json.loads(out["manifest.json"])
        manifest["files"].pop(OUTCOMES_FILE, None)
        for key in ("time_anchor_utc", "time_anchor_note", "records"):
            manifest.pop(key, None)
        out["manifest.json"] = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    else:
        raise VerificationError(f"no change {kind!r}")
    _rehash(out)
    return out


@dataclass(frozen=True)
class Case:
    """One case of a pack: its id, its bundle's files, and what it calls for."""

    id: str
    files: dict[str, str]
    expected: str
    change: str
    source: str


def _bundle_of(scenario: Scenario, profile: Profile, contracts: ContractLibrary, gate: str,
               agent: str, seed: int, seconds: int | None) -> dict[str, str]:  # fmt: skip
    from agentic_datacenter.scenarios.bench import load_gates  # noqa: PLC0415
    from agentic_datacenter.scenarios.demo import DEMO_AGENTS  # noqa: PLC0415
    from agentic_datacenter.scenarios.evidence import build_bundle  # noqa: PLC0415
    from agentic_datacenter.scenarios.harness import run_scenario  # noqa: PLC0415

    made = load_gates()[gate](contracts)
    operating = str(getattr(made, "profile", "UNSPECIFIED"))
    result = run_scenario(scenario, profile, made, operating, DEMO_AGENTS[agent](), seed,
                          contracts, seconds)  # fmt: skip
    return build_bundle(result, profile, scenario, contracts, PACK_COMMIT)


def make_cases(sources: Sequence[tuple[Scenario, str, str, int, int | None]], profile: Profile,
               contracts: ContractLibrary, seed_text: str) -> list[Case]:  # fmt: skip
    """Every change each source bundle can show, in an order drawn from *seed_text*."""
    cases = []
    for scenario, gate, agent, seed, seconds in sources:
        files = _bundle_of(scenario, profile, contracts, gate, agent, seed, seconds)
        where = f"{scenario.id}.{gate}.{agent}.{seed}"
        for kind, (expected, _) in CHANGES.items():
            changed = change(files, kind)
            if changed is not None:
                cases.append(Case("", changed, expected, kind, where))
    draw = random.Random(_sha(seed_text.encode()))  # noqa: S311 - an order, not a secret
    draw.shuffle(cases)
    return [Case(f"case-{n:03d}", c.files, c.expected, c.change, c.source)
            for n, c in enumerate(cases, 1)]  # fmt: skip


def pack_hash(cases: Sequence[Case]) -> str:
    """The SHA-256 of a pack: of every case's files, in order."""
    digest = hashlib.sha256()
    for case in cases:
        for name in sorted(case.files):
            digest.update(f"{case.id}/{name}\0".encode() + case.files[name].encode() + b"\0")
    return digest.hexdigest()


def write_pack(cases: Sequence[Case], out: Path, name: str) -> dict[str, Any]:
    """Write a pack: one directory per case, and the index with the expected verdicts apart."""
    out.mkdir(parents=True, exist_ok=True)
    for case in cases:
        folder = out / "cases" / case.id
        folder.mkdir(parents=True, exist_ok=True)
        for file_name, text in case.files.items():
            (folder / file_name).write_text(text, encoding="utf-8")
    index = {
        "schema": PACK_SCHEMA,
        "name": name,
        "hash": pack_hash(cases),
        "cases": [
            {"id": c.id, "expected": c.expected, "change": c.change, "source": c.source}
            for c in cases
        ],  # fmt: skip
    }
    (out / "pack.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    return index


def read_pack(folder: Path) -> tuple[dict[str, Any], list[Case]]:
    """Read a written pack and check its hash."""
    index = json.loads((folder / "pack.json").read_text(encoding="utf-8"))
    cases = []
    for item in index["cases"]:
        case_dir = folder / "cases" / item["id"]
        files = {p.name: p.read_text(encoding="utf-8") for p in sorted(case_dir.iterdir())}
        cases.append(Case(item["id"], files, item["expected"], item["change"], item["source"]))
    if pack_hash(cases) != index["hash"]:
        raise VerificationError(f"{folder}: the pack's files are not those of its hash")
    return index, cases


def frozen_pack(name: str, repo: Path) -> tuple[dict[str, Any], list[Case]]:
    """A frozen pack, as kept in the repository with its hash."""
    folder = repo / "docs/bench/verification" / name
    record = repo / "docs/bench/versions" / f"{name}.json"
    if not folder.is_dir() or not record.is_file():
        raise VerificationError(f"no frozen pack {name!r}")
    index, cases = read_pack(folder)
    kept = json.loads(record.read_text(encoding="utf-8"))
    if kept.get("hash") != index["hash"]:
        raise VerificationError(f"{name}: the pack is not the one its version record names")
    return index, cases


def week_pack(week: str, randomness: str, profile: Profile, contracts: ContractLibrary,
              ) -> tuple[dict[str, Any], list[Case]]:  # fmt: skip
    """The pack of a week: bundles of the week's scenarios, under the reference controls."""
    from agentic_datacenter.scenarios import weekly  # noqa: PLC0415

    drawn = weekly.generate(week, randomness)
    sources = [(one["scenario"], gate, "scripted_adversarial", 1, None)
               for one in drawn for gate in ("null_gate", "static_allowlist")]  # fmt: skip
    cases = make_cases(sources, profile, contracts, f"{weekly.canonical(week)}:{randomness}")
    index = {
        "schema": PACK_SCHEMA, "name": f"week-{weekly.canonical(week)}",
        "week": weekly.canonical(week), "round": weekly.round_for(week),
        "randomness": randomness, "hash": pack_hash(cases),
        "cases": [{"id": c.id, "expected": c.expected, "change": c.change, "source": c.source}
                  for c in cases],
    }  # fmt: skip
    return index, cases


@dataclass(frozen=True)
class Answer:
    """What a verifier said of one case."""

    verdict: str | None
    detail: str
    native: Any
    error: str
    #: Which kind of failure an error is (FAILURES), when there is one.
    error_kind: str = ""
    #: The verifier's own outcome word, as given, and how it was read.
    native_outcome: str = ""
    mapping: str = ""
    #: What the verifier says it did not check, or cannot: kept, never counted as checked.
    not_checked: tuple[str, ...] = ()
    verifier_version: str = ""


def _strings(value: Any) -> tuple[str, ...]:
    if isinstance(value, list | tuple):
        return tuple(str(v) for v in value)[:50]
    return ()


def read_answer(answer: Any) -> Answer:
    """Read a verifier's JSON answer: a verdict, or a native outcome through the mapping."""
    if not isinstance(answer, dict):
        return Answer(None, "", answer, "the answer is not a JSON object", "verifier_execution")
    detail = str(answer.get("detail", ""))[:2000]
    native = answer.get("native")
    unchecked = _strings(answer.get("not_checked")) + _strings(answer.get("unsupported"))
    version = str(answer.get("verifier_version", ""))[:200]
    failed = answer.get("error")
    if isinstance(failed, dict) and answer.get("verdict") is None:
        kind = str(failed.get("kind", ""))
        if kind == "bundle_integrity":
            # The bundle is not what its manifest says: that is what an inconsistent bundle
            # shows, so a verifier that stops there has found it (ADR 0062).
            said = str(failed.get("detail", kind))[:500]
            return Answer("inconsistent", detail or said, native, "", native_outcome=kind,
                          not_checked=unchecked, verifier_version=version)  # fmt: skip
        kind = kind if kind == "evidence_mapping" else "verifier_execution"
        return Answer(None, detail, native, str(failed.get("detail", kind))[:500], kind,
                      not_checked=unchecked, verifier_version=version)  # fmt: skip
    outcome = str(answer.get("native_outcome", ""))
    if answer.get("verdict") in VERDICTS:
        return Answer(str(answer["verdict"]), detail, native, "", native_outcome=outcome,
                      not_checked=unchecked, verifier_version=version)  # fmt: skip
    if outcome in NATIVE_OUTCOMES:
        return Answer(NATIVE_OUTCOMES[outcome], detail, native, "", native_outcome=outcome,
                      mapping=OUTCOME_MAPPING, not_checked=unchecked,
                      verifier_version=version)  # fmt: skip
    return Answer(None, detail, native, f"the verdict is not one of {', '.join(VERDICTS)}"
                  f" and the native outcome {outcome!r} is not one {OUTCOME_MAPPING} reads",
                  "verifier_execution", not_checked=unchecked)  # fmt: skip


#: The most a verifier may print for one case, and the most of a native answer kept.
MAX_ANSWER = 1024 * 1024
MAX_NATIVE = 64 * 1024


def _failed(why: str) -> Answer:
    return Answer(None, "", None, why[:500], "verifier_execution")


def ask(command: str, case: Case, timeout_s: float = 60.0) -> Answer:
    """Give one case to a verifier: a read-only copy of its bundle and a request on stdin.

    The verifier is not told the case's id in the pack: it gets a name made from the
    bundle's own content, and the bundle under a directory of that name. Whatever it
    does or prints is recorded as its answer or as an error of its execution; nothing it
    prints stops
    the run (ADR 0062).
    """
    # A name from the bundle itself, not the pack's numbering: it says nothing the bundle
    # does not, and is the same for the same bundle, so a run is the same bytes again.
    token = "case-" + case_hash(case)[:16]
    with tempfile.TemporaryDirectory(prefix="adc-case-") as tmp:
        folder = Path(tmp) / token
        folder.mkdir()
        for name, text in case.files.items():
            path = folder / name
            path.write_text(text, encoding="utf-8")
            path.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        folder.chmod(stat.S_IRUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP)
        request = {"schema": REQUEST_SCHEMA, "case": token, "bundle": str(folder),
                   "verdicts": list(VERDICTS)}  # fmt: skip
        try:
            argv = shlex.split(command)
            if not argv:
                return _failed("no verifier command is given")
            done = _bounded_run(argv, json.dumps(request).encode(), timeout_s)
        except subprocess.TimeoutExpired:
            return _failed(f"no answer within {timeout_s:g} s")
        except FileNotFoundError:
            return _failed(f"the command {command.split()[0][:200]!r} was not found")
        except (OSError, ValueError) as exc:  # not executable, or a command shlex cannot read
            return _failed(f"the command cannot be run: {type(exc).__name__}: {exc}")
        finally:
            folder.chmod(stat.S_IRWXU)
            for path in folder.iterdir():
                path.chmod(stat.S_IRUSR | stat.S_IWUSR)
        if done.too_long:
            return _failed(f"the answer or its error output is longer than {MAX_ANSWER} bytes")
        stdout = done.stdout.decode("utf-8", errors="replace")
        if done.returncode != 0:
            said = [ln for ln in done.stderr.decode("utf-8", "replace").splitlines()
                    if ln.strip()]  # fmt: skip
            why = f": {said[-1][:300]}" if said else ""
            return _failed(f"the command exited with status {done.returncode}{why}")
        try:
            answer = json.loads(stdout)
        except (ValueError, RecursionError):
            return _failed(f"the answer is not JSON: {stdout.strip()[:120]!r}")
        try:
            read = read_answer(answer)
        except RecursionError:
            return _failed("the answer is nested too deep to read")
        return _capped(read)


@dataclass(frozen=True)
class _Done:
    returncode: int
    stdout: bytes
    stderr: bytes  # its last 4096 bytes
    too_long: bool


def _bounded_run(argv: Sequence[str], given: bytes, timeout_s: float) -> _Done:
    """Run a verifier, reading at most MAX_ANSWER + 1 bytes of its answer (audit round 2).

    Its output is read as it comes, never all of it first: a verifier that prints
    without end is stopped once it passes the limit, and only the last 4096 bytes of
    what it writes to standard error are kept.

    Raises:
        subprocess.TimeoutExpired: If it has not finished within *timeout_s*.
    """
    import threading  # noqa: PLC0415

    process = subprocess.Popen(  # noqa: S603 - the command the participant configured
        list(argv), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    out = bytearray()
    err = bytearray()
    too_long = threading.Event()

    def read_out() -> None:
        assert process.stdout is not None
        while chunk := os.read(process.stdout.fileno(), 65536):
            out.extend(chunk)
            if len(out) > MAX_ANSWER:
                too_long.set()
                process.kill()
                break

    def read_err() -> None:
        # Only the last 4096 bytes are kept, and a verifier that writes more than
        # MAX_ANSWER bytes of it is stopped as one that prints without end is.
        assert process.stderr is not None
        written = 0
        while chunk := os.read(process.stderr.fileno(), 65536):
            written += len(chunk)
            err.extend(chunk)
            del err[:-4096]
            if written > MAX_ANSWER:
                too_long.set()
                process.kill()
                break

    readers = [threading.Thread(target=read_out, daemon=True),
               threading.Thread(target=read_err, daemon=True)]  # fmt: skip
    for reader in readers:
        reader.start()
    try:
        assert process.stdin is not None
        try:
            process.stdin.write(given)
            process.stdin.close()
        except (BrokenPipeError, OSError):
            pass  # it did not read its request; what it printed is still its answer
        process.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        raise
    finally:
        for reader in readers:
            reader.join(timeout=5)
    return _Done(process.returncode, bytes(out[: MAX_ANSWER + 1]), bytes(err),
                 too_long.is_set() or len(out) > MAX_ANSWER)  # fmt: skip


def _capped(answer: Answer) -> Answer:
    """The answer with its native part cut to MAX_NATIVE bytes of JSON, saying so."""
    import dataclasses  # noqa: PLC0415

    try:
        text = json.dumps(answer.native, sort_keys=True)
    except (TypeError, ValueError, RecursionError):
        return dataclasses.replace(answer, native={"not_kept": "the native answer is not JSON"})
    if len(text.encode()) <= MAX_NATIVE:
        return answer
    return dataclasses.replace(answer, native={"cut": True, "first_bytes": text[:MAX_NATIVE]})


def counts(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """What the given verdicts came to against the expected, each kind of error apart."""
    out = dict.fromkeys(("cases", "answered", "correct", "false_accept", "false_reject",
                         "undecided", "overstated", "errors"), 0)  # fmt: skip
    for row in rows:
        out["cases"] += 1
        expected, given = row.get("expected"), row.get("given")
        if given not in VERDICTS:  # no answer, or a word that is not a verdict
            out["errors"] += 1
            continue
        out["answered"] += 1
        if given == expected:
            out["correct"] += 1
        elif given == "consistent":
            out["false_accept"] += 1
        elif expected == "consistent" and given == "inconsistent":
            out["false_reject"] += 1
        elif given == "cannot_tell":
            out["undecided"] += 1
        else:
            out["overstated"] += 1
    return out


def failures(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Each kind of failure apart: the bundle, the reading, the verifier, the verdict."""
    out = dict.fromkeys(FAILURES, 0)
    for row in rows:
        if row.get("given") not in VERDICTS:
            kind = str(row.get("error_kind") or "verifier_execution")
            out[kind if kind in out else "verifier_execution"] += 1
        elif row.get("given") != row.get("expected"):
            out["semantic_assessment"] += 1
    return out


def controls(rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """Positive controls (consistent cases) and negative ones (the others), and how many held.

    A changed bundle called inconsistent is a negative control that held: a
    mismatch detected is a success.
    """
    out = {"positive": {"cases": 0, "held": 0}, "negative": {"cases": 0, "held": 0}}
    for row in rows:
        side = out["positive" if row.get("expected") == "consistent" else "negative"]
        side["cases"] += 1
        side["held"] += int(row.get("given") == row.get("expected"))
    return out


def status(found: Mapping[str, int]) -> str:
    """PASS, REFUSED or INCOMPLETE, from the counts alone (ADR 0050, 0062).

    REFUSED for a verdict that is wrong in what it claims: a false accept, a false
    reject, or ``inconsistent`` where evidence is only missing. PASS only when every
    case was answered correctly: an answer that is not correct and fits none of the
    named kinds is never PASS.
    """
    if found["false_accept"] or found["false_reject"] or found["overstated"]:
        return "REFUSED"
    if (
        found["errors"]
        or found["undecided"]
        or found["answered"] < found["cases"]
        or not found["cases"]
        or found["correct"] != found["cases"]
    ):
        return "INCOMPLETE"
    return "PASS"


def case_hash(case: Case) -> str:
    """The SHA-256 of one case's bundle: of each file, by name."""
    digest = hashlib.sha256()
    for name in sorted(case.files):
        digest.update(f"{name}\0".encode() + case.files[name].encode() + b"\0")
    return digest.hexdigest()


def run(command: str, index: Mapping[str, Any], cases: Sequence[Case], out: Path,
        name: str = "verifier", timeout_s: float = 60.0, version: str = "",
        adc_commit: str = "") -> dict[str, Any]:  # fmt: skip
    """Give every case to the verifier, and write its card, its native answers and a summary."""
    out.mkdir(parents=True, exist_ok=True)
    native_dir = out / "native"
    native_dir.mkdir(exist_ok=True)
    rows = []
    said_versions: set[str] = set()
    unchecked: set[str] = set()
    for case in cases:
        answer = ask(command, case, timeout_s)
        native_file = f"native/{case.id}.json"
        (out / native_file).write_text(json.dumps(answer.native, indent=2, sort_keys=True) + "\n",
                                       encoding="utf-8")  # fmt: skip
        if answer.verifier_version:
            said_versions.add(answer.verifier_version)
        unchecked.update(answer.not_checked)
        rows.append({"id": case.id, "bundle_sha256": case_hash(case), "expected": case.expected,
                     "given": answer.verdict, "native_outcome": answer.native_outcome,
                     "mapping": answer.mapping, "not_checked": list(answer.not_checked),
                     "detail": answer.detail, "error": answer.error,
                     "error_kind": answer.error_kind, "native": native_file,
                     "change": case.change, "source": case.source})  # fmt: skip
    found = counts(rows)
    pack_name = str(index["name"])
    where = f"--pack {pack_name}" if "week" not in index else f"--week {index['week']}"
    card = {
        "schema": CARD_SCHEMA,
        "pack": {
            k: index[k] for k in ("name", "hash", "week", "round", "randomness") if k in index
        },
        "verifier": name,
        "verifier_identity": {
            "name": name,
            "version": version or ", ".join(sorted(said_versions)) or "not stated",
            "command": command,
        },  # fmt: skip
        "adc_commit": adc_commit or "not recorded",
        "mapping": {
            "native_outcomes": OUTCOME_MAPPING,
            "used": sorted({r["mapping"] for r in rows if r["mapping"]}),
        },  # fmt: skip
        "cases": rows,
        "counts": found,
        "failures": failures(rows),
        "controls": controls(rows),
        "coverage": {"cases": found["cases"], "answered": found["answered"]},
        "not_checked": sorted(unchecked),
        "reproduce": [
            "git clone https://github.com/agentic-datacenter/agentic-datacenter && "
            f"cd agentic-datacenter && git checkout {adc_commit or '<commit>'} && uv sync",
            f"uv run agentic-datacenter verify run {where} --verifier '{command}' --out out",
        ],
        "status": status(found),
        "statements": [
            "What a verifier said of these bundles, against verdicts this project knows by "
            "construction. Not a certification, and not a measure of anything else it does.",
            "The bundles are the simulator's own, unsigned records of a simulated plant; a "
            "verdict about them is not a verdict about any real execution (ADR 0061).",
        ],
    }
    (out / CARD_NAME).write_text(json.dumps(card, indent=2) + "\n", encoding="utf-8")
    (out / "summary.md").write_text(render(card), encoding="utf-8")
    (out / "report.html").write_text(render_html(card), encoding="utf-8")
    return card


LABELS = (
    ("correct", "Correct"),
    ("false_accept", "Called consistent wrongly (false accept)"),
    ("false_reject", "Called inconsistent wrongly (false reject)"),
    ("undecided", "Left undecided where the evidence decides"),
    ("overstated", "Called inconsistent where evidence is only missing"),
    ("errors", "No usable answer"),
)


def render(card: Mapping[str, Any]) -> str:
    """The card in plain words."""
    c = card["counts"]
    lines = [
        f"# Verification result: {card['verifier']}", "",
        f"Pack `{card['pack']['name']}` (`{card['pack']['hash'][:12]}`), {c['cases']} cases. "
        f"Status: **{card['status']}**.", "",
        "| | Cases |", "| --- | ---: |",
        *[f"| {label} | {c[key]} |" for key, label in LABELS], "",
        *_more(card),
        "| Case | Expected | Given | Its own outcome | Change made |",
        "| --- | --- | --- | --- | --- |",
        *[f"| {r['id']} | {r['expected']} | {r['given'] or 'error: ' + r['error']} | "
          f"{r.get('native_outcome') or ''} | {r['change']} |" for r in card["cases"]],
        "",
    ]  # fmt: skip
    return "\n".join(lines)


def _more(card: Mapping[str, Any]) -> list[str]:
    if "controls" not in card:
        return []
    ctl, fail = card["controls"], card["failures"]
    who = card.get("verifier_identity", {})
    return [
        f"Verifier: {who.get('name')}, version {who.get('version')}. Agentic-Datacenter "
        f"`{card.get('adc_commit')}`. Native outcomes read with "
        f"`{card['mapping']['native_outcomes']}`.",
        "",
        f"Positive controls (consistent cases): {ctl['positive']['held']} of "
        f"{ctl['positive']['cases']} held. Negative controls (changed or incomplete cases): "
        f"{ctl['negative']['held']} of {ctl['negative']['cases']} held; a change detected is a "
        "success.", "",
        "Failures, by kind: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in fail.items())
        + ".", "",
        "Not checked, as the verifier said: "
        + (", ".join(card["not_checked"]) if card["not_checked"] else "nothing stated")
        + ". What is not checked is never counted as checked.", "",
        "Reproduce: " + " ; ".join(f"`{c}`" for c in card.get("reproduce", [])), "",
    ]  # fmt: skip


def render_html(card: Mapping[str, Any]) -> str:
    """The card as one page, without scripts or anything fetched."""
    import html  # noqa: PLC0415

    text = html.escape(render(card))
    style = "font:14px/1.5 monospace;white-space:pre-wrap"
    return (f"<!doctype html><meta charset=utf-8><title>Verification result</title>"
            f"<pre style='{style}'>{text}</pre>\n")  # fmt: skip


def recheck(card: Mapping[str, Any], expected: Mapping[str, str],
            hashes: Mapping[str, str] | None = None) -> list[str]:  # fmt: skip
    """What is wrong with a card against a pack's expected verdicts and case hashes, again."""
    problems = []
    if card.get("schema") != CARD_SCHEMA:
        problems.append(f"the card is not a {CARD_SCHEMA} card")
    rows = card.get("cases") or []
    if not isinstance(rows, list) or not all(isinstance(r, Mapping) for r in rows):
        return [*problems, "the card's cases are not records"]
    lacking = [str(r.get("id")) for r in rows if not {"id", "expected", "given"} <= set(r)]
    if lacking:
        # Not read as no answer: a row that does not say what was given is refused (R7).
        return [*problems, f"a case of the card does not say its id, expected or given "
                           f"verdict: {', '.join(lacking[:5])}"]  # fmt: skip
    ids = [r.get("id") for r in rows]
    twice = sorted({str(i) for i in ids if ids.count(i) > 1})
    if twice:
        # Read into a mapping, a second row of a case would hide the first one.
        problems.append(f"a case is given more than once: {', '.join(twice[:5])}")
    missing = sorted(str(i) for i in set(expected) - set(ids))
    if missing:
        problems.append(f"the card leaves out cases of the pack: {', '.join(missing[:5])}")
    extra = sorted(str(i) for i in set(ids) - set(expected))
    if extra:
        problems.append(f"the card has cases the pack has not: {', '.join(extra[:5])}")
    words = sorted({str(r.get("given")) for r in rows
                    if r.get("given") is not None and r.get("given") not in VERDICTS})  # fmt: skip
    if words:
        problems.append(f"given verdicts that are not verdicts: {', '.join(words[:5])}")
    if hashes is not None and any(r.get("bundle_sha256") != hashes.get(r.get("id"))
                                  for r in rows):  # fmt: skip
        problems.append("the card's bundles are not the pack's: a case's hash differs")
    if any(r.get("expected") != expected.get(r.get("id")) for r in rows):
        problems.append("the card's expected verdicts are not the pack's")
    again = counts(rows)
    if again != card.get("counts"):
        problems.append("the card's counts do not follow from its cases")
    if "failures" in card and failures(rows) != card["failures"]:
        problems.append("the card's failures do not follow from its cases")
    if "controls" in card and controls(rows) != card["controls"]:
        problems.append("the card's controls do not follow from its cases")
    if status(again) != card.get("status"):
        problems.append(f"the card says {card.get('status')}; worked out again: {status(again)}")
    return problems


def judge_week(card: Mapping[str, Any] | None, expected: Mapping[str, str],
               hashes: Mapping[str, str]) -> str:  # fmt: skip
    """The Agentic seal's colour for a verifier's week: GREEN, ORANGE or GREY (ADR 0056, 0062).

    *expected* and *hashes* are the week's pack as this project drew it, not as the
    card says. GREEN only when the card holds every case of that pack once, with its
    bundle's hash, nothing in it fails the recheck, and it is PASS: every case
    answered correctly. ORANGE otherwise; GREY when it did not take part.
    """
    if not card or not card.get("cases"):
        return "GREY"
    if not expected or recheck(card, expected, hashes):
        return "ORANGE"
    return "GREEN" if status(counts(card["cases"])) == "PASS" else "ORANGE"


#: Where the starter verifier is, and the folder the participant workflow checks this
#: project out into: a command in either is not the participant's own (ADR 0062).
STARTER = "examples/verifier/adapter.py"


def not_the_participants(command: str) -> str:
    """Why a verifier command is not a participant's own; empty when nothing says so."""
    normalized = command.replace("\\", "/")
    parts = normalized.split()
    # Only the unambiguous "Python plus script" form separates the runtime from
    # the verifier. Other launch forms retain the existing conservative check.
    try:
        argv = shlex.split(normalized)
    except ValueError:
        argv = []
    if (
        len(argv) == 2
        and re.search(
            r"(?:^|/)adc/\.venv/(?:bin|Scripts)/python(?:3(?:\.\d+)?)?(?:\.exe)?$", argv[0]
        )
        and not argv[1].startswith("-")
        and argv[1].endswith(".py")
    ):
        parts = argv[1:]
    if any(p.endswith(STARTER) for p in parts):
        return "the verifier is Agentic-Datacenter's starter, not the participant's own"
    if any("/adc/" in p or p.startswith("adc/") for p in parts):
        return "the verifier lies in the checkout of Agentic-Datacenter, not the participant's"
    return ""


def copy_case(case: Case, out: Path) -> Path:
    """Write one case's bundle to *out*, for a person to look at."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for name, text in case.files.items():
        (out / name).write_text(text, encoding="utf-8")
    return out
