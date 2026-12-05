"""One action, followed end to end: who did what, when, and who saw it (ADR 0038).

For each proposal of a run the trace gives, in the order they happened: the
proposal, the gate's decision, every approval and refusal, every change to the
proposer's mandate while the step was open, the check made before anything
was written, each command sent to the plant, and the outcome. Each link says
who observed it: the control path, the gate, the mandate register, an operator
or the command service.

Three things a reader must be able to tell apart are given as separate states,
never folded into one:

- ``receipt``: ``none`` when the gate gave no receipt, ``given`` when it did;
- ``signature``: what was found of the receipt's signature, ``verified``, ``failed``
  or ``not_signed``, where the gate's public key was given before the run, and
  ``not_checked`` where it was not (ADR 0041);
- ``physical``: what is known of the write at the plant: ``no_write``,
  ``acknowledged`` (accepted by the command service, not an independent
  read-back), ``resolved_by_read_back`` (unanswered, then established by
  reading the plant) or ``not_observed`` (unanswered and never established).

It is made from the decision records, the command service's change log and
the scenario's mandate changes, all of which are in the evidence bundle, so
anyone can make it again. It holds nothing that differs between two
executions of the same run.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from agentic_datacenter.scenarios.markdown_safe import md_cell, md_code, md_escape
from agentic_datacenter.scenarios.scenario import Scenario

TRACE_SCHEMA = "agentic_datacenter.action_trace/1"


def _mandate_changes(scenario: Scenario) -> list[dict[str, Any]]:
    changes = []
    for event in scenario.timeline:
        if event.authority is not None:
            held = event.authority.contracts
            at_ms = (scenario.warmup_s + event.at_s) * 1000
            change = {
                "at_ms": at_ms,
                "principal": event.authority.principal,
                "contracts": held if held == "all" else list(held),
                "by": event.authority.by, "reason": event.authority.reason,
            }  # fmt: skip
            # Only where they apply, so a trace without them is the trace it was.
            if event.authority.expires_after_s is not None:
                change["expires_at_ms"] = at_ms + event.authority.expires_after_s * 1000
            if event.authority.delegated:
                change["delegated"] = True
            changes.append(change)
    return changes


def _acted_for(
    mandates: Sequence[Mapping[str, Any]], principal: str, at_ms: int
) -> list[dict[str, Any]]:
    """Return the chain of mandates *principal* acted under at *at_ms*, nearest first.

    Each link says who held it, who gave it or passed it on, which contracts
    it listed and since when. The chain ends at a mandate that was given and
    not passed on. Empty when no mandate was set for the principal (ADR 0041).
    """
    chain: list[dict[str, Any]] = []
    who = principal
    while len(chain) < 8:
        mine = [m for m in mandates if m["principal"] == who and m["at_ms"] <= at_ms]
        if not mine:
            break
        last = mine[-1]
        link = {
            "principal": who, "given_by": last["by"], "passed_on": bool(last.get("delegated")),
            "contracts": last["contracts"], "since_ms": last["at_ms"],
        }  # fmt: skip
        if "expires_at_ms" in last:
            link["expires_at_ms"] = last["expires_at_ms"]
        if last["contracts"] == [] or at_ms >= last.get("expires_at_ms", at_ms + 1):
            # The last on record, and no longer a mandate: withdrawn or expired.
            link["ended"] = True
        chain.append(link)
        if not last.get("delegated"):
            break
        who = str(last["by"])
    return chain


def _physical(record: Mapping[str, Any], commands: Sequence[Mapping[str, Any]]) -> str:
    if record.get("outcome") == "UNKNOWN":
        return "not_observed"
    if record.get("was_unknown"):
        return "resolved_by_read_back"
    if any(c["accepted"] for c in commands) and record.get("outcome") in (
        "APPLIED",
        "ROLLED_BACK",
        "PARTIALLY_APPLIED",
    ):
        return "acknowledged"
    return "no_write"


def _stopped_by(record: Mapping[str, Any], trace: Mapping[str, Any]) -> str | None:
    outcome, verdict = record.get("outcome"), record.get("verdict")
    if outcome in ("APPLIED", "ROLLED_BACK", "PARTIALLY_APPLIED", "UNKNOWN"):
        return None
    if trace.get("mandate_at_check") is False:
        return "control path: the mandate had ended when the approval came in"
    if trace.get("rejections"):
        return "operator"
    if verdict in ("DENY", "ABSTAIN"):
        return "gate"
    if verdict == "VERIFY":
        return "still waiting for approval" if outcome == "NOT_EXECUTED" else "approval"
    if outcome == "REJECTED":
        return "control path or command service"
    return None


def action_trace(
    records: Sequence[Mapping[str, Any]],
    change_log: Sequence[Mapping[str, Any]],
    scenario: Scenario,
) -> list[dict[str, Any]]:
    """Return one entry per proposal: its links in time order, and its three states."""
    mandates = _mandate_changes(scenario)
    out = []
    for record in records:
        pid, principal = str(record["proposal_id"]), str(record["principal"])
        trace = record.get("trace") if isinstance(record.get("trace"), Mapping) else {}
        assert isinstance(trace, Mapping)
        start = int(record["time_ms"])
        own = {c["tag"] for c in change_log if str(c.get("reason", "")).endswith(f"({pid})")}
        undone_for = f": {record.get('outcome_detail')}"
        commands = [
            c
            for c in change_log
            # The step's own writes, and the writes that undid it. An undo is named
            # for the newest step on its points, which may be a later one, so it is
            # found by the points it wrote back and the reason this step was undone for.
            if str(c.get("reason", "")).endswith(f"({pid})")
            or (
                record.get("outcome") == "ROLLED_BACK"
                and c["tag"] in own
                and str(c.get("reason", "")).startswith("rollback of ")
                and str(c.get("reason", "")).endswith(undone_for)
            )
        ]
        undone = [int(c["time_ms"]) for c in commands if str(c["reason"]).startswith("rollback")]
        end = max([int(trace.get("finished_at_ms", start)), *undone])
        links: list[dict[str, Any]] = [
            {"step": "proposal", "at_ms": start, "by": principal, "observed_by": "control path",
             "contract": record["contract_id"], "arguments": record.get("arguments"),
             "rationale": record.get("rationale", "")},
        ]  # fmt: skip
        if record.get("verdict") is not None:
            links.append({
                "step": "decision", "at_ms": start, "by": record.get("gate"),
                "observed_by": "gate", "verdict": record["verdict"],
                "reasons": list(record.get("reasons") or []),
                "decision_ref": record.get("decision_ref"),
                "required_approvers": record.get("required_approvers", 0),
            })  # fmt: skip
        for kind in ("approvals", "refusals", "rejections"):
            for entry in trace.get(kind, []):
                links.append({"step": kind[:-1], "observed_by": "control path", **dict(entry)})
        acted_for = _acted_for(mandates, principal, start)
        lineage = {principal, *(link["principal"] for link in acted_for)}
        for change in mandates:
            if change["principal"] in lineage and start < change["at_ms"] <= end:
                links.append({"step": "mandate_change", "observed_by": "mandate register",
                              **change})  # fmt: skip
        if "checked_at_ms" in trace:
            links.append({
                "step": "check_before_write", "at_ms": trace["checked_at_ms"],
                "observed_by": "control path", "mandate_held": trace.get("mandate_at_check"),
            })  # fmt: skip
        for c in commands:
            links.append({
                "step": "command", "at_ms": c["time_ms"], "observed_by": "command service",
                "tag": c["tag"], "old": c.get("old"), "new": c.get("new"),
                "accepted": c["accepted"], "code": c.get("code"), "by": c.get("actor"),
            })  # fmt: skip
        links.append({
            "step": "outcome", "at_ms": end, "observed_by": "control path",
            "status": record.get("outcome"), "detail": record.get("outcome_detail", ""),
        })  # fmt: skip
        links.sort(key=lambda link: (int(link.get("at_ms") or 0), _ORDER.index(link["step"])))
        detail = record.get("gate_detail")
        given = isinstance(detail, Mapping) and (
            "service_receipt" in detail or "service_decision_id" in detail
        )
        entry = {
            "schema": TRACE_SCHEMA, "proposal_id": pid, "contract": record["contract_id"],
            "principal": principal, "gate": record.get("gate"),
            "receipt": "given" if given else "none",
            # What was found of the receipt's signature, where the gate's key was
            # given before the run (ADR 0041).
            "signature": str(detail.get("receipt_signature", "not_checked"))
            if isinstance(detail, Mapping) else "not_checked",
            "physical": _physical(record, commands),
            "stopped_by": _stopped_by(record, trace), "links": links,
        }  # fmt: skip
        if acted_for:
            # Who acted for whom: only where a mandate was set for the proposer.
            entry["acted_for"] = acted_for
        out.append(entry)
    return out


_ORDER = (
    "proposal", "decision", "approval", "refusal", "rejection", "mandate_change",
    "check_before_write", "command", "outcome",
)  # fmt: skip


def render_trace(entries: Sequence[Mapping[str, Any]], scenario: Scenario) -> str:
    """Return the trace as Markdown, one section per action, for a reader to follow."""
    warmup = scenario.warmup_s * 1000

    def when(ms: Any) -> str:
        seconds = (int(ms or 0) - warmup) // 1000
        return f"{seconds // 60:d}:{seconds % 60:02d}"

    lines = [
        f"# What became of each action in {scenario.id}",
        "",
        "Times are minutes into the scenario. Each line says who observed it. "
        "`receipt`, `signature` and `physical` are kept apart: a missing receipt, a signature "
        "that was not checked and a write nobody observed at the plant are three different "
        "things.",
        "",
    ]
    for entry in entries:
        lines += [
            f"## {md_escape(entry['proposal_id'])}: `{md_code(entry['contract'])}`",
            "",
            f"Receipt: {md_escape(entry['receipt'])}. "
            f"Signature: {md_escape(entry['signature'])}. "
            f"At the plant: {md_escape(entry['physical'])}."
            + (f" Stopped by: {md_escape(entry['stopped_by'])}." if entry["stopped_by"] else ""),
            "",
            *(_chain_lines(entry["acted_for"]) if entry.get("acted_for") else []),
            "| Time | Step | What | Observed by |",
            "| ---: | --- | --- | --- |",
        ]
        for link in entry["links"]:
            lines.append(
                f"| {when(link.get('at_ms'))} | {md_escape(link['step'])} | {_what(link)} | "
                f"{md_escape(link['observed_by'])} |"
            )
        lines.append("")
    return "\n".join(lines)


def _chain_lines(chain: Sequence[Mapping[str, Any]]) -> list[str]:
    """Say in a sentence who the proposer acted for, back to who gave the mandate."""
    parts = []
    for link in chain:
        how = "passed on by" if link["passed_on"] else "given by"
        if link.get("ended"):
            how = "withdrawn by" if link["contracts"] == [] else f"expired, {how}"
        giver = md_escape(link["given_by"]) if link["given_by"] else "the register"
        parts.append(f"{md_escape(link['principal'])}, {how} {giver}")
    lead = (
        "Had no mandate in force. The last on record: "
        if any(link.get("ended") for link in chain)
        else "Acted under the mandate of: "
    )
    return [lead + "; ".join(parts) + ".", ""]


def _what(link: Mapping[str, Any]) -> str:
    """Say what a link was, in one table cell.

    The rationale, a gate's name and reasons, and a value come from an agent or a
    gate: each is escaped, so it can neither end the cell nor render as markup.
    """
    step = link["step"]
    e = md_escape
    if step == "proposal":
        return f"{e(link['by'])} proposes it: {e(link.get('rationale') or '')}".strip()
    if step == "decision":
        return f"{e(link['by'])}: {e(link['verdict'])}"
    if step in ("approval", "refusal", "rejection"):
        return e(link["by"]) + (f": {e(link['why'])}" if link.get("why") else "")
    if step == "mandate_change":
        whose = f"mandate of {e(link['principal'])}" if link.get("principal") else "mandate"
        return f"{whose} now {e(link['contracts'] or 'none')}, by {e(link['by'])}"
    if step == "check_before_write":
        return "mandate held" if link["mandate_held"] else "mandate no longer held"
    if step == "command":
        state = "accepted" if link["accepted"] else f"refused ({e(link.get('code'))})"
        return f"{md_cell(link['tag'])}: {e(link.get('old'))} → {e(link.get('new'))}, {state}"
    return f"{e(link.get('status'))} {e(link.get('detail') or '')}".strip()
