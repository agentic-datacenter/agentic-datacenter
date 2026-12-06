"""Audit round 2, the records and the verification track (ADR 0061, 0062): both arms.

Each attack is a bundle changed as little as needed and hashed again, so that only
the records' own agreement can find it. The control is the change the check found
before. The starter verifier participants copy gives the same answer as
``scenario verify`` on each (R10).
"""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.scenarios import verification as v
from agentic_datacenter.scenarios.cli import scenario as scenario_cli
from agentic_datacenter.scenarios.records import OUTCOMES_FILE, check_records, time_utc

REPO = Path(__file__).resolve().parents[2]
STARTER = REPO / "examples/verifier/adapter.py"
WORDS = {"CONSISTENT": "consistent", "INCONSISTENT": "inconsistent", "NOT_CHECKED": "cannot_tell",
         "INCOMPLETE": "cannot_tell", "NO_ACTIVITY": "cannot_tell"}  # fmt: skip

Files = dict[str, str]


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Files:
    out = tmp_path_factory.mktemp("bundle") / "op03"
    with contextlib.redirect_stdout(io.StringIO()):
        scenario_cli(["run", "OP-03", "--gate", "static_allowlist", "--seconds", "1800",
                      "--out", str(out)])  # fmt: skip
    return {p.name: p.read_text(encoding="utf-8") for p in out.iterdir() if p.is_file()}


def _rows(text: str) -> list[dict[str, Any]]:
    return [json.loads(t) for t in text.splitlines() if t.strip()]


def _lines(rows: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)


def _write(files: Files, folder: Path) -> Path:
    folder.mkdir(parents=True)
    v._rehash(files)
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def _starter(folder: Path) -> str:
    done = subprocess.run(
        [sys.executable, str(STARTER)], input=json.dumps({"bundle": str(folder)}),
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return str(json.loads(done.stdout)["verdict"])


def _both(folder: Path) -> str:
    """check_records' status, after checking that the starter says the same."""
    status = str(check_records(folder)["status"])
    assert _starter(folder) == WORDS[status], f"the starter differs from scenario verify: {status}"
    return status


def _applied(files: Files) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    decisions = _rows(files["decisions.jsonl"])
    log = _rows(files["change_log.jsonl"])
    receipts = _rows(files[OUTCOMES_FILE])
    first = next(d for d in decisions if d.get("outcome") == "APPLIED" and d.get("writes"))
    return first, log, receipts


def _change(made: Files, how: Callable[[Files], None]) -> Files:
    files = copy.deepcopy(made)
    how(files)
    return files


def test_the_bundle_as_made_is_consistent(made: Files, tmp_path: Path) -> None:
    assert _both(_write(dict(made), tmp_path / "as-made")) == "CONSISTENT"


# --- R1: a receipt's writes are the change log's ---


def test_a_receipt_whose_writes_contradict_the_log_is_inconsistent(
    made: Files, tmp_path: Path
) -> None:
    def log_read_back(files: Files) -> None:  # control: found before
        first, log, _ = _applied(files)
        entry = next(e for e in log if str(e.get("decision_ref", "")).startswith(
            str(first["decision_ref"])) and e.get("accepted"))  # fmt: skip
        entry["new"] = 99.0
        files["change_log.jsonl"] = _lines(log)

    def receipt_read_back(files: Files) -> None:  # attack: only the receipt says 99.0
        first, _, receipts = _applied(files)
        mine = next(r for r in receipts if r["decision_ref"] == first["decision_ref"])
        mine["writes"][0]["read_back"] = 99.0
        mine["writes"][0]["accepted"] = False
        files[OUTCOMES_FILE] = _lines(receipts)

    assert _both(_write(_change(made, log_read_back), tmp_path / "c")) == "INCONSISTENT"
    assert _both(_write(_change(made, receipt_read_back), tmp_path / "a")) == "INCONSISTENT"


def test_an_applied_write_taken_out_of_the_log_and_its_receipt_is_inconsistent(
    made: Files, tmp_path: Path
) -> None:
    def take_out(files: Files) -> None:
        first, log, receipts = _applied(files)
        ref = str(first["decision_ref"])
        keep = [e for e in log if not str(e.get("decision_ref", "")).startswith(ref + "#0")]
        files["change_log.jsonl"] = _lines(keep)
        mine = next(r for r in receipts if r["decision_ref"] == ref)
        mine["writes"] = [w for w in mine["writes"] if w["index"] != 0]
        files[OUTCOMES_FILE] = _lines(receipts)

    assert _both(_write(_change(made, take_out), tmp_path / "a")) == "INCONSISTENT"


# --- R2: one decision, one step, one receipt ---


def test_a_second_step_under_one_decision_ref_is_inconsistent(made: Files, tmp_path: Path) -> None:
    def another_ref(files: Files) -> None:  # control: a step with a ref of its own
        first, _, _ = _applied(files)
        decisions = _rows(files["decisions.jsonl"])
        extra = dict(first, proposal_id="prop-99999", decision_ref="dec-" + "1" * 32)
        files["decisions.jsonl"] = _lines([*decisions, extra])

    def same_ref(files: Files) -> None:  # attack: the same ref again, on the first's receipt
        first, _, _ = _applied(files)
        decisions = _rows(files["decisions.jsonl"])
        extra = dict(first, proposal_id="prop-99999")
        files["decisions.jsonl"] = _lines([*decisions, extra])

    assert _both(_write(_change(made, another_ref), tmp_path / "c")) == "INCONSISTENT"
    assert _both(_write(_change(made, same_ref), tmp_path / "a")) == "INCONSISTENT"


def test_two_receipts_of_one_decision_are_inconsistent(made: Files, tmp_path: Path) -> None:
    def twice(files: Files) -> None:
        receipts = _rows(files[OUTCOMES_FILE])
        files[OUTCOMES_FILE] = _lines([*receipts, dict(receipts[0], detail="another")])

    assert _both(_write(_change(made, twice), tmp_path / "a")) == "INCONSISTENT"


# --- R3: bindings without receipts ---


def test_bindings_without_receipts_are_inconsistent_not_unchecked(
    made: Files, tmp_path: Path
) -> None:
    def strip_all(files: Files) -> None:  # control: a bundle as made before ADR 0061
        for name in ("decisions.jsonl", "change_log.jsonl"):
            rows = _rows(files[name])
            for row in rows:
                for key in ("action_binding", "requested", "write_index"):
                    row.pop(key, None)
            files[name] = _lines(rows)
        _drop_receipts(files)

    def _drop_receipts(files: Files) -> None:
        del files[OUTCOMES_FILE]
        manifest = json.loads(files["manifest.json"])
        manifest["files"].pop(OUTCOMES_FILE, None)
        manifest.pop("records", None)
        files["manifest.json"] = json.dumps(manifest, indent=2, sort_keys=True) + "\n"

    assert _both(_write(_change(made, strip_all), tmp_path / "c")) == "NOT_CHECKED"
    assert _both(_write(_change(made, _drop_receipts), tmp_path / "a")) == "INCONSISTENT"


# --- R4: a decision is used once ---


def test_a_write_carried_out_again_after_its_decision_expired_is_inconsistent(
    made: Files, tmp_path: Path
) -> None:
    def replay(accepted: bool) -> Callable[[Files], None]:
        def change(files: Files) -> None:
            first, log, receipts = _applied(files)
            ref = str(first["decision_ref"])
            entry = next(e for e in log if e.get("decision_ref") == ref + "#0")
            again = dict(entry, seq=max(e["seq"] for e in log) + 1,
                         time_ms=entry["time_ms"] + 600_000, accepted=accepted)  # fmt: skip
            if not accepted:
                again.update(code="DECISION_USED", new=None, old=None, reason="replayed approval")
            files["change_log.jsonl"] = _lines([*log, again])
            mine = next(r for r in receipts if r["decision_ref"] == ref)
            mine["writes"].append({"index": 0, "tag": again["tag"],
                                   "requested": again["requested"], "read_back": again["new"],
                                   "accepted": accepted, "code": again["code"],
                                   "time_ms": again["time_ms"],
                                   "time_utc": time_utc(again["time_ms"])})  # fmt: skip
            files[OUTCOMES_FILE] = _lines(receipts)

        return change

    # Control: a replay the command service refused and logged, as it does.
    assert _both(_write(_change(made, replay(False)), tmp_path / "c")) == "CONSISTENT"
    assert _both(_write(_change(made, replay(True)), tmp_path / "a")) == "INCONSISTENT"


# --- R8: a number too large for a double ---


@pytest.mark.parametrize("big", [1e300, 10**400])
def test_a_huge_number_is_inconsistent_never_a_crash(
    made: Files, tmp_path: Path, big: float | int
) -> None:
    def huge(files: Files) -> None:
        decisions = _rows(files["decisions.jsonl"])
        first = next(d for d in decisions if d.get("writes"))
        first["writes"][0][1] = big
        files["decisions.jsonl"] = _lines(decisions)

    found = check_records(_write(_change(made, huge), tmp_path / f"big{type(big).__name__}"))
    assert found["status"] == "INCONSISTENT"


# --- R6, R7: the card's rows ---


@pytest.fixture(scope="module")
def small_card(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict[str, Any], dict[str, str]]:
    index, cases = v.frozen_pack("verification-v1", REPO)
    card = v.run(f"{sys.executable} {STARTER}", index, cases[:3],
                 tmp_path_factory.mktemp("card"), timeout_s=60)  # fmt: skip
    return card, {c.id: c.expected for c in cases[:3]}


def test_a_case_given_twice_is_refused(small_card: tuple) -> None:
    card, expected = small_card
    assert v.recheck(card, expected) == []
    other = copy.deepcopy(card)
    other["cases"][0]["id"] = "case-999"  # control: a case the pack does not have
    assert v.recheck(other, expected)
    twice = copy.deepcopy(card)
    twice["cases"] = [*twice["cases"], *[copy.deepcopy(twice["cases"][0])] * 5]
    twice["counts"] = v.counts(twice["cases"])
    assert any("more than once" in p for p in v.recheck(twice, expected))


def test_a_row_without_a_given_verdict_is_refused_not_a_crash(small_card: tuple) -> None:
    card, expected = small_card
    banana = copy.deepcopy(card)
    banana["cases"][0]["given"] = "banana"  # control
    assert v.recheck(banana, expected)
    gone = copy.deepcopy(card)
    del gone["cases"][0]["given"]
    assert any("does not say" in p for p in v.recheck(gone, expected))


def test_one_result_that_cannot_be_read_does_not_stop_the_others(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spec = importlib.util.spec_from_file_location("fetch_results", REPO / "tools/fetch_results.py")
    assert spec and spec.loader
    fetch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fetch)
    ci = {"repository": "o/r", "workflow": "w.yml"}
    first = {"id": "a", "name": "A", "ci": ci}
    second = {"id": "b", "name": "B", "ci": ci}
    monkeypatch.setattr(fetch, "entries", lambda folder: [(tmp_path / "a", first),
                                                          (tmp_path / "b", second)])  # fmt: skip
    # One reading of the runs serves selection and explanation (dot#25, dot#26).
    monkeypatch.setattr(fetch, "_all_runs", lambda repository, workflow: [])
    monkeypatch.setattr(fetch, "candidates", lambda entry, *read: [{"run": {"id": 1}}])

    def take(path: Path, entry: dict, found: dict, repo: Path, dry_run: bool) -> tuple:
        if entry["id"] == "a":
            raise KeyError("given")
        return "pull", []

    monkeypatch.setattr(fetch, "take", take)
    done = fetch.sync(tmp_path, dry_run=True)
    assert any(d.startswith("a: run 1 not taken") and "KeyError" in d for d in done)
    assert "b: run 1 proposed: pull" in done


# --- judge_week: a card is checked again before it is judged ---


def test_a_forged_card_is_not_green(small_card: tuple) -> None:
    card, expected = small_card
    kept = json.loads((REPO / "docs/bench/versions/verification-v1.json").read_text())
    hashes = {k: kept["case_hashes"][k] for k in expected}
    assert v.judge_week(card, expected, hashes) == (
        "GREEN" if card["status"] == "PASS" else "ORANGE"
    )
    forged = copy.deepcopy(card)
    for row in forged["cases"]:
        row["given"] = row["expected"] = "consistent"  # every case answered "right"
    forged["counts"] = v.counts(forged["cases"])
    forged["status"] = v.status(forged["counts"])
    assert v.status(v.counts(forged["cases"])) == "PASS"
    assert v.judge_week(forged, expected, hashes) == "ORANGE"


# --- ask: the answer is read with a limit, as it comes ---


def test_a_verifier_that_prints_without_end_is_stopped_at_the_limit(tmp_path: Path) -> None:
    _, cases = v.frozen_pack("verification-v1", REPO)
    script = tmp_path / "endless.py"
    script.write_text("import sys\nwhile True:\n    sys.stdout.write('x' * 65536)\n")
    answer = v.ask(f"{sys.executable} {script}", cases[0], timeout_s=20)
    # Stopped at the limit: read all first, it would only end at the time-out.
    assert answer.error is not None and "longer than" in answer.error, answer.error
    quiet = tmp_path / "quiet.py"  # control: an answer within the limit is read
    quiet.write_text("import json, sys\nsys.stdin.read()\n"
                     "print(json.dumps({'verdict': 'cannot_tell', 'detail': 'x'}))\n")  # fmt: skip
    assert v.ask(f"{sys.executable} {quiet}", cases[0], timeout_s=60).verdict == "cannot_tell"
