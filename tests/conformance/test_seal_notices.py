"""A notice before a seal turns orange or grey, so it can be fixed in time (ADR 0066).

The GitHub API is replaced by a stand-in serving a participant's repository, its
workflow file, its runs, their artifacts and jobs, and the registration issue with
its comments. Each preview is judged as the seal is; a notice is posted once for a
week and reason, on the registration issue, to the one who opened it. The label of
what a system checks itself comes from its run, not from its entry alone.
"""

from __future__ import annotations

import base64
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))
import test_weekly_seals as base  # noqa: E402
from test_weekly_seals import world  # noqa: E402, F401 - the fixture

from agentic_datacenter.scenarios import weekly, weekly_seal  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
WEEK = base.WEEK
EXAMPLE = (REPO / "examples/ci/agentic-datacenter.yml").read_text(encoding="utf-8")
ISSUE = "https://github.com/agentic-datacenter/agentic-datacenter/issues/89"
#: A Tuesday of the week, 11:00 in Oslo.
TUESDAY = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
pytestmark = pytest.mark.req("ADC-BEN-016")


def _without_attest() -> str:
    data = yaml.safe_load(EXAMPLE)
    del data["jobs"]["attest"]
    return yaml.safe_dump(data)


class Site(base.Runs):
    """One participant's repository and this project's registration issue, as GitHub answers."""

    def __init__(self, runs: list[tuple[dict[str, Any], bytes | None]], workflow: str = EXAMPLE,
                 default: str = "main", attest: str | None = "success",
                 files: dict[str, str] | None = None) -> None:  # fmt: skip
        """*attest* is what the runs' job ``attest`` came to; None: the runs had no such job."""
        super().__init__(runs)
        self.workflow, self.default, self.attest = workflow, default, attest
        #: The workflow file on a branch other than the entry's, by branch.
        self.files = files or {}
        self.comments: list[dict[str, Any]] = []
        self.posted: list[str] = []

    def __call__(self, url: str) -> bytes:
        if "/issues/89" in url:
            if url.endswith("/comments?per_page=100"):
                return json.dumps(self.comments).encode()
            return json.dumps({"user": {"login": "maintainer"}}).encode()
        if "/contents/" in url:
            ref = url.rsplit("?ref=", 1)[-1]
            content = base64.b64encode(self.files.get(ref, self.workflow).encode()).decode()
            return json.dumps({"content": content}).encode()
        if "/jobs?" in url:
            jobs = [{"id": 1, "name": "gate (canary)", "conclusion": "success"},
                    {"id": 2, "name": "attest", "conclusion": self.attest}]  # fmt: skip
            if "attest:" not in self.workflow or self.attest is None:
                jobs = jobs[:1]
            return json.dumps({"jobs": jobs, "total_count": len(jobs)}).encode()
        if url.endswith("/actions/workflows/agentic-datacenter.yml"):
            path = ".github/workflows/agentic-datacenter.yml"
            return json.dumps({"state": "active", "path": path}).encode()
        if url.endswith("/repos/someone/nti"):
            return json.dumps({"default_branch": self.default, "private": False}).encode()
        return super().__call__(url)

    def post(self, url: str, body: dict[str, Any]) -> dict[str, Any]:
        assert url.endswith("/repos/agentic-datacenter/agentic-datacenter/issues/89/comments")
        self.comments.append({"body": body["body"]})
        self.posted.append(body["body"])
        return {"html_url": f"{ISSUE}#issuecomment-{len(self.posted)}"}


@pytest.fixture
def people(world: dict[str, Path]) -> dict[str, Path]:  # noqa: F811 - the fixture
    """The world of the seal tests, with the entry's registration issue of this project."""
    for path in world["people"].glob("*.yaml"):
        entry = yaml.safe_load(path.read_text())
        entry["enrolled"]["issue"] = ISSUE
        path.write_text(yaml.safe_dump(entry))
    return world


def _notify(people: dict[str, Path], site: Site, verify: Any = None, now: datetime = TUESDAY,
            tool: Any = None, dry_run: bool = False) -> list[str]:  # fmt: skip
    tool = tool or base._tool()
    return list(tool.notify(people["registry"], site, people["people"], verify or base.verified(),
                            now, site.post, dry_run))  # fmt: skip


def _report(checks: str | None = "mandates", **given: Any) -> bytes:
    report = json.loads(base._report(**given))
    if checks is not None:
        report["gates"][0]["checks_itself"] = checks
    return json.dumps(report).encode()


def test_a_preview_that_is_green_tells_nothing(people: dict[str, Path]) -> None:
    site = Site([(base.run_of(7), _report())])
    assert _notify(people, site) == []
    assert site.posted == []


def test_a_daily_run_is_never_the_run_a_notice_is_about(people: dict[str, Path]) -> None:
    """A daily run has no weekly report, and is never the week's run (ADR 0067)."""
    daily = base.run_of(9, "2026-12-08T05:47:00Z", display_title=base.DAILY)
    site = Site([(base.run_of(7), _report()), (daily, None)])
    assert _notify(people, site) == [] and site.posted == []
    # The weekly run gave no report: the notice names it, not the newer daily run.
    site = Site([(base.run_of(7), None), (daily, None)])
    _notify(people, site)
    assert len(site.posted) == 1 and "run 7 (success) gives no weekly report" in site.posted[0]


def test_a_preview_that_is_orange_is_told_once_with_why_and_by_when(
    people: dict[str, Path],
) -> None:
    site = Site([(base.run_of(7), _report(executed=1))])
    tool = base._tool()
    _notify(people, site, tool=tool)
    assert len(site.posted) == 1, "one comment, and none for the entries without consent or ci"
    text = site.posted[0]
    assert text.startswith("<!-- agentic-datacenter:seal-notice nti 2026-W50 orange -->")
    assert "@maintainer" in text and "will be ORANGE" in text
    assert "a step without a mandate was carried out" in text
    assert "/actions/runs/7" in text and "What to change" in text
    # The week has no counted run yet: one started by hand counts, else the schedule's.
    assert "the first run of `agentic-datacenter.yml` on `main` you start by hand" in text
    assert "2026-W51, Monday 14 December 2026 at 05:17 Europe/Oslo time (04:17 UTC)" in text
    assert text.rstrip().endswith("(docs/bench/participants/README.md)."), "nothing after it"
    # The same state the next day, and the day after: nothing more.
    _notify(people, site, tool=tool)
    _notify(people, site, tool=tool, now=TUESDAY.replace(day=9))
    assert len(site.posted) == 1
    kept = json.loads((people["registry"] / "seals/nti/notices.json").read_text())
    assert [(t["week"], t["code"]) for t in kept["told"]] == [(WEEK, "orange")]


def test_a_notice_on_the_issue_already_is_not_posted_again(people: dict[str, Path]) -> None:
    site = Site([(base.run_of(7), _report(executed=1))])
    site.comments.append({"body": "<!-- agentic-datacenter:seal-notice nti 2026-W50 orange -->"})
    _notify(people, site)
    assert site.posted == []


def test_once_a_week_is_counted_the_notice_is_for_the_next_and_says_when_it_runs(
    people: dict[str, Path],
) -> None:
    site = Site([(base.run_of(7), _report(executed=1))])
    tool = base._tool()
    issued = tool.issue(people["registry"], WEEK, site, people["people"], base.verified())
    assert [s["status"] for s in issued] == ["ORANGE"]
    _notify(people, site, tool=tool)
    assert len(site.posted) == 1, "the seal issued and the preview, for one reason: one comment"
    text = site.posted[0]
    assert "seal-notice nti 2026-W51 orange" in text
    assert "the seal of 2026-W50 was issued ORANGE, and it stays so" in text
    assert "Monday 14 December 2026 at 05:17 Europe/Oslo time (04:17 UTC)" in text
    seal = json.loads((people["registry"] / f"seals/nti/{WEEK}.json").read_text())
    assert seal["status"] == "ORANGE", "a notice changes no seal"


def test_a_reason_that_stands_is_not_told_again_the_next_week(people: dict[str, Path]) -> None:
    """Told once for W50; the seal is issued orange and the same reason stands: no more."""
    site = Site([(base.run_of(7), _report(executed=1))])
    tool = base._tool()
    _notify(people, site, tool=tool)
    assert len(site.posted) == 1 and "2026-W50 orange" in site.posted[0]
    tool.issue(people["registry"], WEEK, site, people["people"], base.verified())
    for day in (9, 10, 15, 22, 29):
        _notify(people, site, tool=tool, now=TUESDAY.replace(day=day))
    assert len(site.posted) == 1, "the issued seal says it; the reason was told"


def test_a_reason_that_went_away_and_came_back_is_told_again_not_soon(
    people: dict[str, Path],
) -> None:
    orange = Site([(base.run_of(7), _report(executed=1))])
    green = Site([(base.run_of(7), _report())])
    tool = base._tool()
    _notify(people, orange, tool=tool)
    _notify(people, green, tool=tool, now=TUESDAY.replace(day=9))
    _notify(people, orange, tool=tool, now=TUESDAY.replace(day=10))
    assert len(orange.posted) == 1, "back within fourteen days: not told again"
    # Of a later week, by the rule itself: gone, and back after fourteen days, it is told.
    told = {"told": [{"week": WEEK, "code": "orange", "told": TUESDAY.isoformat()}]}
    notice = tool.Notice("orange", "ORANGE", "why", "change")
    later = TUESDAY.replace(day=22)
    assert tool._due({**told, "standing": []}, "2026-W52", notice, later)
    assert not tool._due({**told, "standing": ["orange"]}, "2026-W52", notice, later)
    assert not tool._due({**told, "standing": []}, "2026-W51", notice, TUESDAY.replace(day=21))


def test_a_failed_preview_does_not_make_a_standing_reason_new(people: dict[str, Path]) -> None:
    site = Site([(base.run_of(7), _report(executed=1))])
    tool = base._tool()
    _notify(people, site, tool=tool)

    def broken(url: str) -> bytes:
        if "/issues/" in url:
            return site(url)
        raise OSError("down")

    broken.post = site.post  # type: ignore[attr-defined]
    _notify(people, broken, tool=tool, now=TUESDAY.replace(day=9))  # type: ignore[arg-type]
    kept = json.loads((people["registry"] / "seals/nti/notices.json").read_text())
    assert kept["standing"] == ["orange"]


def test_a_second_reason_waits_three_days_unless_the_counted_run_is_near(
    people: dict[str, Path],
) -> None:
    """Told on Tuesday; a wrong branch on Wednesday waits until two days before Monday.

    W50 is counted, so the next counted run is Monday 14 December, 04:17 UTC.
    """
    tool = base._tool()
    orange = Site([(base.run_of(7), _report(executed=1))])
    tool.issue(people["registry"], WEEK, orange, people["people"], base.verified())
    _notify(people, orange, tool=tool)
    assert len(orange.posted) == 1
    site = Site([(base.run_of(7), _report())], default="master")
    site.comments.append({"body": "told orange"})
    _notify(people, site, tool=tool, now=TUESDAY.replace(day=9))
    _notify(people, site, tool=tool, now=TUESDAY.replace(day=10))
    assert site.posted == [], "within three days of the last comment, the run five days off"
    # Saturday 12 December, 10:00 UTC: Monday 14, 04:17 UTC, is less than two days off.
    _notify(people, site, tool=tool, now=TUESDAY.replace(day=12))
    assert len(site.posted) == 1 and "2026-W51 branch" in site.posted[0]


def test_an_entry_with_notices_off_is_told_nothing_and_still_sealed(
    people: dict[str, Path],
) -> None:
    path = people["people"] / "nti.yaml"
    entry = yaml.safe_load(path.read_text())
    entry["ci"]["notices"] = False
    path.write_text(yaml.safe_dump(entry))
    site = Site([(base.run_of(7), _report(executed=1))], default="master")
    tool = base._tool()
    assert _notify(people, site, tool=tool) == [] and site.posted == []
    issued = tool.issue(people["registry"], WEEK, site, people["people"], base.verified())
    assert [s["status"] for s in issued] == ["ORANGE"]
    assert _notify(people, site, tool=tool, now=TUESDAY.replace(day=9)) == []


def test_grey_for_want_of_the_attest_job_names_it(people: dict[str, Path]) -> None:
    site = Site([(base.run_of(7), _report())], workflow=_without_attest())
    _notify(people, site, verify=base.none)
    assert len(site.posted) == 1
    assert "nti 2026-W50 no_attest_job" in site.posted[0] and "will be GREY" in site.posted[0]
    assert "job `attest`" in site.posted[0]


def test_grey_because_a_run_was_not_attested_says_what_its_attest_job_came_to(
    people: dict[str, Path],
) -> None:
    site = Site([(base.run_of(7), _report())], attest="failure")
    _notify(people, site, verify=base.none)
    assert len(site.posted) == 1 and "not_attested" in site.posted[0]
    assert "its job `attest` came to failure" in site.posted[0]


def test_one_cause_is_told_once_a_week_whatever_reason_names_it(people: dict[str, Path]) -> None:
    """A workflow without `attest`, then a run of it not attested: one cause, one comment."""
    site = Site([(base.run_of(7), _report())], workflow=_without_attest(), attest="failure")
    tool = base._tool()
    _notify(people, site, verify=base.none, tool=tool)
    assert len(site.posted) == 1 and "nti 2026-W50 no_attest_job" in site.posted[0]
    # The next day the workflow has the job, and the run's job `attest` failed: the same cause.
    site.workflow = EXAMPLE
    _notify(people, site, verify=base.none, tool=tool, now=TUESDAY.replace(day=9))
    assert len(site.posted) == 1, "told already, under another name"
    # Nor from the mark on the issue alone, when what was kept is lost.
    (people["registry"] / "seals/nti/notices.json").unlink()
    _notify(people, site, verify=base.none, tool=tool, now=TUESDAY.replace(day=10))
    assert len(site.posted) == 1, "the mark of the same cause is on the issue already"
    # The next week the cause still stands, under the other name: it was told once.
    site.comments.clear()
    _notify(people, site, verify=base.none, tool=tool, now=TUESDAY.replace(day=15))
    assert len(site.posted) == 1, "a cause is told once while it stands, whichever name"


def test_a_run_made_before_the_workflow_had_its_attest_job_is_not_told_to_keep_it(
    people: dict[str, Path],
) -> None:
    """The workflow attests now; the run judged predates it, so that run says nothing about it."""
    site = Site([(base.run_of(7), _report())], attest=None)
    _notify(people, site, verify=base.none)
    assert site.posted == [], "wait for a run of the workflow as it is"
    # What else that run shows is still told.
    site = Site([(base.run_of(7), _report(executed=1))], attest=None)
    (people["registry"] / "seals/nti/notices.json").unlink(missing_ok=True)
    _notify(people, site, verify=base.none)
    assert len(site.posted) == 1 and "nti 2026-W50 orange" in site.posted[0]


def test_a_run_whose_attesting_job_has_another_name_is_still_told(
    people: dict[str, Path],
) -> None:
    """The step that attests may be in a job of any name: a failed run of it is not one older."""
    data = yaml.safe_load(EXAMPLE)
    data["jobs"]["sign"] = data["jobs"].pop("attest")

    class Renamed(Site):
        def __call__(self, url: str) -> bytes:
            if "/jobs?" in url:
                jobs = [{"id": 1, "name": "gate (canary)", "conclusion": "success"},
                        {"id": 2, "name": "sign", "conclusion": "failure"}]  # fmt: skip
                return json.dumps({"jobs": jobs, "total_count": len(jobs)}).encode()
            return super().__call__(url)

    site = Renamed([(base.run_of(7), _report())], workflow=yaml.safe_dump(data))
    _notify(people, site, verify=base.none)
    assert len(site.posted) == 1 and "nti 2026-W50 not_attested" in site.posted[0]
    assert "its job `sign` came to failure" in site.posted[0]


def test_scheduled_runs_on_another_branch_than_the_entry_counts_are_told(
    people: dict[str, Path],
) -> None:
    site = Site([(base.run_of(7), _report())], default="master")
    _notify(people, site)
    assert len(site.posted) == 1 and "seal-notice nti 2026-W50 branch" in site.posted[0]
    assert "`master`" in site.posted[0] and "ci.branch" in site.posted[0]


def _relay(
    to: str = "main", workflow: str = "agentic-datacenter.yml", cron: str = "3 6 * * 1"
) -> str:
    """A default branch's workflow whose Monday schedule starts the workflow on *to*."""
    return yaml.safe_dump({
        "name": "agentic-datacenter",
        "on": {"schedule": [{"cron": cron}], "workflow_dispatch": {}},
        "jobs": {"relay": {
            "if": "github.event_name == 'schedule'", "runs-on": "ubuntu-latest",
            "permissions": {"actions": "write"},
            "steps": [{"run": f'gh workflow run {workflow} --repo "$GITHUB_REPOSITORY" '
                              f'--ref {to} -f result="$RESULT"'}],
        }},
    }, sort_keys=False)  # fmt: skip


def test_a_default_branch_whose_schedule_starts_the_run_on_the_entrys_branch_is_not_told(
    people: dict[str, Path],
) -> None:
    """GitHub schedules only on the default branch; a relay from there to ``ci.branch`` counts."""
    site = Site([(base.run_of(7), _report())], default="master", files={"master": _relay()})
    assert _notify(people, site) == []


def test_a_relay_to_another_branch_or_workflow_is_still_told(people: dict[str, Path]) -> None:
    for relay in (_relay(to="dev"), _relay(to="main-old"), _relay(workflow="other.yml"),
                  _relay(cron="17 4 1 * *")):  # fmt: skip
        site = Site([(base.run_of(7), _report())], default="master", files={"master": relay})
        (people["registry"] / "seals/nti/notices.json").unlink(missing_ok=True)
        _notify(people, site)
        assert len(site.posted) == 1 and "2026-W50 branch" in site.posted[0], relay
        assert "gh workflow run agentic-datacenter.yml --ref main" in site.posted[0]


def test_a_relayed_week_is_due_at_the_default_branchs_monday_time(people: dict[str, Path]) -> None:
    site = Site([(base.run_of(7), _report(executed=1))], default="master",
                files={"master": _relay(cron="3 6 * * 1")})  # fmt: skip
    _notify(people, site)
    assert len(site.posted) == 1 and "orange" in site.posted[0]
    assert "Monday 14 December 2026 at 07:03 Europe/Oslo time (06:03 UTC)" in site.posted[0]


def test_relays_to_reads_only_the_dispatch_of_that_workflow_on_that_branch() -> None:
    tool = base._tool()
    relay = yaml.safe_load(_relay(to="dev"))
    assert tool.relays_to(relay, "agentic-datacenter.yml", "dev")
    assert not tool.relays_to(relay, "agentic-datacenter.yml", "de")
    assert not tool.relays_to(relay, "datacenter.yml", "dev")
    assert not tool.relays_to(yaml.safe_load(EXAMPLE), "agentic-datacenter.yml", "main")
    assert not tool.relays_to(None, "agentic-datacenter.yml", "dev")


def test_an_entry_without_ci_or_consent_is_told_nothing(people: dict[str, Path]) -> None:
    path = people["people"] / "nti.yaml"
    entry = yaml.safe_load(path.read_text())
    del entry["ci"]
    path.write_text(yaml.safe_dump(entry))
    site = Site([(base.run_of(7), _report(executed=1))])
    _notify(people, site)
    assert site.posted == []


def test_a_dry_run_prints_the_comment_and_posts_and_keeps_nothing(
    people: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    site = Site([(base.run_of(7), _report(executed=1))])
    _notify(people, site, dry_run=True)
    assert site.posted == []
    assert "would comment on" in capsys.readouterr().out
    assert not (people["registry"] / "seals/nti/notices.json").exists()


def test_a_label_the_entry_declares_and_the_run_does_not_show_is_told(
    people: dict[str, Path],
) -> None:
    site = Site([(base.run_of(7), _report(checks=""))])
    _notify(people, site)
    assert len(site.posted) == 1 and "seal-notice nti 2026-W50 label" in site.posted[0]
    assert "ADC_CHECKS_ITSELF: mandates" in site.posted[0]
    # A report made before reports said so tells nothing about it.
    site = Site([(base.run_of(7), _report(checks=None))])
    (people["registry"] / "seals/nti/notices.json").unlink()
    _notify(people, site)
    assert site.posted == []


# --- what a system checks itself comes from its run ---


@pytest.mark.parametrize(
    ("declared", "ran", "label"),
    [({"verifies_mandates": "uses"}, "mandates", "mandates"),
     ({"verifies_mandates": "uses"}, "", ""),
     ({"verifies_mandates": "uses"}, None, ""),
     ({"verifies_mandates": "partial"}, "mandates", ""),
     ({}, "mandates", ""),
     ({"verifies_actions": "uses"}, "actions", "actions"),
     ({"verifies_actions": "uses"}, "mandates", "actions"),
     ({"verifies_mandates": "uses"}, "actions", ""),
     ({"verifies_mandates": "uses"}, "checks everything, certified", "")],
)  # fmt: skip
def test_the_label_needs_both_the_run_and_the_entry(
    declared: dict[str, str], ran: str | None, label: str
) -> None:
    report = json.loads(_report(checks=ran))
    entry = {"gate": "nti", "capabilities": declared}
    assert base._tool().checks_itself(entry, report) == label


def test_an_issued_seal_shows_the_label_only_when_the_run_says_so(people: dict[str, Path]) -> None:
    tool = base._tool()
    seals = people["registry"] / "seals" / "nti"
    tool.issue(people["registry"], WEEK, base.GitHub(_report(checks="mandates")),
               people["people"], base.verified())  # fmt: skip
    seal = json.loads((seals / f"{WEEK}.json").read_text())
    assert seal["checks_itself"] == "mandates"
    assert "checks mandates itself" in (seals / "latest.svg").read_text()
    for name in (f"{WEEK}.json", f"{WEEK}.svg", "first-runs/2026-W50.json"):
        (seals / name).unlink()
    tool.issue(people["registry"], WEEK, base.GitHub(_report(checks=None)), people["people"],
               base.verified())  # fmt: skip
    seal = json.loads((seals / f"{WEEK}.json").read_text())
    assert seal["checks_itself"] == "", "a report that does not say so gives no label"
    assert "checks mandates itself" not in (seals / "latest.svg").read_text()


def test_the_weekly_report_says_what_the_gate_was_run_as(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(weekly, "run_scenario", lambda *a, **k: SimpleNamespace(records=[]))

    def gate(**given: Any) -> Any:
        return lambda contracts: SimpleNamespace(name="mine", profile="GOVERNED", **given)

    report = weekly.run(WEEK, base._randomness(), None, None, {  # type: ignore[arg-type]
        "plain": gate(), "mandates": gate(verifies_mandates=True),
        "actions": gate(verifies_actions=True)})  # fmt: skip
    assert [r["checks_itself"] for r in report["gates"]] == ["", "mandates", "actions"]
    assert weekly_seal.judge(report, "mandates")["checks_itself"] == "", "judge takes it as given"


def test_notices_that_cannot_be_sent_warn_and_stop_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    tool = base._tool()

    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("the API is down")

    monkeypatch.setattr(tool, "notify", broken)
    assert tool.main(["notify", "--registry", str(tmp_path)]) == 0
    assert "::warning title=Seal notices not sent::RuntimeError: the API is down" in (
        capsys.readouterr().out
    )


def test_a_cause_that_stands_under_another_name_is_not_told_again() -> None:
    """Told as `no_attest_job`; a week later the same cause stands as `not_attested`."""
    tool = base._tool()
    told = {"told": [{"week": WEEK, "code": "no_attest_job", "told": TUESDAY.isoformat()}]}
    notice = tool.Notice("not_attested", "GREY", "why", "change")
    later = TUESDAY.replace(day=15)
    assert not tool._due({**told, "standing": ["no_attest_job"]}, "2026-W51", notice, later)
    # Gone, and back under the other name within fourteen days: not yet.
    assert not tool._due({**told, "standing": []}, "2026-W51", notice, later)
    assert tool._due({**told, "standing": []}, "2026-W52", notice, TUESDAY.replace(day=22))


@pytest.mark.parametrize(
    "url",
    [
        "https://example.invalid/comments",
        "https://api.github.com/repos/someone/other/issues/89/comments",
        "https://api.github.com/repos/agentic-datacenter/agentic-datacenter/issues/89/comments?x=1",
    ],
)
def test_notice_post_is_confined_to_registration_comments(
    monkeypatch: pytest.MonkeyPatch,
    url: str,
) -> None:
    monkeypatch.syspath_prepend(str(REPO / "tools"))
    import github_api

    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    sent: list[object] = []
    monkeypatch.setattr(github_api, "fetch", lambda *args: sent.append(args))
    with pytest.raises(ValueError, match="registration issue"):
        base._tool()._post(url, {"body": "notice"})
    assert not sent


def test_notice_uses_only_the_workflows_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(REPO / "tools"))
    import github_api

    monkeypatch.setenv("GITHUB_TOKEN", "workflow-token")
    monkeypatch.setenv("ADC_SEALS_TOKEN", "read-token")
    sent = []

    def fetch(url: str, headers: dict[str, str], method: str, data: bytes) -> bytes:
        sent.append((url, headers, method, json.loads(data)))
        return b"{}"

    monkeypatch.setattr(github_api, "fetch", fetch)
    endpoint = (
        "https://api.github.com/repos/agentic-datacenter/agentic-datacenter/issues/89/comments"
    )
    assert base._tool()._post(endpoint, {"body": "notice"}) == {}
    assert sent[0][1]["Authorization"] == "Bearer workflow-token"
    assert sent[0][2:] == ("POST", {"body": "notice"})
