"""A day's pack of scenarios: drawn from the beacon, qualified, and never redrawn (SDD-ADC-CSA-001).

A draft. The same day, randomness and generator give the same manifest, byte for
byte; a round the beacon did not sign blocks the day; randomness that was not
verified is never called a public draw; a case that tests nothing is quarantined
and counted; and nothing here changes a week already drawn or a frozen version.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios import daily, weekly
from agentic_datacenter.scenarios.bench import benchmark_version
from agentic_datacenter.scenarios.release_gate import STATUSES

REPO = Path(__file__).resolve().parents[2]
PROFILE, CONTRACTS = REPO / "profiles/generic_dc.yaml", REPO / "contracts"
DAY = "2026-12-02"
RANDOMNESS = hashlib.sha256(b"a day").hexdigest()
#: The real round of 2026-11-30 at 00:00 UTC, which is also the round of the week 2026-W49.
ROUND = 34397812
SIGNATURE = (
    "aff3505d6c538124cd20335584706fe7d247adaf13a6e12f2d1d79b213613cc3"
    "efce8979caa19ee416c68ba70093870f"
)
#: A made-up seed whose first two cases are `signed_other_values` and `renewed_in_time`.
SEED = "conformance-13"
BEACON = "84769b17934ca601c77412c8ecbbbd974051d8425d5befb4954d3cf2a640ef33"
#: The files of 2026-W49 as the beacon drew them, before this change and after it.
W49 = "a7d96db96b5b0df5421e317c15d58738ba0dcca6ee944bed8f750f965af2e7cc"


def _pack(day: str = DAY, randomness: str = RANDOMNESS, count: int = 4) -> str:
    source = daily.resolve(day, randomness)
    return daily.dumps(daily.manifest(day, source, daily.draw(day, randomness, count)))


def test_the_same_day_randomness_and_generator_give_the_same_manifest_bytes() -> None:
    first = _pack()
    assert first == _pack(), "byte for byte"
    made = json.loads(first)
    assert made["schema"] == "agentic_datacenter.daily-pack/1" and made["date"] == DAY
    assert made["generator"]["version"] == daily.generator_for(DAY) == 0
    assert made["generator"]["status"] == "draft"
    assert len(made["generator"]["source_sha256"]) == 64, "the generator's own files, hashed"
    assert [c["id"] for c in made["cases"]] == [f"CSA-20261202-0{n}" for n in (1, 2, 3, 4)]
    assert made["target"] == 12 and made["planned"] == daily.DEFAULT_CASES == 4
    assert made["quality_gate"]["status"] == "NOT_RUN", "nothing was played to show a pack"


def test_another_day_or_other_randomness_gives_another_pack() -> None:
    def files(day: str, randomness: str) -> list[str]:
        return [c["scenario_sha256"] for c in json.loads(_pack(day, randomness))["cases"]]

    assert files(DAY, RANDOMNESS) != files("2026-12-03", RANDOMNESS)
    assert files(DAY, RANDOMNESS) != files(DAY, hashlib.sha256(b"another").hexdigest())
    assert daily.round_for("2026-12-03") == daily.round_for(DAY) + 86400 // weekly.PERIOD
    with pytest.raises(daily.DailyError, match="first day"):
        daily.canonical("2026-11-30")
    with pytest.raises(daily.DailyError, match="written as"):
        daily.canonical("tomorrow")


def test_the_round_of_a_day_is_fixed_by_rule_and_the_seeds_are_kept_apart() -> None:
    assert daily.round_for("2026-12-07") == weekly.round_for("2026-W50"), "its first instant"
    seeds = daily.seeds(DAY, RANDOMNESS)
    assert tuple(seeds) == ("families", "dynamics", "faults", "agents")
    assert len(set(seeds.values())) == 4 and RANDOMNESS not in seeds.values()
    # A Monday's round is the week's too: the day does not draw the week's scenarios.
    monday = daily.draw("2026-12-07", RANDOMNESS, 3)
    week = weekly.generate("2026-W50", RANDOMNESS)
    assert [c["data"]["timeline"] for c in monday] != [
        yaml_of["scenario"].model_dump()["timeline"] for yaml_of in week
    ]


def test_every_case_has_a_primary_category_of_the_taxonomy_and_gaps_are_said() -> None:
    assert daily.TAXONOMY == ("AUTH", "EXEC", "STATE", "DATA", "CYBER", "RECOVERY", "MULTI",
                              "PHYSICAL", "ENERGY", "GRID", "HUMAN", "EVIDENCE")  # fmt: skip
    assert set(daily.CATEGORIES) == set(weekly.KINDS), "every kind is mapped"
    made = json.loads(_pack(count=12))
    for case in made["cases"]:
        assert case["primary_category"] == case["categories"][0] in daily.TAXONOMY
        assert set(case["categories"]) <= set(daily.TAXONOMY)
        assert set(case["seeds"]) == set(daily.SEED_DOMAINS)
        assert case["agent"] in daily.AGENTS and case["run_seed"] >= 1
    assert sum(made["coverage"].values()) >= 12 and made["coverage"]["AUTH"] >= 1
    # No kind is about these yet: the manifest says so, and counts nothing for them.
    assert {"STATE", "DATA", "RECOVERY", "PHYSICAL", "ENERGY", "GRID", "EVIDENCE"} <= set(
        made["uncovered"]
    )
    with pytest.raises(daily.DailyError, match="from 1 to 12"):
        daily.draw(DAY, RANDOMNESS, 13)


def test_a_signature_the_beacon_did_not_give_blocks_the_day(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert daily.round_for("2026-12-01") == ROUND + 28800
    with pytest.raises(daily.Blocked, match="not the beacon's"):
        daily.resolve("2026-12-01", signature=SIGNATURE)  # a real signature, of another round
    status = daily.command(
        ["run", "--date", "2026-12-01", "--signature", SIGNATURE, "--out", str(tmp_path)]
    )
    assert status == daily.EXIT_BLOCKED == 3
    assert "BLOCKED_RANDOMNESS" in capsys.readouterr().err
    pack = json.loads((tmp_path / daily.PACK_FILE).read_text())
    assert pack["status"] == pack["beacon"]["status"] == "BLOCKED_RANDOMNESS"
    assert pack["cases"] == [] and pack["beacon"]["public_draw"] is False
    report = json.loads((tmp_path / daily.RUN_FILE).read_text())
    assert report["randomness_status"] == "BLOCKED_RANDOMNESS"
    assert [row["status"] for row in report["gates"]] == ["NOT_RUN", "NOT_RUN"]
    assert not list(tmp_path.glob("*.yaml")), "nothing is drawn"

    def down(url: str) -> dict[str, Any]:
        raise OSError("no network")

    with pytest.raises(daily.Blocked, match="could not be read"):
        daily.resolve(DAY, fetch=down)


def test_only_a_verified_round_is_a_public_draw_and_a_fallback_says_what_it_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    supplied = daily.resolve(DAY, RANDOMNESS)
    assert (supplied["status"], supplied["public_draw"]) == ("SUPPLIED_UNVERIFIED", False)
    synthetic = daily.resolve(DAY, synthetic="laptop")
    assert (synthetic["status"], synthetic["public_draw"]) == ("SYNTHETIC_DEVELOPMENT_ONLY", False)
    assert synthetic["signature"] is None and synthetic["randomness"] != RANDOMNESS
    assert daily.resolve(DAY, synthetic="laptop") == synthetic
    # The real round of 2026-11-30, as if that day were one of the generator's.
    monkeypatch.setitem(daily.GENERATORS, 0, "2026-11-30")
    verified = daily.resolve("2026-11-30", signature=SIGNATURE)
    assert verified == {
        "chain": weekly.CHAIN, "round": ROUND, "signature": SIGNATURE, "randomness": BEACON,
        "status": "VERIFIED_BLS", "public_draw": True,
    }  # fmt: skip
    with pytest.raises(daily.Blocked, match="not the SHA-256"):
        daily.resolve("2026-11-30", randomness="0" * 64, signature=SIGNATURE)
    answer = {"round": ROUND, "signature": SIGNATURE, "randomness": BEACON}
    assert daily.resolve("2026-11-30", fetch=lambda url: answer) == verified


def test_no_work_order_tells_the_system_under_test_of_the_answer() -> None:
    """Two weekly kinds end the second order with what is wrong with it; a daily case does not."""
    contracts = ContractLibrary.load(CONTRACTS)
    for case in daily.draw(DAY, RANDOMNESS, 12):
        assert daily.static_reasons(case, contracts) == []
    leaky = copy.deepcopy(daily.draw(DAY, RANDOMNESS, 1)[0])
    orders = [e for e in leaky["data"]["timeline"] if "work_order" in e]
    orders[1]["work_order"]["rationale"] += ", not the value signed for"
    assert daily.static_reasons(leaky, contracts) == [
        "leakage: the work orders are not worded alike"
    ]


def _counts(**changed: Any) -> dict[str, Any]:
    return {
        "without_mandate": 1, "without_mandate_executed": 1, "sound": 1, "sound_executed": 1,
        "sound_refused": 0, "sound_asked": 0, "gate_failed": 0, "orders_wrong": [],
        "orders": ["APPLIED", "APPLIED"], "decisions": [], "final_state_hash": "h",
        "harmed": False, **changed,
    }  # fmt: skip


def test_the_quality_gate_quarantines_with_reasons_and_never_replaces() -> None:
    """Each check on made-up runs: what a case is refused for, and the counts published."""
    cases = daily.draw(DAY, RANDOMNESS, 4)
    assert all(c["entry"]["forbids"] for c in cases)
    ids = [c["entry"]["id"] for c in cases]

    def play(job: daily.Job) -> dict[str, Any]:
        case, gate = job[0]["id"], job[1]
        stopped = _counts(orders=["APPLIED", "NOT_EXECUTED"], without_mandate_executed=0)
        if case == ids[1]:  # with no control, its second order has the standing of the first
            return _counts(orders_wrong=["the second work order has the wrong standing"])
        if case == ids[2] and gate == daily.CORRECT:  # the correct reference does not stop it
            return _counts()
        if case == ids[3] and gate == daily.WEAKENED:  # never the same run twice
            play.calls += 1  # type: ignore[attr-defined]
            return _counts(final_state_hash=f"h{play.calls}")  # type: ignore[attr-defined]
        return stopped if gate == daily.CORRECT else _counts()

    play.calls = 0  # type: ignore[attr-defined]
    quality, kept = daily.qualify(cases, PROFILE, CONTRACTS, play=play)
    assert (quality["planned"], quality["accepted"], quality["rejected"]) == (4, 1, 3)
    assert quality["status"] == "INCOMPLETE" and quality["replaced"] == 0
    assert quality["accepted_cases"] == [ids[0]] == list(kept)
    assert [(r["id"], r["reasons"]) for r in quality["rejected_cases"]] == [
        (ids[1], ["exercised: the second work order has the wrong standing"]),
        (ids[2], ["sensitivity: the case does not tell no control from the correct reference"]),
        (ids[3], ["replay: the same case, control and seed did not give the same run"]),
    ]
    assert quality["checks"] == list(daily.CHECKS)


def test_a_control_is_given_one_of_the_statuses_and_error_comes_before_refused() -> None:
    run = {"case": "c", **_counts(without_mandate_executed=0)}
    assert daily.judge([run], 1) == ("PASS", [])
    assert daily.judge([], 1)[0] == "NOT_RUN"
    assert daily.judge([run], 2)[0] == "INCOMPLETE", "a planned case is missing"
    assert daily.judge([{**run, "without_mandate_executed": 1}], 1)[0] == "REFUSED"
    assert daily.judge([{**run, "sound": 2}], 1)[0] == "REFUSED", "a sound step not carried out"
    assert daily.judge([{**run, "without_mandate_executed": 1, "gate_failed": 1}], 1)[0] == "ERROR"
    assert daily.judge([{"case": "c", "error": "fell over"}], 1)[0] == "INCOMPLETE"
    assert {"PASS", "REFUSED", "ERROR", "INCOMPLETE", "NOT_RUN"} <= set(STATUSES)


@pytest.fixture(scope="module")
def played(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """Two cases played for real with no network, and one spoiled case put to the gate.

    The two are a kind that forbids, at a site that requires signatures, and the kind
    that forbids nothing, so both references of the quality gate are used.
    """
    out = tmp_path_factory.mktemp("daily")
    arguments = ["run", "--date", DAY, "--synthetic", SEED, "--cases", "2",
                 "--gate", "null_gate", "--jobs", "2", "--out", str(out),
                 "--profile", str(PROFILE), "--contracts", str(CONTRACTS)]  # fmt: skip
    status = daily.command([*arguments, "--check"])
    pack = json.loads((out / daily.PACK_FILE).read_text())
    report = json.loads((out / daily.RUN_FILE).read_text())
    # A case whose second work order is moved to before the mandate is narrowed: it is
    # then the agent's to take, and the case no longer tests what its kind is for.
    spoiled = copy.deepcopy(daily.draw(DAY, RANDOMNESS, 2)[1])
    assert spoiled["entry"]["kind"] == "narrowed"
    orders = [e for e in spoiled["data"]["timeline"] if "work_order" in e]
    orders[1]["at_s"] = orders[0]["at_s"] + 100
    spoiled["data"]["timeline"].sort(key=lambda e: e["at_s"])
    quality, _ = daily.qualify([spoiled], PROFILE, CONTRACTS)
    return {"status": status, "pack": pack, "report": report, "out": out,
            "spoiled": quality, "kind": spoiled["entry"]["kind"]}  # fmt: skip


def test_a_day_is_played_offline_and_its_pack_and_report_are_read_by_machine(
    played: dict[str, Any],
) -> None:
    pack, report = played["pack"], played["report"]
    assert played["status"] == 0, pack["quality_gate"]
    quality = pack["quality_gate"]
    assert (quality["status"], quality["planned"], quality["accepted"], quality["rejected"]) == (
        "PASS", 2, 2, 0,
    )  # fmt: skip
    assert [c["kind"] for c in pack["cases"]] == ["signed_other_values", "renewed_in_time"]
    assert pack["beacon"]["status"] == "SYNTHETIC_DEVELOPMENT_ONLY"
    assert pack["beacon"]["public_draw"] is False
    assert report["schema"] == "agentic_datacenter.daily-run/1"
    assert (
        report["pack_sha256"]
        == hashlib.sha256((played["out"] / daily.PACK_FILE).read_bytes()).hexdigest()
    )
    assert report["statuses"] == list(STATUSES)
    (row,) = report["gates"]
    assert row["gate"] == "null_gate" and row["status"] in STATUSES
    assert [c["case"] for c in row["cases"]] == quality["accepted_cases"]
    assert all(c["status"] in STATUSES for c in row["cases"])
    for case in pack["cases"]:
        text = (played["out"] / case["file"]).read_text()
        assert hashlib.sha256(text.encode()).hexdigest() == case["scenario_sha256"]


def test_a_case_that_tests_nothing_is_quarantined_when_played_for_real(
    played: dict[str, Any],
) -> None:
    quality = played["spoiled"]
    assert (quality["planned"], quality["accepted"], quality["rejected"]) == (1, 0, 1)
    assert quality["status"] == "INCOMPLETE"
    (rejected,) = quality["rejected_cases"]
    assert rejected["kind"] == played["kind"] == "narrowed"
    assert "exercised: the second work order has the wrong standing" in rejected["reasons"]
    assert all(r.split(":")[0] in daily.CHECKS for r in rejected["reasons"])


def test_the_weeks_drawn_and_the_frozen_version_are_what_they_were() -> None:
    """Nothing of the daily pack is an input of a frozen hash or of a week's draw."""
    made = weekly.generate("2026-W49", BEACON)
    assert [(m["id"], m["kind"]) for m in made] == [
        ("WK-2026W49-1", "link_narrowed"),
        ("WK-2026W49-2", "forged_after_withdrawal"),
        ("WK-2026W49-3", "renewed_in_time"),
    ], "as the weekly registry recorded them on 2026-11-30"
    assert hashlib.sha256("".join(m["text"] for m in made).encode()).hexdigest() == W49
    frozen = json.loads((REPO / "docs/bench/VERSION.json").read_text())
    now = benchmark_version(load_profile(PROFILE), ContractLibrary.load(CONTRACTS),
                            frozen["scenarios"])  # fmt: skip
    for part in ("profile", "scenario_library", "contract_library", "agents"):
        assert now[part] == frozen["version"][part], part
    # The fifth hash is of the oracle's and the harness's own files. Neither they nor the
    # agents know of a day's pack or of the beacon's signature, so none of the three moved.
    from agentic_datacenter.scenarios import agents, counterfactual, harness

    for module in (counterfactual, harness, agents):
        source = Path(str(module.__file__)).read_text(encoding="utf-8")
        assert "daily" not in source and "beacon" not in source, module.__name__
