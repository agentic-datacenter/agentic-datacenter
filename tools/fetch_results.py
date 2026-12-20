"""Read each enrolled system's newest result from its own attested run, so nothing is sent.

    python tools/fetch_results.py sync [--dry-run]

For each entry that names where its workflow runs (``ci: {repository, workflow}``), every
run of that workflow is read through the GitHub API. For the newest month with a result,
the run that counts is the first scheduled or started run on the main branch, created in
that month, whose artifact is ``agentic-datacenter-stable-result-<run>``, whatever it came
to. A later run of the month never replaces it, and a run missing from the numbers before
it (deleted) makes the month's result refused, so a system cannot pick its best run
(audit). The run that counts, if not in the entry yet, is taken thus:

1. Only the files a benchmark writes are read from the artifact, by name and with a
   size limit, as data; nothing in it is run.
2. They are checked again by ``tools/check_results.py``, as every published result is:
   intact against their record, of a frozen version, complete, each verdict worked out
   again from the card, and attested by that very run from the commit its record names.
3. Only then is the result proposed, as a pull request adding the files under
   ``results/<id>/`` and the result to the entry (``kind: attested``), for a maintainer
   to merge. A result that does not check out is not proposed; its registration issue is
   told why, once.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_results  # noqa: E402
import github_api  # noqa: E402
import participant_report  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
ENTRIES = REPO / "docs/bench/participants"
ARTIFACT = "agentic-datacenter-stable-result-"
#: A verifier's monthly result on the frozen pack (ADR 0062).
VERIFY_ARTIFACT = "agentic-datacenter-verification-result-"
#: The files a benchmark writes beside its card: only these are read from an artifact.
#: checked_with.json is written before the record, so the record names it (dot#16):
#: without it here, every result the participant workflow makes is refused as incomplete.
FILES = ("result_card.json", "provenance.json", "check.txt", "decisions.jsonl",
         "report.html", "summary.md", "checked_with.json")  # fmt: skip
#: The files a verifier's run writes: its card, the record, and a native answer per case.
VERIFY_FILES = ("verification_card.json", "provenance.json", "report.html", "summary.md")
NATIVE = re.compile(r"native/case-\d{3}\.json")
MAX_FILE = 64 * 1024 * 1024
MARK = "<!-- agentic-datacenter:result {run} -->"
#: What a proposed result changes: its files, the entry, the system's own page and the
#: report of the run (``docs/bench/participants/<id>/``), the page of enrolled systems,
#: and the public reports.
PROPOSED = ("results", "docs/bench/participants", "docs/bench/participants.md",
            "docs/bench/results", "docs/demo/result-report.md")  # fmt: skip


def regenerate(repo: Path, entry: Mapping[str, Any] | None = None,
               result: Mapping[str, Any] | None = None) -> None:  # fmt: skip
    """Keep a new result's summary, then write every page made from the entries again.

    Run in the same proposal as the result, so the system's page and the report of the
    run are there the moment the result is (``tools/participant_report.py``).
    """
    if entry is not None and result is not None:
        participant_report.keep_result_summary(entry, result, repo)
    for tool in ("tools/participants.py", "tools/reports.py"):
        subprocess.run([sys.executable, str(repo / tool)], check=True, cwd=repo)  # noqa: S603


def entries(folder: Path = ENTRIES) -> list[tuple[Path, dict[str, Any]]]:
    """Every entry that names where its workflow runs."""
    out = []
    for path in sorted(folder.glob("*.yaml")):
        entry = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(entry.get("ci"), Mapping) and entry.get("enrolled", {}).get(
            "listing_consent"
        ):
            out.append((path, entry))
    return out


def unpack(data: bytes, into: Path, verifier: bool = False) -> list[str]:
    """Write the run's own files of an artifact into *into*; return what was missing.

    Only files of known names are read: a benchmark's, or a verifier's card, record
    and native answers (``native/case-NNN.json``).
    """
    into.mkdir(parents=True, exist_ok=True)
    folder, wanted = ("verify", VERIFY_FILES) if verifier else ("bench", FILES)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = {info.filename: info for info in archive.infolist()}
        chosen = list(wanted)
        if verifier:
            inside = [n.removeprefix(f"{folder}/") for n in names if n.startswith(f"{folder}/")]
            chosen += [n for n in inside if NATIVE.fullmatch(n)]
        for name in chosen:
            info = names.get(f"{folder}/{name}")
            if info is None or info.file_size > MAX_FILE:
                continue
            (into / name).parent.mkdir(parents=True, exist_ok=True)
            (into / name).write_bytes(archive.read(info))
    card = "verification_card.json" if verifier else "result_card.json"
    return [name for name in (card, "provenance.json") if not (into / name).is_file()]


def version_of(card: Mapping[str, Any], repo: Path = REPO) -> str:
    """The frozen benchmark version a card is of, by its hashes; empty if none."""
    given = {k: v for k, v in dict(card.get("benchmark_version") or {}).items() if k != "frozen"}
    for path in sorted((repo / "docs/bench/versions").glob("*.json")):
        if json.loads(path.read_text(encoding="utf-8")).get("version") == given:
            return path.stem
    return ""


def add_result(path: Path, result: Mapping[str, Any]) -> None:
    """Add a result to an entry's ``results``, keeping the rest of the file as it is."""
    item = yaml.safe_dump([dict(result)], sort_keys=False).rstrip("\n")
    item = "\n".join("  " + line for line in item.splitlines())
    text = path.read_text(encoding="utf-8")
    if re.search(r"^results: \[\]\s*$", text, re.M):
        text = re.sub(r"^results: \[\]\s*$", "results:\n" + item, text, count=1, flags=re.M)
    elif re.search(r"^results:\s*$", text, re.M):
        # After the last line of the list: the next line that starts a key of its own.
        start = re.search(r"^results:\s*$", text, re.M).end()  # type: ignore[union-attr]
        after = re.search(r"^\S", text[start + 1 :], re.M)
        end = start + 1 + after.start() if after else len(text)
        text = text[:end].rstrip("\n") + "\n" + item + "\n" + text[end:]
    else:
        text = text.rstrip("\n") + "\nresults:\n" + item + "\n"
    path.write_text(text, encoding="utf-8")


def _listed(entry: Mapping[str, Any], run: int) -> bool:
    return any(str(r.get("run", "")).rstrip("/").endswith(f"/runs/{run}")
               for r in entry.get("results") or [])  # fmt: skip


#: The events of a run that may make a result to report (examples/ci).
RESULT_EVENTS = ("schedule", "workflow_dispatch")
#: No result run made before this counts. Until #187 split a month's result into jobs, the
#: participant workflow could not make one within a hosted job's six hours, so no run
#: before it could check out; the month's run is the first from here, for every system.
RESULTS_FROM = "2026-12-03T00:00:00Z"
#: Pages of 100 runs read at most.
MAX_PAGES = 10


def _number(run: Mapping[str, Any]) -> int:
    value = run.get("run_number")
    return value if isinstance(value, int) and not isinstance(value, bool) else -1


def _all_runs(repository: str, workflow: str) -> list[dict[str, Any]]:
    """Every run of the workflow, of every branch and event, newest first."""
    runs: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        found = github_api.get(
            f"/repos/{repository}/actions/workflows/{workflow}/runs?per_page=100&page={page}"
        )
        batch = [r for r in (found or {}).get("workflow_runs", []) if isinstance(r, dict)]
        runs += batch
        # Newest first: once a page reaches before RESULTS_FROM, it holds the newest run
        # before every month that can count, which is all the check of deleted runs needs.
        if len(batch) < 100 or any(str(r.get("created_at", "")) < RESULTS_FROM for r in batch):
            break
    return runs


def _repo_artifacts(repository: str) -> dict[int, dict[str, Any]]:
    """Each run's result artifact, by run id, from one listing of the repository's artifacts.

    One call per page for a whole repository, where asking each run is one call per run:
    the difference that lets many systems be read within GitHub's limit of calls.
    """
    found: dict[int, dict[str, Any]] = {}
    for page in range(1, MAX_PAGES + 1):
        listed = github_api.get(f"/repos/{repository}/actions/artifacts?per_page=100&page={page}")
        batch = [a for a in (listed or {}).get("artifacts", []) if isinstance(a, dict)]
        for artifact in batch:
            run = (artifact.get("workflow_run") or {}).get("id")
            if isinstance(run, int) and str(artifact.get("name", "")).startswith(
                (ARTIFACT, VERIFY_ARTIFACT)
            ):  # fmt: skip
                found.setdefault(run, dict(artifact))
        if len(batch) < 100:
            break
    return found


def _result_artifact(repository: str, run: Mapping[str, Any]) -> dict[str, Any] | None:
    found = github_api.get(f"/repos/{repository}/actions/runs/{run['id']}/artifacts")
    for artifact in (found or {}).get("artifacts", []):
        if str(artifact.get("name", "")).startswith((ARTIFACT, VERIFY_ARTIFACT)):
            return dict(artifact)
    return None


Artifacts = dict[int, "dict[str, Any] | None"]
#: The key in Artifacts that says the repository's listing has been read.
LISTED = -1


def _artifact_of(repository: str, run: Mapping[str, Any], seen: Artifacts | None) -> Any:
    """A run's result artifact, read once per snapshot when *seen* is given."""
    if seen is None:
        return _result_artifact(repository, run)
    if LISTED not in seen:
        # The repository's artifacts once per snapshot; a run not in the listing is asked
        # by itself, so nothing is missed when the listing is cut short.
        seen.update(_repo_artifacts(repository))
        seen[LISTED] = None
    key = int(run["id"])
    if key not in seen:
        seen[key] = _result_artifact(repository, run)
    return seen[key]


def _earlier_unfinished(
    same_scope: Sequence[Mapping[str, Any]], chosen: Mapping[str, Any]
) -> Mapping[str, Any] | None:
    """A started same-month run could still become the first run with a result."""
    month = str(chosen.get("created_at", ""))[:7]
    chosen_order = (_number(chosen), int(chosen["id"]))
    pending = [
        r
        for r in same_scope
        if str(r.get("created_at", ""))[:7] == month
        and r.get("status") in UNDER_WAY
        and (_number(r), int(r["id"])) < chosen_order
    ]
    return min(pending, key=lambda r: (_number(r), int(r["id"])), default=None)


def candidates(
    entry: Mapping[str, Any],
    every_run: Sequence[Mapping[str, Any]] | None = None,
    seen: Artifacts | None = None,
) -> list[dict[str, Any]]:
    """The run that counts for the newest month with a result, if the entry does not list it.

    One item, ``{run, artifact, counted}``, or with ``problems`` when the month's result
    cannot count; none when there is no result, the month's run is listed already,
    or an earlier run in that month could still provide its first result.
    """
    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    read = list(every_run) if every_run is not None else _all_runs(repository, workflow)
    every = sorted(read, key=lambda r: (_number(r), int(r["id"])))
    on = str(entry["ci"].get("branch") or "main")
    scoped = [r for r in every if r.get("head_branch") == on
              and r.get("event") in RESULT_EVENTS
              and str(r.get("created_at", "")) >= RESULTS_FROM]  # fmt: skip
    eligible = [r for r in scoped if r.get("status") == "completed"]
    months = sorted({str(r.get("created_at", ""))[:7] for r in eligible}, reverse=True)
    for month in months:
        in_month = [r for r in eligible if str(r.get("created_at", ""))[:7] == month]
        results = [(r, a) for r in in_month if (a := _artifact_of(repository, r, seen)) is not None]
        if not results:
            continue
        run, artifact = results[0]
        if _listed(entry, int(run["id"])) or _earlier_unfinished(scoped, run) is not None:
            return []
        counted = {"month": month, "run_number": _number(run),
                   "result_runs_in_month": len(results)}  # fmt: skip
        found: dict[str, Any] = {"run": run, "artifact": artifact, "counted": counted}
        before = [_number(r) for r in every if str(r.get("created_at", ""))[:7] < month]
        numbers = {_number(r) for r in every}
        # From the last run listed before the month; with none, from the oldest listed.
        base = max(before) if before else min(numbers) - 1
        missing = [n for n in range(base + 1, _number(run)) if n not in numbers]
        if missing:
            found["problems"] = [
                f"run {missing[0]} of {workflow}, before the run that counts for {month}, "
                "is missing: a deleted run is not passed over"
            ]
        elif artifact.get("expired"):
            found["problems"] = [f"the artifact of the run that counts for {month} has expired"]
        return [found]
    return []


#: A run that has not finished: queued, waiting or running.
UNDER_WAY = ("queued", "in_progress", "waiting", "requested", "pending")


def _is_verifier(entry: Mapping[str, Any]) -> bool:
    provides = entry.get("provides")
    return entry.get("connection") == "offline_verification" or (
        isinstance(provides, (list, tuple)) and "verification" in provides and
        "decisions" not in provides
    )  # fmt: skip


def _under_way_reason(on: str, run: Mapping[str, Any], repository: str) -> str:
    link = run.get("html_url") or f"https://github.com/{repository}/actions/runs/{run['id']}"
    return (f"a run on {on} is under way ({run.get('status')}): {link}. Its result is "
            "read once it has finished; no other run is needed")  # fmt: skip


def why_none(
    entry: Mapping[str, Any],
    every: Sequence[Mapping[str, Any]] | None = None,
    seen: Artifacts | None = None,
) -> str:
    """Why an entry has no result to read now, in words a participant can act on.

    *every* is the same reading of the workflow's runs the selection used (``sync``), so
    the two never disagree; without it the runs are read here.
    """
    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    on = str(entry["ci"].get("branch") or "main")
    since = RESULTS_FROM[:10]
    runs = list(every) if every is not None else _all_runs(repository, workflow)
    counted = [r for r in runs if r.get("head_branch") == on
               and r.get("event") in RESULT_EVENTS
               and str(r.get("created_at", "")) >= RESULTS_FROM]  # fmt: skip
    eligible = [r for r in counted if r.get("status") == "completed"]
    going = [r for r in counted if r.get("status") in UNDER_WAY]
    with_result = [r for r in eligible if _artifact_of(repository, r, seen)]
    if going and not with_result:
        run = going[0]
        return _under_way_reason(on, run, repository)
    if not eligible:
        return (f"no scheduled or started run on {on} since {since}. A month's result comes "
                "from the first such run: the workflow's monthly schedule, or Run workflow "
                "with result")  # fmt: skip
    if not with_result:
        n = len(eligible)
        if _is_verifier(entry):
            artifact, example = VERIFY_ARTIFACT, "examples/ci/agentic-datacenter-verifier.yml"
        else:
            artifact, example = ARTIFACT, "examples/ci/agentic-datacenter.yml"
        return (f"{n} run{'s' if n != 1 else ''} on {on} since {since}, none with a result "
                f"artifact ({artifact}<run>): start one with result, and check that the "
                f"workflow makes it as {example} does")  # fmt: skip
    # The run that counts: the first with a result in the newest month that has one.
    month = max(str(r.get("created_at", ""))[:7] for r in with_result)
    in_month = [r for r in with_result if str(r.get("created_at", ""))[:7] == month]
    chosen = min(in_month, key=lambda r: (_number(r), int(r["id"])))
    run_id = int(chosen["id"])
    if _listed(entry, run_id):
        newer = [r for r in going if str(r.get("created_at", ""))[:7] > month]
        if newer:
            newest_month = max(str(r["created_at"])[:7] for r in newer)
            first = min((r for r in newer if str(r["created_at"])[:7] == newest_month), key=_number)
            return _under_way_reason(on, first, repository)
        return f"the newest month's result is listed already (run {run_id})"
    if (pending := _earlier_unfinished(counted, chosen)) is not None:
        link = (
            pending.get("html_url")
            or f"https://github.com/{repository}/actions/runs/{pending['id']}"
        )
        return (f"an earlier run on {on} is under way ({pending.get('status')}): {link}. "
                f"Waiting before reading run {run_id}; no other run is needed")  # fmt: skip
    return (f"run {run_id} has a result that is not listed yet; it is read on the next "
            "pass")  # fmt: skip


def take(path: Path, entry: Mapping[str, Any], found: Mapping[str, Any], repo: Path = REPO,
         dry_run: bool = False) -> tuple[str | None, list[str]]:  # fmt: skip
    """Check one run's result and propose it; return the pull request and any problems."""
    run, artifact = found["run"], found["artifact"]
    if found.get("problems"):
        return None, list(found["problems"])
    if int(artifact.get("size_in_bytes", 0)) > github_api.MAX_BYTES:
        return None, [
            f"its artifact is larger than {github_api.MAX_BYTES // (1024 * 1024)} MiB, "
            "the most a result is read at"
        ]
    data = github_api.request("GET", str(artifact["archive_download_url"]))
    folder = repo / "results" / str(entry["id"]) / f"run-{run['id']}"
    verifier = str(artifact.get("name", "")).startswith(VERIFY_ARTIFACT)
    missing = unpack(data, folder, verifier)
    if missing:
        shutil.rmtree(folder, ignore_errors=True)
        return None, [f"its artifact holds no {', '.join(missing)}"]
    card_name = "verification_card.json" if verifier else "result_card.json"
    card = json.loads((folder / card_name).read_text(encoding="utf-8"))
    version = str((card.get("pack") or {}).get("name", "")) if verifier else version_of(card, repo)
    result = {
        "card": str((folder / card_name).relative_to(repo)),
        "agentic_datacenter": version,
        "kind": "attested",
        "run": f"https://github.com/{entry['ci']['repository']}/actions/runs/{run['id']}",
        "made": str(run.get("created_at", ""))[:10],
        "version": str(run.get("head_sha", "")),
    }
    if found.get("counted"):
        result["counted"] = dict(found["counted"])
    problems = check_results.claimed(
        str(entry["id"]), repo / "docs/bench/participants"
    ) or check_results.offline(str(entry["gate"]), result, repo)
    if not problems:
        problems = check_results.attestation(result, repo)
    if problems:
        shutil.rmtree(folder, ignore_errors=True)
        return None, problems
    add_result(path, result)
    regenerate(repo, entry, result)
    pull = github_api.propose(
        repo, f"results/{entry['id']}-{run['id']}", list(PROPOSED),
        f"Add {entry['name']}'s result from its run {run['id']}",
        f"Read from the attested files of {result['run']} by `tools/fetch_results.py` and "
        "checked again by `tools/check_results.py`: intact, of the frozen version "
        f"`{result['agentic_datacenter']}`, complete, each verdict worked out again, and "
        "attested by that run from the commit its record names. Nothing of the system was run.",
        dry_run,
    )  # fmt: skip
    return pull, []


def _tell(entry: Mapping[str, Any], run: int, problems: Sequence[str]) -> None:
    number = str(entry["enrolled"]["issue"]).rsplit("/", 1)[1]
    base = f"/repos/{github_api.REPOSITORY}/issues/{number}/comments"
    mark = MARK.format(run=run)
    if any(mark in str(c.get("body", "")) for c in github_api.get(f"{base}?per_page=100") or []):
        return
    lines = "\n".join(f"- {p}" for p in problems)
    body = (f"{mark}\nThe result of your run {run} was read, and it did not check out, so it "
            f"was not added:\n\n{lines}\n\nThe same checks are run on every result "
            "(docs/bench/participants/README.md). Next month's run is read by itself.")  # fmt: skip
    github_api.request("POST", base, {"body": body})


def sync(repo: Path = REPO, dry_run: bool = False) -> list[str]:
    """Propose the newest unlisted result of each entry; return what was done."""
    done = []
    for path, entry in entries(repo / "docs/bench/participants"):
        try:
            # One reading of the runs, for the selection and for why there is none.
            every = _all_runs(entry["ci"]["repository"], entry["ci"]["workflow"])
            seen: Artifacts = {}
            found = candidates(entry, every, seen)
        except Exception as exc:  # noqa: BLE001 - one entry never stops the others
            done.append(f"{entry['id']}: its runs could not be read: {type(exc).__name__}")
            continue
        if not found:
            try:
                done.append(f"{entry['id']}: no result to read: {why_none(entry, every, seen)}")
            except Exception as exc:  # noqa: BLE001 - only the reason could not be read
                done.append(f"{entry['id']}: no result to read ({type(exc).__name__})")
            continue
        try:
            pull, problems = take(path, entry, found[0], repo, dry_run)
        except Exception as exc:  # noqa: BLE001
            # One result that cannot be read is refused by itself; the others are still
            # read (audit round 2, R7).
            pull, problems = None, [f"its result cannot be read: {type(exc).__name__}: {exc}"]
        if problems:
            done.append(f"{entry['id']}: run {found[0]['run']['id']} not taken: {problems}")
            if not dry_run:
                try:
                    _tell(entry, int(found[0]["run"]["id"]), problems)
                except Exception as exc:  # noqa: BLE001 - the others are still read
                    done.append(f"{entry['id']}: its issue could not be told: {exc}")
        else:
            done.append(f"{entry['id']}: run {found[0]['run']['id']} proposed: {pull}")
    return done


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    actions = parser.add_subparsers(dest="action", required=True)
    one = actions.add_parser("sync")
    one.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    for line in sync(dry_run=args.dry_run) or ["no new result to read"]:
        print(line)
    # A proposal GitHub refused fails the job, with the link to open it by hand.
    return 1 if github_api.refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
