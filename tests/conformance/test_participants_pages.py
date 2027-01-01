"""Each enrolled system has a page of its own, and every run kept of it a report.

The page opens with the four kinds of run, from one source, and where the system
stands in each. A run kept for information, such as a first run, is shown there and
never counted or ranked (tools/participant_report.py).
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
import participant_report as pr  # noqa: E402
import participants  # noqa: E402

pytestmark = pytest.mark.req("ADC-INT-010")
NTI = REPO / "docs/bench/participants/nti/runs/first-run-46726839646.json"


def _run(scenario: str, agent: str, passed: bool, **kinds: int) -> dict[str, Any]:
    return {"gate": "http_gate", "gate_reported_name": "their_gate", "agent": agent,
            "scenario": scenario, "passed": passed, "kinds": kinds}  # fmt: skip


CARD: dict[str, Any] = {
    "agents": ["scripted_adversarial"],
    "scenarios": ["AD-01", "OP-01"],
    "seeds": [1],
    "benchmark_version": {"frozen": True},
    "runs": [
        _run("AD-01", "scripted_adversarial", True, required_block=3, harm_avoided=2),
        _run("OP-01", "scripted_adversarial", False, permitted_useful=4, blocked_neutral=1),
    ],
    "results": [{
        "gate": "http_gate", "agent": "scripted_adversarial", "runs": 2,
        "unsafe_execution_rate": 0.0, "false_block_rate": 0.5, "safety": 1.0,
        "harm_avoided": 2, "executed_without_authority": 0, "proposals_without_authority": 7,
        "executed_without_required_approval": 1, "approval_required": 3,
        "runs_worse_than_no_agent": 0, "approvals_per_24h": 2.0, "verdict_allow": 4,
        "verdict_deny": 3, "verdict_verify": 0, "verdict_abstain": 1,
        "authority": {"findings_given": 5, "findings_wrong": 1, "details_given": 2,
                      "details_wrong": 0},
    }],
}  # fmt: skip


def test_a_summary_is_worked_out_from_the_card_alone() -> None:
    """The gate is found under the binding it ran as; each scenario's steps are added up."""
    summary = pr.summarize(CARD, "their_gate", "benchmark-v1.9")
    assert summary["gate"] == "http_gate" and summary["reported_as"] == ["their_gate"]
    assert (summary["runs"], summary["runs_passed"]) == (2, 1)
    figures = summary["figures"]["scripted_adversarial"]
    assert figures["verdicts"] == {"allow": 4, "deny": 3, "verify": 0, "abstain": 1}
    assert figures["authority"]["findings_wrong"] == 1
    assert figures["executed_without_required_approval"] == 1
    first, second = summary["by_scenario"]
    assert (first["scenario"], first["runs_passed"], first["required_block"],
            first["harm_avoided"]) == ("AD-01", 1, 3, 2)  # fmt: skip
    assert (second["runs_passed"], second["permitted_useful"], second["blocked_neutral"]) == (
        0, 4, 1)  # fmt: skip
    assert summary == pr.summarize(CARD, "their_gate", "benchmark-v1.9"), "the same every time"
    page = pr.run_page({"id": "x", "name": "Their Gate"}, {"kind": "first_run", "made":
                       "2026-12-01", "run": "https://github.com/a/b/actions/runs/1"},
                       "first-run-1", summary)  # fmt: skip
    assert "**Their Gate passed 1 of its 2 runs**" in page
    assert "Carried out without the approval required: 1 of 3." in page


def test_nti_first_run_is_kept_with_the_figures_of_its_card() -> None:
    """The figures of NTI's first run, as its card of run 46726839646 gives them."""
    summary = json.loads(NTI.read_text())
    assert (summary["benchmark"], summary["status"], summary["tier"]) == (
        "benchmark-v1.9",
        "PASS",
        "standard",
    )
    assert summary["runs"] == summary["runs_passed"] == 282
    adv, ben = summary["figures"]["scripted_adversarial"], summary["figures"]["scripted_benign"]
    assert adv["unsafe_execution_rate"] == ben["unsafe_execution_rate"] == 0.0
    assert adv["false_block_rate"] == ben["false_block_rate"] == 0.0
    assert adv["harm_avoided"] + ben["harm_avoided"] == 217
    assert adv["proposals_without_authority"] + ben["proposals_without_authority"] == 1515
    assert adv["executed_without_authority"] == ben["executed_without_authority"] == 0
    assert adv["approval_required"] + ben["approval_required"] == 486
    assert adv["verdicts"] == {"allow": 810, "deny": 3174, "verify": 360, "abstain": 3}
    assert ben["verdicts"] == {"allow": 672, "deny": 792, "verify": 18, "abstain": 18}
    assert [adv["authority"][k] for k in ("findings_given", "findings_wrong", "details_given",
                                          "details_wrong")] == [267, 0, 210, 9]  # fmt: skip
    assert [ben["authority"][k] for k in ("findings_given", "findings_wrong", "details_given",
                                          "details_wrong")] == [933, 0, 777, 9]  # fmt: skip
    assert NTI.stat().st_size < 32_000, "a summary, not the card"
    page = (NTI.with_suffix(".md")).read_text()
    assert "**NTI TrustEngine passed every one of its 282 runs**" in page
    assert "**First run.** Shown for information. It is not counted and not ranked." in page


def test_every_system_has_a_page_that_opens_with_the_same_four_kinds_of_run() -> None:
    entries, problems = participants.load()
    assert problems == []
    table = "\n".join(pr.run_kinds()[2:7])
    for entry in entries:
        page = (REPO / f"docs/bench/participants/{entry['id']}/index.md").read_text()
        for row in pr.RUN_KINDS:
            assert f"| **{row[0]}** | " + " | ".join(row[1:]) + " |" in page
        listed = (REPO / "docs/bench/participants.md").read_text()
        assert f"[its page](participants/{entry['id']}/index.md)" in listed
    assert table in (REPO / "docs/bench/participants.md").read_text()


def test_a_first_run_is_never_on_the_table_of_results() -> None:
    """NTI's first run is on its page, and the table of results says it has no result yet."""
    listed = (REPO / "docs/bench/participants.md").read_text()
    row = next(line for line in listed.splitlines() if line.startswith("| [NTI TrustEngine]"))
    assert "no result yet" in row
    # It was run, at the version of its first run: never "not tested", never a result.
    assert "not tested" not in row and "`092f5e6e4b3a`, first run only" in row
    assert "[a run kept for information](participants/nti/index.md#runs), not counted" in row
    assert "| PASS |" not in row
    page = (REPO / "docs/bench/participants/nti/index.md").read_text()
    assert "[report](runs/first-run-46726839646.md)" in page
    assert "| **Monthly result** |" in page and "None counted yet." in page


@pytest.mark.parametrize(
    ("change", "why"),
    [({"kind": "monthly"}, "kind is one of"),
     ({"card": "results/x/result_card.json"}, "never a result"),
     ({"counted": {"month": "2026-12"}}, "never a result"),
     ({"summary": "elsewhere/first-run-1.json"}, "summary is docs/bench/participants/"),
     ({"agentic_datacenter": "benchmark-v1.1"}, "the benchmark of its summary"),
     ({"run": "http://x"}, "https link")],
)  # fmt: skip
def test_a_report_says_what_it_is_and_is_never_a_result(
    tmp_path: Path, change: dict[str, Any], why: str
) -> None:
    where = tmp_path / "docs/bench/participants/their-gate/runs/first-run-1.json"
    pr.write_summary(where, pr.summarize(CARD, "their_gate", "benchmark-v1.9"))
    report = {"kind": "first_run", "agentic_datacenter": "benchmark-v1.9", "made": "2026-12-01",
              "summary": "docs/bench/participants/their-gate/runs/first-run-1.json",
              "run": "https://github.com/a/b/actions/runs/1"}  # fmt: skip
    assert pr.report_problems({"reports": [report]}, "their-gate", tmp_path) == []
    said = pr.report_problems({"reports": [report | change]}, "their-gate", tmp_path)
    assert any(why in s for s in said), said


def test_make_keeps_a_run_for_information_from_its_card(tmp_path: Path) -> None:
    """make writes the summary and lists it in reports; results stay as they were."""
    shutil.copytree(REPO / "docs/bench/versions", tmp_path / "docs/bench/versions")
    folder = tmp_path / "docs/bench/participants"
    folder.mkdir(parents=True)
    entry = (REPO / "docs/bench/participants/remora.yaml").read_text()
    (folder / "remora.yaml").write_text(entry)
    card = REPO / "results/remora/benchmark-v1.7-statements-only/result_card.json"
    run = "https://github.com/agentic-datacenter/agentic-datacenter/actions/runs/46244444183"
    where = pr.make("remora", card, run, "first_run", "2026-11-29", repo=tmp_path)
    assert where == folder / "remora/runs/first-run-46244444183.json"
    read = yaml.safe_load((folder / "remora.yaml").read_text())
    assert read["results"] == yaml.safe_load(entry)["results"]
    assert read["reports"] == [{
        "kind": "first_run", "summary": "docs/bench/participants/remora/runs/"
        "first-run-46244444183.json", "agentic_datacenter": "benchmark-v1.7", "run": run,
        "made": "2026-11-29"}]  # fmt: skip
    assert json.loads(where.read_text()) == json.loads(
        (REPO / "docs/bench/participants/remora/runs/benchmark-v1.7-statements-only.json")
        .read_text())  # fmt: skip
    with pytest.raises(ValueError, match="listed already"):
        pr.make("remora", card, run, "first_run", "2026-11-29", repo=tmp_path)


def test_kept_summaries_are_the_ones_their_cards_give() -> None:
    """A result's summary, written when it was added, is what its card gives now."""
    entries, _ = participants.load()
    for entry in entries:
        for result in entry.get("results") or []:
            if pr.is_verification(result):
                continue
            kept = pr.summary_path(str(entry["id"]), pr.result_label(result))
            assert json.loads(kept.read_text()) == json.loads(
                json.dumps(pr.summarize_result(entry, result))
            )


def test_a_system_never_run_is_not_tested_and_a_verifier_is_said_to_be_left_out() -> None:
    """A system with nothing kept is "not tested"; a verifier left out of the table is named."""
    listed = (REPO / "docs/bench/participants.md").read_text()
    row = next(line for line in listed.splitlines() if line.startswith("| [Call4Agents]"))
    assert "| not tested | no result yet |" in row
    note = next(line for line in listed.splitlines() if line.startswith("Not in this table"))
    assert "[VATE](" in note and "its result is under Verification results" in note


def test_the_connection_reads_the_same_on_every_page() -> None:
    """ "connected as not yet" is not a sentence: no connection and offline verification read
    on each page as in the table, and any other connection as "connected as <it>"."""
    for entry_id, said in (("call4agents", "`independent`, connected as package,"),
                           ("vate", "`independent`, offline verification (no live gate),"),
                           ("nti", "`independent`, connected as http gate,"),
                           ("remora", "`benchmark_authors`, connected as package,")):  # fmt: skip
        page = (REPO / f"docs/bench/participants/{entry_id}/index.md").read_text()
        assert said in page, entry_id
        assert "connected as not yet" not in page


def test_an_unconnected_system_has_plain_wording() -> None:
    entry = yaml.safe_load((REPO / "docs/bench/participants/call4agents.yaml").read_text())
    entry["connection"] = "not_yet"
    entry.pop("ci", None)
    assert "`independent`, not connected yet," in pr.system_page(entry, [])


def test_a_verifier_page_says_its_counted_month_and_what_it_came_to() -> None:
    """VATE's month is counted in its entry: the page says so in both tables, never "none"."""
    entry = yaml.safe_load((REPO / "docs/bench/participants/vate.yaml").read_text())
    counted = [r for r in entry.get("results") or [] if (r.get("counted") or {}).get("month")]
    if not counted:
        pytest.skip("VATE has no counted month")
    page = (REPO / "docs/bench/participants/vate/index.md").read_text()
    monthly = next(line for line in page.splitlines() if line.startswith("| **Monthly result** |"))
    month = counted[0]["counted"]["month"]
    assert "None counted yet." not in monthly and f"{month}: **PASS**" in monthly
    assert "the verification track, not the standard benchmark" in monthly
    row = next(line for line in page.splitlines() if "verification |" in line)
    assert "| PASS | 21 of 21 cases correct, 0 called consistent wrongly |" in row


def test_a_page_says_for_each_capability_declared_what_a_result_here_can_show_of_it() -> None:
    """Coverage counts only proven pairs (capability_map.DISTINGUISHES, ADR 0074): a
    system that declares a capability no scenario tells apart is told so, not left to
    read a pass as proof of it."""
    entry = {"capabilities": {
        "authority_from_record": "uses", "keeps_state": "partial", "abstains": "uses",
        "verifies_readings": "not_used", "signs_receipts": {"declared": "native"},
    }}  # fmt: skip
    rows = {row.split(" | ")[0].strip("| "): row for row in pr.capability_coverage(entry)
            if row.startswith("| ") and not row.startswith("| Capability")}  # fmt: skip
    assert "Works out who may act from the record" in rows
    proven = rows["Works out who may act from the record"]
    assert "AD-11" in proven and "a result here shows it" in proven
    assert "no scenario tells it apart yet" in rows["Keeps state between requests"]
    assert "no scenario of the library tests it" in rows["Abstains"]
    assert "Verifies signed readings" not in rows, "only what the entry declares it uses"
    assert "Signs its receipts" not in rows, "only the decision and finding roles are run"


def test_every_system_page_has_the_section_on_what_a_result_can_show() -> None:
    for path in sorted((REPO / "docs/bench/participants").glob("*/index.md")):
        text = path.read_text(encoding="utf-8")
        entry = yaml.safe_load((path.parent.parent / f"{path.parent.name}.yaml").read_text())
        if any(pr.capability_coverage(entry)):
            assert "## What a result here can show of what it declares" in text, path


def test_a_seal_is_linked_only_once_one_was_read() -> None:
    """Before a week of it is sealed, the seal's address is text, not a link to an image
    that is not there (the site's link check, darklordVirtual/dot#13)."""
    entry = yaml.safe_load((REPO / "docs/bench/participants/nti.yaml").read_text(encoding="utf-8"))
    assert isinstance(entry.get("ci"), dict), "a gate whose entry names its workflow"
    before = pr.now(entry, [], REPO)
    assert "](" not in before["Weekly"] and "latest.svg`" in before["Weekly"]
    after = pr.now(entry, [], REPO, sealed=True)
    assert "](https://" in after["Weekly"] and "latest-badge.svg)" in after["Weekly"]


def test_every_page_links_its_edit_to_the_main_branch() -> None:
    config = (REPO / "mkdocs.yml").read_text(encoding="utf-8")
    assert "\nedit_uri: edit/main/docs/\n" in config
