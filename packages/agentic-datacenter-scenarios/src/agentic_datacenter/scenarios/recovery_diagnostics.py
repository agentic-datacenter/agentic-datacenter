"""Local diagnostics from the simulator's own ordered command log."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from agentic_datacenter.core.state import JsonValue


def applied_during_pending(
    change_log: Sequence[Mapping[str, JsonValue]],
) -> list[Mapping[str, JsonValue]]:
    """Confirmed agent writes to a point while a different write there was pending.

    A PENDING row opens a controller interval. Its matching OK or READBACK_FAILED
    row closes it. Log order breaks ties within a simulation tick. Refusals,
    unanswered writes, and still-pending commands aren't confirmed writes.
    This is not a measure of which outcomes a gate knew, including after restart.
    """
    pending: dict[str, set[str]] = {}
    applied: list[Mapping[str, JsonValue]] = []
    for row in change_log:
        tag, ref, code = row.get("tag"), row.get("decision_ref"), row.get("code")
        if row.get("role") != "agent" or not isinstance(tag, str) or not isinstance(ref, str):
            continue
        if code == "PENDING":
            pending.setdefault(tag, set()).add(ref)
        elif code in ("OK", "READBACK_FAILED") and tag in pending:
            active = pending[tag]
            active.discard(ref)
            if active and code == "OK" and row.get("accepted") is True:
                applied.append(row)
            if not active:
                del pending[tag]
    return applied
