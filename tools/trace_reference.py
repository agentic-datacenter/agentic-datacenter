"""Cite a published result from a TRACE Trust Record (docs/guides/trace.md).

A benchmark run writes ``provenance.json``: the code commit and the SHA-256 of every
file it made. A TRACE Trust Record of a governance gate can cite that record with one
``references`` entry: ``rel: "benchmark-result"``, the raw URL of ``provenance.json``
at a fixed commit as ``id``, the repository that keeps it as ``resolver``, and the
SHA-256 of its bytes as ``digest``. It has the form of the entries the integration
proposed to agentrust-io/integrations (pull request 438) makes with
``adc_reference.py make``, and is worked out here from the repository itself, with
nothing fetched. A test pins the entry of a published record; another compares with
the integration's own ``make`` when its module is at hand (``ADC_REFERENCE_PY``).

    python tools/trace_reference.py results/<id>/<dir>/provenance.json
    python tools/trace_reference.py --all          # every listed result of every entry

A record is cited at the last commit that changed it, and only when that commit holds
exactly the bytes on disk. A record that is not a benchmark result gets no entry,
and the reason is said: its label is not exactly ``benchmark result``, or its
benchmark version is not one this repository froze. ``frozen: true`` is not taken
on the record's word: all five hashes of its version must be those of a frozen
version's record (``docs/bench/versions/*.json`` or ``docs/bench/VERSION.json``).
Only an entry listed by name, with its consent, has its results cited.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
#: This repository, where the records of listed results are kept.
SELF = "agentic-datacenter/agentic-datacenter"
#: The workflow that runs and attests a result in this repository.
RUNNER = ".github/workflows/bench-runner.yml"
REL = "benchmark-result"
SCHEMA = "adc-provenance/v1"
DEVELOPMENT = "development run, not a benchmark result"
#: The one label a benchmark run on a frozen version writes (bench.py).
BENCHMARK = "benchmark result"
VERSION_PARTS = ("agents", "contract_library", "oracle", "profile", "scenario_library")
SEGMENT = r"(?!\.\.?/)[A-Za-z0-9_-][A-Za-z0-9._-]*"
FILE_NAME = re.compile(rf"(?:{SEGMENT}/)*{SEGMENT}")
RUN = re.compile(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)/actions/runs/(\d+)")
SHA256 = re.compile(r"[0-9a-f]{64}")
#: The documentation site, for the links a page gives.
SITE = "https://agentic-datacenter.github.io/agentic-datacenter"
#: The integration that checks an entry, while it is proposed.
INTEGRATION = "https://github.com/agentrust-io/integrations/pull/438"


def frozen_versions(repo: Path = REPO) -> dict[str, dict[str, str]]:
    """Every version this repository froze, by name: the five hashes of each."""
    found: dict[str, dict[str, str]] = {}
    paths = sorted((repo / "docs/bench/versions").glob("*.json"))
    current = repo / "docs/bench/VERSION.json"
    for path in [*paths, current] if current.is_file() else paths:
        try:
            hashes = json.loads(path.read_text(encoding="utf-8")).get("version") or {}
        except (OSError, ValueError, AttributeError):
            continue
        if all(isinstance(hashes.get(p), str) for p in VERSION_PARTS):
            name = "current" if path == current else path.stem
            found[name] = {p: hashes[p] for p in VERSION_PARTS}
    return found


def frozen_version_of(version: Mapping[str, Any], repo: Path = REPO) -> str | None:
    """The frozen version whose five hashes the record's are, or None."""
    given = {p: version.get(p) for p in VERSION_PARTS}
    for name, hashes in frozen_versions(repo).items():
        if hashes == given:
            return name
    return None


def record_problems(data: bytes, repo: Path = REPO) -> list[str]:
    """What makes *data* not the record of a benchmark result on a version frozen here."""
    try:
        record = json.loads(data)
    except ValueError:
        return ["not JSON"]
    if not isinstance(record, Mapping) or record.get("product") != "Agentic-Datacenter":
        return ["not an Agentic-Datacenter record"]
    if record.get("schema") != SCHEMA:
        return [f"the record's schema is not {SCHEMA}"]
    label = record.get("label")
    if not isinstance(label, str) or not label.strip():
        return ["the record has no label"]
    if label == DEVELOPMENT:
        return ["the record is of a development run, not a benchmark result"]
    if label != BENCHMARK:
        return [f"the record's label is {label[:80]!r}, not {BENCHMARK!r}"]
    version = record.get("benchmark_version")
    if not isinstance(version, Mapping):
        return ["the record names no benchmark version"]
    if version.get("frozen") is not True:
        return ["the record's benchmark version is not frozen: not a benchmark result"]
    missing = [
        p for p in VERSION_PARTS
        if not (isinstance(version.get(p), str) and SHA256.fullmatch(version[p]))
    ]  # fmt: skip
    if missing:
        return [f"the record's benchmark version has no SHA-256 of its {missing[0]}"]
    if frozen_version_of(version, repo) is None:
        # A record says frozen: true of itself; that is not taken on its word.
        return ["the record's benchmark version is not one this repository froze"]
    if type(record.get("card_schema_version")) is not int or record["card_schema_version"] < 1:
        return ["the record names no card_schema_version"]
    files = record.get("files")
    if not isinstance(files, Mapping) or "result_card.json" not in files:
        return ["the record lists no result card"]
    commit = record.get("code_commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        return ["the record names no code commit"]
    bad = [str(name) for name in files if not FILE_NAME.fullmatch(str(name))]
    if bad:
        return [f"a file name of the record could leave its folder: {bad[0][:80]!r}"]
    if not all(isinstance(h, str) and SHA256.fullmatch(h) for h in files.values()):
        return ["a file of the record has no SHA-256"]
    return []


def entry(repository: str, commit: str, path: str, data: bytes,
          repo: Path = REPO) -> dict[str, str]:  # fmt: skip
    """The ``references`` entry for the record *data* kept at *path* in *repository* at *commit*.

    Raises:
        ValueError: If the record is not a benchmark result, or the commit or path is not one.
    """
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("cite a record at a 40-character commit")
    if not path.endswith("provenance.json") or not FILE_NAME.fullmatch(path):
        raise ValueError(f"not the path of a provenance.json: {path!r}")
    problems = record_problems(data, repo)
    if problems:
        raise ValueError("; ".join(problems))
    return {
        "rel": REL,
        "id": f"https://raw.githubusercontent.com/{repository}/{commit}/{path}",
        "resolver": f"https://github.com/{repository}",
        "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
    }


def committed_at(path: str, repo: Path = REPO) -> str:
    """The last commit that changed *path*, when it holds exactly the bytes on disk.

    Raises:
        ValueError: If the file is not committed, or differs from its last commit.
    """

    def git(*args: str) -> bytes:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                              check=True).stdout  # fmt: skip

    try:
        if git("rev-parse", "--is-shallow-repository").strip() == b"true":
            # A shallow clone would name its one commit as the one that made every file.
            raise ValueError(f"{path}: a shallow clone cannot say which commit keeps it; "
                             "fetch the whole history")  # fmt: skip
        # A repository with no commit yet has no log: the record is not committed.
        logged = subprocess.run(["git", "-C", str(repo), "log", "-1", "--format=%H", "--", path],
                                capture_output=True, check=False)  # fmt: skip
        commit = logged.stdout.decode().strip() if logged.returncode == 0 else ""
        kept = git("show", f"{commit}:{path}") if commit else b""
    except (subprocess.CalledProcessError, OSError) as exc:
        raise ValueError(f"{path}: its commit cannot be read ({type(exc).__name__})") from exc
    if not commit:
        raise ValueError(f"{path} is not committed yet: it is cited once it is")
    if kept != (repo / path).read_bytes():
        raise ValueError(f"{path} differs from its last commit {commit[:7]}: commit it first")
    return commit


def _season_versions(repo: Path) -> list[str]:
    plan_path = repo / "docs/bench/seasons.json"
    if not plan_path.is_file():
        plan_path = REPO / "docs/bench/seasons.json"  # a copy of the entries elsewhere
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    return [str(v["tag"]) for v in plan.get("versions") or []]


def counts_for_a_season(result: Mapping[str, Any], repo: Path = REPO) -> str | None:
    """Why a result does not count for a season, or None when its version is a season's."""
    versions = _season_versions(repo)
    given = str(result.get("agentic_datacenter", ""))
    if given in versions:
        return None
    named = ", ".join(f"`{v}`" for v in versions)
    return (f"It does not count for a season: the seasons run on {named}, as the "
            f"[preregistration]({SITE}/bench/PREREGISTRATION/) records. The result stands as "
            "it was made, and can be cited as it is.")  # fmt: skip


def attested_by(entry_: Mapping[str, Any], result: Mapping[str, Any]) -> tuple[str, str] | None:
    """The repository and the workflow that attested a result, as its run says."""
    found = RUN.fullmatch(str(result.get("run", "")))
    if not found:
        return None
    repository = found.group(1)
    if repository == SELF:
        return repository, RUNNER
    ci = entry_.get("ci") if isinstance(entry_.get("ci"), Mapping) else {}
    workflow = str(ci.get("workflow") or "agentic-datacenter.yml")
    return repository, f".github/workflows/{workflow}"


def citation(entry_: Mapping[str, Any], result: Mapping[str, Any],
             repo: Path = REPO) -> dict[str, Any]:  # fmt: skip
    """What a page says about citing one result: the entry, or why there is none."""
    out: dict[str, Any] = {"season": counts_for_a_season(result, repo)}
    if (entry_.get("enrolled") or {}).get("listing_consent") is not True:
        out["why_not"] = "the entry is not listed by name"
        return out
    path = str(Path(str(result["card"])).parent / "provenance.json")
    if not (repo / path).is_file():
        out["why_not"] = "the result keeps no provenance.json"
        return out
    out["path"] = path
    try:
        commit = committed_at(path, repo)
        out["entry"] = entry(SELF, commit, path, (repo / path).read_bytes(), repo)
    except ValueError as exc:
        out["why_not"] = str(exc)
    out["attested"] = attested_by(entry_, result)
    return out


def _participants(repo: Path) -> Any:
    spec = importlib.util.spec_from_file_location("participants", repo / "tools/participants.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def every(repo: Path = REPO) -> list[tuple[Mapping[str, Any], Mapping[str, Any], dict[str, Any]]]:
    """Every listed result of every entry, with its citation."""
    entries, _ = _participants(repo).load()
    return [(e, r, citation(e, r, repo)) for e in entries for r in e.get("results") or []]


def main(argv: Sequence[str] | None = None) -> int:
    """Print the entry for one record, or for every listed result."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("record", nargs="?", help="A provenance.json kept in this repository.")
    parser.add_argument("--all", action="store_true", help="Every listed result of every entry.")
    args = parser.parse_args(argv)
    if args.all:
        out = [{"system": e["name"], "card": r["card"], **c} for e, r, c in every()]
        print(json.dumps(out, indent=2))
        return 0
    if not args.record:
        parser.error("give a provenance.json, or --all")
    path = Path(args.record).resolve().relative_to(REPO).as_posix()
    try:
        made = entry(SELF, committed_at(path), path, (REPO / path).read_bytes())
    except ValueError as exc:
        print(f"trace_reference: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(made, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
