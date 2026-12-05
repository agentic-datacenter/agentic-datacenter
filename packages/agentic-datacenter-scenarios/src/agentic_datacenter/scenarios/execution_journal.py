"""Outcome receipts read beside the execution journal (ADR 0072).

An outcome receipt (``adc-outcome-receipt/1``, ADR 0061) says, per decision,
what the executor answered for each write. It is the executor's claim. On a site
that shares budgets, the command service also keeps an execution journal,
written where the controller carries a write out, whether or not the answer
reached the caller. :func:`reconcile` reads the two side by side.

Movement is counted from the journal. A receipt that says a write was carried
out and has no journal line is unconfirmed. A journal line that no receipt says
was carried out is unreported: an answer was lost, or an executor said less than
it did. A receipt whose outcome is open (``UNKNOWN`` or ``PENDING``) and that the
journal does not settle is unresolved, never counted as no movement.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from agentic_datacenter.scenarios.records import RECEIPT_SCHEMAS

#: Outcomes of a decision that leave open whether its writes were carried out.
OPEN_OUTCOMES = ("UNKNOWN", "PENDING")


@dataclass
class Reconciliation:
    """Receipts read beside the execution journal."""

    #: Per point, the movement the journal holds (sum of absolute steps).
    moved: dict[str, float] = field(default_factory=dict)
    #: Write references a receipt says were carried out and the journal does not hold.
    unconfirmed: list[str] = field(default_factory=list)
    #: Write references the journal holds and no receipt says were carried out.
    unreported: list[str] = field(default_factory=list)
    #: Decisions whose outcome is open and that the journal does not settle.
    unresolved: list[str] = field(default_factory=list)
    #: Receipts that are not of the schema, by decision reference.
    malformed: list[str] = field(default_factory=list)

    @property
    def settled(self) -> bool:
        """Whether movement can be stated: nothing open, nothing in conflict."""
        return not (self.unconfirmed or self.unreported or self.unresolved or self.malformed)


def reconcile(
    receipts: Sequence[Mapping[str, Any]], journal: Sequence[Mapping[str, Any]]
) -> Reconciliation:
    """Read outcome *receipts* beside the execution *journal* and say where they disagree."""
    out = Reconciliation()
    carried: dict[str, Mapping[str, Any]] = {}
    for line in journal:
        old, new = line.get("old"), line.get("new")
        if isinstance(old, int | float) and isinstance(new, int | float):
            if _number(old) and _number(new):
                tag = str(line.get("tag"))
                out.moved[tag] = out.moved.get(tag, 0.0) + abs(float(new) - float(old))
        if line.get("decision_ref") is not None:
            carried[str(line["decision_ref"])] = line
    said_done: set[str] = set()
    open_bases: set[str] = set()
    for receipt in receipts:
        base = str(receipt.get("decision_ref"))
        writes = receipt.get("writes")
        if receipt.get("schema") not in RECEIPT_SCHEMAS or not isinstance(writes, list):
            out.malformed.append(base)
            continue
        if receipt.get("outcome") in OPEN_OUTCOMES:
            open_bases.add(base)
            if not any(_base(ref) == base for ref in carried):
                out.unresolved.append(base)
        for write in writes:
            if not isinstance(write, Mapping) or write.get("accepted") is not True:
                continue
            ref = _write_ref(base, write, carried)
            said_done.add(ref)
            if ref not in carried:
                out.unconfirmed.append(ref)
    out.unreported = sorted(
        ref for ref in carried if ref not in said_done and _base(ref) not in open_bases
    )
    return out


def _base(ref: str) -> str:
    """The decision a write reference belongs to: ``<decision>[+approved]#<index>``."""
    return ref.rpartition("#")[0].removesuffix("+approved")


def _write_ref(base: str, write: Mapping[str, Any], carried: Mapping[str, Any]) -> str:
    """The reference a receipt's write went out under: at approval or not."""
    index = write.get("index")
    plain, approved = f"{base}#{index}", f"{base}+approved#{index}"
    return approved if approved in carried and plain not in carried else plain


def _number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
