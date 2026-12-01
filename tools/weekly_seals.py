"""Issue the Agentic seal to every enrolled system that ran the week (ADR 0056).

    python tools/weekly_seals.py issue --registry DIR [--week 2026-W50]

Only a system with an entry in ``docs/bench/participants/`` that names where its
workflow runs (``ci: {repository, workflow}``) is considered, with its ``gate``. For
the week, the first successful run of that workflow since the week's Monday that
holds the week's report is read through the GitHub API, and a later one never
replaces its seal; from its artifact only ``weekly/weekly_run.json`` is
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


def fetch_report(entry: Mapping[str, Any], week: str, get: Get) -> tuple[bytes | None, Any, str]:
    """The week's report from a successful run on the main branch since Monday, its run, why not.

    Every artifact is read as untrusted data: one that cannot be read is passed over.
    """
    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    since = weekly.monday_of(week).isoformat()
    listing = json.loads(get(
        f"{API}/repos/{repository}/actions/workflows/{workflow}/runs"
        f"?status=success&branch=main&per_page=50&created=%3E%3D{since}"
    ))  # fmt: skip
    # The first run of the week that holds its report is the one that counts: a later run,
    # made once the week's scenarios are known, does not replace it (ADR 0056, 2026-12-01).
    found_runs = [r for r in (listing or {}).get("workflow_runs", []) if isinstance(r, dict)]
    for run in sorted(found_runs, key=lambda r: (str(r.get("created_at", "")), int(r["id"]))):
        artifacts = json.loads(get(f"{API}/repos/{repository}/actions/runs/{run['id']}/artifacts"))
        for artifact in (artifacts or {}).get("artifacts", []):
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
                return report, run, ""
    return None, None, f"no run of {workflow} on main in {repository} since {since} holds it"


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
    run, the entry's workflow on the main branch of the entry's repository, and the
    run's commit.
    """
    import re  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    repository, workflow = entry["ci"]["repository"], entry["ci"]["workflow"]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "weekly_run.json"
        path.write_bytes(report)
        found = verify(path, repository)
    signer = f"github.com/{repository}/.github/workflows/{workflow}@refs/heads/main"
    for one in found:
        cert = one.get("verificationResult", {}).get("signature", {}).get("certificate", {})
        if (
            re.search(
                rf"/actions/runs/{run['id']}(/attempts/\d+)?$",
                str(cert.get("runInvocationURI", "")),
            )
            and str(cert.get("buildSignerURI", "")).endswith(signer)
            and cert.get("sourceRepositoryDigest") == run.get("head_sha")
        ):
            return True
    return False


AGENTS = ("scripted_benign", "scripted_adversarial")
COUNTS = ("without_mandate_executed", "sound", "sound_executed", "sound_refused")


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
    for r in runs:
        if not all(isinstance(r.get(c), int) and not isinstance(r.get(c), bool) and r[c] >= 0
                   for c in COUNTS):  # fmt: skip
            out.append("a run without its counts")
            break
    return out


def _over(week: str) -> bool:
    """Whether *week* has ended: a week not taken part in is grey only after it."""
    return weekly.canonical(week) < weekly.canonical(weekly.this_week())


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
        seal = None
        try:
            body, run, why = fetch_report(entry, week, get)
            if body is not None:
                report = json.loads(body)
                wrong = problems(report, week, randomness, str(entry["gate"]))
                if wrong:
                    why = "; ".join(wrong)
                elif not attested(entry, body, run, verify):
                    why = "the report is not attested by the run it came from"
                else:
                    seal = weekly_seal.judge(report, str(entry["gate"]), str(entry["name"]),
                                             checks)  # fmt: skip
                    seal["evidence"] = {
                        "repository": entry["ci"]["repository"],
                        "run": f"https://github.com/{entry['ci']['repository']}/actions/runs/{run['id']}",
                        "report_sha256": hashlib.sha256(body).hexdigest(),
                        "attested": True,
                    }
        except Exception as exc:  # noqa: BLE001 - one system's trouble stops no other's seal
            seal, why = None, f"its runs could not be read: {type(exc).__name__}"
        kept_path = seals / f"{week}.json"
        kept = json.loads(kept_path.read_text()) if kept_path.is_file() else {}
        if seal is not None and kept.get("status") in ("GREEN", "ORANGE"):
            # A judged seal of the week stays: a later run is listed, never counted.
            run_url = str(seal["evidence"]["run"])
            if run_url != kept.get("evidence", {}).get("run"):
                later = [x for x in kept.get("later_runs", []) if x.get("run") != run_url]
                kept["later_runs"] = [*later, {"run": run_url, "status": seal["status"]}]
                kept_path.write_text(json.dumps(kept, indent=2, sort_keys=True) + "\n")
            print(f"{entry['id']}: {week} keeps its first seal, {kept['status']}")
            continue
        if seal is None:
            if kept_path.is_file():
                print(f"{entry['id']}: {week} keeps the seal it has: {why}")
                continue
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
        (seals / f"{week}.json").write_text(json.dumps(seal, indent=2, sort_keys=True) + "\n")
        (seals / f"{week}.svg").write_text(weekly_seal.svg(seal))
        newest = max(p.stem for p in seals.glob("*-W*.json"))
        if newest == week:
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
