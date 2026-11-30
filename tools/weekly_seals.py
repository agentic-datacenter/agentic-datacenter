"""Issue the Agentic seal to every enrolled system that ran the week (ADR 0056).

    python tools/weekly_seals.py issue --registry DIR [--week 2026-W50]

Only a system with an entry in ``docs/bench/participants/`` that names where its
workflow runs (``ci: {repository, workflow}``) is considered, with its ``gate``. For
the week, the newest successful run of that workflow since the week's Monday is
read through the GitHub API; from its artifact only ``weekly/weekly_run.json`` is
read, as data. It counts only if:

- GitHub holds an attestation of that very file made in the system's repository;
- it is the week's report: the week, the beacon round, the randomness and every
  scenario the week drew, as this project drew them;
- the system's gate is in it.

Then the seal is judged here, by one rule for everyone (``weekly_seal.judge``), and
written to ``seals/<id>/<week>.json`` and ``.svg`` in the registry, with
``latest.svg`` and ``latest-badge.svg``. A system that took part before and not this
week gets a grey seal for the week, so an old green is never shown for a new week.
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
import urllib.request
import zipfile
from collections.abc import Callable, Mapping, Sequence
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
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed https host
        return bytes(response.read(MAX_ARTIFACT + 1))


def entries(folder: Path = ENTRIES) -> list[dict[str, Any]]:
    """Every enrolled system that names where its weekly runs are made."""
    found = []
    for path in sorted(folder.glob("*.yaml")):
        entry = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(entry.get("ci"), Mapping) and entry.get("enrolled", {}).get(
            "listing_consent"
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


def fetch_report(entry: Mapping[str, Any], week: str, get: Get) -> tuple[bytes | None, str]:
    """The week's report from the system's newest successful run since Monday, and why not."""
    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    since = weekly.monday_of(week).isoformat()
    listing = json.loads(get(
        f"{API}/repos/{repository}/actions/workflows/{workflow}/runs"
        f"?status=success&per_page=20&created=%3E%3D{since}"
    ))  # fmt: skip
    for run in listing.get("workflow_runs", []):
        artifacts = json.loads(get(f"{API}/repos/{repository}/actions/runs/{run['id']}/artifacts"))
        for artifact in artifacts.get("artifacts", []):
            if not str(artifact.get("name", "")).startswith(ARTIFACT_PREFIX):
                continue
            if int(artifact.get("size_in_bytes", 0)) > MAX_ARTIFACT or artifact.get("expired"):
                continue
            data = get(str(artifact["archive_download_url"]))
            if len(data) > MAX_ARTIFACT:
                continue
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    info = archive.getinfo(REPORT)
                    if info.file_size > MAX_REPORT:
                        continue
                    report = archive.read(info)
            except (KeyError, zipfile.BadZipFile):
                continue
            try:
                if json.loads(report).get("week") == week:
                    return report, ""
            except ValueError:
                continue
    return None, f"no run of {workflow} in {repository} since {since} holds the week's report"


def attested(entry: Mapping[str, Any], report: bytes, get: Get) -> bool:
    """Whether GitHub holds an attestation of this very report made in the system's repository."""
    digest = hashlib.sha256(report).hexdigest()
    repository = entry["ci"]["repository"]
    try:
        found = json.loads(get(f"{API}/repos/{repository}/attestations/sha256:{digest}"))
    except OSError:
        return False
    return bool(found.get("attestations"))


def problems(report: Mapping[str, Any], week: str, randomness: str) -> list[str]:
    """What makes a report not the week's: another round, randomness or set of scenarios."""
    out = []
    if report.get("round") != weekly.round_for(week):
        out.append("another beacon round")
    if report.get("randomness") != randomness:
        out.append("other randomness than the round's")
    drawn = [(m["id"], m["kind"]) for m in weekly.generate(week, randomness)]
    given = [(s.get("id"), s.get("kind")) for s in report.get("scenarios", [])]
    if given != drawn:
        out.append("not the scenarios the week drew")
    return out


def issue(folder: Path, week: str, get: Get = _get, people: Path = ENTRIES) -> list[dict[str, Any]]:
    """Issue the seal of *week* to every system that took part; return what was issued."""
    cache = registry.RandomnessCache(folder / registry.CACHE)
    randomness = cache.randomness(weekly.round_for(week))
    issued = []
    for entry in entries(people):
        seals = folder / "seals" / str(entry["id"])
        took_part_before = seals.is_dir() and any(seals.glob("*-W*.json"))
        checks = checks_itself(entry)
        seal = None
        try:
            body, why = fetch_report(entry, week, get)
        except (OSError, ValueError) as exc:
            body, why = None, f"its runs could not be read: {type(exc).__name__}"
        if body is not None:
            report = json.loads(body)
            wrong = problems(report, week, randomness)
            if not attested(entry, body, get):
                why = "the report is not attested in its repository"
            elif wrong:
                why = "; ".join(wrong)
            else:
                seal = weekly_seal.judge(report, str(entry["gate"]), str(entry["name"]),
                                         checks)  # fmt: skip
                seal["evidence"] = {
                    "repository": entry["ci"]["repository"],
                    "report_sha256": hashlib.sha256(body).hexdigest(),
                    "attested": True,
                }
        if seal is None:
            if not took_part_before:
                print(f"{entry['id']}: no seal for {week}: {why}")
                continue  # never took part: nothing is shown
            seal = weekly_seal.judge({"week": week, "gates": []}, "", str(entry["name"]), checks)
            seal["why_grey"] = f"did not take part in {week}: {why}"
        seal["issued_by"] = "Agentic-Datacenter, for an enrolled system"
        seal["statement"] = (
            "Issued by Agentic-Datacenter to an enrolled system, from its own attested weekly"
            " report, checked against the week's draw. A weekly result, not a certification."
        )
        seals.mkdir(parents=True, exist_ok=True)
        (seals / f"{week}.json").write_text(json.dumps(seal, indent=2, sort_keys=True) + "\n")
        (seals / f"{week}.svg").write_text(weekly_seal.svg(seal))
        (seals / "latest.svg").write_text(weekly_seal.svg(seal))
        (seals / "latest-badge.svg").write_text(weekly_seal.badge(seal))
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
    week = args.week or (kept[-1]["week"] if kept else None)
    if week is None:
        print("no week recorded yet: nothing to seal")
        return 0
    try:
        issue(args.registry, week)
    except weekly.WeeklyError as exc:
        print(f"weekly seals: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
