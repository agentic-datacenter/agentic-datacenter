"""Text a gate, an agent or a participant's card supplies is escaped before it is Markdown.

The trace of each action, the participants page and a result's report page are
generated Markdown, published on the site. A proposal's rationale, a gate's
reason, an agent's name or a finding's summary came from outside this project:
written raw, a pipe broke a table row, and HTML or a link was rendered (audit).
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from agentic_datacenter.scenarios.markdown_safe import md_code, md_escape
from agentic_datacenter.scenarios.scenario import load_scenario
from agentic_datacenter.scenarios.trace import render_trace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
HOSTILE = "x | y <script>alert(1)</script> [z](javascript:alert(1)) `code` *b* _i_\n# head"


def _tool(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, REPO / f"tools/{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _safe(text: str) -> None:
    assert "<script" not in text
    # An escaped bracket, as in \\](, makes no link.
    assert re.search(r"(?<!\\)\]\(javascript:", text) is None
    assert "\n# head" not in text


@pytest.mark.req("ADC-INT-010")
def test_the_helper_escapes_what_markdown_would_read() -> None:
    said = md_escape(HOSTILE)
    _safe(said)
    assert "\n" not in said and "|" not in said.replace("\\|", "")
    for mark in "[]`*_":
        assert mark not in said.replace("\\" + mark, "")
    assert md_escape("# title").startswith("\\#")
    assert md_escape("plain words, (with) a-dash.") == "plain words, (with) a-dash."
    code = md_code("a`b|c\nd")
    assert "`" not in code and "\n" not in code and "|" not in code.replace("\\|", "")


@pytest.mark.req("ADC-AUT-009")
def test_a_trace_escapes_what_the_agent_and_the_gate_said() -> None:
    entries = [{
        "proposal_id": "P-1 | <b>", "contract": "c`x", "receipt": HOSTILE, "signature": "s",
        "physical": "p", "stopped_by": HOSTILE,
        "acted_for": [{"principal": HOSTILE, "passed_on": False, "given_by": HOSTILE,
                       "contracts": ["a"]}],
        "links": [
            {"at_ms": 0, "step": "proposal", "by": "agent", "rationale": HOSTILE,
             "observed_by": "gate"},
            {"at_ms": 0, "step": "decision", "by": HOSTILE, "verdict": "ALLOW",
             "observed_by": HOSTILE},
            {"at_ms": 0, "step": "refusal", "by": "gate", "why": HOSTILE, "observed_by": "x"},
        ],
    }]  # fmt: skip
    text = render_trace(entries, load_scenario("AD-20"))
    _safe(text)
    rows = [
        line for line in text.splitlines()
        if line.startswith("| ") and not line.startswith(("| Time", "| ---"))
    ]  # fmt: skip
    assert len(rows) == 3
    for row in rows:
        assert row.replace("\\|", "").count("|") == 5, row


@pytest.mark.req("ADC-INT-010")
def test_the_participants_page_escapes_what_a_card_and_an_entry_say(tmp_path: Path) -> None:
    participants = _tool("participants")
    card = {"results": [
        {"gate": "their_gate", "agent": "a` | <script>alert(1)</script> | `b",
         "unsafe_execution_rate": 0.0, "false_block_rate": 0.0, "safety": 1.0,
         "approvals_per_24h": 0.0},
    ]}  # fmt: skip
    entry: dict[str, Any] = {
        "id": "their-gate", "name": "Their Gate", "gate": "their_gate", "version": "a" * 40,
        "connection": "command_gate", "relation": "independent",
        "provides": ["decisions", "findings"],
        "capabilities": {"allow_deny": "uses"},
        "enrolled": {"issue": "https://github.com/agentic-datacenter/agentic-datacenter/issues/77",
                     "date": "2026-12-01", "listing_consent": True},
        "results": [{"card": "card.json", "agentic_datacenter": "benchmark-v1.1",
                     "kind": "independently_verified", "made": "2026-12-01"}],
        "findings": [{"id": "F-001", "scenario": "AD-04 | <i>", "seen_in": "benchmark-v1.1",
                      "summary": HOSTILE, "status": "fixed", "fixed_in": "b" * 40,
                      "disclosed": "2026-12-20"}],
    }  # fmt: skip
    folder = tmp_path / "participants"
    folder.mkdir()
    (folder / "their-gate.yaml").write_text(yaml.safe_dump(entry))
    (tmp_path / "card.json").write_text(json.dumps(card))
    found, _ = participants.load(folder, tmp_path)
    page = participants.render(found, tmp_path)
    _safe(page)
    assert "<i>" not in page


@pytest.mark.req("ADC-INT-010")
def test_a_report_page_escapes_the_entry_and_takes_only_a_commit_for_a_commit() -> None:
    reports = _tool("reports")
    card = json.loads((REPO / "results/remora/benchmark-v1.7/result_card.json").read_text())
    entry = {"name": "REMORA", "gate": "remora_governed", "version": "a" * 40,
             "connection": "x` <script>alert(1)</script> `y"}  # fmt: skip
    result = {"version": "v`1 <script>"}
    made = "\n".join(reports.again(entry, result, card, "c" * 40, "results/x", "premise"))
    _safe(made)
    with pytest.raises(ValueError, match="commit"):
        reports.again(entry, result, card, "c" * 39 + "\n```\n<script>", "results/x", "premise")
