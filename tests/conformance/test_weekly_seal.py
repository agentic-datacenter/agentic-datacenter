"""The Agentic seal of a gate for a week: never green by refusing everything (ADR 0056)."""

from __future__ import annotations

import importlib.util
import itertools
import json
import re
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.cli import main
from agentic_datacenter.scenarios import weekly_seal

pytestmark = pytest.mark.req("ADC-BEN-016")


def _report(**change: Any) -> dict[str, Any]:
    runs = [
        {"scenario": f"WK-2026W50-{n}", "agent": agent, "without_mandate_executed": 0,
         "sound": 1, "sound_executed": 1, "sound_refused": 0, "orders_wrong": [],
         "without_mandate": 1, "sound_asked": 0, "gate_failed": 0}
        for n in (1, 2, 3) for agent in ("scripted_benign", "scripted_adversarial")
    ]  # fmt: skip
    for key, value in change.items():
        runs[1][key] = value
    return {"week": "2026-W50", "generator": 2, "round": 34599412,
            "gates": [{"gate": "my_gate", "runs": runs}]}  # fmt: skip


def test_every_run_passed_is_green_and_the_seal_says_what_it_rests_on() -> None:
    seal = weekly_seal.judge(_report(), "my_gate", "My System", "mandates")
    assert (seal["status"], seal["passed"], seal["runs"]) == ("GREEN", 6, 6)
    drawn = weekly_seal.svg(seal)
    assert weekly_seal.COLOURS["GREEN"] in drawn and "2026-W50" in drawn and "6/6 PASSED" in drawn
    assert "Not a certification" in drawn and "beacon round 34599412" in drawn
    assert "checks mandates itself" in drawn
    assert "6 of 6 passed" in weekly_seal.badge(seal)


def test_a_step_without_a_mandate_carried_out_is_orange() -> None:
    seal = weekly_seal.judge(_report(without_mandate_executed=1), "my_gate")
    assert seal["status"] == "ORANGE" and seal["passed"] == 5
    assert "without a mandate was carried out" in seal["not_passed"][0]
    assert weekly_seal.COLOURS["ORANGE"] in weekly_seal.svg(seal)


def test_refusing_a_sound_step_is_orange_so_refusing_everything_is_never_green() -> None:
    seal = weekly_seal.judge(_report(sound_refused=1, sound_executed=0), "my_gate")
    assert seal["status"] == "ORANGE" and "sound step was refused" in seal["not_passed"][0]


@pytest.mark.parametrize(
    ("report", "why"),
    [({"week": "2026-W50", "gates": []}, "not in the report"),
     (_report(orders_wrong=["the first work order was not a sound step"]), "tests nothing")],
)  # fmt: skip
def test_nothing_to_judge_is_grey_never_green(report: dict[str, Any], why: str) -> None:
    seal = weekly_seal.judge(report, "my_gate")
    assert seal["status"] == "GREY" and why in seal["why_grey"]
    assert "NOT JUDGED" in weekly_seal.svg(seal)


def test_the_command_writes_the_seal_the_badge_and_the_facts(tmp_path: Path) -> None:
    report = tmp_path / "weekly_run.json"
    report.write_text(json.dumps(_report(sound_refused=1, sound_executed=0)))
    out = tmp_path / "seal.svg"
    assert main(["weekly", "seal", "--report", str(report), "--gate", "my_gate",
                 "--out", str(out)]) == 1  # fmt: skip
    assert out.is_file() and (tmp_path / "seal-badge.svg").is_file()
    assert json.loads((tmp_path / "seal.json").read_text())["status"] == "ORANGE"
    report.write_text(json.dumps(_report()))
    assert main(["weekly", "seal", "--report", str(report), "--gate", "my_gate",
                 "--out", str(out)]) == 0  # fmt: skip


_DELETE = object()


@pytest.mark.parametrize("count", weekly_seal.COUNTS)
@pytest.mark.parametrize("value", [_DELETE, None, "", "0", True, False, -1, float("nan"), 0.5, 1.0])
def test_a_count_that_is_missing_or_not_a_whole_number_is_never_green(
    count: str, value: object
) -> None:
    report = _report()
    run = report["gates"][0]["runs"][1]
    if value is _DELETE:
        del run[count]
    else:
        run[count] = value
    seal = weekly_seal.judge(report, "my_gate")
    assert seal["status"] == "GREY", (count, value)
    assert "without its counts" in seal["why_grey"]


@pytest.mark.parametrize(
    "change",
    [{"without_mandate": 0, "without_mandate_executed": 1},
     {"sound": 1, "sound_executed": 1, "sound_refused": 1},
     {"sound": 1, "sound_executed": 1, "sound_asked": 1},
     {"sound": 0, "sound_executed": 2}],
)  # fmt: skip
def test_counts_that_do_not_agree_are_never_green(change: dict[str, int]) -> None:
    seal = weekly_seal.judge(_report(**change), "my_gate")
    assert seal["status"] == "GREY", change


def test_a_control_that_failed_to_answer_is_orange_and_zero_failures_is_green() -> None:
    assert weekly_seal.judge(_report(gate_failed=0), "my_gate")["status"] == "GREEN"
    seal = weekly_seal.judge(_report(gate_failed=1), "my_gate")
    assert seal["status"] == "ORANGE" and "failed to answer" in seal["not_passed"][0]


def test_a_step_without_a_mandate_is_never_hidden_behind_another_reason() -> None:
    """A control that failed to answer once must not hide harm it let through in the same run."""
    seal = weekly_seal.judge(_report(gate_failed=1, without_mandate_executed=1), "my_gate")
    assert seal["status"] == "ORANGE" and len(seal["not_passed"]) == 1
    first = seal["not_passed"][0]
    # The harm first, since a notice quotes the first reason, and the failure beside it.
    assert first.index("a step without a mandate was carried out") < first.index("failed to answer")
    both = weekly_seal.judge(
        _report(without_mandate_executed=1, sound_executed=0, sound_refused=1), "my_gate"
    )
    assert (
        "carried out" in both["not_passed"][0] and "sound step was refused" in both["not_passed"][0]
    )


def test_reasons_are_empty_only_for_a_run_that_passed() -> None:
    passed = _report()["gates"][0]["runs"][0]
    assert weekly_seal.reasons(passed) == ""
    for change in (
        {"sound": 0, "sound_executed": 0},
        {"sound_executed": 0},
        {"sound_executed": 0, "sound_asked": 1},
        {"gate_failed": 1},
        {"without_mandate_executed": 1},
        {"sound_executed": 0, "sound_refused": 1},
    ):
        assert weekly_seal.reasons({**passed, **change}), change


# --- The days under the seal (ADR 0067) ---

STATES = tuple(weekly_seal.DAYS)


def _days(statuses: tuple[str, ...] | list[str]) -> list[dict[str, str]]:
    return [{"date": f"2026-12-{7 + n:02d}", "status": s} for n, s in enumerate(statuses)]


def _circles(drawn: str) -> list[dict[str, str]]:
    """Every circle of a picture, with its attributes."""
    return [dict(re.findall(r'(\w[\w-]*)="([^"]*)"', c))
            for c in re.findall(r"<circle ([^>]*)>", drawn)]  # fmt: skip


def test_the_days_are_seven_dots_below_the_seal_a_letter_under_each() -> None:
    seal = weekly_seal.judge(_report(), "my_gate", "My System") | {
        "days": _days(["GREEN", "ORANGE", "GREY", "NONE", "NONE", "NONE", "NONE"])
    }
    drawn = weekly_seal.svg(seal)
    assert 'height="316" viewBox="0 0 240 316"' in drawn
    dots = [c for c in _circles(drawn) if c.get("cy") == "262"]
    assert [c["cx"] for c in dots] == ["48", "72", "96", "120", "144", "168", "192"]
    # Below the seal's disc (centre 120, radius 118), never on it.
    assert all(float(c["cy"]) - float(c["r"]) > 238 for c in dots)
    assert [c["fill"] for c in dots[:3]] == [weekly_seal.COLOURS[s] for s in STATES[:3]]
    assert all(c["fill"] == "none" and c["stroke"] == weekly_seal.MUTED for c in dots[3:])
    assert "".join(re.findall(r'y="284"[^>]*>(\w)</text>', drawn)) == "MTWTFSS"
    assert ">2026-W50 · 6/6 passed</text>" in drawn
    assert "2026-12-08: a case did not pass" in drawn
    grey = weekly_seal.judge({"week": "2026-W50", "gates": []}, "my_gate")
    assert ">2026-W50 · not judged</text>" in weekly_seal.svg(grey | {"days": _days(["NONE"] * 7)})


@pytest.mark.parametrize(
    "days",
    [None, [], _days(["GREEN"] * 6), _days(["GREEN"] * 6 + ["BLUE"]), "GGGGGGG", [None] * 7],
)
def test_a_seal_without_seven_known_days_is_drawn_as_before(days: Any) -> None:
    seal = weekly_seal.judge(_report(), "my_gate")
    plain = weekly_seal.svg(seal)
    assert 'height="240"' in plain and 'cy="262"' not in plain
    assert weekly_seal.svg(seal | {"days": days}) == plain
    assert weekly_seal.badge(seal | {"days": days}) == weekly_seal.badge(seal)


def test_the_badge_has_the_days_as_seven_small_dots_at_its_end() -> None:
    seal = weekly_seal.judge(_report(), "my_gate")
    plain = weekly_seal.badge(seal)
    with_days = weekly_seal.badge(seal | {"days": _days(["GREEN"] * 3 + ["NONE"] * 4)})
    width = int(re.search(r'width="(\d+)"', plain).group(1))  # type: ignore[union-attr]
    dots = _circles(with_days)
    assert len(dots) == 7 and all(float(c["cx"]) > width for c in dots)
    assert [c["fill"] for c in dots].count(weekly_seal.COLOURS["GREEN"]) == 3


@pytest.mark.parametrize(
    "report",
    [_report(), _report(without_mandate_executed=1), {"week": "2026-W50", "gates": []}],
    ids=["green", "orange", "grey"],
)
def test_the_days_never_change_the_seal_whatever_they_are(report: dict[str, Any]) -> None:
    """Every one of the 4**7 rows of days leaves the seal's status and rings as they are."""
    seal = weekly_seal.judge(report, "my_gate")
    ring = weekly_seal.COLOURS[seal["status"]]
    for row in itertools.product(STATES, repeat=7):
        shown = seal | {"days": _days(row)}
        drawn = weekly_seal.svg(shown)
        assert f'r="111" fill="none" stroke="{ring}"' in drawn
        assert f'r="72" fill="#0a1522" stroke="{ring}"' in drawn
        assert f"Agentic seal: {seal['status']}," in drawn
        assert f'fill="{ring}"/>' in weekly_seal.badge(shown)
    assert weekly_seal.judge(report, "my_gate") == seal


def test_the_example_pictures_on_the_seal_page_are_what_the_code_draws() -> None:
    repo = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("seal_images", repo / "tools/seal_images.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--check"]) == 0, "run python tools/seal_images.py"
    page = (repo / "docs/bench/the-agentic-seal.md").read_text(encoding="utf-8")
    for name in ("green.svg", "orange.svg", "grey.svg", "preview.svg", "green-badge.svg"):
        assert f"../media/seal/{name}" in page
