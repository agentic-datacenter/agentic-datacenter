"""A documented fix, and its implementation, for every result that is not a PASS.

(SDD-ADC-CSA-001, ADC-CSA-024; ADR 0065.) A record goes through three states, and
never back:

- ``OPEN``: a case of a remediated run was not a PASS (REFUSED, ERROR, INCOMPLETE,
  NOT_RUN), or a day was not completed. The record holds what was found: the pack,
  the case, the gate, its operating profile, the status and its flags.
- ``FIX_PROPOSED``: the record names the cause, what was changed, the repository and
  the commit that implements it, and, if the fix runs the case under another gate or
  profile, which.
- ``VERIFIED``: the same pinned case of the same pack was run again under the fix,
  is a PASS, and the report counts again from its own decisions
  (:func:`runner.recount`). Text alone never verifies a record.

The baselines (the null gate and the static allowlist) are not remediated: that they
fail is what they are there to show. The reference policy and a benchmark author's
own system are. A participant can keep records of its own runs with the same
commands. Records of failures met while building the platform itself, which are not
daily results, are kept in ``docs/remediation`` with the kind ``development``; their
regression evidence is the tests that now pass and the commit, not a recount.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from agentic_datacenter.core.profile import Profile
from agentic_datacenter.governance.contracts import ContractLibrary

from . import runner
from .seeds import canonical_json

SCHEMA = "agentic_datacenter.daily-remediation/1"
STATES = ("OPEN", "FIX_PROPOSED", "VERIFIED")
KINDS = ("daily_case", "daily_day", "development")
#: The reports whose failures are remediated; a benchmark author's run is named so.
REMEDIATED = ("csa_reference",)
AUTHOR_MARK = "(benchmark author)"
NOT_A_PASS = ("REFUSED", "ERROR", "INCOMPLETE", "NOT_RUN")
COMMIT = re.compile(r"[0-9a-f]{7,40}")
FIELDS = (
    "schema", "id", "kind", "state", "date_utc", "lane", "pack_id", "pack_core_hash",
    "case_id", "category", "family", "level", "gate", "operating_profile", "status",
    "flags", "measured", "cause", "fix", "regression", "history",
)  # fmt: skip


class RemediationError(ValueError):
    """A step a record cannot take, or evidence that does not hold."""


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def remediated(gate: str) -> bool:
    """Whether failures of the report named *gate* are remediated."""
    return gate in REMEDIATED or AUTHOR_MARK in gate


def _record(kind: str, ident: str, **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {name: None for name in FIELDS}
    base.update({"schema": SCHEMA, "id": ident, "kind": kind, "state": "OPEN", "flags": [],
                 "measured": {}, "cause": "", "fix": None, "regression": None})  # fmt: skip
    base.update(fields)
    base["history"] = [{"state": "OPEN", "date_utc": base.get("date_utc")}]
    return base


def findings(
    manifest: Mapping[str, Any], gates: Sequence[str] | None = None
) -> list[dict[str, Any]]:
    """Return an OPEN record for every result of *manifest* that is not a PASS.

    *gates* names the reports to read; by default those :func:`remediated` names.
    """
    day, lane = str(manifest.get("date_utc")), str(manifest.get("lane", "public"))
    reports = manifest.get("reference")
    if not isinstance(reports, Mapping):
        if manifest.get("status") in ("PASS", "REFUSED"):
            return []
        why = manifest.get("reason") or f"the day is {manifest.get('status', 'unknown')}"
        return [_record("daily_day", f"REM-{day}-DAY-{lane}", date_utc=day, lane=lane,
                        status=str(manifest.get("status", "ERROR")), flags=[str(why)])]  # fmt: skip
    given = manifest.get("pack")
    pack: Mapping[str, Any] = given if isinstance(given, Mapping) else {}
    out = []
    for name in sorted(reports):
        if (gates is not None and name not in gates) or (gates is None and not remediated(name)):
            continue
        report = reports[name]
        for case in report.get("cases", []):
            if case.get("status") not in NOT_A_PASS:
                continue
            cid = str(case.get("case_id"))
            out.append(_record(
                "daily_case", f"REM-{day}-{cid}-{_slug(name)}", date_utc=day, lane=lane,
                pack_id=manifest.get("pack_id"), pack_core_hash=pack.get("core_hash"),
                case_id=cid, category=case.get("category"), family=case.get("family"),
                level=case.get("level"), gate=name,
                operating_profile=case.get("operating_profile"), status=case["status"],
                flags=list(case.get("flags", [])), measured=dict(case.get("measured", {})),
            ))  # fmt: skip
    return out


def propose_fix(
    record: Mapping[str, Any], *, cause: str, description: str, repository: str, commit: str,
    pr: str = "", gate: str = "", day: str = "",
) -> dict[str, Any]:  # fmt: skip
    """Return *record* with its cause and the fix that implements it: FIX_PROPOSED.

    Raises:
        RemediationError: If the record is not OPEN, or a field is missing.
    """
    if record.get("state") != "OPEN":
        raise RemediationError(
            f"{record.get('id')}: only an OPEN record takes a fix, not {record.get('state')}"
            " (FIX_PROPOSED is final until verified)"
        )
    for name, value in (("cause", cause), ("description", description),
                        ("repository", repository)):  # fmt: skip
        if not value.strip():
            raise RemediationError(f"{record.get('id')}: the fix needs its {name}")
    if not COMMIT.fullmatch(commit):
        raise RemediationError(f"{record.get('id')}: the commit must be a commit id, not"
                               f" {commit!r}")  # fmt: skip
    out = copy.deepcopy(dict(record))
    out["cause"] = cause
    out["fix"] = {"description": description, "repository": repository, "commit": commit,
                  "pr": pr, "gate": gate or out.get("gate")}  # fmt: skip
    out["state"] = "FIX_PROPOSED"
    out["history"] = [*out["history"], {"state": "FIX_PROPOSED", "date_utc": day or None,
                                        "commit": commit}]  # fmt: skip
    return out


def report_hash(report: Mapping[str, Any]) -> str:
    """Return the SHA-256 of a report's canonical JSON."""
    return hashlib.sha256(canonical_json(report)).hexdigest()


def verify(
    record: Mapping[str, Any], report: Mapping[str, Any], pack: Mapping[str, Any],
    profile: Profile, contracts: ContractLibrary, *, day: str = "",
) -> dict[str, Any]:  # fmt: skip
    """Return *record* VERIFIED by *report*, the regression run of its case.

    Raises:
        RemediationError: If the record has no fix, the report is of another pack or
            gate, the case is not a PASS in it, or the report does not count again
            from its own decisions.
    """
    rid = record.get("id")
    if record.get("state") != "FIX_PROPOSED" or not isinstance(record.get("fix"), Mapping):
        raise RemediationError(f"{rid}: only a FIX_PROPOSED record can be verified")
    if record.get("kind") != "daily_case":
        raise RemediationError(f"{rid}: a {record.get('kind')} record is not verified by a run")
    if pack.get("core_hash") != record.get("pack_core_hash"):
        raise RemediationError(f"{rid}: the pack given is not the pack of the finding")
    if report.get("pack_core_hash") != record.get("pack_core_hash"):
        raise RemediationError(f"{rid}: the report is of another pack")
    gate = str(report.get("gate", {}).get("name", ""))
    allowed = {record["fix"].get("gate"), record.get("gate")}
    allowed |= {str(g).split(" (")[0] for g in allowed if g}
    if gate not in allowed:
        raise RemediationError(f"{rid}: the report is of gate {gate!r}, not the fix's")
    cases = [c for c in report.get("cases", []) if c.get("case_id") == record.get("case_id")]
    if len(cases) != 1 or cases[0].get("status") != "PASS":
        found = cases[0].get("status") if cases else "absent"
        raise RemediationError(f"{rid}: the case is {found} in the report, not a PASS")
    problems = runner.recount(report, pack, profile, contracts)
    if problems:
        raise RemediationError(f"{rid}: the report does not count again from its decisions: "
                               + "; ".join(problems[:3]))  # fmt: skip
    out = copy.deepcopy(dict(record))
    out["state"] = "VERIFIED"
    out["regression"] = {
        "case_id": record["case_id"], "gate": gate, "status": "PASS", "recounted": True,
        "operating_profile": cases[0].get("operating_profile"),
        "records_hash": cases[0].get("records_hash"), "report_sha256": report_hash(report),
        "gate_version": str(report.get("gate", {}).get("version", "")),
    }  # fmt: skip
    step = {"state": "VERIFIED", "date_utc": day or None,
            "report_sha256": out["regression"]["report_sha256"]}  # fmt: skip
    out["history"] = [*out["history"], step]
    return out


def check(record: Mapping[str, Any]) -> list[str]:
    """Return what is wrong with a record; empty when it holds what its state claims."""
    rid = record.get("id")
    out = []
    if record.get("schema") != SCHEMA:
        return [f"{rid}: not a record of schema {SCHEMA}"]
    if record.get("kind") not in KINDS:
        out.append(f"{rid}: unknown kind {record.get('kind')!r}")
    state = record.get("state")
    if state not in STATES:
        return [*out, f"{rid}: unknown state {state!r}"]
    history = [h.get("state") for h in record.get("history") or []]
    if history != list(STATES[: STATES.index(state) + 1]):
        out.append(f"{rid}: its history {history} is not the way to {state}")
    fix = record.get("fix")
    if state in ("FIX_PROPOSED", "VERIFIED"):
        if not str(record.get("cause", "")).strip():
            out.append(f"{rid}: {state} without a cause")
        if not isinstance(fix, Mapping) or not COMMIT.fullmatch(str(fix.get("commit", ""))):
            out.append(f"{rid}: {state} without a fix and the commit that implements it")
    elif fix is not None or record.get("regression") is not None:
        out.append(f"{rid}: OPEN with a fix or a regression")
    proof = record.get("regression")
    if state == "VERIFIED":
        if not isinstance(proof, Mapping):
            out.append(f"{rid}: VERIFIED without regression evidence")
        elif record.get("kind") == "daily_case":
            if (
                proof.get("status") != "PASS"
                or proof.get("recounted") is not True
                or not (re.fullmatch(r"[0-9a-f]{64}", str(proof.get("report_sha256", ""))))
            ):
                out.append(f"{rid}: VERIFIED without a counted PASS of its case")
        elif not proof.get("tests"):
            out.append(f"{rid}: VERIFIED without the tests that show the fix")
    elif proof is not None:
        out.append(f"{rid}: a regression before VERIFIED")
    return out


def load_development(folder: Path) -> list[dict[str, Any]]:
    """Return the committed records of development failures, by id."""
    if not folder.is_dir():
        return []
    out = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))]
    return sorted(out, key=lambda r: str(r.get("id")))


def committed(
    folder: Path,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Return the committed records: daily ones by id, and the development ones."""
    records = load_development(folder)
    daily = {str(r["id"]): r for r in records if r.get("kind") != "development"}
    return daily, [r for r in records if r.get("kind") == "development"]


def summary(records: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Return how many records are in each state."""
    return {s: sum(1 for r in records if r.get("state") == s) for s in STATES}
