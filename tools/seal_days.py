"""The days under an Agentic seal: a dot for each, from the system's daily run (ADR 0067).

Used by ``tools/weekly_seals.py issue``; there is nothing to run here by hand.

For each day of the seal's week, Monday to Sunday, UTC, the run that counts is the first
run of the entry's workflow on its branch, scheduled or started by hand, created that
day and named as a daily run (``weekly_seals.DAILY_TITLE``: the participant workflow
names its daily runs so, with ``run-name``), whatever it came to, among the runs made
once the day's pack was on the daily registry (its first commit there). A run made
before then could not find the pack, so it is not the day's attempt; while the pack is
not published, the day has no run yet. The run that counts is recorded the first time
it is seen, and a later run of the day never replaces it. From its artifact
``adc-daily-report-<run id>`` only ``daily-run-<day>.json`` is read, as data. A day is:

- ``GREEN`` when the report is attested by that run, is the day's, of the day's pack as
  this project published it, holds every case of the pack once, and every case passed;
- ``ORANGE`` when the same holds and a case did not pass;
- ``GREY`` when the run gives no such report: none, more than one, not attested by that
  run, run again, gone, of another day or pack, not every case of the pack, or its
  overall status is not what its cases give; also when a run numbered before it is
  missing (a run deleted before it was seen is not passed over);
- ``NONE`` when there is no daily run that day once its pack was published, or the day
  has not come.

A day once ``GREEN``, ``ORANGE`` or ``GREY`` is kept for good. A report's statuses are
checked against its own cases and the day's pack, not counted again from its decisions,
as the week's report is: a day is information only and never changes the seal's status.
"""

from __future__ import annotations

import io
import json
import sys
import zipfile
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import weekly_seals as tool  # noqa: E402
from agentic_datacenter.scenarios import weekly  # noqa: E402

#: The artifact of a daily run; it does not match the pattern the job ``attest`` downloads.
ARTIFACT_PREFIX = "adc-daily-report-"
#: Where this project keeps each day's manifest, with the pack it holds (ADR 0065).
PROJECT = "agentic-datacenter/agentic-datacenter"
MANIFEST = "https://raw.githubusercontent.com/{project}/daily-registry/days/{day}/public.json"
#: The registry commits that wrote a day's manifest; the first is when it was published.
COMMITS = ("{api}/repos/{project}/commits?sha=daily-registry&path=days/{day}/public.json"
           "&per_page=100")  # fmt: skip
SETTLED = ("GREEN", "ORANGE", "GREY")


def dates(week: str) -> list[str]:
    """The seven days of *week*, Monday first, as ``2026-12-07``."""
    monday = weekly.monday_of(week)
    return [(monday + timedelta(days=n)).isoformat() for n in range(7)]


def judge_day(report: Any, pack: Mapping[str, Any], gate: str, day: str) -> tuple[str, str]:
    """The status of a day from its report and the day's pack, and why when it is grey."""
    from agentic_datacenter.scenarios.daily import runner  # noqa: PLC0415

    if not isinstance(report, dict) or report.get("schema") != runner.SCHEMA:
        return "GREY", "not a daily report"
    if report.get("date_utc") != day:
        return "GREY", "a report of another day"
    if report.get("pack_core_hash") != pack.get("core_hash"):
        return "GREY", "a report of another pack than the day's"
    if report.get("config") != runner.WHOLE_PACK:
        return "GREY", "not run on the whole pack (daily run --whole-pack)"
    wanted = runner.selection_for(pack, runner.WHOLE_PACK)
    if json.loads(json.dumps(wanted)) != report.get("selection"):
        return "GREY", "its selection is not every case of the day's pack"
    cases = report.get("cases")
    if not isinstance(cases, list) or not all(isinstance(c, dict) for c in cases):
        return "GREY", "its cases cannot be read"
    ids = [c.get("case_id") for c in cases]
    if len(set(map(str, ids))) != len(ids) or sorted(map(str, ids)) != sorted(wanted["cases"]):
        return "GREY", "not every case of the day's pack, once"
    named = report.get("gate")
    names = {named.get("name") if isinstance(named, dict) else None}
    names |= {c.get("reported_name") for c in cases}
    if gate not in names:
        return "GREY", f"{gate} is not the gate of the report"
    statuses = [str(c.get("status")) for c in cases]
    if any(s not in runner.STATUSES for s in statuses):
        return "GREY", "a case with an unknown status"
    counted = statuses + (["INCOMPLETE"] if "NOT_RUN" in statuses else [])
    if report.get("status") != runner.overall(counted):
        return "GREY", "its overall status is not what its cases give"
    return ("GREEN" if report["status"] == "PASS" else "ORANGE"), ""


def _report(entry: Mapping[str, Any], day: str, run: Mapping[str, Any], get: tool.Get) -> bytes:
    """The day's report from the artifact of *run*, read as untrusted data.

    Raises:
        tool.Final: If the run gives none, or more than one.
    """
    repository, name = entry["ci"]["repository"], f"daily-run-{day}.json"
    artifacts = tool._all(get, f"{tool.API}/repos/{repository}/actions/runs/{run['id']}"
                          "/artifacts?", "artifacts", limit=5)  # fmt: skip
    found = []
    for artifact in artifacts:
        if not str(artifact.get("name", "")).startswith(ARTIFACT_PREFIX):
            continue
        if int(artifact.get("size_in_bytes", 0)) > tool.MAX_ARTIFACT or artifact.get("expired"):
            continue
        try:
            data = get(str(artifact["archive_download_url"]))
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                info = archive.getinfo(name)
                if info.file_size > tool.MAX_REPORT:
                    continue
                found.append(archive.read(info))
        except Exception:  # noqa: BLE001, S112 - whatever is wrong with someone else's file
            continue
    if len(found) != 1:
        raise tool.Final(f"the daily run gives {len(found)} reports of {day}, not one")
    return found[0]


def _manifest(day: str, get: tool.Get) -> dict[str, Any] | None:
    """The day's pack as this project published it; None while it cannot be read."""
    from agentic_datacenter.scenarios.daily import pack as packs  # noqa: PLC0415

    try:
        manifest = json.loads(get(MANIFEST.format(project=PROJECT, day=day)))
        pack = manifest.get("pack") if isinstance(manifest, dict) else None
        if isinstance(pack, dict) and pack.get("date_utc") == day and not packs.check_pack(pack):
            return pack
    except Exception:  # noqa: BLE001, S110 - not published yet, or not readable: try again later
        pass
    return None


def _published(day: str, get: tool.Get) -> str | None:
    """When the day's manifest was first committed to the daily registry; None if not yet.

    Raises:
        tool.Unreadable: If the commits cannot be read now.
    """
    try:
        listed = json.loads(get(COMMITS.format(api=tool.API, project=PROJECT, day=day)))
    except ValueError as exc:
        raise tool.Unreadable(f"the commits of {day}'s pack cannot be read") from exc
    dates = [str(c["commit"]["committer"]["date"]) for c in listed
             if isinstance(c, dict) and isinstance(c.get("commit"), dict)]  # fmt: skip
    return min(dates) if dates else None


def _counted(entry: Mapping[str, Any], day: str, runs: list[dict[str, Any]], base: int,
             seals: Path, get: tool.Get) -> dict[str, Any] | None:  # fmt: skip
    """The run that counts for *day*, recorded the first time it is seen; None if none yet.

    Raises:
        tool.Final: If it is gone, or a run numbered before it is missing.
    """
    record = seals / "first-runs" / "days" / f"{day}.json"
    if record.is_file():
        kept = json.loads(record.read_text(encoding="utf-8"))
        run = next((r for r in runs if r.get("id") == kept.get("run")), None)
        if run is None:
            raise tool.Final(f"the daily run that counts for {day}, run {kept.get('run')}, is gone")
        return run
    of_day = [r for r in runs if str(r.get("created_at", ""))[:10] == day]
    candidates = [r for r in of_day if r.get("head_branch") == tool.branch(entry)
                  and r.get("event") in tool.WEEKLY_EVENTS and tool.daily(r)]  # fmt: skip
    if not candidates:
        return None
    published = _published(day, get)
    if published is None:
        return None  # the day's pack is not published: no run is its attempt yet
    candidates = [r for r in candidates if str(r.get("created_at", "")) >= published]
    if not candidates:
        return None
    run = candidates[0]
    before = [tool._number(r) for r in runs if str(r.get("created_at", ""))[:10] < day]
    numbers = {tool._number(r) for r in runs}
    missing = [n for n in range(max([base, *before]) + 1, tool._number(run)) if n not in numbers]
    if missing:
        raise tool.Final(f"run {missing[0]}, before the daily run that counts for {day}, is "
                         "missing: a deleted run is not passed over")  # fmt: skip
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"run": run.get("id"), "run_number": tool._number(run),
                                  "created_at": run.get("created_at")},
                                 indent=2, sort_keys=True) + "\n")  # fmt: skip
    return run


def days(entry: Mapping[str, Any], week: str, kept: Any, get: tool.Get, seals: Path,
         verify: tool.Verify) -> list[dict[str, str]]:  # fmt: skip
    """The seven days of *week* for *entry*, each settled one as it was.

    The others are looked up again. When the runs cannot be read, the days stay as they were.
    """
    given = kept if isinstance(kept, list) else []
    known = {d.get("date"): d for d in given if isinstance(d, dict)}
    out = [dict(known.get(d) or {"date": d, "status": "NONE"}) for d in dates(week)]
    if all(d["status"] in SETTLED for d in out):
        return out
    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    monday = weekly.monday_of(week)
    first, last = monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    try:
        listed = tool._listing(get, repository, workflow, f"created={first}..{last}")
        runs = sorted((r for r in listed if first <= str(r.get("created_at", ""))[:10] <= last
                       and tool._number(r) > 0),
                      key=lambda r: (tool._number(r), int(r.get("id", 0))))  # fmt: skip
        earlier, _ = tool._page(get, f"{tool.API}/repos/{repository}/actions/workflows/"
                                f"{workflow}/runs?per_page=1&page=1&created=%3C{first}",
                                "workflow_runs")  # fmt: skip
        base = max((tool._number(r) for r in earlier), default=0)
    except Exception:  # noqa: BLE001 - the days stay as they were, and are tried again
        return out
    for slot in out:
        if slot["status"] in SETTLED:
            continue
        slot.update(_day(entry, slot["date"], runs, base, get, seals, verify))
    return out


def _day(entry: Mapping[str, Any], day: str, runs: list[dict[str, Any]], base: int,
         get: tool.Get, seals: Path, verify: tool.Verify) -> dict[str, str]:  # fmt: skip
    """One day: its status, the run that counts and why it is grey, if it is."""
    repository = entry["ci"]["repository"]
    try:
        run = _counted(entry, day, runs, base, seals, get)
        if run is None or run.get("status") != "completed":
            return {"status": "NONE"}
        where = {"run": f"https://github.com/{repository}/actions/runs/{run['id']}"}
        if run.get("run_attempt", 1) != 1:
            raise tool.Final("the daily run that counts was run again: only its first attempt"
                             " counts")  # fmt: skip
        body = _report(entry, day, run, get)
        if not tool.attested(entry, body, run, verify):
            raise tool.Final("the daily report is not attested by the run it came from")
        try:
            report = json.loads(body)
        except ValueError as exc:
            raise tool.Final("the daily report is not JSON") from exc
        pack = _manifest(day, get)
        if pack is None:
            return {"status": "NONE"}  # the day's pack is not to be read yet: later
        status, why = judge_day(report, pack, str(entry["gate"]), day)
    except tool.Final as exc:
        return {"status": "GREY", "why": str(exc)}
    except (ValueError, OSError, tool.Unreadable):
        return {"status": "NONE"}  # not readable now: tried again on the next issue
    return {"status": status, **where, **({"why": why} if why else {})}
