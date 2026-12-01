"""Read each enrolled system's newest result from its own attested run, so nothing is sent.

    python tools/fetch_results.py sync [--dry-run]

For each entry that names where its workflow runs (``ci: {repository, workflow}``), the
newest successful runs of that workflow on its main branch are read through the GitHub
API. A run whose artifact ``agentic-datacenter-stable-result-<run>`` holds a result to
report, and that is not in the entry yet, is taken thus:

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

REPO = Path(__file__).resolve().parents[1]
ENTRIES = REPO / "docs/bench/participants"
ARTIFACT = "agentic-datacenter-stable-result-"
#: A verifier's monthly result on the frozen pack (ADR 0062).
VERIFY_ARTIFACT = "agentic-datacenter-verification-result-"
#: The files a benchmark writes beside its card: only these are read from an artifact.
FILES = ("result_card.json", "provenance.json", "check.txt", "decisions.jsonl",
         "report.html", "summary.md")  # fmt: skip
#: The files a verifier's run writes: its card, the record, and a native answer per case.
VERIFY_FILES = ("verification_card.json", "provenance.json", "report.html", "summary.md")
NATIVE = re.compile(r"native/case-\d{3}\.json")
MAX_FILE = 64 * 1024 * 1024
MARK = "<!-- agentic-datacenter:result {run} -->"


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


def candidates(entry: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The entry's runs with a result to report that it does not list yet, newest first."""
    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    runs = github_api.get(
        f"/repos/{repository}/actions/workflows/{workflow}/runs"
        "?status=success&branch=main&per_page=20"
    )
    out = []
    for run in (runs or {}).get("workflow_runs", []):
        if _listed(entry, int(run["id"])):
            continue
        found = github_api.get(f"/repos/{repository}/actions/runs/{run['id']}/artifacts")
        for artifact in (found or {}).get("artifacts", []):
            name = str(artifact.get("name", ""))
            if name.startswith((ARTIFACT, VERIFY_ARTIFACT)) and not artifact.get("expired"):
                out.append({"run": run, "artifact": artifact})
    return out


def take(path: Path, entry: Mapping[str, Any], found: Mapping[str, Any], repo: Path = REPO,
         dry_run: bool = False) -> tuple[str | None, list[str]]:  # fmt: skip
    """Check one run's result and propose it; return the pull request and any problems."""
    run, artifact = found["run"], found["artifact"]
    if int(artifact.get("size_in_bytes", 0)) > github_api.MAX_BYTES:
        return None, ["its artifact is larger than a result can be"]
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
    problems = check_results.claimed(
        str(entry["id"]), repo / "docs/bench/participants"
    ) or check_results.offline(str(entry["gate"]), result, repo)
    if not problems:
        problems = check_results.attestation(result, repo)
    if problems:
        shutil.rmtree(folder, ignore_errors=True)
        return None, problems
    add_result(path, result)
    subprocess.run([sys.executable, str(repo / "tools/participants.py")], check=True, cwd=repo)  # noqa: S603
    pull = github_api.propose(
        repo, f"results/{entry['id']}-{run['id']}",
        ["results", "docs/bench/participants", "docs/bench/participants.md"],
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
            found = candidates(entry)
        except OSError as exc:
            done.append(f"{entry['id']}: its runs could not be read: {type(exc).__name__}")
            continue
        if not found:
            continue
        try:
            pull, problems = take(path, entry, found[0], repo, dry_run)
        except (KeyError, TypeError, ValueError, AttributeError, OSError) as exc:
            # One result that cannot be read is refused by itself; the others are still
            # read (audit round 2, R7).
            pull, problems = None, [f"its result cannot be read: {type(exc).__name__}: {exc}"]
        if problems:
            done.append(f"{entry['id']}: run {found[0]['run']['id']} not taken: {problems}")
            if not dry_run:
                _tell(entry, int(found[0]["run"]["id"]), problems)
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
