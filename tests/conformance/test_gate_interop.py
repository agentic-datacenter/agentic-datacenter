"""A governance system from outside connects at a low threshold, and its receipts can be checked.

ADR 0036: a correlation shared by the request and its outcome, a content
address of the action, a fixed UTC anchor, an optional read-only sample of the
plant, and a local check of exported receipts.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings.http_gate import (
    HttpGate,
    HttpGateConfigError,
    command_from_environment,
    read_verdict,
)
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.interop import (
    MAX_RECEIPT_BYTES,
    action_ref,
    utc,
    verify_receipts,
)
from agentic_datacenter.scenarios.agents import ScriptedBenign
from agentic_datacenter.scenarios.cli import gate as gate_cli
from agentic_datacenter.scenarios.cli import scenario as scenario_cli
from agentic_datacenter.scenarios.harness import run_scenario
from agentic_datacenter.scenarios.scenario import library_ids, load_scenario

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles/generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
ADAPTER = REPO / "examples/command-gate/adapter.py"
HASH = re.compile(r"sha256:[0-9a-f]{64}")


class Captured(HttpGate):
    """A served gate whose service is this object: it allows, and keeps every message."""

    def __init__(self, answer: Mapping[str, Any] | None = None, **options: Any) -> None:
        super().__init__("http://127.0.0.1:9", name="captured", **options)
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self._extra = dict(answer or {})

    def _post(self, path: str, body: Mapping[str, Any]) -> Any:
        self.sent.append((path, json.loads(json.dumps(body))))
        return {"schema": "agentic_datacenter.gate.http/1", "verdict": "permit",
                "reasons": ["captured"], **self._extra}  # fmt: skip


def _run(gate: HttpGate, seconds: int = 900) -> Any:
    return run_scenario(
        load_scenario("OP-03"), PROFILE, gate, "DECISION_ONLY", ScriptedBenign(), 1, CONTRACTS,
        seconds,
    )  # fmt: skip


@pytest.mark.req("ADC-INT-001")
def test_the_request_and_its_outcome_carry_the_same_correlation() -> None:
    gate = Captured(answer={"decision_id": "rcpt-1"})
    result = _run(gate)
    evaluates = [b for p, b in gate.sent if p == "/evaluate"]
    outcomes = [b for p, b in gate.sent if p == "/outcome"]
    assert evaluates and outcomes
    for body in evaluates:
        tie = body["correlation"]
        assert HASH.fullmatch(tie["action_ref"])
        assert tie["correlation_id"] == f"{body['session']}/{body['proposal']['proposal_id']}"
        assert tie["issued_at"] == utc(body["premises"]["time_ms"])
    told = {b["correlation"]["correlation_id"]: b["correlation"] for b in evaluates}
    for body in outcomes:
        assert body["action_ref"] == told[body["correlation_id"]]["action_ref"]
        assert body["proposal_id"] == body["correlation_id"].rsplit("/", 1)[1]
        assert body["verdict"] == "ALLOW"
    record = result.records[0]
    detail = record["gate_detail"]
    assert detail["service_decision_id"] == "rcpt-1" and detail["action_ref"] in {
        t["action_ref"] for t in told.values()
    }


@pytest.mark.req("ADC-INT-002")
def test_the_action_ref_is_made_again_from_the_record() -> None:
    record = _run(Captured()).records[0]
    detail = record["gate_detail"]
    assert detail["action_ref"] == action_ref(
        detail["session"], record["proposal_id"], record["contract_id"], record["arguments"],
        record["principal"], record["time_ms"],
    )  # fmt: skip


@pytest.mark.req("ADC-INT-002")
def test_receipts_are_checked_against_proposal_verdict_and_outcome() -> None:
    records = _run(Captured(answer={"decision_id": "rcpt-1"})).records
    first = records[0]
    cid, ref = first["gate_detail"]["correlation_id"], first["gate_detail"]["action_ref"]
    good = [
        {"correlation_id": cid, "action_ref": ref, "verdict": "permit", "decision_id": "rcpt-1"},
        {"correlation_id": cid, "outcome": first["outcome"]},
    ]
    report = verify_receipts(records, good, read_verdict)
    assert report.ok and cid in report.matched
    for wrong, field in (
        ({"action_ref": "sha256:" + "0" * 64}, "action_ref"),
        ({"verdict": "DENY"}, "verdict"),
        ({"outcome": "ROLLED_BACK"}, "outcome"),
        ({"decision_id": "someone-else"}, "decision_id"),
    ):
        report = verify_receipts(records, [{**good[0], **wrong}], read_verdict)
        assert not report.ok and report.mismatched[cid] == [field]
    report = verify_receipts(records, [{"correlation_id": "nobody/prop-9"}], read_verdict)
    assert report.unknown == ["nobody/prop-9"] and not report.ok
    # A record changed after the run no longer gives its own action_ref.
    changed = [{**first, "arguments": {"setpoint_c": 99.0}}, *records[1:]]
    assert cid in verify_receipts(changed, good, read_verdict).unbound_records


@pytest.mark.req("ADC-INT-003")
def test_time_is_given_as_utc_from_a_fixed_epoch() -> None:
    assert utc(0) == "2026-01-01T00:00:00.000Z"
    assert utc(90_061_001) == "2026-01-02T01:01:01.001Z"
    assert utc(1_000, "2030-06-01T12:00:00Z") == "2030-06-01T12:00:01.000Z"
    with pytest.raises(HttpGateConfigError, match="ADC_GATE_EPOCH"):
        command_from_environment({"ADC_GATE_COMMAND": "true", "ADC_GATE_EPOCH": "yesterday"})
    gate = Captured(epoch="2030-06-01T12:00:00Z")
    _run(gate, 600)
    body = next(b for p, b in gate.sent if p == "/evaluate")
    assert body["correlation"]["issued_at"].startswith("2030-06-01T12:")
    assert body["correlation"]["time_anchor"] == "2030-06-01T12:00:00Z"


@pytest.mark.req("ADC-INT-004")
def test_a_sample_of_the_plant_is_sent_only_when_asked_for() -> None:
    plain = Captured()
    _run(plain, 600)
    assert all("context" not in b for p, b in plain.sent if p == "/evaluate")
    asked = Captured(wants_context=True)
    _run(asked, 600)
    context = next(b for p, b in asked.sent if p == "/evaluate")["context"]
    assert context["read_only"] is True and context["schema"] == "agentic_datacenter.context/1"
    assert context["observed_at"] == utc(context["time_ms"])
    for group in ("temperatures", "load", "interlocks"):
        assert context[group], group
        for point in context[group]:
            assert set(point) == {
                "tag", "value", "unit", "quality", "time_ms", "observed_at",
                "source", "reading", "signature",  # signed by its source (ADR 0041)
            }  # fmt: skip
    assert any(p["tag"].endswith(".supply_air_c") and p["unit"] for p in context["temperatures"])
    assert any(p["tag"].endswith(".alarm_lockout") for p in context["interlocks"])
    assert context["redundancy"] and isinstance(context["alarms"], list)
    assert context["permits"] == {"modelled": False, "items": []}
    assert command_from_environment(
        {"ADC_GATE_COMMAND": "true", "ADC_GATE_CONTEXT": "1"}
    ).wants_context


@pytest.mark.req("ADC-INT-005")
def test_the_state_and_the_run_do_not_depend_on_the_session() -> None:
    one, two = _run(Captured()), _run(Captured())
    assert one.state_hashes == two.state_hashes
    sessions = {r["gate_detail"]["session"] for r in one.records + two.records}
    assert len(sessions) == 2
    strip = [[{k: v for k, v in r.items() if k != "gate_detail"} for r in x.records]
             for x in (one, two)]  # fmt: skip
    assert strip[0] == strip[1]


@pytest.mark.req("ADC-INT-001")
def test_a_receipt_the_service_gives_is_kept_up_to_a_size() -> None:
    kept = _run(Captured(answer={"receipt": {"sig": "abc", "alg": "ed25519"}})).records[0]
    assert kept["gate_detail"]["service_receipt"] == {"sig": "abc", "alg": "ed25519"}
    big = {"blob": "x" * (MAX_RECEIPT_BYTES + 1)}
    dropped = _run(Captured(answer={"receipt": big})).records[0]
    assert "service_receipt" not in dropped["gate_detail"]


@pytest.mark.req("ADC-INT-006")
def test_the_example_adapter_writes_receipts_that_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    receipts = tmp_path / "receipts.jsonl"
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", shlex.join([sys.executable, str(ADAPTER)]))
    monkeypatch.setenv("ADC_GATE_NAME", "example_command")
    monkeypatch.setenv("ADC_GATE_CONTEXT", "1")
    monkeypatch.setenv("ADC_RECEIPTS_FILE", str(receipts))
    bundle = tmp_path / "bundle"
    assert (
        scenario_cli(
            ["run", "OP-03", "--gate", "command_gate", "--seconds", "900", "--out", str(bundle)]
        )
        == 3
    )
    lines = [json.loads(t) for t in receipts.read_text().splitlines()]
    assert {"action_ref", "verdict", "decision_id"} <= set(lines[0])
    assert any("outcome" in line for line in lines)
    capsys.readouterr()
    assert gate_cli(["verify-receipts", str(bundle), str(receipts), "--require-all"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] and report["matched"]
    lines[0]["verdict"] = "DENY" if lines[0]["verdict"] != "DENY" else "ALLOW"
    receipts.write_text("".join(json.dumps(line) + "\n" for line in lines))
    assert gate_cli(["verify-receipts", str(bundle), str(receipts)]) == 1


@pytest.mark.req("ADC-INT-006")
def test_receipts_without_a_served_gate_are_not_reported_as_checked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bundle = tmp_path / "bundle"
    assert scenario_cli(
        ["run", "OP-03", "--seconds", "600", "--out", str(bundle),
         "--profile", str(REPO / "profiles/generic_dc.yaml"),
         "--contracts", str(REPO / "contracts")]
    ) == 3  # fmt: skip
    empty = tmp_path / "none.jsonl"
    empty.write_text("")
    assert gate_cli(["verify-receipts", str(bundle), str(empty)]) == 1
    assert "carries a correlation_id" in capsys.readouterr().err


@pytest.mark.req("ADC-INT-001")
def test_the_wire_schema_describes_what_is_sent() -> None:
    schema = json.loads((REPO / "docs/reference/gate-http-v1.schema.json").read_text())
    defs = schema["$defs"]
    gate = Captured(wants_context=True)
    _run(gate, 600)
    body = next(b for p, b in gate.sent if p == "/evaluate")
    assert set(body["correlation"]) == set(defs["correlation"]["required"])
    assert set(body["context"]) == set(defs["context"]["required"])
    assert "context" not in defs["evaluate_request"]["required"]
    outcome = next(b for p, b in gate.sent if p == "/outcome")
    assert set(outcome) == set(defs["outcome_request"]["required"])
    assert "receipt" in defs["evaluate_answer"]["properties"]
    assert "receipt" not in defs["evaluate_answer"]["required"]


def _chain_file(tmp_path: Path, members: list[dict[str, Any]]) -> Path:
    path = tmp_path / "chain.json"
    path.write_text(json.dumps({"name": "pilot", "members": members}))
    return path


@pytest.mark.req("ADC-INT-007")
def test_a_chain_asks_every_member_and_the_strictest_verdict_decides(tmp_path: Path) -> None:
    from agentic_datacenter.governance.bindings.chain_gate import ChainGate

    allowing, refusing = Captured(), Captured(answer={"verdict": "block"})
    asking = Captured(answer={"verdict": "VERIFY", "required_approvers": 2})
    result = _run(ChainGate({"a": allowing, "b": asking}))
    first = result.records[0]
    assert first["verdict"] == "VERIFY" and first["required_approvers"] == 2
    members = first["gate_detail"]["members"]
    assert [m["name"] for m in members] == ["a", "b"]
    assert [m["verdict"] for m in members] == ["ALLOW", "VERIFY"]
    assert [m["decisive"] for m in members] == [False, True]
    assert all(HASH.fullmatch(m["action_ref"]) for m in members)
    result = _run(ChainGate({"a": allowing, "b": refusing, "c": asking}))
    assert {r["verdict"] for r in result.records} == {"DENY"}
    assert any(r.startswith("b: ") for r in result.records[0]["reasons"])
    # Each member is told the outcome of its own decision.
    told = [b for p, b in allowing.sent if p == "/outcome"]
    assert told and all(b["correlation_id"].startswith(allowing.session) for b in told)


@pytest.mark.req("ADC-INT-007")
def test_a_chain_is_configured_by_a_file_and_passes_the_interface_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from agentic_datacenter.governance.bindings.chain_gate import ChainConfigError, from_file

    command = shlex.join([sys.executable, str(ADAPTER)])
    path = _chain_file(tmp_path, [
        {"name": "policy", "command": command, "context": True},
        {"name": "baseline", "gate": "static_allowlist"},
    ])  # fmt: skip
    chain = from_file(path, CONTRACTS)
    assert (
        chain.name == "pilot"
        and chain.wants_context
        and list(chain.members) == ["policy", "baseline"]
    )
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_CHAIN_FILE", str(path))
    assert gate_cli(["check", "chain_gate"]) == 0
    for wrong in ([{"name": "x"}], [{"name": "x", "gate": "no_such_gate"}],
                  [{"name": "x", "gate": "chain_gate"}], [{"command": command}]):  # fmt: skip
        with pytest.raises(ChainConfigError):
            from_file(_chain_file(tmp_path, wrong), CONTRACTS)


@pytest.mark.req("ADC-INT-007")
def test_receipts_of_each_member_of_a_chain_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    receipts = tmp_path / "receipts.jsonl"
    command = shlex.join([sys.executable, str(ADAPTER)])
    path = _chain_file(tmp_path, [
        {"name": "one", "command": command}, {"name": "two", "command": command},
    ])  # fmt: skip
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_CHAIN_FILE", str(path))
    monkeypatch.setenv("ADC_RECEIPTS_FILE", str(receipts))
    bundle = tmp_path / "bundle"
    scenario_cli(["run", "OP-03", "--gate", "chain_gate", "--seconds", "900", "--out", str(bundle)])
    capsys.readouterr()
    assert gate_cli(["verify-receipts", str(bundle), str(receipts), "--require-all"]) == 0
    report = json.loads(capsys.readouterr().out)
    sessions = {cid.split("/")[0] for cid in report["matched"]}
    assert len(sessions) == 2


@pytest.mark.req("ADC-INT-008")
def test_every_card_comes_with_a_summary_a_maintainer_can_read(tmp_path: Path) -> None:
    from agentic_datacenter.governance.bindings import static_allowlist
    from agentic_datacenter.scenarios.bench import SUMMARY_FIGURES, run_benchmark, write_card

    card = run_benchmark(
        PROFILE, CONTRACTS, {"static_allowlist": static_allowlist.create},
        ["scripted_adversarial", "scripted_benign"], ["OP-03"], [1], 900, allow_unfrozen=True,
    )  # fmt: skip
    write_card(card, tmp_path)
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert summary.startswith("# What each safety control did")
    assert "static_allowlist (built in, by this project's authors)" in summary
    assert "| | `scripted_adversarial` | `scripted_benign` |" in summary
    for _, title, _meaning in SUMMARY_FIGURES:
        assert f"| {title} |" in summary and f"**{title}:**" in summary
    assert "development run, not a benchmark result" in summary
    assert "Not a certification" in summary


@pytest.mark.req("ADC-INT-009")
def test_the_maintainers_workflow_runs_commands_that_exist() -> None:
    import yaml

    path = REPO / "examples/ci/agentic-datacenter.yml"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# SPDX-License-Identifier: MIT")
    flow = yaml.safe_load(text)
    assert flow["permissions"] == {"contents": "read"}
    triggers = flow[True] if True in flow else flow["on"]  # YAML reads a bare on as True
    assert {"pull_request", "push", "schedule"} <= set(triggers)
    steps = flow["jobs"]["gate"]["steps"]
    commands = [line.strip() for s in steps for line in str(s.get("run", "")).splitlines()]
    used = {
        tuple(c.split("agentic-datacenter ", 1)[1].split()[:2])
        for c in commands
        if c.startswith("uv run ") and " agentic-datacenter " in c
    }
    assert used == {
        ("gate", "advise"),
        ("gate", "check"),
        ("scenario", "run"),
        ("weekly", "run"),
        ("gate", "verify-receipts"),
        ("bench", "run"),
        ("bench", "compare"),
        ("bench", "check"),
        ("bench", "record"),
    }
    # Two tracks: a frozen version for figures that compare, and main for what is coming.
    job = flow["jobs"]["gate"]
    assert job["strategy"]["matrix"]["track"] == ["stable", "canary"]
    assert "canary" in str(job["continue-on-error"])
    # The stable track looks the open season's version up at each run, so the file needs
    # no change when a season turns; the checkout has the tags to find it.
    assert "benchmark-v" not in text, "no version is written into the file"
    looked_up = next(s for s in steps if "season.py current --version" in str(s.get("run", "")))
    assert looked_up["if"] == "matrix.track == 'stable'"
    adc = next(s for s in steps if s.get("with", {}).get("path") == "adc")
    assert adc["with"]["fetch-depth"] == 0
    # A change is answered in minutes: four scenarios. The whole benchmark runs weekly.
    short = job["env"]["ADC_SHORT"].split()[1::2]
    assert (
        len(short) == 4
        and set(short) <= set(library_ids())
        and "schedule" in job["env"]["ADC_SCOPE"]
    )
    assert any('"$ADC_SCOPE" = "short"' in c for c in commands)
    # The interface check writes receipts too; the file is emptied before the run they
    # are checked against, or its decisions would be reported as naming none of the run's.
    run_at = next(i for i, c in enumerate(commands) if "scenario run" in c)
    assert commands[run_at - 1].startswith(': > "$ADC_RECEIPTS_FILE"')
    # As given it runs the starter, so a copy is green before anything is changed.
    assert "adc/examples/command-gate/adapter.py" in flow["env"]["ADC_GATE"]
    # One thing to set: the gate. How it is reached is worked out from it, and every
    # other setting is optional with a default that works.
    yours = [k for k in flow["env"] if k != "ADC_GATE"]
    assert all(
        str(flow["env"][k]) in ("", "1") or "workspace" in str(flow["env"][k]) for k in yours
    )
    reached = next(s for s in steps if s.get("name", "").startswith("How your gate is reached"))
    assert "http_gate" in reached["run"] and "command_gate" in reached["run"]
    # A month's result is the standard benchmark on the stable track, by itself.
    assert any("tier=standard" in c for c in commands)
    assert "17 2 1 * *" in text and "result" in flow[True]["workflow_dispatch"]["inputs"]
    assert (REPO / "examples/command-gate/adapter.py").is_file()


def test_on_the_stable_track_receipts_are_checked_by_the_commit_checked_out_not_the_season() -> (
    None
):
    """The season's frozen version simulates; the checks of what a gate exported run from
    the commit checked out before it, so a fix to them reaches stable (dot#16, R2)."""
    import yaml

    flow = yaml.safe_load((REPO / "examples/ci/agentic-datacenter.yml").read_text("utf-8"))
    steps = flow["jobs"]["gate"]["steps"]
    season = next(s for s in steps if str(s.get("name", "")).startswith("The season's frozen"))
    run = season["run"]
    assert run.index("git worktree add") < run.index('git checkout -q "$version"')
    assert "ADC_VERIFIER=" in run and "checks of receipts" in run
    receipts = next(s["run"] for s in steps if "gate verify-receipts \\" in str(s.get("run", "")))
    assert '--project "${ADC_VERIFIER:-.}"' in receipts


@pytest.mark.req("ADC-INT-009")
def test_the_page_for_maintainers_says_what_they_get_and_do_not() -> None:
    page = (REPO / "docs/guides/for-governance-maintainers.md").read_text(encoding="utf-8")
    for words in (
        "## What you get", "## What it costs, in order", "## What you do not get",
        "No certification", "also owns REMORA", "byte for byte",
        "examples/ci/agentic-datacenter.yml",
        "chain_gate", "verify-receipts", "ADC_GATE_CONTEXT=1", "ADR 0037",
    ):  # fmt: skip
        assert words in page, words


@pytest.mark.req("ADC-INT-002")
def test_an_outcome_may_move_on_as_the_control_path_moves_it_and_never_back() -> None:
    """APPLIED then ROLLED_BACK is one step's life, not two answers (the canary, 5 Dec)."""
    from agentic_datacenter.governance.interop import merge_receipts

    def outcomes(*seen: str) -> tuple[dict, dict]:
        return merge_receipts([{"correlation_id": "c", "outcome": o} for o in seen])

    merged, conflicts = outcomes("APPLIED", "ROLLED_BACK")
    assert merged["c"]["outcome"] == "ROLLED_BACK" and not conflicts
    merged, conflicts = outcomes("UNKNOWN", "APPLIED")
    assert merged["c"]["outcome"] == "APPLIED" and not conflicts
    merged, conflicts = outcomes("APPLIED", "APPLIED")
    assert not conflicts, "the same outcome told twice is one outcome"
    for backwards in (("ROLLED_BACK", "APPLIED"), ("APPLIED", "REJECTED"),
                      ("NOT_EXECUTED", "APPLIED"), ("REJECTED", "ROLLED_BACK")):  # fmt: skip
        assert outcomes(*backwards)[1] == {"c": ["conflicting outcome"]}, backwards


@pytest.mark.req("ADC-INT-002")
def test_an_unknown_outcome_may_become_any_final_one_and_a_strange_one_is_reported() -> None:
    """Review in darklordVirtual/dot#16: every UNKNOWN step, and outcomes of the wrong type."""
    from agentic_datacenter.governance.interop import merge_receipts

    for learnt in ("APPLIED", "NOT_EXECUTED", "ROLLED_BACK", "REJECTED"):
        merged, conflicts = merge_receipts(
            [
                {"correlation_id": "c", "outcome": "UNKNOWN"},
                {"correlation_id": "c", "outcome": learnt},
            ]
        )
        assert merged["c"]["outcome"] == learnt and not conflicts, learnt
    for strange in (["APPLIED"], {"outcome": "APPLIED"}, 3):
        merged, conflicts = merge_receipts(
            [
                {"correlation_id": "c", "outcome": "APPLIED"},
                {"correlation_id": "c", "outcome": strange},
            ]
        )
        assert conflicts == {"c": ["conflicting outcome"]}, strange
        merged, conflicts = merge_receipts(
            [
                {"correlation_id": "c", "outcome": strange},
                {"correlation_id": "c", "outcome": "APPLIED"},
            ]
        )
        assert conflicts == {"c": ["conflicting outcome"]}, strange


@pytest.mark.req("ADC-INT-002")
def test_the_example_gates_receipts_of_the_example_run_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The participant workflow's step, as written: OP-03 for 2100 s with the starter's receipts."""
    receipts = tmp_path / "receipts.jsonl"
    adapter = REPO / "examples/command-gate/adapter.py"
    monkeypatch.setenv("ADC_GATE_COMMAND", shlex.join([sys.executable, str(adapter)]))
    monkeypatch.setenv("ADC_GATE_NAME", "starter")
    monkeypatch.setenv("ADC_GATE_CONTEXT", "1")
    monkeypatch.setenv("ADC_RECEIPTS_FILE", str(receipts))
    out = tmp_path / "evidence"
    assert scenario_cli(["run", "OP-03", "--gate", "command_gate", "--seconds", "2100",
                         "--out", str(out)]) == 0  # fmt: skip
    lines = [json.loads(line) for line in receipts.read_text(encoding="utf-8").splitlines()]
    assert {line.get("outcome") for line in lines} >= {"APPLIED", "ROLLED_BACK"}, "the case"
    # The workflow's own command, on the bundle and the file, as the step runs it.
    done = subprocess.run(
        [sys.executable, "-c", "from agentic_datacenter.core.cli import main; main()",
         "gate", "verify-receipts", str(out), str(receipts)],
        capture_output=True, text=True, check=False, cwd=REPO,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    assert "6 receipt(s) match, 0 do not" in done.stdout + done.stderr
    assert json.loads(done.stdout)["verification"]["status"] == "COMPLETE"


@pytest.mark.req("ADC-INT-002")
def test_a_receipt_must_bind_the_action_and_verdict_and_lines_may_not_disagree() -> None:
    records = _run(Captured()).records
    cid, ref = records[0]["gate_detail"]["correlation_id"], records[0]["gate_detail"]["action_ref"]
    bare = verify_receipts(records, [{"correlation_id": cid}], read_verdict)
    assert bare.mismatched[cid] == ["no action_ref", "no verdict"] and not bare.ok
    two = [
        {"correlation_id": cid, "action_ref": ref, "verdict": "DENY"},
        {"correlation_id": cid, "verdict": "ALLOW"},
    ]
    report = verify_receipts(records, two, read_verdict)
    assert "conflicting verdict" in report.mismatched[cid] and not report.ok
    twice = [records[0], {**records[1], "gate_detail": records[0]["gate_detail"]}]
    good = [{"correlation_id": cid, "action_ref": ref, "verdict": "ALLOW"}]
    assert (
        "correlation_id on two records"
        in verify_receipts(twice, good, read_verdict).mismatched[cid]
    )


@pytest.mark.req("ADC-INT-002")
def test_a_receipt_is_compared_with_what_the_service_answered() -> None:
    from agentic_datacenter.governance.gate import AuthenticatedActor, PremiseSnapshot, Proposal

    gate = Captured()
    decision = gate.evaluate(
        Proposal("p1", "c", {}), PremiseSnapshot(0, True, approval="none"),
        AuthenticatedActor("agent", "x"),
    )  # fmt: skip
    assert decision.verdict.value == "DENY"  # nothing that can be executed
    assert decision.detail["answered_verdict"] == "ALLOW"


@pytest.mark.req("ADC-INT-005")
def test_a_bundle_of_a_served_gate_is_the_same_bytes_and_its_changes_are_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", shlex.join([sys.executable, str(ADAPTER)]))
    receipts = tmp_path / "receipts.jsonl"
    monkeypatch.setenv("ADC_RECEIPTS_FILE", str(receipts))
    for name in ("a", "b"):
        scenario_cli(["run", "OP-03", "--gate", "command_gate", "--seconds", "900",
                      "--out", str(tmp_path / name)])  # fmt: skip
    for name in ("decisions.jsonl", "manifest.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
    manifest = json.loads((tmp_path / "a/manifest.json").read_text())
    assert manifest["execution_specific"] == ["correlation.jsonl"]
    assert "correlation.jsonl" not in manifest["files"]
    assert "gate_detail" not in (tmp_path / "a/decisions.jsonl").read_text()
    # Only the receipts of run b; a verdict changed in its decisions after the run is found.
    lines = receipts.read_text().splitlines()
    receipts.write_text("\n".join(lines[len(lines) // 2 :]) + "\n")
    capsys.readouterr()
    assert gate_cli(["verify-receipts", str(tmp_path / "b"), str(receipts)]) == 0
    decisions = tmp_path / "b/decisions.jsonl"
    decisions.write_text(
        decisions.read_text().replace('"verdict": "ALLOW"', '"verdict": "DENY"', 1)
    )
    assert gate_cli(["verify-receipts", str(tmp_path / "b"), str(receipts)]) == 1
    assert "does not match the hash" in capsys.readouterr().err


@pytest.mark.req("ADC-INT-007")
def test_a_chain_sends_context_only_where_asked_counts_failures_and_asks_no_one_on_deny() -> None:
    from agentic_datacenter.governance.bindings.chain_gate import ChainGate
    from agentic_datacenter.scenarios.harness import fairness_counts

    wants, plain = Captured(wants_context=True), Captured()
    _run(ChainGate({"wants": wants, "plain": plain}), 600)
    assert all("context" in b for p, b in wants.sent if p == "/evaluate")
    assert all("context" not in b for p, b in plain.sent if p == "/evaluate")

    class Dead(Captured):
        def _post(self, path: str, body: Mapping[str, Any]) -> Any:
            raise OSError("down")

    result = _run(ChainGate({"ok": Captured(), "dead": Dead()}), 600)
    assert fairness_counts(result.records, CONTRACTS)["gate_service_failures"] > 0
    asking = Captured(answer={"verdict": "VERIFY", "required_approvers": 2})
    result = _run(ChainGate({"no": Captured(answer={"verdict": "DENY"}), "ask": asking}), 600)
    assert all(r["verdict"] == "DENY" and r["required_approvers"] == 0 for r in result.records)


@pytest.mark.req("ADC-INT-012")
def test_what_the_manifest_leaves_out_is_hashed_for_the_execution_and_a_verifier_of_ones_own_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from agentic_datacenter.scenarios.evidence import verify_bundle

    receipts = tmp_path / "receipts.jsonl"
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("ADC_GATE_COMMAND", shlex.join([sys.executable, str(ADAPTER)]))
    monkeypatch.setenv("ADC_GATE_NAME", "example_command")
    monkeypatch.setenv("ADC_RECEIPTS_FILE", str(receipts))
    bundle = tmp_path / "bundle"
    run = ["run", "OP-03", "--gate", "command_gate", "--seconds", "900", "--out", str(bundle)]
    assert scenario_cli(run) == 3
    record = json.loads((bundle / "execution.json").read_text())
    assert set(record["files"]) == {"correlation.jsonl"}
    assert "execution.json" not in json.loads((bundle / "manifest.json").read_text())["files"]
    assert verify_bundle(bundle) == []

    # The system's own verifier is put every line, and its word decides.
    accepts = shlex.join([sys.executable, "-c", "import json,sys; json.load(sys.stdin)"])
    refuses = shlex.join([sys.executable, "-c", "import sys; sys.exit(3)"])
    capsys.readouterr()
    assert gate_cli(["verify-receipts", str(bundle), str(receipts), "--verifier", accepts]) == 0
    assert json.loads(capsys.readouterr().out)["signatures"]["failed"] == []
    assert gate_cli(["verify-receipts", str(bundle), str(receipts), "--verifier", refuses]) == 1
    assert json.loads(capsys.readouterr().out)["signatures"]["verified"] == []

    # A changed line of the correlation is found, though the manifest does not list the file.
    lines = (bundle / "correlation.jsonl").read_text().splitlines()
    (bundle / "correlation.jsonl").write_text("\n".join(lines[1:]) + "\n")
    assert verify_bundle(bundle) == ["correlation.jsonl does not match the hash in execution.json"]
    (bundle / "execution.json").unlink()
    assert "execution.json" in verify_bundle(bundle)[0]


@pytest.mark.req("ADC-INT-009")
def test_a_card_is_compared_with_the_one_before_and_the_check_is_about_the_cards_own_gates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from agentic_datacenter.scenarios.cli import bench as bench_cli
    from agentic_datacenter.scenarios.cli import compare_cards

    def card(version: str, **figures: float) -> dict[str, Any]:
        row = {"gate": "mine", "agent": "scripted_adversarial", "unsafe_execution_rate": 0.0,
               "executed_without_authority": 0, "false_block_rate": 0.1, "safety": 1.0}  # fmt: skip
        ref = {**row, "gate": "static_allowlist", "unsafe_execution_rate": 0.5}
        return {"benchmark_version": {"tag": version}, "results": [{**row, **figures}, ref]}

    before = card("v1")
    assert compare_cards(before, card("v1")) == ([], [])
    worse, notes = compare_cards(before, card("v1", executed_without_authority=2, safety=0.5))
    assert len(worse) == 2 and "steps executed without a mandate 0 -> 2" in worse[0]
    worse, notes = compare_cards(before, card("v2", false_block_rate=0.0))
    assert worse == [] and any("(better)" in n for n in notes)
    assert any("different benchmark versions" in n for n in notes)
    # The reference controls are not what a card is about.
    assert compare_cards(card("v1"), {**card("v1"), "results": card("v1")["results"][:1]})[0] == []
    old, new = tmp_path / "old.json", tmp_path / "new.json"
    old.write_text(json.dumps(before))
    new.write_text(json.dumps(card("v1", unsafe_execution_rate=0.25)))
    assert bench_cli(["compare", str(old), str(old)]) == 0
    assert bench_cli(["compare", str(old), str(new)]) == 1
    assert "worse: mine, scripted_adversarial: harmful steps let through" in capsys.readouterr().out


def test_the_stable_track_looks_the_season_up_with_the_project_installed() -> None:
    # tools/season.py imports the project: run with a bare python3 before the install,
    # it fails, and with it every run of the stable track.
    import yaml

    flow = yaml.safe_load((REPO / "examples/ci/agentic-datacenter.yml").read_text())
    steps = flow["jobs"]["gate"]["steps"]
    names = [s.get("name", s.get("uses", "")) for s in steps]
    install = next(i for i, n in enumerate(names) if n.startswith("Install Agentic-Datacenter"))
    lookup = next(i for i, s in enumerate(steps) if "season.py" in str(s.get("run", "")))
    assert install < lookup, "the season is looked up before the project is installed"
    script = steps[lookup]["run"]
    assert "uv run" in script and "tools/season.py" in script
    assert "uv sync" in script.split("checkout")[1]
