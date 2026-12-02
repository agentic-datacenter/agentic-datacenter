r"""A season's Track D, made by a participant's own workflow and read back here (ADR 0069).

After a season closes, an enrolled system's workflow (examples/ci/agentic-datacenter.yml)
runs that season's Track D by itself: at the version its registration named at the
deadline, on the season's frozen benchmark version, with the held-out variants drawn
from the season's beacon round. This tool decides when that is due, and reads the
result back as the monthly result is read.

    python tools/track_d.py due --repository owner/name --workflow agentic-datacenter.yml \
        --branch main --run <run id> [--github-output FILE]
    python tools/track_d.py sync [--dry-run]

``due`` is run by the participant's workflow with its own token. Track D is due for a
season when the season has closed, its registrations are published here
(``docs/bench/season-<n>-registrations.json``), the system's registration is in it
with a commit as its version, and no earlier run of the workflow on the entry's branch
made that season's Track D or is making it now. The newest such season comes first.

``sync`` reads, for each enrolled system, the first run on its branch after a season's
deadline that made the season's Track D, whatever it came to. A later run never
replaces it, and a run or a Track D artifact missing before it refuses the season, so
a system cannot pick its best run. The files are checked as every published result is,
and also: the card is of the season's frozen version, a complete season for
publication, run with the held-out variants of the season's round, and of the very
version registered for it. Only then is the result proposed, as a pull request.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import subprocess
import sys
import urllib.parse
import zipfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))

import cards  # noqa: E402
import check_results  # noqa: E402
import fetch_results  # noqa: E402
import github_api  # noqa: E402
import heldout_beacon  # noqa: E402
import season as seasons  # noqa: E402

#: The one artifact a run's Track D makes, and what an earlier one is known by.
ARTIFACT = "agentic-datacenter-season-{season}-track-d-{run}"
#: The jobs of a run's Track D are named from this; the last one makes the artifact.
JOB = "Track D, season {season}"
RESULT_JOB = JOB + ", the result"
#: Held-out variants of each scenario: the default of bench run, as the season's page runs it.
VARIANTS = 3
#: The files read from a Track D artifact. The decisions are not among them: as large as
#: the card, they stay with the participant's run.
FILES = ("result_card.json", "provenance.json", "check.txt", "report.html", "summary.md",
         "track_d.json")  # fmt: skip
REQUIRED = ("result_card.json", "provenance.json", "track_d.json")
#: The most one file of an artifact is read to uncompressed, and all of them together.
MAX_FILE = 1024 * 1024 * 1024
MAX_TOTAL = 2 * MAX_FILE
COMMIT = re.compile(r"[0-9a-f]{40}")
MARK = "<!-- agentic-datacenter:track-d {run} -->"

SecretFor = Callable[[int], str]


def _instant(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def artifact_name(number: int, run: int | str) -> str:
    """The name of the artifact of season *number*'s Track D made by *run*."""
    return ARTIFACT.format(season=number, run=run)


def closed(now: datetime, plan: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """Every season that has closed by *now*, the newest first."""
    open_now = seasons.current(now, plan)["number"]
    return [seasons.season(n, plan) for n in range(open_now - 1, 0, -1)]


def registrations(number: int, repo: Path = REPO) -> dict[str, Any] | None:
    """Season *number*'s published registrations; None while they are not published."""
    path = repo / f"docs/bench/season-{number}-registrations.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def issue_of(entry: Mapping[str, Any]) -> int | None:
    """The number of the entry's registration issue."""
    tail = str((entry.get("enrolled") or {}).get("issue", "")).rstrip("/").rsplit("/", 1)[-1]
    return int(tail) if tail.isdigit() else None


def registered(entry: Mapping[str, Any], record: Mapping[str, Any]) -> tuple[str | None, str]:
    """The version the entry's registration named at the season's deadline, or why none."""
    number, issue = record.get("season"), issue_of(entry)
    mine = [r for r in record.get("registrations") or []
            if isinstance(r, Mapping) and r.get("issue") == issue]  # fmt: skip
    if issue is None or not mine:
        return None, f"season {number}: issue {issue} is not among its registrations"
    found = mine[0]
    if found.get("problem"):
        return None, f"season {number}: its registration has no version: {found['problem']}"
    if found.get("open_at_deadline") is False:
        return None, f"season {number}: its registration was closed at the deadline"
    version = str(found.get("version") or "")
    if not version:
        return None, f"season {number}: its registration names no version"
    return version, ""


def entry_for(repository: str, entries: Iterable[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The enrolled entry whose workflow runs in *repository*."""
    for entry in entries:
        ci = entry.get("ci")
        if isinstance(ci, Mapping) and str(ci.get("repository", "")).lower() == repository.lower():
            return entry
    return None


def _verifier_only(entry: Mapping[str, Any]) -> bool:
    brings = set(entry.get("provides") or [])
    return bool(brings) and brings <= {"verification"}


def _branch(entry: Mapping[str, Any]) -> str:
    return str((entry.get("ci") or {}).get("branch") or "main")


@dataclass
class Decision:
    """Whether a season's Track D is due, and why."""

    due: bool
    why: str
    season: dict[str, Any] = field(default_factory=dict)
    version: str = ""


def decide(
    entry: Mapping[str, Any] | None,
    now: datetime,
    branch: str,
    run_id: int,
    runs_since: Callable[[str], list[dict[str, Any]]],
    artifact_names: Callable[[Mapping[str, Any]], list[str]],
    jobs: Callable[[Mapping[str, Any]], list[dict[str, Any]]],
    repo: Path = REPO,
    plan: Mapping[str, Any] | None = None,
) -> Decision:
    """Whether this run should make a season's Track D, and which season's.

    *runs_since* gives the runs of the workflow on *branch* created at or after a
    deadline; *artifact_names* and *jobs* what one run made and is running.
    """
    if entry is None:
        return Decision(False, "this repository is not where an enrolled system's workflow "
                        "runs (ci: in its entry): nothing is read from it")  # fmt: skip
    if _verifier_only(entry):
        return Decision(False, "a system that checks evidence takes no part in Track D")
    if branch != _branch(entry):
        return Decision(False, f"Track D is made on {_branch(entry)}, the branch the entry "
                        f"names, not on {branch}")  # fmt: skip
    reasons = []
    for s in closed(now, plan):
        number = s["number"]
        record = registrations(number, repo)
        if record is None:
            reasons.append(f"season {number} has closed; its registrations are not published yet")
            continue
        version, why = registered(entry, record)
        if version is None:
            reasons.append(why)
            continue
        if not COMMIT.fullmatch(version):
            reasons.append(f"season {number}: the registered version {version} is not a commit "
                           "of this repository, so this workflow cannot check it out; run Track D "
                           "by hand (docs/bench/PUBLIC_TEST.md)")  # fmt: skip
            continue
        earlier = [r for r in runs_since(s["deadline"]) if int(r["id"]) != run_id
                   and r.get("event") in fetch_results.RESULT_EVENTS]  # fmt: skip
        prefix = artifact_name(number, "")
        made = [r for r in earlier if any(n.startswith(prefix) for n in artifact_names(r))]
        if made:
            reasons.append(f"season {number}: run {made[0]['id']} made its Track D, and the "
                           "first one counts")  # fmt: skip
            continue
        name = JOB.format(season=number) + ","  # season 1 is not season 10
        for run in earlier:
            if run.get("status") != "completed" and any(
                str(j.get("name", "")).startswith(name) and j.get("status") != "completed"
                for j in jobs(run)
            ):
                return Decision(False, f"season {number}: run {run['id']} is making its Track D")
        return Decision(True, f"season {number} closed at {s['deadline']}; its Track D is made "
                        f"now at the registered version {version}, on {s['version']}", s,
                        version)  # fmt: skip
    return Decision(False, "; ".join(reasons) or "no season has closed yet")


def _pages(url: str, key: str, pages: int = fetch_results.MAX_PAGES) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for page in range(1, pages + 1):
        found = github_api.get(f"{url}&per_page=100&page={page}")
        batch = [r for r in (found or {}).get(key, []) if isinstance(r, dict)]
        out += batch
        if len(batch) < 100:
            break
    return out


def _runs_since(repository: str, workflow: str, branch: str) -> Callable[[str], list[dict]]:
    def runs(deadline: str) -> list[dict[str, Any]]:
        query = urllib.parse.urlencode({"branch": branch, "created": f">={deadline}"})
        return _pages(f"/repos/{repository}/actions/workflows/{workflow}/runs?{query}",
                      "workflow_runs")  # fmt: skip

    return runs


def _artifacts(repository: str, run: Mapping[str, Any]) -> list[dict[str, Any]]:
    return _pages(f"/repos/{repository}/actions/runs/{run['id']}/artifacts?", "artifacts", 3)


def _jobs(repository: str, run: Mapping[str, Any]) -> list[dict[str, Any]]:
    return _pages(f"/repos/{repository}/actions/runs/{run['id']}/jobs?filter=latest", "jobs", 3)


def _outputs(path: Path | None, values: Mapping[str, Any]) -> None:
    if path is None:
        return
    with path.open("a", encoding="utf-8") as out:
        for key, value in values.items():
            out.write(f"{key}={value}\n")


def due_main(args: argparse.Namespace) -> int:
    """The participant's workflow asks whether Track D is due; it says why either way."""
    import participants  # noqa: PLC0415

    entries, _ = participants.load(REPO / "docs/bench/participants", REPO)
    repository = args.repository
    decision = decide(
        entry_for(repository, entries),
        datetime.now(UTC),  # noqa: TID251 - whether a season has closed depends on today
        args.branch,
        int(args.run),
        _runs_since(repository, args.workflow, args.branch),
        lambda run: [str(a.get("name", "")) for a in _artifacts(repository, run)],
        lambda run: _jobs(repository, run),
    )
    print(("Track D is due: " if decision.due else "Track D is not due: ") + decision.why)
    if not decision.due:
        _outputs(args.github_output, {"due": "false"})
        return 0
    s = decision.season
    try:
        secret = heldout_beacon.secret_for(int(s["round"]))
    except (heldout_beacon.BeaconError, OSError, ValueError, KeyError) as exc:
        print(f"::error title=The season's beacon round could not be read::{exc}")
        _outputs(args.github_output, {"due": "false"})
        return 1
    _outputs(args.github_output, {
        "due": "true", "season": s["number"], "round": s["round"], "tag": s["version"],
        "deadline": s["deadline"], "version": decision.version, "secret": secret,
    })  # fmt: skip
    return 0


# --- Reading a Track D result back -------------------------------------------------


def problems(entry: Mapping[str, Any], gate: str, result: Mapping[str, Any], repo: Path = REPO,
             secret_for: SecretFor | None = None) -> list[str]:  # fmt: skip
    """What makes a Track D result not its season's, at the version registered for it.

    Beside what every result is checked for (``tools/check_results.py``): it is of the
    season's frozen version, a complete season for publication, with the held-out
    variants of the season's beacon round, and made at the version the registration
    named at the deadline. With *secret_for*, the round is also read from the beacon.
    """
    from agentic_datacenter.scenarios.heldout import commitment  # noqa: PLC0415
    from agentic_datacenter.scenarios.release_gate import status  # noqa: PLC0415

    number = result.get("season")
    if type(number) is not int or number < 1 or result.get("track") != "D":
        return ["a Track D result names its season as a whole number and track: D"]
    s = seasons.season(number)
    out = []
    if result.get("agentic_datacenter") != s["version"]:
        out.append(f"season {number} runs on {s['version']}, not on "
                   f"{result.get('agentic_datacenter')}")  # fmt: skip
    record = registrations(number, repo)
    version, why = registered(entry, record) if record is not None else (None, "")
    if record is None:
        out.append(f"season {number}'s registrations are not published")
    elif version is None:
        out.append(why)
    elif result.get("tested_version") != version:
        out.append(f"the result names {result.get('tested_version')} as the version tested; "
                   f"the registration named {version}")  # fmt: skip
    card_path = repo / str(result.get("card", ""))
    try:
        said = json.loads((card_path.parent / "track_d.json").read_text(encoding="utf-8"))
        card = cards.read_card(card_path)
    except (OSError, ValueError) as exc:
        return [*out, f"its card or track_d.json cannot be read: {exc}"]
    if not isinstance(said, Mapping):
        return [*out, "track_d.json is not an object"]
    wanted = {"season": number, "round": s["round"], "benchmark": s["version"]}
    out += [f"track_d.json says {k} {said.get(k)!r}; season {number}'s is {v!r}"
            for k, v in wanted.items() if said.get(k) != v]  # fmt: skip
    if version is not None:
        for key in ("registered_version", "gate_commit"):
            if said.get(key) != version:
                out.append(f"track_d.json gives {key} {said.get(key)!r}; the registration named "
                           f"{version}")  # fmt: skip
    secret = str(said.get("secret") or "")
    if not secret.startswith(f"drand-quicknet:{heldout_beacon.CHAIN}:{s['round']}:"):
        out.append(f"the held-out secret is not of the drand quicknet round {s['round']}")
    elif secret_for is not None and secret_for(int(s["round"])) != secret:
        out.append(f"the held-out secret is not the beacon's round {s['round']}")
    held = card.get("heldout")
    if not isinstance(held, Mapping):
        out.append("the card was run without held-out variants")
    else:
        if held.get("commitment") != commitment(secret):
            out.append("the card's held-out variants were not drawn from the season's round")
        if held.get("variants_per_template") != VARIANTS:
            out.append(f"the card has {held.get('variants_per_template')!r} held-out variants "
                       f"of each scenario; Track D has {VARIANTS}")  # fmt: skip
    kept = repo / "docs/bench/versions" / f"{s['version']}.json"
    frozen = json.loads(kept.read_text(encoding="utf-8")) if kept.is_file() else None
    own = check_results.card_gate(card, gate)
    report = status(card, own, publication=True, frozen=frozen)
    if report.status not in check_results.PUBLISHABLE:
        first = f": {report.violations[0]}" if report.violations else ""
        out.append(f"{own} is {report.status} for publication{first}")
    return out


def candidates(entry: Mapping[str, Any], repo: Path = REPO,
               now: datetime | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """For each closed season not listed yet, the run whose Track D counts, if one made it."""
    now = now or datetime.now(UTC)  # noqa: TID251 - which seasons have closed depends on today
    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    listed = {r.get("season") for r in entry.get("results") or [] if r.get("track") == "D"}
    out: list[dict[str, Any]] = []
    every: list[dict[str, Any]] | None = None
    for s in closed(now):
        number = s["number"]
        record = registrations(number, repo)
        version = registered(entry, record)[0] if record is not None else None
        if number in listed or version is None:
            continue
        if every is None:
            every = sorted(fetch_results._all_runs(repository, workflow),  # noqa: SLF001
                           key=lambda r: (fetch_results._number(r), int(r["id"])))  # noqa: SLF001  # fmt: skip
        deadline = _instant(s["deadline"])
        eligible = [r for r in every if r.get("head_branch") == _branch(entry)
                    and r.get("event") in fetch_results.RESULT_EVENTS
                    and r.get("status") == "completed"
                    and _instant(str(r.get("created_at"))) >= deadline]  # fmt: skip
        before: list[dict[str, Any]] = []
        for run in eligible:
            artifacts = _artifacts(repository, run)
            mine = [a for a in artifacts if a.get("name") == artifact_name(number, run["id"])]
            if mine:
                out.append(_found(entry, s, version, run, mine[0], before, every))
                break
            before.append(run)
    return out


def _found(entry: Mapping[str, Any], s: Mapping[str, Any], version: str,
           run: Mapping[str, Any], artifact: Mapping[str, Any], before: Sequence[Mapping[str, Any]],
           every: Sequence[Mapping[str, Any]]) -> dict[str, Any]:  # fmt: skip
    """The run that counts, with what refuses it: a run or a Track D gone before it."""
    number, repository = s["number"], entry["ci"]["repository"]
    found: dict[str, Any] = {
        "run": run, "artifact": artifact, "season": dict(s), "version": version,
        "counted": {"season": number, "run_number": fetch_results._number(run)},  # noqa: SLF001
    }  # fmt: skip
    deadline = _instant(s["deadline"])
    numbers = {fetch_results._number(r) for r in every}  # noqa: SLF001
    earlier = [fetch_results._number(r) for r in every  # noqa: SLF001
               if _instant(str(r.get("created_at"))) < deadline]  # fmt: skip
    base = max(earlier) if earlier else min(numbers) - 1
    missing = [n for n in range(base + 1, fetch_results._number(run)) if n not in numbers]  # noqa: SLF001
    name = RESULT_JOB.format(season=number)
    gone = [r for r in before
            if any(j.get("name") == name and j.get("conclusion") == "success"
                   for j in _jobs(repository, r))]  # fmt: skip
    if missing:
        found["problems"] = [f"run {missing[0]} of {entry['ci']['workflow']}, before the run "
                             f"that counts for season {number}'s Track D, is missing: a deleted "
                             "run is not passed over"]  # fmt: skip
    elif gone:
        found["problems"] = [
            f"run {gone[0]['id']} made season {number}'s Track D before run {run['id']}, "
            "and its artifact is gone: the first one counts"
        ]
    elif artifact.get("expired"):
        found["problems"] = [f"the artifact of season {number}'s Track D has expired"]
    return found


def unpack(data: bytes, into: Path) -> list[str]:
    """Write the Track D files of an artifact into *into*; return what was missing."""
    into.mkdir(parents=True, exist_ok=True)
    total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = {info.filename: info for info in archive.infolist()}
        for name in FILES:
            info = names.get(f"bench/{name}")
            if info is None or info.file_size > MAX_FILE or total + info.file_size > MAX_TOTAL:
                continue
            total += info.file_size
            with archive.open(info) as source, (into / name).open("wb") as out:
                shutil.copyfileobj(source, out)
    return [name for name in REQUIRED if not (into / name).is_file()]


def take(path: Path, entry: Mapping[str, Any], found: Mapping[str, Any], repo: Path = REPO,
         dry_run: bool = False, secret_for: SecretFor = heldout_beacon.secret_for,
         ) -> tuple[str | None, list[str]]:  # fmt: skip
    """Check one season's Track D and propose it; return the pull request and any problems."""
    run, artifact, number = found["run"], found["artifact"], found["season"]["number"]
    if found.get("problems"):
        return None, list(found["problems"])
    if int(artifact.get("size_in_bytes", 0)) > github_api.MAX_BYTES:
        return None, [f"its artifact is larger than {github_api.MAX_BYTES // (1024 * 1024)} MiB, "
                      "the most a result is read at"]  # fmt: skip
    data = github_api.request("GET", str(artifact["archive_download_url"]))
    folder = repo / "results" / str(entry["id"]) / f"season-{number}-track-d"
    shutil.rmtree(folder, ignore_errors=True)
    missing = unpack(data, folder)
    if missing:
        shutil.rmtree(folder, ignore_errors=True)
        return None, [f"its artifact holds no {', '.join(missing)}"]
    cards.pack(folder)
    card = next(p for p in (folder / "result_card.json.gz", folder / "result_card.json")
                if p.is_file())  # fmt: skip
    result = {
        "card": str(card.relative_to(repo)),
        "agentic_datacenter": fetch_results.version_of(cards.read_card(card), repo),
        "kind": "attested",
        "track": "D",
        "season": number,
        "run": f"https://github.com/{entry['ci']['repository']}/actions/runs/{run['id']}",
        "made": str(run.get("created_at", ""))[:10],
        # The commit the run was made from, which its attestation names; the gate ran at
        # tested_version, the version registered for the season.
        "version": str(run.get("head_sha", "")),
        "tested_version": found["version"],
        "counted": dict(found["counted"]),
    }
    gate = str(entry["gate"])
    found_problems = (
        check_results.claimed(str(entry["id"]), repo / "docs/bench/participants")
        or check_results.offline(gate, result, repo)
        or problems(entry, gate, result, repo, secret_for)
        or check_results.attestation(result, repo)
    )
    if found_problems:
        shutil.rmtree(folder, ignore_errors=True)
        return None, found_problems
    fetch_results.add_result(path, result)
    subprocess.run([sys.executable, str(repo / "tools/participants.py")], check=True, cwd=repo)  # noqa: S603
    pull = github_api.propose(
        repo, f"results/{entry['id']}-season-{number}-track-d",
        ["results", "docs/bench/participants", "docs/bench/participants.md"],
        f"Add {entry['name']}'s Track D of season {number} from its run {run['id']}",
        f"Read from the attested files of {result['run']} by `tools/track_d.py` and checked "
        "again by `tools/check_results.py`: intact, of the frozen version "
        f"`{result['agentic_datacenter']}`, a complete season with the held-out variants of "
        f"round {found['season']['round']}, at the registered version `{found['version']}`, "
        "and attested by that run. It is the first run that made it. Nothing of the system "
        "was run here.",
        dry_run,
    )  # fmt: skip
    return pull, []


def _tell(entry: Mapping[str, Any], run: int, number: int, said: Sequence[str]) -> None:
    issue = issue_of(entry)
    base = f"/repos/{github_api.REPOSITORY}/issues/{issue}/comments"
    mark = MARK.format(run=run)
    if any(mark in str(c.get("body", "")) for c in github_api.get(f"{base}?per_page=100") or []):
        return
    lines = "\n".join(f"- {p}" for p in said)
    body = (f"{mark}\nSeason {number}'s Track D from your run {run} was read, and it did not "
            f"check out, so it was not added:\n\n{lines}\n\nThe first run that made it "
            "counts for the season (ADR 0069, docs/bench/PUBLIC_TEST.md).")  # fmt: skip
    github_api.request("POST", base, {"body": body})


def sync(repo: Path = REPO, dry_run: bool = False) -> list[str]:
    """Propose each closed season's Track D of each entry, once; return what was done."""
    done = []
    for path, entry in fetch_results.entries(repo / "docs/bench/participants"):
        if _verifier_only(entry):
            continue
        try:
            found = candidates(entry, repo)
        except OSError as exc:
            done.append(f"{entry['id']}: its runs could not be read: {type(exc).__name__}")
            continue
        for one in found:
            number, run = one["season"]["number"], int(one["run"]["id"])
            try:
                pull, said = take(path, entry, one, repo, dry_run)
            except (KeyError, TypeError, ValueError, AttributeError, OSError,
                    heldout_beacon.BeaconError) as exc:  # fmt: skip
                pull, said = None, [f"its result cannot be read: {type(exc).__name__}: {exc}"]
            if said:
                done.append(f"{entry['id']}: season {number}, run {run} not taken: {said}")
                if not dry_run:
                    _tell(entry, run, number, said)
            else:
                done.append(f"{entry['id']}: season {number}, run {run} proposed: {pull}")
    return done


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    actions = parser.add_subparsers(dest="action", required=True)
    due = actions.add_parser("due", help="Whether this run should make a season's Track D.")
    due.add_argument("--repository", required=True, help="owner/name of the workflow's repo.")
    due.add_argument("--workflow", required=True, help="The workflow's file name.")
    due.add_argument("--branch", required=True)
    due.add_argument("--run", required=True, help="This run's id, which is left out.")
    due.add_argument("--github-output", type=Path, help="Where the job's outputs go.")
    read = actions.add_parser("sync", help="Read and propose each season's Track D.")
    read.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.action == "due":
        return due_main(args)
    for line in sync(dry_run=args.dry_run) or ["no new Track D to read"]:
        print(line)
    return 1 if github_api.refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
