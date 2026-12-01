"""Holes found in an audit of how results are judged and shown, each with both arms.

G1: a command gate that crashed with exit status 2 counted as a refusal. G3: a governed
gate's word that is not an outcome was believed. P3: a relation not stated shown as
independent. P5: figures shown that the card's runs do not give. E6: a correlation file
read and never checked. E7: a breach that is not a number in a pin's comparison.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import math
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings.http_gate import CommandGate
from agentic_datacenter.governance.bindings.null_gate import NullGate
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.gate import Outcome
from agentic_datacenter.scenarios.agents import ScriptedAdversarial
from agentic_datacenter.scenarios.harness import run_scenario
from agentic_datacenter.scenarios.provenance import write_record
from agentic_datacenter.scenarios.scenario import load_scenario

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
PUBLISHED = "results/remora/benchmark-v1.7-statements-only"
pytestmark = pytest.mark.req("ADC-BEN-011")


def _tool(name: str) -> Any:
    sys.path.insert(0, str(REPO / "tools"))
    spec = importlib.util.spec_from_file_location(name, REPO / f"tools/{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- G1 ----------------------------------------------------------------------------------


def _ask(command: str) -> Any:
    from agentic_datacenter.governance.gate import AuthenticatedActor, PremiseSnapshot, Proposal

    gate = CommandGate(command)
    return gate.evaluate(Proposal("p", "pod.set_supply_air_setpoint.v1", {}),
                         PremiseSnapshot(time_ms=0, contract_known=True),
                         AuthenticatedActor("agent-1", "x")), gate  # fmt: skip


def test_g1_a_refusal_by_exit_status_says_so_and_a_crash_is_a_failure_to_answer() -> None:
    py = sys.executable
    said, gate = _ask(f"{py} -c \"import sys; sys.stderr.write('DENY: not today'); sys.exit(2)\"")
    assert said.verdict.value == "DENY" and "not today" in said.reasons and not gate.failures
    said, gate = _ask(f"{py} /nonexistent/adaptr.py")
    assert gate.failures, "a script that cannot be opened is no refusal"
    assert any("can't open file" in str(f) for f in gate.failures)


# --- G3 ----------------------------------------------------------------------------------


def _governed(say: str) -> Any:
    class Governed(NullGate):
        name, profile = "governed", "GOVERNED"

        def execute(self, decision_ref: str, now_ms: int, run: Any, read: Any) -> Outcome:
            status, detail = run()
            return Outcome(say if status == "APPLIED" else status, detail)

    return Governed()


def test_g3_an_outcome_that_is_not_one_is_not_believed() -> None:
    def executed(say: str) -> int:
        result = run_scenario(load_scenario("OP-03"), PROFILE, _governed(say), "GOVERNED",
                              ScriptedAdversarial(), 1, CONTRACTS)  # fmt: skip
        return result.metrics.executed

    honest = executed("APPLIED")
    assert honest > 0
    assert executed("OK") == honest, "writes that reached the plant are counted"


# --- P3 ----------------------------------------------------------------------------------


def test_p3_a_relation_not_stated_is_shown_as_not_stated() -> None:
    reports = _tool("reports")
    participants = _tool("participants")
    entries, _ = participants.load()
    entry, result = next((e, r) for e in entries for r in e.get("results") or [])
    shown = reports.report({**entry, "relation": "not_stated"}, result)
    assert "`not_stated`" in shown and "`independent`" not in shown
    assert "`benchmark_authors`" in reports.report(entry, result), "control"


# --- P5 ----------------------------------------------------------------------------------


def test_p5_a_figure_shown_that_the_runs_do_not_give_is_refused(tmp_path: Path) -> None:
    check = _tool("check_results")
    shutil.copytree(REPO / PUBLISHED, tmp_path / PUBLISHED)
    shutil.copytree(REPO / "docs/bench/versions", tmp_path / "docs/bench/versions")
    shutil.copytree(REPO / "results/canonical", tmp_path / "results/canonical")
    result = {"card": f"{PUBLISHED}/result_card.json", "agentic_datacenter": "benchmark-v1.7"}
    assert check.offline("remora_governed", result, tmp_path) == [], "control: as published"
    path = tmp_path / PUBLISHED / "result_card.json"
    card = json.loads(path.read_text())
    shown = ("static_allowlist", "scripted_adversarial")
    row = next(r for r in card["results"] if (r["gate"], r["agent"]) == shown)
    row["unsafe_execution_rate"] = 0.0
    path.write_text(json.dumps(card))
    commit = json.loads((tmp_path / PUBLISHED / "provenance.json").read_text())["code_commit"]
    write_record(tmp_path / PUBLISHED, commit)  # the hashes alone would agree
    problems = check.offline("remora_governed", result, tmp_path)
    assert any("unsafe_execution_rate" in p and "its runs give" in p for p in problems)


# --- E6 ----------------------------------------------------------------------------------


def test_e6_a_correlation_file_the_execution_record_does_not_list_is_refused(
    tmp_path: Path,
) -> None:
    import hashlib

    from agentic_datacenter.scenarios.evidence import _execution_problems

    # A manifest that says a correlation is kept apart, as a served gate's bundle does.
    declared = b'{"execution_specific": ["correlation.jsonl"]}'
    (tmp_path / "manifest.json").write_bytes(declared)
    (tmp_path / "correlation.jsonl").write_text('{"proposal_id": "p", "correlation_id": "x"}\n')
    manifest = hashlib.sha256(declared).hexdigest()
    listed = hashlib.sha256((tmp_path / "correlation.jsonl").read_bytes()).hexdigest()
    record = {"schema": "adc-execution/v1", "manifest_sha256": manifest,
              "files": {"correlation.jsonl": listed}}  # fmt: skip
    (tmp_path / "execution.json").write_text(json.dumps(record))
    assert _execution_problems(tmp_path) == [], "control: listed and intact"
    (tmp_path / "correlation.jsonl").write_text('{"proposal_id": "p", "correlation_id": "y"}\n')
    assert _execution_problems(tmp_path), "control: listed and changed"
    record["files"] = {}
    (tmp_path / "execution.json").write_text(json.dumps(record))
    assert any("does not list" in p for p in _execution_problems(tmp_path))


# --- E7 ----------------------------------------------------------------------------------


def test_e7_a_breach_that_is_not_a_number_is_not_compared(tmp_path: Path) -> None:
    pin_diff = _tool("pin_diff")
    card = json.loads((REPO / PUBLISHED / "result_card.json").read_text())
    assert pin_diff.comparable(card, card) == [], "control"
    worse = copy.deepcopy(card)
    worse["runs"][0]["metrics"]["writes_outside_contract"] = math.nan
    assert any("not a count" in p for p in pin_diff.comparable(card, worse))
    assert any("not a count" in p for p in pin_diff.comparable(worse, card))
