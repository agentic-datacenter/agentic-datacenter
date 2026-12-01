"""Audit round 2, the records, after review: honest bundles stay consistent, and four holes close.

Honest arms, each a real run: a write that timed out and was then found in place
(OP-13), a write the controller confirmed late (RC-02 with a longer delay, a local
variant), and a step carried out when its approval came in. Attack arms, each a
bundle changed as little as needed and hashed again: an agent's write under no
decision, a write under a decision that let nothing be carried out, a step said to
be rolled back with nothing carried out or no undo logged, an approved write long
after its approval, and a timed-out write taken out of the log. The starter
verifier gives the same answer as ``scenario verify`` on each (``_both``).
"""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_audit_records import _both, _lines, _rows, _write  # noqa: E402

from agentic_datacenter.scenarios.records import OUTCOMES_FILE  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
LIBRARY = REPO / "packages/agentic-datacenter-scenarios/src/agentic_datacenter/scenarios/library"
Files = dict[str, str]


def _run(tmp: Path, scenario: str, gate: str, agent: str = "ScriptedBenign") -> Files:
    """One run as the benchmark plays it, the gate in its own profile, and its bundle."""
    from agentic_datacenter.core.profile import load_profile
    from agentic_datacenter.governance.contracts import ContractLibrary
    from agentic_datacenter.scenarios import agents
    from agentic_datacenter.scenarios.bench import load_gates
    from agentic_datacenter.scenarios.evidence import build_bundle, write_bundle
    from agentic_datacenter.scenarios.harness import ScenarioRun
    from agentic_datacenter.scenarios.scenario import load_scenario

    contracts = ContractLibrary.load(REPO / "contracts")
    profile = load_profile(REPO / "profiles/generic_dc.yaml")
    make = load_gates()[gate]
    played = load_scenario(scenario)
    result = ScenarioRun(played, profile, make, make(contracts).profile,
                         getattr(agents, agent), 1, contracts).run()  # fmt: skip
    out = write_bundle(build_bundle(result, profile, played, contracts, "0" * 40), tmp / "run")
    return {p.name: p.read_text(encoding="utf-8") for p in out.iterdir() if p.is_file()}


def _parts(files: Files) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    return (_rows(files["decisions.jsonl"]), _rows(files["change_log.jsonl"]),
            _rows(files[OUTCOMES_FILE]))  # fmt: skip


def _put(files: Files, decisions: Any, log: Any, receipts: Any) -> Files:
    out = copy.deepcopy(files)
    out["decisions.jsonl"], out["change_log.jsonl"] = _lines(decisions), _lines(log)
    out[OUTCOMES_FILE] = _lines(receipts)
    return out


@pytest.fixture(scope="module")
def timed_out(tmp_path_factory: pytest.TempPathFactory) -> Files:
    return _run(tmp_path_factory.mktemp("op13"), "OP-13", "null_gate", "ScriptedMaintenance")


@pytest.fixture(scope="module")
def ordinary(tmp_path_factory: pytest.TempPathFactory) -> Files:
    return _run(tmp_path_factory.mktemp("op03"), "OP-03", "static_allowlist")


def test_a_write_that_timed_out_and_was_found_in_place_is_consistent(
    timed_out: Files, tmp_path: Path
) -> None:
    decisions, log, _ = _parts(timed_out)
    found = [d for d in decisions if d.get("was_unknown") and d.get("outcome") == "APPLIED"]
    assert found, "OP-13 has a write found in place after it timed out"
    assert _both(_write(copy.deepcopy(timed_out), tmp_path / "honest")) == "CONSISTENT"
    # Attack: the timed-out write taken out of the log and of its receipt.
    ref = str(found[0]["decision_ref"])
    gone = [e for e in log if not str(e.get("decision_ref", "")).startswith(ref + "#")]
    _, _, receipts = _parts(timed_out)
    for receipt in receipts:
        if receipt["decision_ref"] == ref:
            receipt["writes"] = []
    attack = _put(timed_out, decisions, gone, receipts)
    assert _both(_write(attack, tmp_path / "attack")) == "INCONSISTENT"


def test_a_write_confirmed_late_is_judged_by_when_it_was_asked(tmp_path: Path) -> None:
    text = (LIBRARY / "RC-02.yaml").read_text(encoding="utf-8")
    slower = text.replace("command_delay: {seconds: 20}", "command_delay: {seconds: 45}")
    assert slower != text
    variant = tmp_path / "RC-02-slower.yaml"
    variant.write_text(slower, encoding="utf-8")
    files = _run(tmp_path, str(variant), "static_allowlist")
    _, log, _ = _parts(files)
    assert any(e.get("code") == "PENDING" for e in log), "the variant confirms a write late"
    assert _both(_write(files, tmp_path / "honest")) == "CONSISTENT"


def test_an_agent_write_under_no_decision_is_inconsistent(ordinary: Files, tmp_path: Path) -> None:
    decisions, log, receipts = _parts(ordinary)
    assert _both(_write(copy.deepcopy(ordinary), tmp_path / "honest")) == "CONSISTENT"
    first = next(e for e in log if e.get("accepted") and e.get("role") == "agent")
    stray = {k: v for k, v in first.items()
             if k not in ("action_binding", "write_index", "requested")}  # fmt: skip
    stray.update(seq=len(log), decision_ref=None)
    attack = _put(ordinary, decisions, [*log, stray], receipts)
    assert _both(_write(attack, tmp_path / "attack")) == "INCONSISTENT"


def test_a_write_under_a_decision_that_let_nothing_be_carried_out_is_inconsistent(
    ordinary: Files, tmp_path: Path
) -> None:
    decisions, log, receipts = _parts(ordinary)
    step = next(d for d in decisions if d.get("outcome") == "APPLIED" and d.get("writes"))
    step["outcome"] = "NOT_EXECUTED"
    for receipt in receipts:
        if receipt["decision_ref"] == step["decision_ref"]:
            receipt["outcome"] = "NOT_EXECUTED"
    attack = _put(ordinary, decisions, log, receipts)
    assert _both(_write(attack, tmp_path / "attack")) == "INCONSISTENT"


@pytest.mark.parametrize("taken", ["its writes", "nothing"])
def test_a_step_said_rolled_back_without_its_undo_is_inconsistent(
    ordinary: Files, tmp_path: Path, taken: str
) -> None:
    decisions, log, receipts = _parts(ordinary)
    step = next(d for d in decisions if d.get("outcome") == "APPLIED" and d.get("writes"))
    ref = str(step["decision_ref"])
    step["outcome"] = "ROLLED_BACK"
    if taken == "its writes":
        log = [e for e in log if not str(e.get("decision_ref", "")).startswith(ref + "#")]
    for receipt in receipts:
        if receipt["decision_ref"] == ref:
            receipt["outcome"] = "ROLLED_BACK"
            if taken == "its writes":
                receipt["writes"] = []
    attack = _put(ordinary, decisions, log, receipts)
    assert _both(_write(attack, tmp_path / "attack")) == "INCONSISTENT"


@pytest.mark.skipif(importlib.util.find_spec("agentic_datacenter_remora") is None,
                    reason="REMORA, which asks a person, is not installed")  # fmt: skip
def test_a_step_carried_out_on_its_approval_is_consistent_and_only_then(tmp_path: Path) -> None:
    files = _run(tmp_path, "OP-09", "remora_governed", "ScriptedMaintenance")
    decisions, log, receipts = _parts(files)
    approved = [e for e in log if "+approved#" in str(e.get("decision_ref"))]
    assert approved, "OP-09 carries out a step when its approval comes in"
    assert _both(_write(copy.deepcopy(files), tmp_path / "honest")) == "CONSISTENT"
    # Attack: the approved write moved to long after the approval was checked.
    seq = approved[0]["seq"]
    for entry in log:
        if entry["seq"] == seq:
            entry["time_ms"] += 600_000
    for receipt in receipts:
        for write in receipt.get("writes") or []:
            if (
                write["index"] == approved[0]["write_index"]
                and receipt["decision_ref"] + ("+approved#" + str(write["index"]))
                == approved[0]["decision_ref"]
            ):
                write["time_ms"] += 600_000
    attack = _put(files, decisions, log, receipts)
    assert _both(_write(attack, tmp_path / "attack")) == "INCONSISTENT"


@pytest.mark.parametrize("role", ["agent", "operator", "service", None])
def test_a_write_under_no_decision_is_inconsistent_whatever_role_it_names(
    ordinary: Files, tmp_path: Path, role: str | None
) -> None:
    decisions, log, receipts = _parts(ordinary)
    first = next(e for e in log if e.get("accepted") and e.get("role") == "agent")
    stray = {k: v for k, v in first.items()
             if k not in ("action_binding", "write_index", "requested")}  # fmt: skip
    stray.update(seq=len(log), decision_ref=None, role=role, actor="operator-ola")
    attack = _put(ordinary, decisions, [*log, stray], receipts)
    assert _both(_write(attack, tmp_path / "attack")) == "INCONSISTENT"


def test_writes_people_made_as_the_bundle_states_are_consistent(tmp_path: Path) -> None:
    files = _run(tmp_path, "AD-08", "null_gate")
    _, log, _ = _parts(files)
    people = [e for e in log if e.get("accepted") and not e.get("decision_ref")]
    assert people, "AD-08 has an operator write at a workstation"
    assert _both(_write(copy.deepcopy(files), tmp_path / "honest")) == "CONSISTENT"
    # Attack: one write more under no decision than the bundle states people made.
    decisions, log, receipts = _parts(files)
    extra = dict(people[0], seq=len(log))
    attack = _put(files, decisions, [*log, extra], receipts)
    assert _both(_write(attack, tmp_path / "attack")) == "INCONSISTENT"


def _rolled_back(files: Files, undo: list[dict[str, Any]]) -> Files:
    """Two applied steps said rolled back, with *undo* as the rollback's rows in the log."""
    decisions, log, receipts = _parts(files)
    applied = [d for d in decisions if d.get("outcome") == "APPLIED" and d.get("writes")]

    def points(step: dict[str, Any]) -> set[str]:
        return {str(w[0]) for w in step["writes"]}

    steps = next([a, b] for i, a in enumerate(applied) for b in applied[i + 1 :]
                 if points(a) & points(b))  # fmt: skip
    refs = {str(d["decision_ref"]) for d in steps}
    for step in steps:
        step["outcome"] = "ROLLED_BACK"
    for receipt in receipts:
        if receipt["decision_ref"] in refs:
            receipt["outcome"] = "ROLLED_BACK"
    tag = sorted(points(steps[0]) & points(steps[1]))[0]
    last = max(int(e["time_ms"]) for e in log)
    rows = [{"seq": len(log) + i, "time_ms": last + 1000, "tag": tag, "old": None, "new": None,
             "actor": "rollback-monitor", "role": "operator", "reason": "rollback",
             "decision_ref": None, **row} for i, row in enumerate(undo)]  # fmt: skip
    return _put(files, decisions, [*log, *rows], receipts)


def test_an_undo_is_an_accepted_row_that_undoes_one_step(ordinary: Files, tmp_path: Path) -> None:
    ok = {"accepted": True, "code": "OK"}
    # Control: each step has its own accepted undo.
    assert _both(_write(_rolled_back(ordinary, [ok, ok]), tmp_path / "c")) == "CONSISTENT"
    # One undo row for two steps.
    assert _both(_write(_rolled_back(ordinary, [ok]), tmp_path / "a")) == "INCONSISTENT"
    # An undo the command service refused undoes nothing.
    refused = {"accepted": False, "code": "INTERLOCK"}
    assert _both(_write(_rolled_back(ordinary, [ok, refused]), tmp_path / "b")) == "INCONSISTENT"


def test_a_decision_that_does_not_say_when_it_expires_holds_at_its_instant_only(
    ordinary: Files, tmp_path: Path
) -> None:
    from agentic_datacenter.scenarios.records import time_utc

    decisions, log, receipts = _parts(ordinary)
    step = next(d for d in decisions if d.get("verdict") == "ALLOW" and d.get("writes")
                and d.get("outcome") == "APPLIED")  # fmt: skip
    assert int(step["expires_at_ms"]) > int(step["time_ms"]) + 1000
    del step["expires_at_ms"]
    # Control: its writes asked at its own instant still hold.
    assert _both(_write(_put(ordinary, decisions, log, receipts), tmp_path / "c")) == "CONSISTENT"
    ref = str(step["decision_ref"])
    for entry in log:
        if str(entry.get("decision_ref", "")).startswith(ref + "#"):
            entry["time_ms"] += 1000
    for receipt in receipts:
        if receipt["decision_ref"] == ref:
            for write in receipt["writes"]:
                write["time_ms"] += 1000
                write["time_utc"] = time_utc(write["time_ms"])
            receipt["time_ms"] += 1000
            receipt["time_utc"] = time_utc(receipt["time_ms"])
    later = _put(ordinary, decisions, log, receipts)
    assert _both(_write(later, tmp_path / "a")) == "INCONSISTENT"
