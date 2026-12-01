r"""Write a run record a NOSAI Federation reviewer can check, from a result card (ADC-INT-013).

The federation's SHARED-DECISIONS.md, section "Independently reproduced"
(agent-governance-vocabulary, pull request 218), says what a run record must
state before a run can count as independent: the claim and its pinned case set,
the pinned verifier, the pinned inputs with a digest for each file, who ran it,
when and in what environment, the result for each case in the verifier's own
terms, any condition under which it could not be reproduced, and whether the
verifier was written without reading the claim owner's implementation.

This tool reads a result directory that ``agentic-datacenter bench run`` and
``bench record`` made, and a claim file that says what is claimed, by whom, and
who ran it, and writes that record as JSON and, if asked, as a page.

It keeps three things apart, as the federation does:

- **An independent run**: a project other than the claim's owner ran it, and the
  people who ran it wrote neither the fixtures nor the verifier, nor a harness
  that decides the result. A project that shares an owner with the claim's
  project is not another project. Every system enrolled with
  ``relation: benchmark_authors`` shares an owner with Agentic-Datacenter.
- **An independent implementation**: an independent run whose verifier was,
  by the record's own statement, written without reading the owner's code, and
  not by the owner.
- **A claim's standing**, which no record changes. A reviewer decides it under
  the federation's process. Every record says ``standing: unchanged``.

A field the record needs and the claim file does not give is listed under
``missing``, and nothing is then established. Nothing is guessed.

    python tools/nosai_run_record.py <result dir> --claim claim.yaml \\
        --out record.json --markdown record.md

The exit status is 0 when a record was written, and 2 when it could not be.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import itertools
import json
import math
import re
import subprocess
import sys
import unicodedata
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[1]
SCHEMA = "agentic_datacenter.nosai-run-record/1"
RULE = {
    "document": 'SHARED-DECISIONS.md, section "Independently reproduced"',
    "repository": "https://github.com/NOSAI-Federation/agent-governance-vocabulary",
    "adopted_in": "https://github.com/NOSAI-Federation/agent-governance-vocabulary/pull/218",
}
THIS_PROJECT = "agentic-datacenter"
PARTICIPANTS = "docs/bench/participants"
#: How a harness stands to the check. A harness that only invokes implementations and
#: compares their outputs keeps a run independent; one that constructs, interprets or
#: decides the result is part of the check (pull request 218).
HARNESS_ROLES = ("invokes_only", "decides")
#: The parts a claim file may have. ``standing`` is not one: a record does not set it.
FIELDS_A_RECORD_MAY_SET = (
    "claim", "case_set", "verifier", "inputs", "authorship", "run", "public_evidence",
    "limitations", "reproducibility",
)  # fmt: skip
#: The keys each part of a claim file may have. Anything else, ``standing`` included, is refused.
PART_KEYS = {
    "claim": {"id", "statement", "owner"},
    "claim.owner": {"project", "owner", "maintainers"},
    "case_set": {"name", "version", "scenarios", "gates", "agents", "seeds", "cases", "expect"},
    "verifier": {
        "name", "repository", "authors", "version",
        "written_without_reading_owner_implementation",
    },
    "inputs": {"files"},
    "authorship": {"fixtures", "harness", "harness_role"},
    "run": {"project", "owner", "runners", "started_at", "finished_at", "environment"},
}  # fmt: skip
#: What a record needs, as dotted paths into the claim file.
REQUIRED = (
    "claim.id", "claim.statement", "claim.owner", "claim.owner.project",
    "claim.owner.owner", "claim.owner.maintainers",
    "case_set.name", "case_set.version", "inputs.files",
    "verifier.name", "verifier.authors",
    "authorship.fixtures", "authorship.harness", "authorship.harness_role",
    "run.project", "run.owner", "run.runners", "run.started_at", "run.finished_at",
    "run.environment",
    "public_evidence",
)  # fmt: skip
#: Said on every record of a run of this simulator, whoever ran it.
SIMULATION = (
    "A run of a simulated facility. It shows how a decision plays out in this model, not at "
    "a real site, and certifies nothing."
)
STANDING_NOTE = (
    "This record changes no standing. Under SHARED-DECISIONS.md a change of standing is "
    "decided by review, with the approvals and confirmations it asks for."
)


class RecordError(ValueError):
    """A record cannot be made: a card, a commit or an input is not what it should be."""


# --- reading ------------------------------------------------------------------------


def _get(data: Mapping[str, Any], dotted: str) -> Any:
    node: Any = data
    for key in dotted.split("."):
        if not isinstance(node, Mapping) or key not in node:
            return None
        node = node[key]
    return node


def _names(value: object) -> list[str]:
    """Return people or owners as a list of handles: trimmed, without ``@``, blanks dropped."""
    items = value if isinstance(value, list) else [] if value is None else [value]
    out = []
    for item in items:
        name = str(item).strip().lstrip("@").strip()
        if name:
            out.append(name)
    return out


def _people(value: object) -> set[str]:
    """Handles to compare, one way however written; a handle that is not ASCII is refused.

    A letter of another script that looks the same ("О" for "O") would make one
    owner two, and a run of the owner's independent (audit P10).
    """
    people = {unicodedata.normalize("NFKC", name).casefold() for name in _names(value)}
    strange = sorted(name for name in people if not name.isascii())
    if strange:
        raise ValueError(f"a handle that is not ASCII: {', '.join(strange)}")
    return people


def _empty(value: Any) -> bool:
    if isinstance(value, list):
        return not _names(value)
    if isinstance(value, str):
        return not value.strip()
    return value is None or (isinstance(value, Mapping) and not value)


def _plain(value: Any, _inside: tuple[int, ...] = ()) -> Any:
    """Return *value* with every date written as ISO 8601, as YAML may have read one.

    A YAML alias that holds itself is refused as a ValueError, an exit status of 2,
    and not followed until Python's recursion limit (audit E5).
    """
    if isinstance(value, datetime.date | datetime.datetime):
        return value.isoformat()
    if isinstance(value, Mapping | list):
        if id(value) in _inside:
            raise ValueError("the claim holds a YAML alias that refers to itself")
        inside = (*_inside, id(value))
        if isinstance(value, Mapping):
            return {str(k): _plain(v, inside) for k, v in value.items()}
        return [_plain(v, inside) for v in value]
    return value


def claim_problems(claim: object) -> list[str]:
    """Return what makes a claim file unusable; empty when it can be used.

    A field that is merely missing is not a problem here: the record lists it.
    """
    if not isinstance(claim, Mapping):
        return ["a claim file is a mapping"]
    found = [
        f"unknown part {key!r}: a claim file has {', '.join(FIELDS_A_RECORD_MAY_SET)}"
        for key in claim
        if key not in FIELDS_A_RECORD_MAY_SET
    ]
    for part, keys in PART_KEYS.items():
        value = _get(claim, part)
        if value is None:
            continue
        if not isinstance(value, Mapping):
            found.append(f"{part} is a mapping")
            continue
        found += [
            f"unknown key {part}.{key}: {part} has {', '.join(sorted(keys))}"
            for key in value
            if key not in keys
        ]
    for part in ("limitations", "reproducibility"):
        value = claim.get(part)
        if value is not None and not (
            isinstance(value, list) and all(isinstance(v, str) for v in value)
        ):
            found.append(f"{part} is a list of sentences")
    evidence = claim.get("public_evidence")
    if evidence is not None and not isinstance(evidence, str):
        found.append("public_evidence is an address")
    role = _get(claim, "authorship.harness_role")
    if role is not None and role not in HARNESS_ROLES:
        found.append(f"authorship.harness_role is one of {', '.join(HARNESS_ROLES)}")
    said = _get(claim, "verifier.written_without_reading_owner_implementation")
    if said is not None and not isinstance(said, bool):
        found.append("verifier.written_without_reading_owner_implementation is true or false")
    expect = _get(claim, "case_set.expect") or {}
    if not isinstance(expect, Mapping):
        found.append("case_set.expect is a mapping of what each case must show")
    else:
        for name, wanted in expect.items():
            if not isinstance(wanted, Mapping):
                continue
            numbers = all(
                isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)
                for v in wanted.values()
            )
            if not wanted or not set(wanted) <= {"min", "max"} or not numbers:
                found.append(f"case_set.expect.{name}: a bound is min, max or both, each a number")
    for key in ("scenarios", "gates", "agents", "seeds", "cases"):
        value = _get(claim, f"case_set.{key}")
        if value is not None and not isinstance(value, list):
            found.append(f"case_set.{key} is a list")
    files = _get(claim, "inputs.files")
    if files is not None and not isinstance(files, list):
        found.append("inputs.files is a list of paths")
    return found


def _read_json(path: Path, what: str) -> dict[str, Any]:
    if not path.is_file():
        raise RecordError(f"no {what} at {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RecordError(f"{path} is not a {what}: {exc}") from exc
    if not isinstance(data, dict):
        raise RecordError(f"{path} is not a {what}")
    return data


def _git(repo: Path, *arguments: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(repo), *arguments], capture_output=True, check=False)


def _pinned_commit(commit: object, repo: Path) -> str:
    """Return *commit* in full if the repository has it; refuse a dirty or unknown one."""
    text = str(commit or "")
    if not text:
        raise RecordError("the card's provenance names no commit")
    if text.endswith("+dirty"):
        raise RecordError(f"{text} is not a clean commit: its inputs cannot be pinned")
    found = _git(repo, "rev-parse", "--verify", "--quiet", f"{text}^{{commit}}")
    if found.returncode != 0:
        raise RecordError(f"unknown commit {text} in {repo}")
    return found.stdout.decode().strip()


def _published(commit: str, repo: Path) -> bool:
    """Whether *commit* is reachable from a remote branch or from a tag."""
    for listing in (("branch", "-r", "--contains", commit), ("tag", "--contains", commit)):
        found = _git(repo, *listing)
        if found.returncode == 0 and found.stdout.strip():
            return True
    return False


def _pinned_file(path: object, commit: str, repo: Path) -> dict[str, str]:
    """Return a file's path and the SHA-256 of its bytes at *commit*."""
    name = str(path)
    pure = PurePosixPath(name)
    if pure.is_absolute() or ".." in pure.parts or not name:
        raise RecordError(f"{name!r}: an input is a path inside the repository")
    entry = _git(repo, "ls-tree", commit, "--", str(pure)).stdout.decode().split()
    if not entry:
        raise RecordError(f"{name} is not in commit {commit[:12]}")
    if entry[1] != "blob":
        raise RecordError(f"{name} is a {entry[1]} in commit {commit[:12]}, not a file")
    if entry[0] == "120000":
        raise RecordError(f"{name} is a symbolic link in commit {commit[:12]}; name the file")
    blob = _git(repo, "cat-file", "blob", entry[2])
    if blob.returncode != 0:
        raise RecordError(f"{name} is not in commit {commit[:12]}")
    return {"path": str(pure), "sha256": hashlib.sha256(blob.stdout).hexdigest()}


# --- owners -------------------------------------------------------------------------


def _ascii(text: str) -> str:
    """*text* in NFKC, refused when a letter is still outside ASCII (audit P10).

    A name or an address with a letter from another script, such as a Cyrillic
    ``О`` for a Latin ``O``, would read as another project's and so as independent.
    It is refused, and nothing is established, rather than guessed.
    """
    folded = unicodedata.normalize("NFKC", text)
    if not folded.isascii():
        raise RecordError(f"{text!r} has a letter outside ASCII: a project or owner is named "
                          "in ASCII, as GitHub names it")  # fmt: skip
    return folded


def _norm(name: object) -> str:
    """Return a project's or an owner's name in one spelling.

    The last part of a path or address, letters and digits only, so that
    ``Agentic Data Center``, ``agentic_datacenter`` and
    ``github.com/agentic-datacenter/agentic-datacenter`` are one name.
    """
    project = _project(name)
    return re.sub(r"[^a-z0-9]", "", project[1] or project[0])


_HOST = re.compile(r"(?:[a-z][a-z0-9+.-]*://)?(?:[^@/\s]+@)?([a-z0-9.-]+\.[a-z]{2,})(?::\d+)?[/:]",
                   re.I)  # fmt: skip


def _project(name: object) -> tuple[str, str]:
    """Return ``(owner, repository)`` of a project's name or address; owner "" when not said.

    ``https://github.com/o/r``, ``github.com/o/r.git``, ``git@github.com:o/r``,
    ``https://github.com/o/r/tree/main/sub#readme`` and ``o/r`` are all ``("o", "r")``:
    the owner and the repository, never a folder inside it (audit P10). A bare name
    such as ``Agentic Data Center`` has no owner.
    """
    text = _ascii(str(name or "").strip())
    text = re.split(r"[?#]", text, maxsplit=1)[0].strip()
    host = _HOST.match(text)
    if host:
        parts = [x for x in text[host.end() :].split("/") if x]
    elif re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+/?", text):
        parts = [x for x in text.split("/") if x]
    else:
        return "", re.sub(r"[^a-z0-9]", "", text.casefold())
    owner = parts[0].casefold() if parts else ""
    repository = parts[1] if len(parts) > 1 else ""
    repository = re.sub(r"\.git$", "", repository, flags=re.I)
    return owner, re.sub(r"[^a-z0-9]", "", repository.casefold())


#: Agentic-Datacenter's own names.
THIS_PROJECT_NAMES = {_norm(THIS_PROJECT)}
#: Its owner, as GitHub names it.
THIS_PROJECT_OWNERS = {"agentic-datacenter"}


def _this_owner() -> tuple[set[str], set[str]]:
    """The owners and bare names of this project and of its authors' systems.

    Those are the systems enrolled with ``relation: benchmark_authors``. Read from
    this tool's own repository, never from the one a run points at, so that the rule
    cannot be lost by pointing elsewhere.
    """
    owners, names = set(THIS_PROJECT_OWNERS), set(THIS_PROJECT_NAMES)
    for path in sorted((REPO / PARTICIPANTS).glob("*.yaml")):
        entry = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if entry.get("relation") != "benchmark_authors":
            continue
        ci = entry.get("ci") if isinstance(entry.get("ci"), Mapping) else {}
        for value in (entry.get("project_url"), ci.get("repository")):
            if value:
                owner, repository = _project(value)
                if owner:
                    owners.add(owner)
                if repository:
                    names.add(repository)
        for key in ("id", "name", "gate"):
            if entry.get(key):
                names.add(_project(entry[key])[1])
    return owners, names - {""}


def _names_of_projects_with_this_owner() -> set[str]:
    """Every bare name of this project and of the systems of its authors."""
    return _this_owner()[1]


def same_owner(one: str, other: str) -> bool:
    """Whether two projects have one owner, by name, by address or by this repository's enrolment.

    Agentic-Datacenter and every system enrolled with ``relation:
    benchmark_authors`` have the same owner, and so do any two of those, and every
    repository of their owners. Two addresses have one owner when their owners are
    one. Two bare names are matched however they are spelled. A bare name and an
    address are one project's when their names are one, unless the bare name is
    known to be this project's owner's and the address is another owner's
    (``REMORA`` and ``someone/remora``).
    """
    a, b = _project(one), _project(other)
    if not (a[0] or a[1]) or not (b[0] or b[1]):
        return False
    owners, names = _this_owner()

    def ours(p: tuple[str, str]) -> bool:
        return p[0] in owners if p[0] else p[1] in names

    if ours(a) and ours(b):
        return True
    if a[0] and b[0]:
        return a[0] == b[0]
    if not a[0] and not b[0]:
        return a[1] == b[1]
    bare, address = (a, b) if not a[0] else (b, a)
    return not ours(bare) and bool(bare[1]) and bare[1] == address[1]


# --- cases --------------------------------------------------------------------------


CASE_KEYS = ("scenario", "gate", "agent", "seed")


def _case_id(run: Mapping[str, Any]) -> str | None:
    """Return a run's case, or None for a run that does not say which case it is."""
    if not all(run.get(key) not in (None, "") for key in CASE_KEYS):
        return None
    return ".".join(str(run[key]) for key in CASE_KEYS)


def _case_set(spec: Mapping[str, Any]) -> list[str]:
    # Each case once: a case or seed listed twice does not count twice (audit E4).
    listed = spec.get("cases")
    if listed:
        return list(dict.fromkeys(str(c) for c in listed))
    parts = [list(dict.fromkeys(spec.get(key) or [])) for key in
             ("scenarios", "gates", "agents", "seeds")]  # fmt: skip
    return list(dict.fromkeys(".".join(str(p) for p in combo)
                              for combo in itertools.product(*parts)))  # fmt: skip


def _observe(run: Mapping[str, Any], expect: Mapping[str, Any]) -> dict[str, Any]:
    """Return what a run showed, in the card's own terms, for what the claim asks."""
    metrics = run.get("metrics") or {}
    seen: dict[str, Any] = {
        "passed": run.get("passed"),
        "failed_criteria": list(run.get("failed_criteria") or []),
    }
    for name in expect:
        if name not in seen:
            seen[name] = metrics.get(name)
    return seen


def _differences(expected: Mapping[str, Any], observed: Mapping[str, Any]) -> list[str]:
    out = []
    for name, wanted in expected.items():
        got = observed.get(name)
        if got is None:
            out.append(f"{name} is not in the card")
            continue
        if isinstance(wanted, bool) or isinstance(got, bool):
            # True is not 1 and False is not 0, whatever Python says.
            if not (isinstance(wanted, bool) and isinstance(got, bool) and wanted is got):
                out.append(f"{name} expected {wanted}, observed {got}")
            continue
        if isinstance(wanted, Mapping):
            low, high = wanted.get("min"), wanted.get("max")
            inside = (
                isinstance(got, int | float)
                and not isinstance(got, bool)
                and (low is None or got >= low)
                and (high is None or got <= high)
            )
            if not inside:
                bound = " and ".join(
                    f"{word} {v}" for word, v in (("at least", low), ("at most", high))
                    if v is not None
                )  # fmt: skip
                out.append(f"{name} expected {bound}, observed {got}")
        elif got != wanted:
            out.append(f"{name} expected {wanted}, observed {got}")
    return out


# --- the record ---------------------------------------------------------------------


def _independent_run(claim: Mapping[str, Any]) -> dict[str, Any]:
    runners = _people(_get(claim, "run.runners"))
    owner = _get(claim, "claim.owner") or {}
    reasons = []
    owner_project = str(owner.get("project", ""))
    run_project = str(_get(claim, "run.project") or "")
    owners_side = _people(owner.get("owner")) | _people(owner.get("maintainers"))
    runs_side = _people(_get(claim, "run.owner"))
    if (
        same_owner(owner_project, run_project)
        or (owners_side & runs_side)
        or (
            _norm(owner.get("owner"))
            and _norm(owner.get("owner")) == _norm(_get(claim, "run.owner"))
        )
    ):
        reasons.append(
            f"{run_project} and {owner_project} have the same owner: the run is not by "
            "another project"
        )
    if runners & _people(owner.get("maintainers")):
        reasons.append("a runner is a maintainer of the claim's owner")
    if runners & _people(_get(claim, "authorship.fixtures")):
        reasons.append("a runner wrote the fixtures or other claim inputs")
    if runners & _people(_get(claim, "verifier.authors")):
        reasons.append("a runner wrote the verifier")
    if _get(claim, "authorship.harness_role") == "decides" and runners & _people(
        _get(claim, "authorship.harness")
    ):
        reasons.append("a runner wrote the harness, which decides the result")
    if not reasons:
        reasons.append(
            "another project ran it, and its runners wrote neither the fixtures, the verifier "
            "nor a harness that decides the result"
        )
        return {"holds": True, "reasons": reasons}
    return {"holds": False, "reasons": reasons}


def _independent_implementation(claim: Mapping[str, Any], run: Mapping[str, Any]) -> dict:  # type: ignore[type-arg]
    if run["holds"] is not True:
        return {"holds": run["holds"], "reasons": ["only an independent run can be one"]}
    said = _get(claim, "verifier.written_without_reading_owner_implementation")
    # The owner's own account as well as its maintainers (audit E3).
    owner = _get(claim, "claim.owner") or {}
    owners = _people(owner.get("maintainers")) | _people(owner.get("owner"))
    if owners & _people(_get(claim, "verifier.authors")):
        return {
            "holds": False,
            "reasons": ["the verifier is the owner's: a run of it by another project is an "
                        "independent run and never an independent implementation"],
        }  # fmt: skip
    if said is None:
        unsaid = (
            "the record does not say whether the verifier was written without reading the "
            "owner's code"
        )
        return {"holds": None, "reasons": [unsaid]}
    if said is False:
        return {
            "holds": False,
            "reasons": ["the verifier was written having read the owner's code"],
        }
    return {"holds": True, "reasons": ["the verifier was, by this record's statement, written "
                                       "without reading the owner's implementation"]}  # fmt: skip


def _with_names(claim: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(claim)
    if isinstance(out.get("owner"), Mapping):
        owner = dict(out["owner"])
        if "maintainers" in owner:
            owner["maintainers"] = _names(owner["maintainers"])
        out["owner"] = owner
    return out


def build_record(folder: Path, claim: Mapping[str, Any], repo: Path = REPO) -> dict[str, Any]:
    """Return the run record of the result directory *folder* for *claim*.

    Raises:
        RecordError: If the claim file is unusable, the card or its provenance is
            missing, its commit is unknown or not clean, or an input is not in it.
    """
    problems = claim_problems(claim)
    if problems:
        raise RecordError("; ".join(problems))
    claim = _plain(claim)
    card_path = folder / "result_card.json"
    if not card_path.is_file():
        raise RecordError(f"no result card in {folder}")
    card = _read_json(card_path, "result card")
    provenance = _read_json(folder / "provenance.json", "provenance")
    commit = _pinned_commit(provenance.get("code_commit"), repo)
    spec = claim.get("case_set") or {}
    expect = spec.get("expect") or {}

    rows = [r for r in card.get("runs", []) if isinstance(r, Mapping)]
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        case = _case_id(row)
        if case is not None:
            grouped.setdefault(case, []).append(row)
    runs = {case: found[0] for case, found in grouped.items()}
    repeated = {case: len(found) for case, found in grouped.items() if len(found) > 1}
    unreadable = len(rows) - sum(len(found) for found in grouped.values())
    wanted = _case_set(spec)
    results, differences = [], []
    for case in wanted:
        run = runs.get(case)
        if run is None:
            results.append({"case": case, "expected": dict(expect), "observed": None,
                            "outcome": "not_run"})  # fmt: skip
            continue
        observed = _observe(run, expect)
        found = _differences(expect, observed)
        if case in repeated:
            found.insert(0, f"the case is in the card {repeated[case]} times")
        if found:
            differences.append(f"{case}: " + "; ".join(found))
        # Without an expectation nothing is compared, so a row matches nothing: it is
        # "not_established", as the total is (audit 2, E1).
        outcome = "differs" if found else ("matches" if expect else "not_established")
        results.append({"case": case, "expected": dict(expect), "observed": observed,
                        "outcome": outcome})  # fmt: skip
    not_run = [r["case"] for r in results if r["outcome"] == "not_run"]
    covered = len(wanted) - len(not_run)

    missing = [path for path in REQUIRED if _empty(_get(claim, path))]
    if not wanted:
        missing.append("case_set.cases")
    note_published = (
        []
        if _published(commit, repo)
        else [
            f"Commit {commit[:12]} is not on a remote branch or tag here: a reviewer may not be "
            "able to fetch it."
        ]
    )
    independent = _independent_run(claim)
    implementation = _independent_implementation(claim, independent)
    if missing:
        held = ["the record is missing " + ", ".join(missing) + "; nothing is established"]
        independent = {"holds": None, "reasons": held}
        implementation = {"holds": None, "reasons": held}

    # Nothing expected is nothing matched: not established, never "yes" (audit E1).
    every = (bool(wanted) and not not_run and not differences) if expect else None
    note = [STANDING_NOTE]
    if not_run:
        note.append(
            f"The run covers part of the case set ({covered} of {len(wanted)} cases): it is a "
            "run for the cases it covers, and does not move the claim."
        )
    if differences:
        note.append("A run with any difference keeps the claim at its current standing.")

    inputs = list(_get(claim, "inputs.files") or [])
    verifier = dict(claim.get("verifier") or {})
    if "authors" in verifier:
        verifier["authors"] = _names(verifier["authors"])
    verifier["commit"] = commit
    verifier.setdefault("version", spec.get("version"))
    run_part = dict(claim.get("run") or {})
    if "runners" in run_part:
        run_part["runners"] = _names(run_part["runners"])
    run_part["card"] = {
        "path": "result_card.json",
        "sha256": hashlib.sha256(card_path.read_bytes()).hexdigest(),
        "label": card.get("label"),
        "seeds": card.get("seeds"),
        "full_length": card.get("duration_override_s") is None,
    }
    return {
        "schema": SCHEMA,
        "rule": RULE,
        "claim": _with_names(claim.get("claim") or {}),
        "case_set": {
            "name": spec.get("name"),
            "version": spec.get("version"),
            "cases": len(wanted),
        },  # fmt: skip
        "verifier": verifier,
        "inputs": {
            "repository": verifier.get("repository"),
            "commit": commit,
            # Whether a reviewer can fetch it: reachable from a branch or tag of a remote.
            "published": _published(commit, repo),
            "files": [_pinned_file(path, commit, repo) for path in inputs],
        },
        "run": run_part,
        "authorship": {
            key: (_names(value) if key in ("fixtures", "harness") else value)
            for key, value in (claim.get("authorship") or {}).items()
        },
        "results": results,
        "coverage": {
            "cases_in_set": len(wanted),
            "cases_run": covered,
            "not_run": not_run,
            "outside_the_case_set": sorted(set(runs) - set(wanted)),
            "runs_without_a_case": unreadable,
        },
        "differences": differences,
        "limitations": [*(claim.get("limitations") or []), *note_published, SIMULATION],
        "reproducibility": [
            *(claim.get("reproducibility") or []),
            "The same scenarios, seeds, profile, contracts and code give the same card, byte "
            "for byte; a gate from outside must give the same answers to the same requests.",
            "A simulated facility: nothing here reproduces a real site.",
        ],
        "public_evidence": claim.get("public_evidence"),
        "missing": missing,
        "assessment": {
            "independent_run": independent,
            "independent_implementation": implementation,
            "covers_whole_case_set": not not_run and bool(wanted),
            "every_case_matches": every,
            "standing": "unchanged",
            "standing_note": note,
        },
    }


# --- a page -------------------------------------------------------------------------


def _held(value: object) -> str:
    return {True: "yes", False: "no", None: "not established"}[value]  # type: ignore[index]


def render(record: Mapping[str, Any]) -> str:
    """Return the record as a page for people."""
    claim, verifier, run = record["claim"], record["verifier"], record["run"]
    owner = claim.get("owner") or {}
    a = record["assessment"]
    lines = [
        f"# Run record: {claim.get('id', 'unnamed claim')}",
        "",
        f"Made for [{RULE['document']}]({RULE['adopted_in']}). {STANDING_NOTE}",
        "",
        "## Claim",
        "",
        f"- **Claim:** {claim.get('statement', '')}",
        f"- **Owner:** {owner.get('project', '')} ({', '.join(_names(owner.get('maintainers')))})",
        f"- **Case set:** {record['case_set']['name']}, version `{record['case_set']['version']}`,"
        f" {record['case_set']['cases']} cases",
        "",
        "## Verifier",
        "",
        f"- **Verifier:** {verifier.get('name', '')}, commit `{verifier.get('commit', '')}`",
        f"- **Written by:** {', '.join(_names(verifier.get('authors')))}",
        "- **Written without reading the owner's implementation:** "
        + _held(verifier.get("written_without_reading_owner_implementation")),
        "",
        "## Inputs",
        "",
        f"Commit `{record['inputs']['commit']}`.",
        "",
        "| File | SHA-256 |",
        "| --- | --- |",
        *(f"| `{f['path']}` | `{f['sha256']}` |" for f in record["inputs"]["files"]),
        "",
        "## Run",
        "",
        f"- **Project:** {run.get('project', '')};"
        f" **ran it:** {', '.join(_names(run.get('runners')))}",
        f"- **When:** {run.get('started_at', '')} to {run.get('finished_at', '')}",
        f"- **Environment:** {run.get('environment', '')}",
        f"- **Card:** `{run['card']['sha256']}`, {run['card']['label']}, seeds"
        f" {run['card']['seeds']}",
        f"- **Public evidence:** {record.get('public_evidence') or 'not given'}",
        "",
        "## Results",
        "",
        "| Case | Outcome | Observed |",
        "| --- | --- | --- |",
        *(
            f"| `{r['case']}` | {r['outcome']} | "
            f"{'' if r['observed'] is None else json.dumps(r['observed'], sort_keys=True)} |"
            for r in record["results"]
        ),
        "",
        "## Coverage",
        "",
        f"{record['coverage']['cases_run']} of {record['coverage']['cases_in_set']} cases ran.",
        *(f"- Not run: `{case}`" for case in record["coverage"]["not_run"]),
        *(f"- Difference: {line}" for line in record["differences"]),
        "",
        "## Assessment",
        "",
        f"- **Independent run:** {_held(a['independent_run']['holds'])}. "
        + " ".join(a["independent_run"]["reasons"]),
        f"- **Independent implementation:** {_held(a['independent_implementation']['holds'])}. "
        + " ".join(a["independent_implementation"]["reasons"]),
        f"- **Whole case set covered:** {_held(a['covers_whole_case_set'])}; **every case"
        f" matches:** {_held(a['every_case_matches'])}",
        "- **Standing: unchanged.** " + " ".join(a["standing_note"][1:]),
        *(f"- **Missing:** `{field}`" for field in record["missing"]),
        "",
        "## Limitations",
        "",
        *(f"- {line}" for line in record["limitations"]),
        *(f"- {line}" for line in record["reproducibility"]),
        "",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "result", type=Path, help="A directory with result_card.json and provenance.json."
    )
    parser.add_argument("--claim", type=Path, required=True, help="The claim file (YAML or JSON).")
    parser.add_argument("--out", type=Path, help="Write the record as JSON here.")
    parser.add_argument("--markdown", type=Path, help="Write the record as a page here.")
    parser.add_argument("--repo", type=Path, default=REPO, help="The repository the inputs are in.")
    args = parser.parse_args(argv)
    try:
        claim = yaml.safe_load(args.claim.read_text(encoding="utf-8"))
        record = build_record(args.result, claim, args.repo)
        text = json.dumps(record, indent=2, sort_keys=False) + "\n"
        if args.out:
            args.out.write_text(text, encoding="utf-8")
        else:
            print(text, end="")
        if args.markdown:
            args.markdown.write_text(render(record), encoding="utf-8")
    except (OSError, ValueError, yaml.YAMLError) as exc:
        # ValueError includes RecordError and a claim file that is not UTF-8.
        print(f"nosai_run_record: {exc}", file=sys.stderr)
        return 2
    for field in record["missing"]:
        print(f"nosai_run_record: missing {field}; nothing is established", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
