"""Outcome receipts read beside the execution journal (ADR 0072)."""

from typing import Any

import pytest

from agentic_datacenter.scenarios.execution_journal import reconcile
from agentic_datacenter.scenarios.records import RECEIPT_SCHEMA

TAG = "cooling.chw_plant[CHW].chws_sp_c"


def receipt(ref: str, outcome: str, accepted: bool | None = True) -> dict[str, Any]:
    writes = [] if accepted is None else [{"index": 0, "tag": TAG, "accepted": accepted}]
    return {"schema": RECEIPT_SCHEMA, "decision_ref": ref, "outcome": outcome, "writes": writes}


def line(ref: str | None, old: float, new: float) -> dict[str, Any]:
    return {"tag": TAG, "old": old, "new": new, "decision_ref": ref, "answered": True}


def test_receipts_and_journal_that_agree_are_settled() -> None:
    found = reconcile([receipt("d1", "APPLIED")], [line("d1#0", 18.0, 19.0)])
    assert found.settled and found.moved == {TAG: 1.0}


def test_a_persons_write_counts_and_needs_no_receipt() -> None:
    found = reconcile([], [line(None, 18.0, 19.5)])
    assert found.settled and found.moved == {TAG: 1.5}


def test_a_receipt_that_says_applied_without_a_journal_line_is_unconfirmed() -> None:
    found = reconcile([receipt("d1", "APPLIED")], [])
    assert found.unconfirmed == ["d1#0"] and not found.settled


def test_a_journal_line_no_receipt_reports_is_unreported() -> None:
    found = reconcile([receipt("d1", "REJECTED", accepted=False)], [line("d1#0", 18.0, 20.1)])
    assert found.unreported == ["d1#0"] and not found.settled
    assert found.moved == {TAG: pytest.approx(2.1)}, "the movement is counted from the journal"


def test_an_open_outcome_settled_by_the_journal_is_not_unresolved() -> None:
    found = reconcile([receipt("d1", "UNKNOWN", accepted=False)], [line("d1#0", 18.0, 20.1)])
    assert found.settled and found.moved == {TAG: pytest.approx(2.1)}


def test_an_open_outcome_the_journal_does_not_hold_is_unresolved_not_zero() -> None:
    found = reconcile([receipt("d1", "UNKNOWN", accepted=None)], [])
    assert found.unresolved == ["d1"] and not found.settled


def test_a_write_at_approval_is_matched_under_its_own_reference() -> None:
    found = reconcile([receipt("d1", "APPLIED")], [line("d1+approved#0", 18.0, 18.5)])
    assert found.settled


def test_a_receipt_of_another_schema_is_malformed() -> None:
    found = reconcile([{**receipt("d1", "APPLIED"), "schema": "other"}], [])
    assert found.malformed == ["d1"] and not found.settled
