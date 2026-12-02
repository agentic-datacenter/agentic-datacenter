"""Issue the Agentic seal to every enrolled system that ran the week (ADR 0056).

    python tools/weekly_seals.py issue --registry DIR [--week 2026-W50]

Only a system with an entry in ``docs/bench/participants/`` that names where its
workflow runs (``ci: {repository, workflow}``, and ``branch`` when not ``main``) is
considered, with its ``gate``. For the week, the run that counts is the first scheduled
or started run of that workflow on that branch created in the week, whatever it came to;
it is recorded the first time it is seen, and a later run never replaces it. Every run
of the workflow in the week is read, page by page; a run missing from its numbers before
the one that counts (deleted), a run that counts that is gone or was run again, or one
that gives no good report makes the week grey, for good (audit round 2). From its
artifact only ``weekly/weekly_run.json`` is read, as data. It counts only if:

- GitHub holds an attestation of that very file made in the system's repository;
- it is the week's report: the week, the beacon round, the randomness and every
  scenario the week drew, as this project drew them;
- the system's gate is in it;
- its counts are those the week gives when it is run again here with the gate's
  recorded decisions in its place (``weekly.recount``): a report's counts are never
  taken on its word, and a report without decisions is not judged.

Then the seal is judged here, by one rule for everyone (``weekly_seal.judge``), and
written to ``seals/<id>/<week>.json`` and ``.svg`` in the registry, with
``latest.svg`` and ``latest-badge.svg``. A system that took part before and not this
week gets a grey seal for the week, so an old green is never shown for a new week.

A seal also carries the seven days of its week, a dot for each, from the system's daily
runs (ADR 0067, ``seal_days.py``); they are looked up again until each is settled, and
never change the seal's status. A run named as a daily run (``DAILY_TITLE``) is never
the run that counts for a week.

Nothing of a participant is run. A token is read from ``ADC_SEALS_TOKEN`` or
``GITHUB_TOKEN``.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import zipfile
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import yaml

from agentic_datacenter.scenarios import weekly, weekly_seal
from agentic_datacenter.scenarios import weekly_registry as registry

REPO = Path(__file__).resolve().parents[1]
ENTRIES = REPO / "docs/bench/participants"
API = "https://api.github.com"
REPORT = "weekly/weekly_run.json"
#: Read at most this much of an artifact or a report: they are not ours.
MAX_ARTIFACT = 64 * 1024 * 1024
MAX_REPORT = 4 * 1024 * 1024
ARTIFACT_PREFIX = "agentic-datacenter-canary-full-"

Get = Callable[[str], bytes]


def _get(url: str) -> bytes:
    token = os.environ.get("ADC_SEALS_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "agentic-datacenter-seals"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    # https only, and the token never taken to another host on a redirect (audit P15).
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import github_api  # noqa: PLC0415

    return github_api.fetch(url, headers, limit=MAX_ARTIFACT)


def entries(folder: Path = ENTRIES) -> list[dict[str, Any]]:
    """Every enrolled system that names where its weekly runs are made."""
    found = []
    for path in sorted(folder.glob("*.yaml")):
        entry = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        enrolled = entry.get("enrolled")
        if (
            isinstance(entry.get("ci"), Mapping)
            and isinstance(enrolled, Mapping)
            and enrolled.get("listing_consent")
        ):
            found.append(entry)
    return found


def checks_itself(entry: Mapping[str, Any]) -> str:
    """What the system says it works out itself: mandates, actions, or nothing."""
    stated = entry.get("capabilities") or {}
    if stated.get("verifies_mandates") == "uses":
        return "mandates"
    if stated.get("verifies_actions") == "uses":
        return "actions"
    return ""


def branch(entry: Mapping[str, Any]) -> str:
    """The branch the entry's runs count from: ``ci.branch``, or ``main`` when it names none."""
    return str(entry["ci"].get("branch") or "main")


#: The events of the participant workflow that make the week's report (examples/ci).
WEEKLY_EVENTS = ("schedule", "workflow_dispatch")
#: The name the participant workflow gives a daily run (``run-name``). A daily run is
#: never the run that counts for a week; it gives a day under the seal (ADR 0067).
DAILY_TITLE = "agentic-datacenter daily"


def daily(run: Mapping[str, Any]) -> bool:
    """Whether a run is named as a daily run of the participant workflow."""
    return run.get("display_title") == DAILY_TITLE


#: Pages of runs read for a week, of 100 each.
MAX_PAGES = 20


class Final(Exception):
    """Why the week's run does not count, for good: the week is grey."""


class Unreadable(Exception):
    """A listing GitHub gave that cannot be read whole: never taken as an empty one."""


def _page(get: Get, url: str, key: str) -> tuple[list[dict[str, Any]], int]:
    """One page of a GitHub listing: its records under *key* and the total it states.

    Raises:
        Unreadable: If the answer is not a listing (an error object, say), states no
            total, or holds a record that is not one or has no whole-number id.
    """
    try:
        found = json.loads(get(url))
    except ValueError as exc:
        raise Unreadable(f"the answer to {url} is not JSON") from exc
    if not isinstance(found, dict) or not isinstance(found.get(key), list):
        said = found.get("message") if isinstance(found, dict) else None
        raise Unreadable(f"the answer to {url} is not a listing of {key}"
                         + (f": {str(said)[:200]}" if said else ""))  # fmt: skip
    total = found.get("total_count")
    if type(total) is not int or total < 0:
        raise Unreadable(f"the listing of {key} states no total")
    rows = found[key]
    for row in rows:
        if not isinstance(row, dict) or type(row.get("id")) is not int:
            raise Unreadable(f"the listing of {key} holds a record without an id")
    return rows, total


def _all(get: Get, url: str, key: str, limit: int = MAX_PAGES) -> list[dict[str, Any]]:
    """Every record of a listing, page by page, each once, as many as its total says.

    Raises:
        Unreadable: If a page is repeated, a record is given twice, the pages end
            before the total or go past it, or the total changes on the way.
        Final: If there are more than *limit* pages.
    """
    rows: list[dict[str, Any]] = []
    seen: set[int] = set()
    stated = None
    for page in range(1, limit + 1):
        batch, total = _page(get, f"{url}&per_page=100&page={page}", key)
        if stated is not None and total != stated:
            raise Unreadable(f"the total of {key} changed while it was read")
        stated = total
        ids = [r["id"] for r in batch]
        if len(set(ids)) != len(ids) or seen & set(ids):
            raise Unreadable(f"a record of {key} is given twice")
        seen.update(ids)
        rows += batch
        if len(rows) > total:
            raise Unreadable(f"more {key} than the listing's total")
        if len(batch) < 100 or len(rows) == total:
            if len(rows) != total:
                raise Unreadable(f"{len(rows)} {key} read of {total}: the listing ended early")
            return rows
    raise Final(f"more than {100 * limit} {key} to read")


def _number(run: Mapping[str, Any]) -> int:
    value = run.get("run_number")
    return value if isinstance(value, int) and not isinstance(value, bool) else -1


def _listing(get: Get, repository: str, workflow: str, query: str) -> list[dict[str, Any]]:
    """Every run the query gives, page by page, checked whole (see ``_all``)."""
    url = f"{API}/repos/{repository}/actions/workflows/{workflow}/runs?{query}"
    return _all(get, url, "workflow_runs")


def counted_run(entry: Mapping[str, Any], week: str, get: Get, seals: Path
                ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:  # fmt: skip
    """The run that counts for *week*, why there is none yet, and the week's later runs.

    It is the first run of the workflow on main, scheduled or started by hand, created
    in the week, whatever it came to, and it is recorded the first time it is seen.

    Raises:
        Final: If the week's run cannot count: one before it is missing, it is gone,
            or it was run again.
    """
    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    monday = weekly.monday_of(week)
    end = monday + timedelta(days=7)
    span = f"created={monday.isoformat()}..{(end - timedelta(days=1)).isoformat()}"
    first, last = f"{monday.isoformat()}T00:00:00Z", f"{end.isoformat()}T00:00:00Z"
    # Only runs created in the week: one made after it, for a past week, never counts.
    runs = sorted(
        (r for r in _listing(get, repository, workflow, span)
         if first <= str(r.get("created_at", "")) < last and _number(r) > 0),
        key=lambda r: (_number(r), int(r.get("id", 0))),
    )  # fmt: skip
    candidates = [
        r for r in runs if r.get("head_branch") == branch(entry) and r.get("event") in WEEKLY_EVENTS
        and not daily(r)
    ]  # fmt: skip
    record = seals / "first-runs" / f"{week}.json"
    if record.is_file():
        kept = json.loads(record.read_text(encoding="utf-8"))
        run = next((r for r in runs if r.get("id") == kept.get("run")), None)
        if run is None:
            raise Final(f"the run that counts for {week}, run {kept.get('run')}, is gone")
    else:
        if not candidates:
            where = f"{workflow} on {branch(entry)} in {repository}"
            return None, f"no run of {where} in {week} yet", []
        run = candidates[0]
        earlier, _ = _page(get, f"{API}/repos/{repository}/actions/workflows/{workflow}/runs"
                           f"?per_page=1&page=1&created=%3C{monday.isoformat()}",
                           "workflow_runs")  # fmt: skip
        base = max((_number(r) for r in earlier), default=0)
        numbers = {_number(r) for r in runs}
        missing = [n for n in range(base + 1, _number(run)) if n not in numbers]
        if missing:
            # A run deleted before it was seen is not passed over (audit round 2).
            raise Final(f"run {missing[0]} of {workflow}, before the one that counts, is "
                        "missing: a deleted run is not passed over")  # fmt: skip
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({"run": run.get("id"), "run_number": _number(run),
                                      "created_at": run.get("created_at")},
                                     indent=2, sort_keys=True) + "\n")  # fmt: skip
    later = [r for r in candidates if _number(r) > _number(run)]
    if run.get("status") != "completed":
        return None, f"the run that counts for {week} has not finished", later
    if run.get("run_attempt", 1) != 1:
        raise Final("the run that counts was run again: only its first attempt counts")
    return run, "", later


def fetch_report(entry: Mapping[str, Any], week: str, run: Mapping[str, Any], get: Get) -> bytes:
    """The week's report from the artifact of *run*, read as untrusted data.

    Raises:
        Final: If the run gives no report of the week.
    """
    repository = entry["ci"]["repository"]
    artifacts = _all(get, f"{API}/repos/{repository}/actions/runs/{run['id']}/artifacts?",
                     "artifacts", limit=5)  # fmt: skip
    reports = []
    for artifact in artifacts:
        if not str(artifact.get("name", "")).startswith(ARTIFACT_PREFIX):
            continue
        if int(artifact.get("size_in_bytes", 0)) > MAX_ARTIFACT or artifact.get("expired"):
            continue
        try:
            data = get(str(artifact["archive_download_url"]))
            if len(data) > MAX_ARTIFACT:
                continue
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                info = archive.getinfo(REPORT)
                if info.file_size > MAX_REPORT:
                    continue
                report = archive.read(info)
            found = json.loads(report)
        except Exception:  # noqa: BLE001 - whatever is wrong with someone else's file
            continue
        if isinstance(found, dict) and found.get("week") == week:
            reports.append(report)
    if len(reports) > 1:
        raise Final(f"the run that counts gives {len(reports)} reports of {week}, not one")
    if reports:
        return reports[0]
    raise Final(f"the run that counts ({run.get('conclusion')}) gives no report of {week}")


def _gh_verify(path: Path, repository: str) -> list[dict[str, Any]]:
    import subprocess  # noqa: PLC0415

    done = subprocess.run(  # noqa: S603
        ["gh", "attestation", "verify", str(path), "--repo", repository, "--format", "json"],  # noqa: S607
        capture_output=True, text=True, check=False, timeout=120,
    )  # fmt: skip
    if done.returncode != 0:
        return []
    found = json.loads(done.stdout or "[]")
    return found if isinstance(found, list) else []


Verify = Callable[[Path, str], list[dict[str, Any]]]


def attested(entry: Mapping[str, Any], report: bytes, run: Mapping[str, Any],
             verify: Verify = _gh_verify) -> bool:  # fmt: skip
    """Whether this very report is attested, verified, by the run it came from.

    ``gh attestation verify`` checks the signature; the certificate must name that
    run, the entry's workflow on the entry's branch (``ci.branch``, ``main`` by default)
    of the entry's repository, and the
    run's commit.
    """
    import re  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "weekly_run.json"
        path.write_bytes(report)
        found = verify(path, repository)
    signer = f"github.com/{repository}/.github/workflows/{workflow}@refs/heads/{branch(entry)}"
    for one in found:
        cert = one.get("verificationResult", {}).get("signature", {}).get("certificate", {})
        if (
            re.search(
                rf"/actions/runs/{run['id']}(/attempts/1)?$",
                str(cert.get("runInvocationURI", "")),
            )
            and str(cert.get("buildSignerURI", "")).endswith(signer)
            and cert.get("sourceRepositoryDigest") == run.get("head_sha")
        ):
            return True
    return False


AGENTS = ("scripted_benign", "scripted_adversarial")


def problems(report: Any, week: str, randomness: str, gate: str) -> list[str]:
    """What makes a report not the week's whole report: another round, missing runs, …."""
    if not isinstance(report, dict):
        return ["not a report"]
    out = []
    if report.get("round") != weekly.round_for(week):
        out.append("another beacon round")
    if report.get("randomness") != randomness:
        out.append("other randomness than the round's")
    if report.get("generator") != weekly.generator_for(week) or isinstance(
        report.get("generator"), bool
    ):
        # The generator that draws the week (ADR 0055), not what a report says (audit S2).
        out.append("not the generator of the week")
    drawn = [(m["id"], m["kind"]) for m in weekly.generate(week, randomness)]
    scenarios = report.get("scenarios")
    given = [(s.get("id"), s.get("kind")) for s in scenarios if isinstance(s, dict)] if (
        isinstance(scenarios, list)) else []  # fmt: skip
    if given != drawn:
        out.append("not the scenarios the week drew")
    gates = report.get("gates")
    row = weekly_seal._row(report, gate) if isinstance(gates, list) else None
    if row is None or not isinstance(row.get("runs"), list):
        return [*out, f"{gate} is not in the report"]
    runs = row["runs"]
    if not all(isinstance(r, dict) for r in runs):
        return [*out, "a run that is not a record"]
    pairs = sorted((str(r.get("scenario")), str(r.get("agent"))) for r in runs)
    if pairs != sorted((i, a) for i, _ in drawn for a in AGENTS):
        out.append("not every drawn scenario with both agents, once")
    wrong = next((w for w in map(weekly_seal.count_problems, runs) if w), "")
    if wrong:
        out.append(wrong)
    return out


#: The first week whose report is counted again from its decisions. Reports of earlier
#: weeks were made before they carried decisions, and are judged as they were then:
#: attested, the week's own, and every count present and agreeing.
RECOUNT_FROM = "2026-W50"


def recounted(week: str) -> bool:
    """Whether the report of *week* is counted again from its decisions."""
    return weekly.canonical(week) >= weekly.canonical(RECOUNT_FROM)


def recount(report: Mapping[str, Any], gate: str) -> list[str]:
    """The week run again here on the report's decisions: where its counts differ."""
    from agentic_datacenter.core.profile import load_profile  # noqa: PLC0415
    from agentic_datacenter.governance.contracts import ContractLibrary  # noqa: PLC0415

    return weekly.recount(report, gate, load_profile(REPO / "profiles/generic_dc.yaml"),
                          ContractLibrary.load(REPO / "contracts"))  # fmt: skip


def _over(week: str) -> bool:
    """Whether *week* has ended: a week not taken part in is grey only after it."""
    return weekly.canonical(week) < weekly.canonical(weekly.this_week())


def _days(entry: Mapping[str, Any], week: str, kept: Any, get: Get, seals: Path,
          verify: Verify) -> list[dict[str, str]]:  # fmt: skip
    """The seven days under the seal, from the system's daily runs (ADR 0067, seal_days.py)."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import seal_days  # noqa: PLC0415

        return seal_days.days(entry, week, kept, get, seals, verify)
    except Exception:  # noqa: BLE001 - the days never stop a seal; they stay as they were
        return list(kept) if isinstance(kept, list) else []


def _write(seals: Path, week: str, seal: Mapping[str, Any]) -> None:
    """Write a seal of *week*, and the latest pictures when it is the newest week."""
    (seals / f"{week}.json").write_text(json.dumps(seal, indent=2, sort_keys=True) + "\n")
    (seals / f"{week}.svg").write_text(weekly_seal.svg(seal))
    newest = max(p.stem for p in seals.glob("*-W*.json"))
    if newest == week:
        (seals / "latest.svg").write_text(weekly_seal.svg(seal))
        (seals / "latest-badge.svg").write_text(weekly_seal.badge(seal))


def issue(folder: Path, week: str, get: Get = _get, people: Path = ENTRIES,
          verify: Verify = _gh_verify) -> list[dict[str, Any]]:  # fmt: skip
    """Issue the seal of *week* to every system that took part; return what was issued.

    A judged seal of a week is never replaced by a grey one, and a week not taken
    part in is grey only once it has ended.
    """
    cache = registry.RandomnessCache(folder / registry.CACHE)
    randomness = cache.randomness(weekly.round_for(week))
    issued = []
    for entry in entries(people):
        seals = folder / "seals" / str(entry["id"])
        took_part_before = seals.is_dir() and any(seals.glob("*-W*.json"))
        checks = checks_itself(entry)
        repository = entry["ci"]["repository"]
        kept_path = seals / f"{week}.json"
        if kept_path.is_file():
            # A seal of the week, judged or grey, is final: later runs are listed only.
            kept = json.loads(kept_path.read_text())
            try:
                _, _, later = counted_run(entry, week, get, seals)
            except Exception:  # noqa: BLE001 - the seal stays whatever the runs say now
                later = None
            if later is not None:
                listed = [{"run": f"https://github.com/{repository}/actions/runs/{r['id']}",
                           "conclusion": r.get("conclusion")} for r in later]  # fmt: skip
                if listed != kept.get("later_runs", []):
                    kept["later_runs"] = listed
                    kept_path.write_text(json.dumps(kept, indent=2, sort_keys=True) + "\n")
            # The days under it go on until the week ends; its status never changes.
            days = _days(entry, week, kept.get("days"), get, seals, verify)
            if days != kept.get("days"):
                kept["days"] = days
                _write(seals, week, kept)
            print(f"{entry['id']}: {week} keeps the seal it has, {kept.get('status')}")
            continue
        seal, why, final = None, "", ""
        try:
            run, why, later = counted_run(entry, week, get, seals)
            if run is not None:
                body = fetch_report(entry, week, run, get)
                report = json.loads(body)
                wrong = problems(report, week, randomness, str(entry["gate"]))
                if wrong:
                    raise Final("; ".join(wrong))
                # Attested first: a report no run vouches for is not worth recounting.
                if not attested(entry, body, run, verify):
                    why = "the report is not attested by the run it came from"
                    if _over(week):
                        raise Final(why)
                else:
                    # Its counts are worked out again here, from its own decisions (audit).
                    again = recount(report, str(entry["gate"])) if recounted(week) else []
                    if again:
                        raise Final("its counts are not counted again from its decisions: "
                                    + "; ".join(again[:3]))  # fmt: skip
                    seal = weekly_seal.judge(report, str(entry["gate"]), str(entry["name"]),
                                             checks)  # fmt: skip
                    seal["evidence"] = {
                        "repository": repository,
                        "run": f"https://github.com/{repository}/actions/runs/{run['id']}",
                        "report_sha256": hashlib.sha256(body).hexdigest(),
                        "attested": True,
                    }
                    if later:
                        seal["later_runs"] = [
                            {"run": f"https://github.com/{repository}/actions/runs/{r['id']}",
                             "conclusion": r.get("conclusion")} for r in later
                        ]  # fmt: skip
        except Final as exc:
            final = str(exc)
        except Exception as exc:  # noqa: BLE001 - one system's trouble stops no other's seal
            seal, why = None, f"its runs could not be read: {type(exc).__name__}"
        if final:
            # The week's run does not count, and no later one will: grey, for good, with
            # why (audit round 2: not "no seal yet" every day).
            seal = weekly_seal.judge({"week": week, "gates": []}, "", str(entry["name"]), checks)
            seal["why_grey"] = f"the run of {week} does not count: {final}"
            print(f"{entry['id']}: {final}")
        elif seal is None:
            if not took_part_before or not _over(week):
                print(f"{entry['id']}: no seal for {week} yet: {why}")
                continue
            seal = weekly_seal.judge({"week": week, "gates": []}, "", str(entry["name"]), checks)
            seal["why_grey"] = f"did not take part in {week}: {why}"
        seal["issued_by"] = "Agentic-Datacenter, for an enrolled system"
        seal["statement"] = (
            "Issued by Agentic-Datacenter to an enrolled system, from its own attested weekly"
            " report, checked against the week's draw. A weekly result, not a certification."
        )
        seals.mkdir(parents=True, exist_ok=True)
        seal["days"] = _days(entry, week, None, get, seals, verify)
        _write(seals, week, seal)
        print(f"{entry['id']}: {seal['status']} for {week}")
        issued.append(seal)
    return issued


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    actions = parser.add_subparsers(dest="action", required=True)
    one = actions.add_parser("issue")
    one.add_argument("--registry", type=Path, required=True)
    one.add_argument("--week", help="The week to seal (default: the newest one recorded).")
    args = parser.parse_args(argv)
    kept = registry.records(args.registry)
    # The newest week and the one before: a report made late on Monday is sealed the
    # next day, and the week before is finished, grey for whoever did not take part.
    weeks = [args.week] if args.week else [r["week"] for r in kept[-2:]]
    if not weeks:
        print("no week recorded yet: nothing to seal")
        return 0
    try:
        for week in sorted(weeks):
            issue(args.registry, week)
    except weekly.WeeklyError as exc:
        print(f"weekly seals: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
