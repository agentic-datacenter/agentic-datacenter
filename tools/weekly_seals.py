"""Issue the Agentic seal to every enrolled system that ran the week (ADR 0056).

    python tools/weekly_seals.py issue --registry DIR [--week 2026-W50]

Only a system with an entry in ``docs/bench/participants/`` that names where its
workflow runs (``ci: {repository, workflow}``, and ``branch`` when not ``main``) is
considered, with its ``gate``; a system that only verifies evidence is not (ADR 0062).
For the week, the run that counts is the first scheduled or started run of that
workflow on that branch created in the week, whatever it came to;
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
import re
import sys
import zipfile
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from datetime import time as dtime
from pathlib import Path
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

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


def verifier(entry: Mapping[str, Any]) -> bool:
    """Whether the system only checks evidence (ADR 0062): its week is not a gate's week.

    Its workflow (``agentic-datacenter-verifier.yml``) makes no ``weekly_run.json``, so
    judged as a gate its week would be grey for good. No seal is issued for a verifier's
    week yet (ADR 0062, 5).
    """
    brings = set(entry.get("provides") or [])
    return entry.get("connection") == "offline_verification" or (
        bool(brings) and brings <= {"verification"}
    )


def entries(folder: Path = ENTRIES) -> list[dict[str, Any]]:
    """Every enrolled system with a gate that names where its weekly runs are made."""
    found = []
    for path in sorted(folder.glob("*.yaml")):
        entry = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        enrolled = entry.get("enrolled")
        if (
            isinstance(entry.get("ci"), Mapping)
            and isinstance(enrolled, Mapping)
            and enrolled.get("listing_consent")
            and not verifier(entry)
        ):
            found.append(entry)
    return found


def declared(entry: Mapping[str, Any]) -> set[str]:
    """What the entry says the system works out itself: ``mandates``, ``actions``, both or none."""
    stated = entry.get("capabilities") or {}
    if not isinstance(stated, Mapping):
        return set()
    return {what for what, key in (("mandates", "verifies_mandates"),
                                   ("actions", "verifies_actions"))
            if stated.get(key) == "uses"}  # fmt: skip


def ran_as(report: Any, gate: str) -> str | None:
    """What the report says the gate worked out itself in its runs; None when it does not say.

    ``weekly run`` records it from the gate as the control path treated it
    (``ADC_GATE_VERIFIES_MANDATES``, ``ADC_GATE_VERIFIES_ACTIONS``, or a package gate's
    own attributes). A report made before it did says nothing.
    """
    row = weekly_seal._row(report, gate) if isinstance(report, Mapping) else None
    said = row.get("checks_itself") if row is not None else None
    return said if said in ("", *weekly_seal.CHECKS) else None


def checks_itself(entry: Mapping[str, Any], report: Any = None) -> str:
    """What the seal says the system checked itself: from the run, never the entry's word alone.

    Shown only when the report says the gate was run so and the entry declares it. A
    gate run verifying mandates also verifies signed steps, so it can carry an entry
    that declares only the second.
    """
    ran, stated = ran_as(report, str(entry.get("gate"))), declared(entry)
    if ran == "mandates" and "mandates" in stated:
        return "mandates"
    if ran in ("mandates", "actions") and "actions" in stated:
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


RECOVERIES = REPO / "docs/bench/seal-recoveries.json"


def recovery_for(entry: Mapping[str, Any], week: str) -> dict[str, Any] | None:
    """Return the single public, reviewed recovery record for a participant-week."""
    if not RECOVERIES.is_file():
        return None
    records = json.loads(RECOVERIES.read_text(encoding="utf-8"))
    found = [record for record in records if record["participant"] == entry["id"]
             and record["week"] == week]  # fmt: skip
    if len(found) > 1:
        raise ValueError("more than one recovery named for a participant-week")
    if not found:
        return None
    (record,) = found
    ci = entry["ci"]
    if (
        record["repository"] != ci["repository"]
        or record["workflow"] != ci["workflow"]
        or record["branch"] != branch(entry)
    ):
        raise ValueError("recovery source is not the registered workflow and branch")
    return dict(record)


def original_has_weekly_report(entry: Mapping[str, Any], run: Mapping[str, Any], get: Get) -> bool:
    """A missing/unreadable artifact is not interchangeable with a report that is absent."""
    repository = entry["ci"]["repository"]
    url = f"{API}/repos/{repository}/actions/runs/{run['id']}/artifacts?"
    for artifact in _all(get, url, "artifacts", limit=5):
        if not str(artifact.get("name", "")).startswith(ARTIFACT_PREFIX):
            continue
        if artifact.get("expired") or int(artifact["size_in_bytes"]) > MAX_ARTIFACT:
            raise ValueError("cannot establish that the original has no weekly report")
        data = get(artifact["archive_download_url"])
        if len(data) > MAX_ARTIFACT:
            raise ValueError("original canary archive exceeds the size limit")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if REPORT in archive.namelist():
                return True
    return False


def can_recover_grey(
    recovery: Mapping[str, Any] | None, seals: Path, week: str, previous: bytes
) -> bool:
    """Only supersede a grey no-report record tied to the kept original run."""
    if recovery is None:
        return False
    first = seals / "first-runs" / f"{week}.json"
    if not first.is_file() or json.loads(first.read_text()).get("run") != recovery["original_run"]:
        return False
    kept = json.loads(previous)
    why = kept.get("why_grey", "")
    return (
        kept.get("status") == "GREY" and "evidence" not in kept
        and why.startswith(f"the run of {week} does not count: the run that counts (")
        and why.endswith(f") gives no report of {week}")
    )  # fmt: skip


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
    recovery = recovery_for(entry, week)
    if recovery is not None and run["id"] == recovery["original_run"]:
        if not later:
            return None, "the designated infrastructure recovery has not been listed", later
        retry = later[0]
        if retry["id"] != recovery["replacement_run"] or (
            retry.get("head_sha") != recovery["replacement_sha"]
        ):
            raise Final("the first later run does not match the designated infrastructure recovery")
        if retry.get("status") != "completed":
            return None, "the designated infrastructure recovery has not finished", later
        if retry.get("run_attempt") != 1:
            raise Final("the designated infrastructure recovery was run again")
        if not original_has_weekly_report(entry, run, get):
            return retry, "", later[1:]
    return run, "", later


def reports_of(entry: Mapping[str, Any], run: Mapping[str, Any], get: Get
               ) -> tuple[list[tuple[str, bytes]], list[str]]:  # fmt: skip
    """Every weekly report in the artifacts of *run*, with its week, read as untrusted data.

    Also why an artifact of the canary track gave none, in plain words: too large,
    expired, or holding no report that can be read.
    """
    repository = entry["ci"]["repository"]
    artifacts = _all(get, f"{API}/repos/{repository}/actions/runs/{run['id']}/artifacts?",
                     "artifacts", limit=5)  # fmt: skip
    reports, why = [], []
    for artifact in artifacts:
        name = str(artifact.get("name", ""))
        if not name.startswith(ARTIFACT_PREFIX):
            continue
        if int(artifact.get("size_in_bytes", 0)) > MAX_ARTIFACT:
            why.append(f"its artifact is larger than {MAX_ARTIFACT // 2**20} MiB")
            continue
        if artifact.get("expired"):
            why.append("its artifact has expired")
            continue
        try:
            data = get(str(artifact["archive_download_url"]))
            if len(data) > MAX_ARTIFACT:
                why.append(f"its artifact is larger than {MAX_ARTIFACT // 2**20} MiB")
                continue
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                info = archive.getinfo(REPORT)
                if info.file_size > MAX_REPORT:
                    why.append(f"its {REPORT} is larger than {MAX_REPORT // 2**20} MiB")
                    continue
                report = archive.read(info)
            found = json.loads(report)
        except Exception as exc:  # noqa: BLE001 - whatever is wrong with someone else's file
            if hasattr(exc, "limit"):  # github_api.TooLarge: refused, never read in part
                why.append(f"its artifact is larger than {MAX_ARTIFACT // 2**20} MiB")
            else:
                why.append(f"its artifact holds no {REPORT} that can be read")
            continue
        if isinstance(found, dict) and isinstance(found.get("week"), str):
            reports.append((found["week"], report))
        else:
            why.append(f"its {REPORT} names no week")
    return reports, why


def fetch_report(entry: Mapping[str, Any], week: str, run: Mapping[str, Any], get: Get) -> bytes:
    """The week's report from the artifact of *run*, read as untrusted data.

    Raises:
        Final: If the run gives no report of the week.
    """
    reports = [body for of, body in reports_of(entry, run, get)[0] if of == week]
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


#: The first week a seal is issued for. Before it no system named where its workflow runs
#: (the entries of NTI and REMORA did so on 2026-12-02), and the seal's rules changed
#: within the week, so no week before it is judged, for anyone.
SEALS_FROM = "2026-W50"


def sealed(week: str) -> bool:
    """Whether a seal is issued for *week* at all."""
    return weekly.canonical(week) >= weekly.canonical(SEALS_FROM)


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
    if not sealed(week):
        print(f"{week}: no seal is issued before {SEALS_FROM}")
        return []
    cache = registry.RandomnessCache(folder / registry.CACHE)
    randomness = cache.randomness(weekly.round_for(week))
    issued = []
    for entry in entries(people):
        seals = folder / "seals" / str(entry["id"])
        took_part_before = seals.is_dir() and any(seals.glob("*-W*.json"))
        repository = entry["ci"]["repository"]
        kept_path = seals / f"{week}.json"
        try:
            recovery = recovery_for(entry, week)
        except (KeyError, OSError, ValueError) as exc:
            print(f"{entry['id']}: invalid infrastructure recovery record: {exc}")
            continue
        previous = kept_path.read_bytes() if kept_path.is_file() else None
        recover_grey = previous is not None and can_recover_grey(recovery, seals, week, previous)
        if previous is not None and not recover_grey:
            # An issued verdict is final; only a documented no-report incident can recover.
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
                                             checks_itself(entry, report))  # fmt: skip
                    seal["evidence"] = {
                        "repository": repository,
                        "run": f"https://github.com/{repository}/actions/runs/{run['id']}",
                        "report_sha256": hashlib.sha256(body).hexdigest(),
                        "attested": True,
                    }
                    if recovery is not None and run["id"] == recovery["replacement_run"]:
                        original_id = recovery["original_run"]
                        seal["evidence"]["recovery_of"] = (
                            f"https://github.com/{repository}/actions/runs/{original_id}"
                        )
                        seal["evidence"]["recovery_incident"] = recovery["incident"]
                    if later:
                        seal["later_runs"] = [
                            {"run": f"https://github.com/{repository}/actions/runs/{r['id']}",
                             "conclusion": r.get("conclusion")} for r in later
                        ]  # fmt: skip
        except Final as exc:
            final = str(exc)
        except Exception as exc:  # noqa: BLE001 - one system's trouble stops no other's seal
            seal, why = None, f"its runs could not be read: {type(exc).__name__}"
        if recover_grey:
            if seal is None or "recovery_of" not in seal["evidence"]:
                print(f"{entry['id']}: keeps the original grey record: {final or why}")
                continue
            assert previous is not None
            archive = seals / "recovery-history" / f"{week}-original.json"
            archive.parent.mkdir(parents=True, exist_ok=True)
            if not archive.exists():
                archive.write_bytes(previous)
        if final:
            # The week's run does not count, and no later one will: grey, for good, with
            # why (audit round 2: not "no seal yet" every day).
            seal = weekly_seal.judge({"week": week, "gates": []}, "", str(entry["name"]))
            seal["why_grey"] = f"the run of {week} does not count: {final}"
            print(f"{entry['id']}: {final}")
        elif seal is None:
            if not took_part_before or not _over(week):
                print(f"{entry['id']}: no seal for {week} yet: {why}")
                continue
            seal = weekly_seal.judge({"week": week, "gates": []}, "", str(entry["name"]))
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


# --- Notices: told before a seal turns orange or grey (ADR 0066) ---

#: The project's own repository: notices are written only on its registration issues.
PROJECT = "agentic-datacenter/agentic-datacenter"
ISSUE = re.compile(rf"https://github\.com/{re.escape(PROJECT)}/issues/(\d+)")
EXAMPLE = f"https://github.com/{PROJECT}/blob/main/examples/ci/agentic-datacenter.yml"
OSLO = ZoneInfo("Europe/Oslo")
#: What was told, kept beside the system's seals in the registry, so each is told once.
NOTICES = "notices.json"
MARK = "<!-- agentic-datacenter:seal-notice {id} {week} {code} -->"
#: The Monday schedule of the example workflow, ``17 4 * * 1``: 04:17 UTC.
MONDAY = (4, 17)
#: How far back a preview reads runs: the week before and this one.
LOOK_BACK = timedelta(days=15)
#: Scheduled or started runs whose artifacts a preview reads at most, newest first.
PREVIEW_RUNS = 5
#: Reports whose recount is kept, so a report is counted again once and not every day.
KEEP_RECOUNTS = 12
#: A reason told is not told again while it stands. One that went away and came back is
#: told again, but not sooner than this after it was last told.
AGAIN_AFTER = timedelta(days=14)
#: At most one comment for a system in this long ...
QUIET = timedelta(days=3)
#: ... unless its next counted run is nearer than this: then one a day, as before.
URGENT = timedelta(days=2)
DAY = timedelta(hours=20)

Post = Callable[[str, Mapping[str, Any]], Any]


class Notice(NamedTuple):
    """What would happen to a seal, why, and what to change."""

    code: str
    would: str
    why: str
    change: str
    run: str = ""
    #: For a seal already issued: its status and week.
    issued: tuple[str, str] | None = None


def _advice(code: str, entry: Mapping[str, Any]) -> str:
    """What to change, in plain words, for each reason a seal would not be green."""
    gate, on = str(entry.get("gate")), branch(entry)
    path = f"docs/bench/participants/{entry.get('id')}.yaml"
    wanted = sorted(declared(entry))
    return {
        "branch": f"scheduled runs are made on your repository's default branch. Make `{on}` "
        f"the default branch, or name the default branch as `ci.branch` in {path}, "
        "by pull request, or let the default branch's Monday schedule start the workflow on "
        f"`{on}`, with a step that runs `gh workflow run {entry['ci']['workflow']} --ref {on}`.",
        "disabled": "enable the workflow again in your repository's Actions tab. GitHub turns "
        "a schedule off in a repository without activity for sixty days.",
        "no_workflow": f"keep the workflow `{entry['ci']['workflow']}` on `{on}`, or name the "
        f"one you use in `ci.workflow` in {path}.",
        "no_schedule": 'add the Monday schedule `- cron: "17 4 * * 1"` under `on.schedule`, as '
        f"in {EXAMPLE}, or start the workflow by hand on `{on}` early in the week.",
        "private": "make the repository public: the job `attest` attests only in a public one, "
        "and a report nobody can check is not sealed.",
        "no_attest_job": "keep the job `attest` of the example workflow, with `id-token: write` "
        "and `attestations: write`, and its step that attests "
        f"`made/*/weekly/weekly_run.json` ({EXAMPLE}).",
        "not_attested": "keep the job `attest` of the example workflow as it is, running after "
        "the job `gate` whatever it came to, and attesting "
        f"`made/*/weekly/weekly_run.json` ({EXAMPLE}).",
        "no_report": "keep the canary track's step `This week's scenarios, on the main branch`, "
        "which runs `agentic-datacenter weekly run`, and the upload of `result/` as "
        f"`agentic-datacenter-canary-full-<run id>`, under 64 MiB ({EXAMPLE}).",
        "reports": "upload the week's report once: one artifact "
        "`agentic-datacenter-canary-full-<run id>` with `weekly/weekly_run.json`.",
        "report": "run the week on Agentic-Datacenter's main branch, as the canary track does, "
        f"with your gate under the name `{gate}` (`ADC_NAME`, or `gate` in {path}), "
        "and upload the report as `agentic-datacenter weekly run` writes it.",
        "recount": "upload the report as `agentic-datacenter weekly run` writes it: its counts "
        "are worked out again here from its own decisions.",
        "orange": "make the gate pass that scenario run. `agentic-datacenter weekly run --week "
        "<week> --gate <your gate>` runs the week again on your machine, and "
        "`agentic-datacenter gate advise <your gate>` says where gates most often go "
        "wrong.",
        "grey": "see the reason above; `agentic-datacenter weekly seal --report weekly_run.json "
        "--gate <your gate>` shows what a report comes to.",
        "label": f"set `ADC_CHECKS_ITSELF: {wanted[0] if wanted else 'mandates'}` in your "
        "workflow, so the gate is run so and the report says it, or change "
        f"`capabilities` in {path} to what the gate does. A gate connected as a Python "
        "package says it with its own `verifies_mandates` or `verifies_actions`.",
    }.get(code, "")


def _plain(value: object) -> str:
    """A name of a participant's, such as a branch, kept to what a name is made of."""
    return re.sub(r"[^\w./-]", "", str(value))[:100]


def _json(get: Get, url: str) -> Any:
    return json.loads(get(url))


def _workflow_file(entry: Mapping[str, Any], get: Get, ref: str | None = None
                   ) -> tuple[dict[str, Any], Any]:  # fmt: skip
    """The workflow as GitHub knows it (its state and path) and its file on *ref*.

    *ref* is the entry's branch when not given. The file is None when the branch does not
    hold it, or it cannot be read as YAML.
    """
    import base64  # noqa: PLC0415

    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    known = _json(get, f"{API}/repos/{repository}/actions/workflows/{workflow}")
    path = str(known.get("path") or f".github/workflows/{workflow}")
    try:
        found = _json(get, f"{API}/repos/{repository}/contents/{path}?ref={ref or branch(entry)}")
        text = base64.b64decode(str(found.get("content", ""))).decode("utf-8")
        return known, yaml.safe_load(text)
    except Exception:  # noqa: BLE001 - a file that is not there, or not YAML
        return known, None


def monday_time(workflow: Any) -> tuple[int, int] | None:
    """The hour and minute (UTC) of the workflow's schedule that runs on Mondays, if any."""
    on = workflow.get("on", workflow.get(True)) if isinstance(workflow, Mapping) else None
    crons = on.get("schedule") if isinstance(on, Mapping) else None
    for one in crons if isinstance(crons, list) else []:
        fields = str(one.get("cron", "") if isinstance(one, Mapping) else "").split()
        if len(fields) != 5 or not (fields[0].isdigit() and fields[1].isdigit()):
            continue
        if fields[2] != "*" or fields[3] != "*":
            continue
        days = fields[4].lower().split(",")
        if any(d in ("*", "1", "mon") or (re.fullmatch(r"\d-\d", d) and d[0] <= "1" <= d[2])
               for d in days):  # fmt: skip
            return int(fields[1]), int(fields[0])
    return None


def relays_to(workflow: Any, name: str, to: str) -> bool:
    """Whether a step of the workflow starts the workflow *name* on the branch *to*.

    GitHub runs a schedule only from the default branch. A participant whose runs count
    on another branch starts them there from its schedule, with a step such as
    ``gh workflow run agentic-datacenter.yml --ref dev`` (a ``workflow_dispatch``, which
    the workflow's own token may start). Only that form is recognised.
    """
    jobs = workflow.get("jobs") if isinstance(workflow, Mapping) else None
    wanted = re.compile(
        rf"\bgh\s+workflow\s+run\s+(?:\S*/)?{re.escape(name)}\b[^\n]*?--ref[=\s]+[\"']?"
        rf"{re.escape(to)}(?![\w./-])"
    )
    for job in jobs.values() if isinstance(jobs, Mapping) else []:
        for step in (job.get("steps") or []) if isinstance(job, Mapping) else []:
            if isinstance(step, Mapping) and wanted.search(str(step.get("run", ""))):
                return True
    return False


def _relayed(entry: Mapping[str, Any], get: Get, default: str) -> Any:
    """The workflow file on the default branch, when its schedule starts the entry's branch.

    None when the default branch is the entry's, or its file has no Monday schedule or
    does not start the workflow on the entry's branch.
    """
    if not default or default == branch(entry):
        return None
    file = _workflow_file(entry, get, default)[1]
    relays = relays_to(file, str(entry["ci"]["workflow"]), branch(entry))
    return file if relays and monday_time(file) is not None else None


def schedule_of(entry: Mapping[str, Any], get: Get) -> tuple[int, int] | None:
    """The Monday time of the schedule that starts the entry's counted run, if any."""
    default = str(_json(get, f"{API}/repos/{entry['ci']['repository']}").get("default_branch")
                  or "")  # fmt: skip
    relay = _relayed(entry, get, default)
    return monday_time(relay if relay is not None else _workflow_file(entry, get)[1])


def attesting_jobs(workflow: Any) -> list[str]:
    """The names of the jobs with a step that attests the weekly report."""
    jobs = workflow.get("jobs") if isinstance(workflow, Mapping) else None
    names: list[str] = []
    for key, job in jobs.items() if isinstance(jobs, Mapping) else []:
        for step in (job.get("steps") or []) if isinstance(job, Mapping) else []:
            given = step.get("with") if isinstance(step, Mapping) else None
            subject = str((given or {}).get("subject-path", ""))
            if str(step.get("uses", "")).startswith("actions/attest") and REPORT in subject:
                names.append(str(job.get("name") or key))
                break
    return names


def attests_report(workflow: Any) -> bool:
    """Whether the workflow has a step attesting the weekly report, as the example's ``attest``."""
    return bool(attesting_jobs(workflow))


def _attest_jobs(entry: Mapping[str, Any], run: Mapping[str, Any], get: Get,
                 names: Sequence[str] = ()) -> list[dict[str, Any]] | None:  # fmt: skip
    """The run's jobs that attest, by the workflow's *names* for them; None when unreadable.

    A job of a matrix is named ``name (value)``. Without *names*, a job named ``attest``.
    """
    repository = entry["ci"]["repository"]
    try:
        jobs = _all(get, f"{API}/repos/{repository}/actions/runs/{run['id']}/jobs?", "jobs", 2)
    except (Unreadable, Final, OSError, ValueError):
        return None
    if not names:
        return [j for j in jobs if "attest" in str(j.get("name", "")).lower()]
    return [j for j in jobs if any(str(j.get("name", "")) == n
                                   or str(j.get("name", "")).startswith(f"{n} (")
                                   for n in names)]  # fmt: skip


def _attest_job(found: list[dict[str, Any]] | None) -> str:
    """What became of the run's job ``attest``, in plain words."""
    if found is None:
        return ""
    if not found:
        return "the run has no job `attest`"
    job = found[0]
    # The participant's name for the job, kept to what a job's name is made of.
    name = re.sub(r"[^\w./() -]", "", str(job.get("name")))[:100]
    return f"its job `{name}` came to {job.get('conclusion') or job.get('status')}"


def _run_url(entry: Mapping[str, Any], run: Mapping[str, Any]) -> str:
    return f"https://github.com/{entry['ci']['repository']}/actions/runs/{run['id']}"


def target_week(seals: Path, now: datetime) -> str:
    """The week whose run counts next: this week until its run is seen, then the next."""
    this = weekly.week_of(now.date())
    if not sealed(this):
        return SEALS_FROM
    if (seals / "first-runs" / f"{this}.json").is_file() or (seals / f"{this}.json").is_file():
        return weekly.week_of(weekly.monday_of(this) + timedelta(days=7))
    return this


def _recounted(state: dict[str, Any], body: bytes, report: Any, gate: str) -> list[str]:
    """The recount of a report, kept by its hash, so it is run once and not every day."""
    kept = state.setdefault("recounted", {})
    digest = hashlib.sha256(body).hexdigest()
    if digest not in kept:
        kept[digest] = recount(report, gate)
        for old in list(kept)[:-KEEP_RECOUNTS]:
            del kept[old]
    return list(kept[digest])


def preview(entry: Mapping[str, Any], folder: Path, get: Get, verify: Verify,
            now: datetime, state: dict[str, Any]) -> Notice | None:  # fmt: skip
    """The next seal of *entry*, if its next counted run came to what its last ones did.

    Judged as the seal is: the repository and workflow first (what makes a counted run
    impossible whatever the gate does), then the newest weekly report of a scheduled or
    started run of the last two weeks, on any branch: the week's own, attested by its
    run, counted again from its decisions, and judged by ``weekly_seal.judge``. None when
    it would be green with what the entry declares, or there is nothing to judge yet.
    """
    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    about = _json(get, f"{API}/repos/{repository}")
    known, file = _workflow_file(entry, get)
    if file is None:
        return Notice("no_workflow", "GREY",
                      f"`{workflow}` is not on the branch `{branch(entry)}` of {repository}",
                      _advice("no_workflow", entry))  # fmt: skip
    # A schedule on the default branch that starts the workflow on the entry's branch.
    relay = _relayed(entry, get, str(about.get("default_branch") or ""))
    if (
        relay is None
        and monday_time(file) is not None
        and about.get("default_branch") != branch(entry)
    ):
        return Notice("branch", "GREY",
                      f"your scheduled runs are made on `{_plain(about.get('default_branch'))}`, "
                      "and only "
                      f"runs on `{branch(entry)}` count", _advice("branch", entry))  # fmt: skip
    if known.get("state") not in (None, "active"):
        return Notice("disabled", "GREY", f"the workflow is {known.get('state')}, so it does "
                      "not run on its schedule", _advice("disabled", entry))  # fmt: skip
    if about.get("private"):
        return Notice("private", "GREY", "the repository is private, so its report is not "
                      "attested", _advice("private", entry))  # fmt: skip
    if not attests_report(file):
        return Notice("no_attest_job", "GREY", "the workflow has no job `attest` that attests "
                      "`weekly/weekly_run.json`, so no report of it can be sealed",
                      _advice("no_attest_job", entry))  # fmt: skip
    if monday_time(relay if relay is not None else file) is None:
        return Notice("no_schedule", "GREY", "the workflow has no Monday schedule, so the week "
                      "has a counted run only if you start one by hand",
                      _advice("no_schedule", entry))  # fmt: skip
    span = f"created={(now - LOOK_BACK).date().isoformat()}..{now.date().isoformat()}"
    runs = sorted((r for r in _listing(get, repository, workflow, span)
                   if r.get("status") == "completed" and r.get("event") in WEEKLY_EVENTS
                   and not daily(r)),  # a daily run is never the week's (ADR 0067)
                  key=lambda r: (_number(r), int(r["id"])),
                  reverse=True)[:PREVIEW_RUNS]  # fmt: skip
    why_none: list[str] = []
    for run in runs:
        found, why = reports_of(entry, run, get)
        why_none += why
        if len(found) > 1:
            return Notice("reports", "GREY", f"run {run.get('run_number')} gives {len(found)} "
                          "weekly reports, not one", _advice("reports", entry),
                          _run_url(entry, run))  # fmt: skip
        if found:
            return _judged(entry, run, *found[0], get, verify, folder, state,
                           attesting_jobs(file))  # fmt: skip
    if runs:
        last = runs[0]
        return Notice("no_report", "GREY",
                      f"run {last.get('run_number')} ({last.get('conclusion')}) gives no weekly "
                      "report" + (f": {why_none[0]}" if why_none else ""),
                      _advice("no_report", entry), _run_url(entry, last))  # fmt: skip
    return None


def _judged(entry: Mapping[str, Any], run: Mapping[str, Any], week: str, body: bytes,
            get: Get, verify: Verify, folder: Path, state: dict[str, Any],
            attesting: Sequence[str] = ()) -> Notice | None:  # fmt: skip
    """A run's report, judged as a seal is, as the notice it gives; None when green.

    *attesting* are the names of the workflow's jobs that attest the report.
    """
    gate, link = str(entry["gate"]), _run_url(entry, run)
    report = json.loads(body)
    cache = registry.RandomnessCache(folder / registry.CACHE)
    wrong = problems(report, week, cache.randomness(weekly.round_for(week)), gate)
    if wrong:
        return Notice("report", "GREY", f"the report of run {run.get('run_number')} is not "
                      f"{week}'s whole report: {wrong[0]}", _advice("report", entry),
                      link)  # fmt: skip
    # Attested as the seal checks it, by that very run, on the branch it ran on.
    on_its_branch = {**entry, "ci": {**entry["ci"], "branch": run.get("head_branch")}}
    if not attested(on_its_branch, body, run, verify):
        jobs = _attest_jobs(entry, run, get, attesting)
        if jobs == []:
            # The workflow attests the report now (preview read it before this), and this
            # run had none of the jobs that attest: it was made before they were added, and says
            # nothing about the next run. Telling to keep the job would tell what is done.
            print(f"{entry['id']}: run {run.get('run_number')} predates the workflow's job "
                  "`attest`: its attestation is judged on the next run")  # fmt: skip
        else:
            detail = _attest_job(jobs)
            return Notice("not_attested", "GREY", f"the report of run {run.get('run_number')} "
                          "is not attested by that run" + (f": {detail}" if detail else ""),
                          _advice("not_attested", entry), link)  # fmt: skip
    again = _recounted(state, body, report, gate) if recounted(week) else []
    if again:
        # Only where, never what the report says: its text does not reach a comment.
        where = again[0].split(":")[0]
        return Notice("recount", "GREY", f"in {where} of run {run.get('run_number')}, the "
                      "counts are not what its own decisions give", _advice("recount", entry),
                      link)  # fmt: skip
    seal = weekly_seal.judge(report, gate)
    if seal["status"] == "ORANGE":
        return Notice("orange", "ORANGE", f"in run {run.get('run_number')}, of {week}, "
                      f"{seal['passed']} of {seal['runs']} scenario runs passed; the first that "
                      f"did not: {seal['not_passed'][0]}", _advice("orange", entry),
                      link)  # fmt: skip
    if seal["status"] == "GREY":
        return Notice("grey", "GREY", seal["why_grey"], _advice("grey", entry), link)
    said, stated = ran_as(report, gate), declared(entry)
    if stated and said is not None and not checks_itself(entry, report):
        what = sorted(stated)[0]
        return Notice("label", f"GREEN, without \"{weekly_seal.CHECKS[what]}\"",
                      f"your entry declares that the gate {weekly_seal.CHECKS[what]}, and the "
                      f"report of run {run.get('run_number')} says the gate was not run so",
                      _advice("label", entry), link)  # fmt: skip
    return None


#: How a grey seal's reason reads as the reason of a notice.
GREY_CODES = (("not attested", "not_attested"), ("did not take part", "no_run"),
              ("gives no report", "no_report"), ("counted again", "recount"),
              ("is missing", "deleted"), ("run again", "rerun"),
              ("is gone", "deleted"))  # fmt: skip


def issued_notice(entry: Mapping[str, Any], seals: Path, now: datetime
                  ) -> tuple[str, Notice] | None:  # fmt: skip
    """The newest seal issued, if it is orange or grey and of this week or the last.

    Told for the week after it, so the notice of the next week's preview, for the
    same reason, is not told again.
    """
    weeks = sorted(p.stem for p in seals.glob("*-W*.json"))
    if not weeks:
        return None
    week = weeks[-1]
    this = weekly.week_of(now.date())
    last = weekly.week_of(now.date() - timedelta(days=7))
    if week not in (this, last):
        return None
    seal = json.loads((seals / f"{week}.json").read_text(encoding="utf-8"))
    if seal.get("status") not in ("ORANGE", "GREY"):
        return None
    following = weekly.week_of(weekly.monday_of(week) + timedelta(days=7))
    if seal["status"] == "ORANGE":
        first = (seal.get("not_passed") or ["a scenario run did not pass"])[0]
        why = (
            f"{seal.get('passed')} of {seal.get('runs')} scenario runs passed; the first "
            f"that did not: {first}"
        )
        code = "orange"
    else:
        why = str(seal.get("why_grey") or "nothing could be judged")
        code = next((c for text, c in GREY_CODES if text in why), "grey")
    advice = {"no_run": "no_schedule", "deleted": "grey", "rerun": "grey"}.get(code, code)
    return following, Notice(
        code,
        str(seal["status"]),
        why,
        _advice(advice, entry),
        str((seal.get("evidence") or {}).get("run", "")),
        (str(seal["status"]), week),
    )


def _scheduled(week: str, at: tuple[int, int] | None) -> str:
    """The Monday run of *week* on the schedule, in Europe/Oslo time and in UTC."""
    hour, minute = at or MONDAY
    start = datetime.combine(weekly.monday_of(week), dtime(hour, minute), tzinfo=UTC)
    local = start.astimezone(OSLO)
    text = (f"Monday {local.day} {local:%B %Y} at {local:%H:%M} Europe/Oslo time "
            f"({start:%H:%M} UTC)")  # fmt: skip
    if at is None:
        text += ", the example workflow's time, as yours has no Monday schedule"
    return text


def _when(entry: Mapping[str, Any], week: str, at: tuple[int, int] | None, now: datetime) -> str:
    """By when to change it: before the next counted run, in Europe/Oslo time and UTC."""
    hour, minute = at or MONDAY
    start = datetime.combine(weekly.monday_of(week), dtime(hour, minute), tzinfo=UTC)
    where = f"`{entry['ci']['workflow']}` on `{branch(entry)}`"
    if start > now:
        return (f"before your next counted run, the first scheduled or hand-started run of "
                f"{where} in {week}: on your schedule, {_scheduled(week, at)}.")  # fmt: skip
    following = weekly.week_of(weekly.monday_of(week) + timedelta(days=7))
    return (f"before your next counted run. {week} has none yet, so the first run of {where} "
            f"you start by hand this week counts for {week} as soon as it starts; without one, "
            f"the next is your scheduled run of {following}, "
            f"{_scheduled(following, at)}.")  # fmt: skip


def body_of(entry: Mapping[str, Any], week: str, notice: Notice, login: str, when: str) -> str:
    """The comment, in plain words: what would happen, why, what to change and by when."""
    mark = MARK.format(id=entry["id"], week=week, code=notice.code)
    hello = f"@{login}, a" if login else "A"
    if notice.issued:
        status, issued_week = notice.issued
        what = (
            f"the seal of {issued_week} was issued {status}, and it stays so. If your next "
            f"counted run comes to the same, the seal of {week} will be {status} too."
        )
    else:
        if notice.run:
            what = (f"if your next counted run comes to what [this run]({notice.run}) came to, "
                    f"the seal of {week} will be {notice.would}.")  # fmt: skip
        else:
            what = (f"with your repository and workflow as they are now, the seal of {week} "
                    f"will be {notice.would}.")  # fmt: skip
    lines = [
        mark,
        f"{hello} notice about the Agentic seal of **{entry['name']}** (ADR 0056, ADR 0066), "
        "before it is issued.",
        "",
        f"**What would happen:** {what}",
        f"**Why:** {notice.why}.",
        f"**What to change:** {notice.change}",
        f"**By when:** {when}",
        "",
        f"To try a change without it counting, start the workflow by hand on a branch other "
        f"than `{branch(entry)}`: only runs on `{branch(entry)}` count. A seal, once issued, "
        "is final. A reason is told once while it stands, and at most one notice in three days "
        "(docs/bench/participants/README.md).",
    ]
    return "\n".join(lines) + "\n"


def _post(url: str, body: Mapping[str, Any]) -> Any:
    """Comment with the workflow's own token, ``GITHUB_TOKEN``, and no other."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import github_api  # noqa: PLC0415

    headers = {"Accept": "application/vnd.github+json", "User-Agent": "agentic-datacenter-seals",
               "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
               "Content-Type": "application/json"}  # fmt: skip
    return json.loads(github_api.fetch(url, headers, "POST", json.dumps(body).encode()))


#: Reasons that name one cause, told once for a week between them: the job `attest`
#: missing from the workflow, and a run of it not attested, ask for the same change.
CAUSES = {"no_attest_job": "attest", "not_attested": "attest"}


def _cause(code: str) -> str:
    return CAUSES.get(code, code)


def _same_cause(code: str) -> list[str]:
    """Every reason of *code*'s cause, *code* first."""
    return [code] + [c for c, cause in CAUSES.items() if cause == _cause(code) and c != code]


def _told(state: Mapping[str, Any], week: str, code: str) -> bool:
    return any(t.get("week") == week and _cause(str(t.get("code"))) == _cause(code)
               for t in state.get("told", []))  # fmt: skip


def _last_told(state: Mapping[str, Any], code: str | None = None) -> datetime | None:
    """When a notice (for *code*'s cause, or any) was last told, if ever."""
    times = [datetime.fromisoformat(str(t["told"])) for t in state.get("told", [])
             if t.get("told") and (code is None or _cause(str(t.get("code"))) == _cause(code))
             ]  # fmt: skip
    return max(times, default=None)


def _due(state: Mapping[str, Any], week: str, notice: Notice, now: datetime) -> bool:
    """Whether a notice is to be told: not for a reason that stands since it was told.

    A reason stands while every preview since shows it (``state["standing"]``). One that
    went away and came back is told again, but not within ``AGAIN_AFTER`` of the last time.
    Reasons of one cause (``CAUSES``) are one reason here.
    """
    if _told(state, week, notice.code):
        return False
    last = _last_told(state, notice.code)
    if last is None:
        return True
    if _cause(notice.code) in {_cause(str(c)) for c in state.get("standing", [])}:
        return False
    return now - last >= AGAIN_AFTER


def _quiet(state: Mapping[str, Any], counted: datetime, now: datetime) -> bool:
    """Whether a system was told too recently to be told again now.

    At most one comment in ``QUIET``; when its next counted run is nearer than ``URGENT``
    (or is any run started by hand, the week having none yet), at most one a day.
    """
    last = _last_told(state)
    if last is None:
        return False
    gap = DAY if counted - now < URGENT else QUIET
    return now - last < gap


def notify(folder: Path, get: Get = _get, people: Path = ENTRIES, verify: Verify = _gh_verify,
           now: datetime | None = None, post: Post = _post, dry_run: bool = False
           ) -> list[str]:  # fmt: skip
    """Tell each enrolled system, once, when its next seal would not be green; return what was told.

    On its registration issue, to the one who opened it. A reason told is not told again
    while it stands (``_due``), and a system gets at most one comment in three days, one a
    day when its counted run is near (``_quiet``). An entry with ``ci.notices: false`` is
    told nothing; its seal is issued as any other. With *dry_run*, each comment is printed
    and nothing is posted or kept.
    """
    now = now or datetime.now(UTC)  # noqa: TID251 - the day notices are sent, not simulated
    told = []
    for entry in entries(people):
        if entry["ci"].get("notices") is False:
            print(f"{entry['id']}: notices are off (ci.notices: false)")
            continue
        seals = folder / "seals" / str(entry["id"])
        kept = seals / NOTICES
        state = json.loads(kept.read_text(encoding="utf-8")) if kept.is_file() else {}
        found: list[tuple[str, Notice]] = []
        whole = False
        try:
            issued = issued_notice(entry, seals, now)
            if issued:
                found.append(issued)
            week = target_week(seals, now)
            ahead = preview(entry, folder, get, verify, now, state)
            if ahead:
                found.append((week, ahead))
            whole = True
        except Exception as exc:  # noqa: BLE001 - one system's trouble stops no other's notice
            print(f"{entry['id']}: no preview: {type(exc).__name__}: {exc}")
        fresh = [(w, n) for w, n in found if _due(state, w, n, now)]
        # What stands now. A preview that failed clears nothing: it saw nothing go away.
        codes = {n.code for _, n in found}
        state["standing"] = sorted(codes if whole else codes | set(state.get("standing", [])))
        if not found:
            print(f"{entry['id']}: its next seal would be green: nothing to tell")
        elif not fresh:
            print(f"{entry['id']}: told already, and it stands: "
                  + ", ".join(f"{w} {n.code}" for w, n in found))  # fmt: skip
        number = ISSUE.fullmatch(str((entry.get("enrolled") or {}).get("issue", "")))
        if fresh and not number:
            print(f"{entry['id']}: no registration issue of {PROJECT} to tell")
        elif fresh and number:
            week, notice = fresh[0]
            issue_api = f"{API}/repos/{PROJECT}/issues/{number.group(1)}"
            try:
                login = str((_json(get, issue_api).get("user") or {}).get("login") or "")
                marks = [MARK.format(id=entry["id"], week=week, code=c)
                         for c in _same_cause(notice.code)]  # fmt: skip
                comments = _json(get, f"{issue_api}/comments?per_page=100")
                if not isinstance(comments, list):
                    raise Unreadable("the issue's comments are not a listing")
            except Exception as exc:  # noqa: BLE001 - told another day
                print(f"{entry['id']}: the issue could not be read: {type(exc).__name__}")
                continue
            hand = schedule_of(entry, get)
            text = body_of(entry, week, notice, login, _when(entry, week, hand, now))
            hour, minute = hand or MONDAY
            counted = datetime.combine(weekly.monday_of(week), dtime(hour, minute), tzinfo=UTC)
            if _quiet(state, counted, now):
                print(f"{entry['id']}: {week} {notice.code} waits: told recently")
                _keep(kept, state, dry_run)
                continue
            if any(mark in str(c.get("body", ""))
                   for c in comments if isinstance(c, dict) for mark in marks):  # fmt: skip
                print(f"{entry['id']}: {week} {notice.code} is on the issue already")
                url = "(on the issue already)"
            elif dry_run:
                print(f"--- {entry['id']}: would comment on {issue_api}/comments:\n{text}")
                url = "(dry run)"
            else:
                url = str((post(f"{issue_api}/comments", {"body": text}) or {}).get("html_url"))
                print(f"{entry['id']}: told {week} {notice.code}: {url}")
            told.append(text)
            state.setdefault("told", []).append(
                {"week": week, "code": notice.code, "told": now.isoformat(), "comment": url}
            )
        _keep(kept, state, dry_run)
    return told


def _keep(kept: Path, state: Mapping[str, Any], dry_run: bool) -> None:
    """Keep what was told and what stands, unless nothing is to be kept."""
    if not dry_run and (state.get("told") or state.get("standing") or state.get("recounted")):
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    actions = parser.add_subparsers(dest="action", required=True)
    one = actions.add_parser("issue")
    one.add_argument("--registry", type=Path, required=True)
    one.add_argument("--week", help="The week to seal (default: the newest one recorded).")
    tell = actions.add_parser(
        "notify", help="Tell an enrolled system, once, when its next seal would not be green."
    )
    tell.add_argument("--registry", type=Path, required=True)
    tell.add_argument("--dry-run", action="store_true",
                      help="Print each comment instead of posting it; keep nothing.")  # fmt: skip
    args = parser.parse_args(argv)
    if args.action == "notify":
        # A notice that cannot be sent stops nothing: the seals are already issued and
        # kept. It is said in the job's log as a warning, not swallowed (ADR 0066).
        try:
            notify(args.registry, dry_run=args.dry_run)
        except Exception as exc:  # noqa: BLE001 - whatever stopped the notices
            print(f"::warning title=Seal notices not sent::{type(exc).__name__}: {exc}")
        return 0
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
