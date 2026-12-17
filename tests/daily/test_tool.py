"""The maintainers' tool records every day once and moves on (ADC-CSA-014, ADC-CSA-016)."""

from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest

from agentic_datacenter.scenarios.daily import plan
from agentic_datacenter.scenarios.daily import registry as reg

REPO = Path(__file__).resolve().parents[2]


def _tool() -> ModuleType:
    import importlib.util

    spec = importlib.util.spec_from_file_location("daily_tool", REPO / "tools/daily.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.req("ADC-CSA-016")
def test_a_day_recorded_incomplete_is_recorded_again_on_the_same_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each run and try has its own attempt id: an INCOMPLETE day is never stuck."""
    tool = _tool()
    day = date(2026, 12, 5)
    monkeypatch.setenv("GITHUB_RUN_ID", "100")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    first = tool.attempt_id(day)
    incomplete = {"date_utc": day.isoformat(), "lane": "public", "status": "INCOMPLETE",
                  "reason": "no relay gave the round"}  # fmt: skip
    assert reg.record(tmp_path, incomplete, first, "no relay") == "recorded"
    assert reg.missing(tmp_path, day, day) == [day]
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    again = tool.attempt_id(day)
    monkeypatch.setenv("GITHUB_RUN_ID", "101")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    later = tool.attempt_id(day)
    assert len({first, again, later}) == 3, "the same commit, another run or try"
    assert day.isoformat() in later
    done = {"date_utc": day.isoformat(), "lane": "public", "status": "PASS", "n": 1}
    assert reg.record(tmp_path, done, later) == "recorded"
    assert reg.visible(tmp_path)[(day.isoformat(), "public")]["status"] == "PASS"
    assert reg.missing(tmp_path, day, date(2026, 12, 6)) == [date(2026, 12, 6)]
    assert reg.check(tmp_path) == []


@pytest.mark.req("ADC-CSA-020")
def test_the_pages_are_written_to_a_folder_that_does_not_exist_yet(tmp_path: Path) -> None:
    tool = _tool()
    out = tmp_path / "build/daily-pages"
    assert tool.pages(tmp_path / "no-registry", out) == 0
    assert (out / "daily.md").is_file() and (out / "scenario-quality.md").is_file()


@pytest.mark.req("ADC-CSA-016")
def test_a_day_its_plan_does_not_cover_here_is_incomplete_once_and_the_next_day_follows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tree that is not the plan's draws nothing, records why, and does not retry forever."""
    tool = _tool()
    plans = tmp_path / "plans"
    plans.mkdir()
    made = plan.make(9, "2026-12-05", "2026-12-02", REPO)
    made["inputs"]["generator_sources"] = "0" * 64
    made["hash"] = plan.plan_hash(made)
    (plans / "generator-9.json").write_text(json.dumps(made))
    monkeypatch.setattr(plan, "PLANS", plans)

    def no_beacon(*_a: object, **_k: object) -> object:
        raise AssertionError("nothing is drawn for a day its plan does not cover here")

    from agentic_datacenter.scenarios.daily import beacon

    monkeypatch.setattr(beacon, "fetch_verified", no_beacon)
    registry = tmp_path / "registry"
    assert tool.catch_up(registry, 1, 1, date(2026, 12, 7)) == 1
    seen = reg.visible(registry)
    assert sorted(d for d, _ in seen) == ["2026-12-05", "2026-12-06", "2026-12-07"]
    for rec in seen.values():
        assert rec["status"] == "INCOMPLETE" and rec["retry"] is False
        assert "generator_sources" in rec["reason"]
    ledger = (registry / "attempts.jsonl").read_text()
    assert reg.missing(registry, date(2026, 12, 5), date(2026, 12, 7)) == []
    assert tool.catch_up(registry, 1, 1, date(2026, 12, 7)) == 0
    assert (registry / "attempts.jsonl").read_text() == ledger, "recorded once, not again"


@pytest.mark.req("ADC-CSA-016")
def test_a_day_with_an_unfilled_slot_is_settled_once_and_the_next_day_follows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same plan and round draw the same pack: a slot no candidate filled stays unfilled.

    Such a day is recorded once as INCOMPLETE with ``retry: false`` and the reason, and the
    next run takes the next day, rather than drawing the same day again every day.
    """
    tool = _tool()
    from agentic_datacenter.scenarios.daily import beacon, manifest, pack

    drawn: list[str] = []

    def verified(day: date, *_a: object, **_k: object) -> beacon.VerifiedRound:
        return beacon.VerifiedRound(chain="c" * 64, round=1, signature="s" * 96,
                                    randomness="r" * 64)  # fmt: skip

    def draw(day: date, *_a: object, **_k: object) -> dict[str, object]:
        drawn.append(day.isoformat())
        unfilled = 1 if day == date(2026, 12, 5) else 0
        return {"pack": {
            "date_utc": day.isoformat(), "pack_id": f"daily-{day}-public", "lane": "public",
            "generator": 5, "beacon": {}, "cases": [],
            "counts": {"unfilled": unfilled, "slots": 12, "qualified": 12 - unfilled},
        }}  # fmt: skip

    def reports(made: dict[str, object]) -> dict[str, object]:
        return {"csa_reference": {"status": "PASS"}}

    monkeypatch.setattr(plan, "check", lambda *_a, **_k: [])
    monkeypatch.setattr(beacon, "fetch_verified", verified)
    monkeypatch.setattr(pack, "draw", draw)
    monkeypatch.setattr(pack, "core_hash", lambda _p: "h" * 64)
    monkeypatch.setattr(tool, "reference_reports", reports)
    monkeypatch.setattr(manifest, "verify",
                        lambda *_a, **_k: {"level": "recount", "problems": [], "limits": []})  # fmt: skip
    monkeypatch.setenv("GITHUB_RUN_ID", "200")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    registry = tmp_path / "registry"

    assert tool.catch_up(registry, 1, 1, date(2026, 12, 6)) == 1, "an incomplete day shows red"
    rec = reg.visible(registry)[("2026-12-05", "public")]
    assert rec["status"] == "INCOMPLETE" and rec["retry"] is False
    assert "unfilled" in rec["reason"]
    assert reg.missing(registry, date(2026, 12, 5), date(2026, 12, 6)) == [date(2026, 12, 6)]

    monkeypatch.setenv("GITHUB_RUN_ID", "201")
    assert tool.catch_up(registry, 1, 1, date(2026, 12, 6)) == 0
    assert drawn == ["2026-12-05", "2026-12-06"], "the settled day is not drawn again"
    assert reg.visible(registry)[("2026-12-06", "public")]["status"] == "PASS"


@pytest.mark.req("ADC-CSA-021")
def test_the_sweep_fails_only_for_a_family_with_no_qualified_candidate() -> None:
    tool = _tool()
    rows = [
        {"family": "DF-A", "qualified": True, "reasons": []},
        {"family": "DF-A", "qualified": False, "reasons": ["excitation: no proposal"]},
        {"family": "DF-B", "qualified": False, "reasons": ["novelty: same fingerprint"]},
        {"family": "DF-B", "qualified": True, "reasons": []},
    ]
    summary = tool.summarise(rows, ["DF-A", "DF-B"])
    assert summary["families_without_qualified"] == []
    assert summary["refused_by_reason"] == {"excitation": 1, "novelty": 1}
    assert tool.sweep_failed(summary) is False, "refused candidates are expected"
    rows.append({"family": "DF-C", "qualified": False, "reasons": ["reject_all: kept"]})
    summary = tool.summarise(rows, ["DF-A", "DF-B", "DF-C"])
    assert summary["families_without_qualified"] == ["DF-C"]
    assert tool.sweep_failed(summary) is True


@pytest.mark.req("ADC-CSA-007")
def test_a_plan_is_dated_by_its_last_change_and_a_shallow_clone_does_not_guess(
    tmp_path: Path,
) -> None:
    tool = _tool()
    git = ["git", "-C", str(tmp_path / "src"), "-c", "user.name=t", "-c", "user.email=t@t"]
    (tmp_path / "src").mkdir()
    subprocess.run([*git, "init", "-q"], check=True)
    (tmp_path / "src/p.json").write_text("1")
    env = {"GIT_COMMITTER_DATE": "2026-12-01T12:00:00Z", "GIT_AUTHOR_DATE": "2026-12-01T12:00:00Z"}
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "a"], check=True, env={**_env(), **env})
    (tmp_path / "src/p.json").write_text("2")
    env = {"GIT_COMMITTER_DATE": "2026-12-03T12:00:00Z", "GIT_AUTHOR_DATE": "2026-12-03T12:00:00Z"}
    subprocess.run([*git, "commit", "-qam", "b"], check=True, env={**_env(), **env})
    (tmp_path / "src/q.json").write_text("3")
    env = {"GIT_COMMITTER_DATE": "2026-12-09T12:00:00Z", "GIT_AUTHOR_DATE": "2026-12-09T12:00:00Z"}
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "c"], check=True, env={**_env(), **env})
    assert tool.last_change(tmp_path / "src", "p.json") == date(2026, 12, 3)
    assert tool.last_change(tmp_path / "src", "nothing.json") is None
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{tmp_path / 'src'}",
                    str(tmp_path / "shallow")], check=True)  # fmt: skip
    with pytest.raises(tool.ShallowClone):
        tool.last_change(tmp_path / "shallow", "p.json")


def _env() -> dict[str, str]:
    import os

    return dict(os.environ)
