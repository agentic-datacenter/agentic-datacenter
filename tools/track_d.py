r"""A season's Track D, made by a participant's own workflow and read back here (ADR 0069).

After a season closes, an enrolled system's workflow (examples/ci/agentic-datacenter.yml)
runs that season's Track D by itself: at the version its registration named at the
deadline, on the season's frozen benchmark version, with the held-out variants drawn
from the season's beacon round. This tool decides when that is due, and reads the
result back as the monthly result is read.

    python tools/track_d.py due --repository owner/name --workflow agentic-datacenter.yml \
        --branch main --run <run id> [--github-output FILE]
    python tools/track_d.py sync [--dry-run]
    python tools/track_d.py pilot --round <past round> --version <commit>   # never a result

A season has one attempt. It is spent by the first run of the workflow on the entry's
branch, created after the deadline, in which a part of the season's Track D started,
whatever came of it: cancelled, a part failed, the card refused, the artifact deleted.

``due`` is run by the participant's workflow with its own token. Track D is due for a
season when the season has closed, its registrations are published here
(``docs/bench/season-<n>-registrations.json``), the system's registration is in it
with a commit as its version, and no earlier run of the workflow on the entry's branch
has spent the season or is about to. The newest such season comes first.

``sync`` reads, for each enrolled system and closed season, the run that spent it, the
lowest-numbered such run, once it has ended. Its artifact, checked as every published
result is and also for the season's frozen version, publication, the season's round,
the registered version and that the gate was started from that checkout, is proposed
as the season's result, REFUSED or not. A run with no artifact, an artifact that does
not check out, or a run missing before it, is proposed as the season with no Track D
result (``no_track_d`` in the entry), with why. Either is final.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import posixpath
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import zipfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import IO, Any

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))

import cards  # noqa: E402
import check_results  # noqa: E402
import fetch_results  # noqa: E402
import github_api  # noqa: E402
import heldout_beacon  # noqa: E402
import season as seasons  # noqa: E402

#: Time between the end of an upload and the end of its job that GitHub may report.
SLACK = timedelta(minutes=5)
#: The one artifact a run's Track D makes, and what an earlier one is known by.
ARTIFACT = "agentic-datacenter-season-{season}-track-d-{run}"
#: Each part of a run's Track D is a job named from this, with its seed and gate.
JOB = "Track D, season {season}"
PART_JOB = JOB + ", seed "
#: The job that merges the parts and uploads the season's artifact, and its upload step.
RESULT_JOB = "Track D, season {season}, the result"
UPLOAD_STEP = "Upload the season's Track D"
#: How long after its run was made a Track D may be finished by re-running its failed or
#: cancelled jobs, as long as no attempt has uploaded the result yet.
RECOVERY = timedelta(days=7)
#: The artifact of a pilot, against a past round: never read as a result (ADR 0069).
PILOT_ARTIFACT = "agentic-datacenter-track-d-pilot-{run}"
#: The name of a daily run (ADR 0067), which never makes Track D.
DAILY = "agentic-datacenter daily"
#: Held-out variants of each scenario: the default of bench run, as the season's page runs it.
VARIANTS = 3
#: The files read from a Track D artifact, and the most each may be as it is stored. The
#: decisions are not among them: as large as the card, they stay with the participant's run.
CAPS = {
    "provenance.json": 4 * 2**20, "track_d.json": 4 * 2**20, "check.txt": 4 * 2**20,
    "check.txt.gz": 4 * 2**20, "report.html": 16 * 2**20, "summary.md": 16 * 2**20,
    "result_card.json.gz": 64 * 2**20,
}  # fmt: skip
#: The most a compressed file is uncompressed, read in a stream before it is parsed. A
#: season's Track D card of a gate and both reference controls is about 35,000 runs at
#: about 11 kB each (a standard card of 756 runs is 8.2 MB): some 380 MB. 512 MiB leaves a
#: third over that and is parsed in a few GB, which a hosted runner has (ADR 0069).
PLAIN_CAPS = {"result_card.json.gz": cards.MAX_PLAIN, "check.txt.gz": 64 * 2**20}
REQUIRED = ("result_card.json.gz", "provenance.json", "track_d.json")
#: The key of an entry that lists the seasons with no Track D result, and why.
NONE_KEY = "no_track_d"
#: How long a beacon or an attestation check that gives no answer is tried again, from
#: the end of the run, before the season is listed with no result for it.
PATIENCE = timedelta(days=7)
#: A beacon that gives no answer: tried again, not final (ADR 0069).
BEACON_UNANSWERED = (heldout_beacon.BeaconError, OSError, urllib.error.URLError, ValueError,
                     KeyError)  # fmt: skip
#: How an attestation is verified: a gh that gives no answer raises.
VERIFY = check_results.gh_verify_strict
#: Runs are listed a week at a time: GitHub gives at most 1000 for one filtered listing.
WINDOW = timedelta(days=7)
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


def started(jobs: Iterable[Mapping[str, Any]], number: int) -> bool:
    """Whether a part of season *number*'s Track D started in a run with these jobs."""
    prefix = PART_JOB.format(season=number)
    return any(str(j.get("name", "")).startswith(prefix) and j.get("started_at")
               and j.get("conclusion") != "skipped" for j in jobs)  # fmt: skip


def waiting(jobs: Iterable[Mapping[str, Any]], number: int) -> bool:
    """Whether a part of season *number*'s Track D is queued in a run with these jobs."""
    prefix = PART_JOB.format(season=number)
    return any(str(j.get("name", "")).startswith(prefix) and j.get("status") != "completed"
               for j in jobs)  # fmt: skip


def uploaded(jobs: Iterable[Mapping[str, Any]], number: int) -> list[Mapping[str, Any]]:
    """The result jobs, of every attempt, that ran past the upload of season *number*'s result."""
    name = RESULT_JOB.format(season=number)
    return [j for j in jobs if j.get("name") == name and any(
        s.get("name") == UPLOAD_STEP and s.get("conclusion") == "success"
        for s in j.get("steps") or [])]  # fmt: skip


def _created(run: Mapping[str, Any]) -> datetime:
    return _instant(str(run.get("created_at")))


def attempt_problems(
    run: Mapping[str, Any], jobs: Sequence[Mapping[str, Any]], number: int,
    artifact: Mapping[str, Any] | None,
) -> tuple[int | None, list[str]]:  # fmt: skip
    """The one attempt of the run that made the season's result, and what is wrong (ADR 0069).

    Failed or cancelled jobs may be re-run in later attempts to finish the run, within
    RECOVERY of its making. But the result may be uploaded in one attempt only, nothing of
    the season's Track D may run again after it, and the artifact must be that attempt's.
    """
    made = uploaded(jobs, number)
    attempts = sorted({int(j.get("run_attempt") or 1) for j in made})
    if len(attempts) > 1:
        return None, [f"run {run['id']} uploaded season {number}'s Track D in attempts "
                      f"{', '.join(map(str, attempts))}: a result is made once, and a run made "
                      "again after it is not counted"]  # fmt: skip
    if not attempts:
        return None, [f"no attempt of run {run['id']} uploaded season {number}'s Track D"]
    attempt, out = attempts[0], []
    prefix = JOB.format(season=number) + ","
    again = sorted({int(j.get("run_attempt") or 1) for j in jobs
                    if str(j.get("name", "")).startswith(prefix) and j.get("started_at")
                    and j.get("conclusion") != "skipped"
                    and int(j.get("run_attempt") or 1) > attempt})  # fmt: skip
    if again:
        out.append(f"jobs of season {number}'s Track D ran again in attempt {again[0]} of run "
                   f"{run['id']}, after attempt {attempt} made the result")  # fmt: skip
    late = [j for j in jobs if str(j.get("name", "")).startswith(prefix) and j.get("started_at")
            and _instant(str(j["started_at"])) > _created(run) + RECOVERY]  # fmt: skip
    if late:
        out.append(f"a job of season {number}'s Track D ran more than {RECOVERY.days} days after "
                   f"run {run['id']} was made")  # fmt: skip
    job = made[0]
    if artifact is not None and job.get("started_at") and job.get("completed_at"):
        at = _instant(str(artifact.get("created_at") or job["started_at"]))
        if not _instant(str(job["started_at"])) <= at <= _instant(str(job["completed_at"])) + SLACK:
            out.append(f"the artifact was not made by attempt {attempt}, which uploaded the "
                       "result")  # fmt: skip
    return attempt, out


def _daily(run: Mapping[str, Any]) -> bool:
    """A daily run (ADR 0067) never makes Track D: its jobs are not read."""
    return run.get("display_title") == DAILY or run.get("name") == DAILY


@dataclass
class Decision:
    """Whether a season's Track D is due, and why."""

    due: bool
    why: str
    season: dict[str, Any] = field(default_factory=dict)
    version: str = ""
    #: The run to finish by re-running its failed jobs, when there is one.
    finish: int | None = None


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

    One attempt per season: once a part of a season's Track D has started in an earlier
    run on the branch, whatever came of it (cancelled, a part failed, a card refused,
    the artifact deleted), the season is spent. *runs_since* gives the runs of the
    workflow on *branch* created at or after a deadline; *artifact_names* and *jobs*
    what one run made and runs.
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
        earlier = sorted((r for r in runs_since(s["deadline"]) if int(r["id"]) != run_id
                          and r.get("event") in fetch_results.RESULT_EVENTS
                          and not _daily(r)),
                         key=lambda r: (fetch_results._number(r), int(r["id"])))  # noqa: SLF001  # fmt: skip
        spent, making, made = None, None, False
        for run in earlier:
            prefix = artifact_name(number, "")
            found = jobs(run)
            made = any(n.startswith(prefix) for n in artifact_names(run)) or bool(
                uploaded(found, number)
            )
            if made or started(found, number):
                spent = run
                break
            if making is None and waiting(found, number):
                making = run
        if spent is not None and not made and now < _created(spent) + RECOVERY:
            until = _text(_created(spent) + RECOVERY)
            return Decision(False, f"season {number}: run {spent['id']} started its Track D and "
                            "has no result yet; finish it in that run by re-running its failed "
                            f"or cancelled jobs (Re-run failed jobs) before {until}. A new run "
                            "would not count", finish=int(spent["id"]))  # fmt: skip
        if spent is not None:
            reasons.append(f"season {number}: run {spent['id']} started its Track D, and a "
                           "season has one attempt")  # fmt: skip
            continue
        if making is not None:
            return Decision(False, f"season {number}: run {making['id']} is about to make its "
                            "Track D")  # fmt: skip
        return Decision(True, f"season {number} closed at {s['deadline']}; its Track D is made "
                        f"now at the registered version {version}, on {s['version']}", s,
                        version)  # fmt: skip
    return Decision(False, "; ".join(reasons) or "no season has closed yet")


def _pages(url: str, key: str, pages: int = fetch_results.MAX_PAGES) -> list[dict[str, Any]]:
    """Every item of a listing, *pages* of 100 at most; refused when there are more."""
    out: list[dict[str, Any]] = []
    for page in range(1, pages + 1):
        found = github_api.get(f"{url}&per_page=100&page={page}")
        batch = [r for r in (found or {}).get(key, []) if isinstance(r, dict)]
        out += batch
        if len(batch) < 100:
            return out
    raise OSError(f"more than {pages * 100} {key} to read at {url.split('?')[0]}")


def _text(instant: datetime) -> str:
    return instant.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def runs_between(repository: str, workflow: str, start: str, end: datetime,
                 branch: str = "") -> list[dict[str, Any]]:  # fmt: skip
    """Every run of the workflow created from *start* to *end*, read a week at a time.

    GitHub gives at most 1000 runs for a listing filtered by time, so each week is read
    whole by itself, and a week with more is refused rather than read in part.
    """
    out: dict[int, dict[str, Any]] = {}
    begin = _instant(start)
    while begin <= end:
        until = min(begin + WINDOW, end)
        query = {"created": f"{_text(begin)}..{_text(until)}"}
        if branch:
            query["branch"] = branch
        url = (f"/repos/{repository}/actions/workflows/{workflow}/runs?"
               f"{urllib.parse.urlencode(query)}")  # fmt: skip
        for run in _pages(url, "workflow_runs"):
            out[int(run["id"])] = run
        begin = until + timedelta(seconds=1)
    return list(out.values())


def run_before(repository: str, workflow: str, deadline: str) -> int | None:
    """The number of the last run of the workflow created before *deadline*, if any."""
    query = urllib.parse.urlencode({"created": f"<{deadline}"})
    found = github_api.get(f"/repos/{repository}/actions/workflows/{workflow}/runs?{query}"
                           "&per_page=1")  # fmt: skip
    runs = [r for r in (found or {}).get("workflow_runs", []) if isinstance(r, dict)]
    return fetch_results._number(runs[0]) if runs else None  # noqa: SLF001


def _artifacts(repository: str, run: Mapping[str, Any]) -> list[dict[str, Any]]:
    return _pages(f"/repos/{repository}/actions/runs/{run['id']}/artifacts?", "artifacts", 3)


def _jobs(repository: str, run: Mapping[str, Any]) -> list[dict[str, Any]]:
    # Every attempt's jobs: a re-run is seen, not only its last attempt.
    return _pages(f"/repos/{repository}/actions/runs/{run['id']}/jobs?filter=all", "jobs")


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
    now = datetime.now(UTC)  # noqa: TID251 - whether a season has closed depends on today
    decision = decide(
        entry_for(repository, entries),
        now,
        args.branch,
        int(args.run),
        lambda deadline: runs_between(repository, args.workflow, deadline, now, args.branch),
        lambda run: [str(a.get("name", "")) for a in _artifacts(repository, run)],
        lambda run: _jobs(repository, run),
    )
    print(("Track D is due: " if decision.due else "Track D is not due: ") + decision.why)
    if decision.finish is not None:
        print(f"::notice title=Finish the season's Track D in run {decision.finish}::"
              f"{decision.why}")  # fmt: skip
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


def pilot(
    round_number: int, now: datetime, plan: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """What a pilot of Track D runs: Season 1's tag, against a past round (ADR 0069).

    A pilot measures a whole Track D on hosted runners before a season closes. It is never
    a result: its jobs are named for no season and its artifact is never read. A round
    a season draws from is refused, as is one not emitted yet.
    """
    listed = int((plan or seasons.load()).get("listed", 13))
    if any(seasons.season(n, plan)["round"] == round_number for n in range(1, listed + 1)):
        raise ValueError(f"round {round_number} is a season's: a pilot runs a past round of none")
    if round_number < 1 or round_number >= heldout_beacon.round_at(int(now.timestamp())):
        raise ValueError(f"round {round_number} has not been emitted yet")
    first = seasons.season(1, plan)
    return {"tag": first["version"], "round": round_number}


def pilot_main(args: argparse.Namespace) -> int:
    """The participant's workflow starts a pilot; it writes the job's outputs."""
    try:
        made = pilot(int(args.round), datetime.now(UTC))  # noqa: TID251 - emitted by now
        secret = heldout_beacon.secret_for(made["round"])
    except (ValueError, heldout_beacon.BeaconError, OSError, KeyError) as exc:
        print(f"::error title=No pilot of Track D::{exc}")
        _outputs(args.github_output, {"due": "false"})
        return 1
    print(f"A pilot of Track D, never a result: {made['tag']}, round {made['round']}, "
          f"at {args.version}")  # fmt: skip
    _outputs(args.github_output, {
        "due": "true", "pilot": "true", "season": "pilot", "round": made["round"],
        "tag": made["tag"], "version": args.version, "secret": secret,
    })  # fmt: skip
    return 0


# --- Reading a Track D result back -------------------------------------------------


def _under(path: object, root: object) -> bool:
    """Whether the runner's *path* lies inside its *root*: both as written, normalised."""
    if not isinstance(path, str) or not isinstance(root, str) or not root.startswith("/"):
        return False
    one, base = PurePosixPath(posixpath.normpath(path)), PurePosixPath(posixpath.normpath(root))
    return one == base or base in one.parents


def gate_problems(said: Mapping[str, Any]) -> list[str]:
    """Whether ``track_d.json`` shows the gate run from the registered checkout (ADR 0069)."""
    gate = said.get("gate")
    if not isinstance(gate, Mapping) or gate.get("kind") not in ("command", "served", "package"):
        return ["track_d.json does not say how the gate was started from the registered "
                "checkout"]  # fmt: skip
    checkout = gate.get("checkout")
    out = []
    if not _under(gate.get("path"), checkout):
        out.append(f"the gate ran {gate.get('path')!r}, which is not inside the registered "
                   f"checkout {checkout!r}")  # fmt: skip
    if gate.get("kind") != "package" and not _under(gate.get("cwd"), checkout):
        out.append(f"the gate ran in {gate.get('cwd')!r}, not in the registered checkout "
                   f"{checkout!r}")  # fmt: skip
    return out


def problems(entry: Mapping[str, Any], gate: str, result: Mapping[str, Any], repo: Path = REPO,
             secret_for: SecretFor | None = None) -> list[str]:  # fmt: skip
    """What makes a Track D result not its season's, at the version registered for it.

    Beside what every result is checked for (``tools/check_results.py``): it is of the
    season's frozen version, a complete season for publication, with the held-out
    variants of the season's beacon round, made at the version the registration named
    at the deadline, with the gate started from that checkout. With *secret_for*, the
    round is also read from the beacon.
    """
    from agentic_datacenter.scenarios.heldout import commitment  # noqa: PLC0415
    from agentic_datacenter.scenarios.release_gate import status  # noqa: PLC0415

    number = result.get("season")
    if type(number) is not int or number < 1 or result.get("track") != "D":
        return ["a Track D result names its season as a whole number and track: D"]
    s = seasons.season(number)
    out = []
    if any(n.get("season") == number for n in entry.get(NONE_KEY) or []
           if isinstance(n, Mapping)):  # fmt: skip
        out.append(f"season {number} is listed with no Track D result too")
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
    said_path = card_path.parent / "track_d.json"
    try:
        if said_path.stat().st_size > CAPS["track_d.json"]:
            return [*out, "track_d.json is larger than it may be"]
        said = json.loads(said_path.read_text(encoding="utf-8"))
        card = cards.read_card(card_path)
    except (OSError, ValueError) as exc:
        return [*out, f"its card or track_d.json cannot be read: {exc}"]
    if not isinstance(said, Mapping) or not isinstance(card, Mapping):
        return [*out, "track_d.json or the card is not an object"]
    wanted = {"season": number, "round": s["round"], "benchmark": s["version"]}
    out += [f"track_d.json says {k} {said.get(k)!r}; season {number}'s is {v!r}"
            for k, v in wanted.items() if said.get(k) != v]  # fmt: skip
    if version is not None:
        for key in ("registered_version", "gate_commit"):
            if said.get(key) != version:
                out.append(f"track_d.json gives {key} {said.get(key)!r}; the registration named "
                           f"{version}")  # fmt: skip
    out += gate_problems(said)
    counted = result.get("counted")
    attempt = counted.get("attempt") if isinstance(counted, Mapping) else None
    if attempt is not None and said.get("attempt") != attempt:
        out.append(f"track_d.json was made in attempt {said.get('attempt')!r} of its run; the "
                   f"result was uploaded in attempt {attempt}")  # fmt: skip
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


def _settled(entry: Mapping[str, Any]) -> set[Any]:
    """The seasons the entry lists already: a Track D result, or none."""
    done = {r.get("season") for r in entry.get("results") or [] if r.get("track") == "D"}
    return done | {n.get("season") for n in entry.get(NONE_KEY) or [] if isinstance(n, Mapping)}


def candidates(entry: Mapping[str, Any], repo: Path = REPO,
               now: datetime | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """For each closed season not listed yet, the run that spent its Track D, once it ended.

    The run that counts is the one with the lowest number, on the entry's branch and
    created after the deadline, in which a part of the season's Track D started,
    whatever came of it and whichever run ended first. With ``problems``, the season has
    no Track D result: the run made no artifact, a run before it is missing, or its
    artifact has expired.
    """
    now = now or datetime.now(UTC)  # noqa: TID251 - which seasons have closed depends on today
    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    out: list[dict[str, Any]] = []
    for s in closed(now):
        number = s["number"]
        record = registrations(number, repo)
        version = registered(entry, record)[0] if record is not None else None
        if number in _settled(entry) or version is None:
            continue
        every = sorted(runs_between(repository, workflow, s["deadline"], now),
                       key=lambda r: (fetch_results._number(r), int(r["id"])))  # noqa: SLF001  # fmt: skip
        eligible = [r for r in every if r.get("head_branch") == _branch(entry)
                    and r.get("event") in fetch_results.RESULT_EVENTS
                    and not _daily(r)]  # fmt: skip
        for run in eligible:
            artifacts = _artifacts(repository, run)
            mine = [a for a in artifacts if a.get("name") == artifact_name(number, run["id"])]
            jobs = _jobs(repository, run)
            if not mine and not started(jobs, number):
                continue
            if run.get("status") != "completed":
                break  # read once it has ended; a later run never counts instead
            if not mine and not uploaded(jobs, number) and now < _created(run) + RECOVERY:
                break  # it may still be finished by re-running its failed jobs
            out.append(_found(entry, s, version, run, mine[0] if mine else None, every,
                              run_before(repository, workflow, s["deadline"]), jobs))  # fmt: skip
            break
    return out


def _found(entry: Mapping[str, Any], s: Mapping[str, Any], version: str,
           run: Mapping[str, Any], artifact: Mapping[str, Any] | None,
           every: Sequence[Mapping[str, Any]], before: int | None,
           jobs: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:  # fmt: skip
    """The run that counts, with why the season has no result when it has none."""
    number = s["number"]
    attempt, wrong = attempt_problems(run, jobs, number, artifact)
    found: dict[str, Any] = {
        "run": run, "artifact": artifact, "season": dict(s), "version": version,
        "counted": {"season": number, "run_number": fetch_results._number(run),  # noqa: SLF001
                    "attempt": attempt, "attempts": int(run.get("run_attempt") or 1)},
    }  # fmt: skip
    numbers = {fetch_results._number(r) for r in every}  # noqa: SLF001
    base = before if before is not None else min(numbers) - 1
    missing = [n for n in range(base + 1, fetch_results._number(run)) if n not in numbers]  # noqa: SLF001
    if missing:
        found["problems"] = [f"run {missing[0]} of {entry['ci']['workflow']}, before the run "
                             f"that counts for season {number}'s Track D, is missing: a deleted "
                             "run is not passed over"]  # fmt: skip
    elif artifact is None:
        found["problems"] = [f"run {run['id']} started season {number}'s Track D and made no "
                             "artifact: a part failed or was cancelled, or the artifact was "
                             "deleted. A season has one attempt"]  # fmt: skip
    elif wrong:
        found["problems"] = wrong
    elif artifact.get("expired"):
        found["problems"] = [f"the artifact of season {number}'s Track D has expired"]
    return found


def _copy(source: IO[bytes], target: Path, cap: int) -> bool:
    """Copy at most *cap* bytes; False, and nothing kept, if there is more."""
    with target.open("wb") as out:
        left = cap
        while chunk := source.read(min(1 << 20, left + 1)):
            if len(chunk) > left:
                break
            out.write(chunk)
            left -= len(chunk)
        else:
            return True
    target.unlink()
    return False


def _plain_size(path: Path, cap: int) -> bool:
    """Whether the compressed file *path* is at most *cap* bytes uncompressed, read in a stream."""
    total = 0
    try:
        with gzip.open(path, "rb") as packed:
            while chunk := packed.read(1 << 20):
                total += len(chunk)
                if total > cap:
                    return False
    except (OSError, EOFError, ValueError):
        return False
    return True


def unpack(data: bytes, into: Path) -> list[str]:
    """Write the Track D files of an artifact into *into*; return what is wrong with them.

    Only the files named in CAPS are read, each up to its cap as stored and, compressed,
    up to its cap uncompressed, read in a stream: a file too large refuses the artifact,
    it is never cut short. The card must come compressed (``result_card.json.gz``).
    """
    into.mkdir(parents=True, exist_ok=True)
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = {info.filename: info for info in archive.infolist()}
        for name, cap in CAPS.items():
            info = names.get(f"bench/{name}")
            if info is None:
                continue
            with archive.open(info) as source:
                if not _copy(source, into / name, cap):
                    out.append(f"{name} is larger than {cap // 2**20} MiB")
                    continue
            plain = PLAIN_CAPS.get(name)
            if plain is not None and not _plain_size(into / name, plain):
                out.append(f"{name} is not gzip, or larger than {plain // 2**20} MiB uncompressed")
        if "bench/result_card.json" in names:
            out.append("the card is uploaded as result_card.json; Track D uploads it compressed, "
                       "result_card.json.gz")  # fmt: skip
    if (into / "check.txt").is_file() and (into / "check.txt.gz").is_file():
        out.append("check.txt is given twice")
    out += [f"its artifact holds no {name}" for name in REQUIRED if not (into / name).is_file()]
    if not (into / "check.txt").is_file() and not (into / "check.txt.gz").is_file():
        out.append("its artifact holds no check.txt")
    return out


def _append(path: Path, key: str, item: Mapping[str, Any]) -> None:
    """Add *item* to the entry's list *key*, keeping the rest of the file as it is."""
    text = path.read_text(encoding="utf-8")
    if not re.search(rf"^{key}:", text, re.M):
        path.write_text(text.rstrip("\n") + f"\n{key}: []\n", encoding="utf-8")
    if key == "results":
        fetch_results.add_result(path, item)
        return
    # The same as a result is added: after the last line of the list.
    lines = yaml.safe_dump([dict(item)], sort_keys=False).rstrip("\n")
    lines = "\n".join("  " + line for line in lines.splitlines())
    text = path.read_text(encoding="utf-8")
    if re.search(rf"^{key}: \[\]\s*$", text, re.M):
        text = re.sub(rf"^{key}: \[\]\s*$", f"{key}:\n" + lines.replace("\\", "\\\\"), text,
                      count=1, flags=re.M)  # fmt: skip
    else:
        start = re.search(rf"^{key}:\s*$", text, re.M).end()  # type: ignore[union-attr]
        after = re.search(r"^\S", text[start + 1 :], re.M)
        end = start + 1 + after.start() if after else len(text)
        text = text[:end].rstrip("\n") + "\n" + lines + "\n" + text[end:]
    path.write_text(text, encoding="utf-8")


def _propose(path: Path, entry: Mapping[str, Any], number: int, title: str, body: str,
             repo: Path, dry_run: bool) -> str | None:  # fmt: skip
    subprocess.run([sys.executable, str(repo / "tools/participants.py")], check=True, cwd=repo)  # noqa: S603
    pull: str | None = github_api.propose(
        repo, f"results/{entry['id']}-season-{number}-track-d",
        ["results", "docs/bench/participants", "docs/bench/participants.md"], title, body, dry_run,
    )  # fmt: skip
    return pull


def record_none(path: Path, entry: Mapping[str, Any], found: Mapping[str, Any],
                said: Sequence[str], repo: Path, dry_run: bool) -> str | None:  # fmt: skip
    """List the season with no Track D result for the entry, with why: it is final."""
    number, run = found["season"]["number"], found["run"]
    item = {"season": number,
            "run": f"https://github.com/{entry['ci']['repository']}/actions/runs/{run['id']}",
            "why": "; ".join(said), "counted": dict(found["counted"])}  # fmt: skip
    _append(path, NONE_KEY, item)
    return _propose(
        path, entry, number,
        f"List {entry['name']}'s season {number} with no Track D result, from its run {run['id']}",
        f"Season {number}'s Track D was spent by {item['run']}, the first run that started it, "
        f"and it gives no result: {item['why']}. A season has one attempt, so this is final "
        "(ADR 0069). Read by `tools/track_d.py`.",
        repo, dry_run,
    )  # fmt: skip


def _ended(run: Mapping[str, Any]) -> datetime:
    """When the run that spent the season ended, as near as GitHub says."""
    return _instant(str(run.get("updated_at") or run.get("created_at")))


def take(path: Path, entry: Mapping[str, Any], found: Mapping[str, Any], repo: Path = REPO,
         dry_run: bool = False, secret_for: SecretFor | None = None,
         now: datetime | None = None) -> tuple[str | None, list[str]]:  # fmt: skip
    """Check one season's Track D; propose its result, or the season with none.

    Return the pull request and, when the season has no result, why. A reason found in
    the files is final; an error in reading them (raised) is not, and is tried again. So
    is a beacon that does not answer, or a verification of the attestation that gives no
    answer (not a clean "none holds"), until PATIENCE after the run ended: then the
    season has no result, for that reason.
    """
    secret_for = secret_for or heldout_beacon.secret_for
    run, artifact, number = found["run"], found["artifact"], found["season"]["number"]
    said = list(found.get("problems") or [])
    folder = repo / "results" / str(entry["id"]) / f"season-{number}-track-d"
    if not said and int(artifact.get("size_in_bytes", 0)) > github_api.MAX_BYTES:
        said = [f"its artifact is larger than {github_api.MAX_BYTES // 2**20} MiB, the most "
                "a result is read at"]  # fmt: skip
    if not said:
        try:
            data = github_api.request("GET", str(artifact["archive_download_url"]))
        except github_api.TooLarge as exc:
            data, said = b"", [f"its artifact is {exc}"]
    if not said:
        shutil.rmtree(folder, ignore_errors=True)
        said = unpack(data, folder)
    if said:
        shutil.rmtree(folder, ignore_errors=True)
        return record_none(path, entry, found, said, repo, dry_run), said
    cards.pack(folder)
    card = folder / "result_card.json.gz"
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
    late = _ended(run) + PATIENCE <= (now or datetime.now(UTC))  # noqa: TID251 - days waited
    said = []
    try:
        secret = secret_for(int(found["season"]["round"]))
    except BEACON_UNANSWERED as exc:
        if not late:
            shutil.rmtree(folder, ignore_errors=True)
            raise  # tried again on the next day
        secret, said = "", [f"the beacon could not be read for {PATIENCE.days} days: {exc}"]
    if not said:
        said = (
            check_results.claimed(str(entry["id"]), repo / "docs/bench/participants")
            or check_results.offline(gate, result, repo)
            or problems(entry, gate, result, repo, lambda _round: secret)
        )
    if not said:
        try:
            said = check_results.attestation(result, repo, VERIFY)
        except check_results.VerifyUnavailable as exc:
            if not late:
                shutil.rmtree(folder, ignore_errors=True)
                raise  # tried again on the next day
            said = [f"the attestation could not be verified for {PATIENCE.days} days: {exc}"]
    if said:
        shutil.rmtree(folder, ignore_errors=True)
        return record_none(path, entry, found, said, repo, dry_run), said
    _append(path, "results", result)
    pull = _propose(
        path, entry, number,
        f"Add {entry['name']}'s Track D of season {number} from its run {run['id']}",
        f"Read from the attested files of {result['run']} by `tools/track_d.py` and checked "
        "again by `tools/check_results.py`: intact, of the frozen version "
        f"`{result['agentic_datacenter']}`, a complete season with the held-out variants of "
        f"round {found['season']['round']}, at the registered version `{found['version']}` "
        "with the gate started from that checkout, and attested by that run. It is the "
        "first run that started the season's Track D. Nothing of the system was run here.",
        repo, dry_run,
    )  # fmt: skip
    return pull, []


def _tell(entry: Mapping[str, Any], run: int, number: int, said: Sequence[str]) -> None:
    issue = issue_of(entry)
    base = f"/repos/{github_api.REPOSITORY}/issues/{issue}/comments"
    mark = MARK.format(run=run)
    if any(mark in str(c.get("body", "")) for c in github_api.get(f"{base}?per_page=100") or []):
        return
    lines = "\n".join(f"- {p}" for p in said)
    body = (f"{mark}\nSeason {number}'s Track D from your run {run} was read, and it gives "
            f"no result:\n\n{lines}\n\nThe first run that started it is the season's one "
            "attempt, so this is final (ADR 0069, docs/bench/PUBLIC_TEST.md).")  # fmt: skip
    github_api.request("POST", base, {"body": body})


def sync(repo: Path = REPO, dry_run: bool = False, now: datetime | None = None) -> list[str]:
    """Propose each closed season's Track D of each entry, or the season with none, once."""
    done = []
    for path, entry in fetch_results.entries(repo / "docs/bench/participants"):
        if _verifier_only(entry):
            continue
        try:
            found = candidates(entry, repo, now)
        except Exception as exc:  # noqa: BLE001 - one entry never stops the others
            done.append(f"{entry['id']}: its runs could not be read: {type(exc).__name__}: {exc}")
            continue
        for one in found:
            number, run = one["season"]["number"], int(one["run"]["id"])
            try:
                pull, said = take(path, entry, one, repo, dry_run, now=now)
                if said and not dry_run:
                    _tell(entry, run, number, said)
            except Exception as exc:  # noqa: BLE001 - tried again on the next day
                done.append(f"{entry['id']}: season {number}, run {run} could not be read, "
                            f"and is read again: {type(exc).__name__}: {exc}")  # fmt: skip
                continue
            if said:
                done.append(f"{entry['id']}: season {number}, run {run}: no Track D result "
                            f"({said}); proposed: {pull}")  # fmt: skip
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
    trial = actions.add_parser("pilot", help="A pilot of Track D against a past round.")
    trial.add_argument("--round", required=True, help="An emitted drand quicknet round.")
    trial.add_argument("--version", required=True, help="The commit the gate runs at.")
    trial.add_argument("--github-output", type=Path, help="Where the job's outputs go.")
    read = actions.add_parser("sync", help="Read and propose each season's Track D.")
    read.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.action == "due":
        return due_main(args)
    if args.action == "pilot":
        return pilot_main(args)
    for line in sync(dry_run=args.dry_run) or ["no new Track D to read"]:
        print(line)
    return 1 if github_api.refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
