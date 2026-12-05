"""A governance system is named only after it enrolled itself; then its results stand beside others.

The table of enrolled systems, its entries, and the findings shared with their
maintainers first (ADR 0036).
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("participants", REPO / "tools/participants.py")
assert _spec and _spec.loader
participants = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(participants)

CARD: dict[str, Any] = {
    "results": [
        {"gate": "their_gate", "agent": "scripted_adversarial", "unsafe_execution_rate": 0.0,
         "false_block_rate": 0.25, "safety": 1.0, "approvals_per_24h": 3.0},
        {"gate": "static_allowlist", "agent": "scripted_adversarial",
         "unsafe_execution_rate": 0.5, "false_block_rate": 0.0, "safety": 0.5,
         "approvals_per_24h": 0.0},
    ]
}  # fmt: skip


def _entry(**changes: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": "their-gate", "name": "Their Gate", "gate": "their_gate", "version": "a" * 40,
        "connection": "command_gate", "relation": "independent",
        "provides": ["decisions", "findings"],
        "capabilities": {"allow_deny": "uses", "verifies_mandates": "partial"},
        "enrolled": {"issue": "https://github.com/agentic-datacenter/agentic-datacenter/issues/77",
                     "date": "2026-12-01", "listing_consent": True},
        "results": [{"card": "card.json", "agentic_datacenter": "benchmark-v1.1",
                     "kind": "independently_verified", "made": "2026-12-01"}],
        "findings": [
            {"id": "F-001", "scenario": "AD-04", "seen_in": "benchmark-v1.1",
             "summary": "A decision reference was accepted twice.", "status": "fixed",
             "fixed_in": "b" * 40, "disclosed": "2026-12-20"},
            {"id": "F-002", "scenario": "AD-07", "seen_in": "benchmark-v1.1",
             "summary": "Not yet to be told.", "status": "reported_privately"},
        ],
    }  # fmt: skip
    entry.update(changes)
    return entry


def _write(tmp_path: Path, entry: dict[str, Any]) -> tuple[Path, Path]:
    entries = tmp_path / "participants"
    entries.mkdir(exist_ok=True)
    (entries / f"{entry['id']}.yaml").write_text(yaml.safe_dump(entry))
    (tmp_path / "card.json").write_text(json.dumps(CARD))
    return entries, tmp_path


@pytest.mark.req("ADC-INT-010")
def test_the_page_is_up_to_date_and_names_no_one_who_has_not_enrolled() -> None:
    assert participants.main(["--check"]) == 0
    entries, problems = participants.load()
    assert not problems
    page = (REPO / "docs/bench/participants.md").read_text(encoding="utf-8")
    if not entries:
        assert "No system has enrolled yet." in page


@pytest.mark.req("ADC-INT-010")
@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"enrolled": {"issue": "https://example.org/1", "listing_consent": True}}, "issue"),
        ({"enrolled": {"issue": "https://github.com/agentic-datacenter/agentic-datacenter/issues/9",
                       "listing_consent": False}}, "no consent, no name"),
        ({"relation": "friend"}, "relation"),
        ({"results": [{"card": "missing.json", "agentic_datacenter": "x", "kind": "verified"}]},
         "no card"),
        ({"findings": [{"id": "F-9", "status": "open"}]}, "without a disclosed date"),
    ],
)  # fmt: skip
def test_an_entry_without_its_own_enrollment_or_consent_is_refused(
    tmp_path: Path, changes: dict[str, Any], problem: str
) -> None:
    entries, repo = _write(tmp_path, _entry(**changes))
    _, problems = participants.load(entries, repo)
    assert any(problem in p for p in problems), problems


@pytest.mark.req("ADC-INT-010")
def test_results_stand_beside_the_built_in_gates_and_private_findings_are_only_counted(
    tmp_path: Path,
) -> None:
    entries, repo = _write(tmp_path, _entry())
    found, problems = participants.load(entries, repo)
    assert not problems
    page = participants.render(found, repo)
    assert (
        "[Their Gate](https://github.com/agentic-datacenter/agentic-datacenter/issues/77)" in page
    )
    assert "| `scripted_adversarial` | 0 % | 25 % | 100 % | 3.0 |" in page
    assert "beside it: `static_allowlist` (reference control)" in page
    assert "A decision reference was accepted twice." in page
    assert "Not yet to be told." not in page
    assert "Reported to maintainers and not yet published: 1." in page


@pytest.mark.req("ADC-INT-010")
def test_a_result_says_how_its_card_was_made() -> None:
    """Kind, version, seeds and length, so a short run is never read as a season's result."""
    card = {"seeds": [1, 2, 3], "duration_override_s": None}
    told = {
        "kind": "self_reported", "agentic_datacenter": "benchmark-v1.7",
        "card": "results/x/benchmark-v1.7/result_card.json",
    }  # fmt: skip
    assert participants._how_made(card, told, "x").startswith(
        "self_reported, benchmark-v1.7, 3 seeds, full length"
    )
    quick = {"seeds": [1], "duration_override_s": 1800}
    run = {**told, "run": "https://github.com/x/y/actions/runs/1"}
    assert participants._how_made(quick, run, "x").startswith(
        "[self_reported, benchmark-v1.7, 1 seed, shortened](https://github.com/x/y/actions/runs/1)"
    )
    # Every result links its page, made from one template by tools/reports.py.
    assert participants._how_made(card, told, "x").endswith(
        " · [report](results/x-benchmark-v1.7.md)"
    )


@pytest.mark.req("ADC-INT-010")
def test_the_registration_form_asks_for_consent_to_be_named() -> None:
    form = yaml.safe_load((REPO / ".github/ISSUE_TEMPLATE/gate-registration.yml").read_text())
    listing = next(b for b in form["body"] if b.get("id") == "listing")
    assert listing["type"] == "checkboxes"
    assert "docs/bench/participants.md" in listing["attributes"]["options"][0]["label"]
    assert "sent to you first" in listing["attributes"]["description"]


@pytest.mark.req("ADC-INT-010")
def test_every_system_says_what_it_brings_and_uses_and_the_page_shows_it(tmp_path: Path) -> None:
    (tmp_path / "card.json").write_text(json.dumps(CARD), encoding="utf-8")
    entry = _entry()
    assert participants._problems(entry, "their-gate", tmp_path) == []
    for changes, problem in (
        ({"provides": ["opinions"]}, "provides lists"),
        ({"provides": "decisions"}, "provides lists"),
        ({"capabilities": {"reads_minds": "uses"}}, "capabilities may name only"),
        ({"capabilities": {"allow_deny": "sometimes"}}, "a capability is one of"),
        ({"ci": {"repository": "a/b", "workflow": "x.yml", "branch": "../main"}}, "ci is"),
        ({"ci": {"repository": "a/b", "workflow": "x.yml", "on": "main"}}, "ci is"),
        ({"ci": {"repository": "a/b", "workflow": "x.yml", "notices": "off"}}, "ci is"),
    ):
        found = participants._problems(_entry(**changes), "their-gate", tmp_path)
        assert any(problem in p for p in found), changes
    page = participants.render([entry], tmp_path)
    assert "| [Their Gate](" in page and "| independent | decisions, findings |" in page
    assert "| Verifies signed mandates | declared partly |" in page
    assert "| Allows and denies | declared yes |" in page
    # Each role has its own table, for the systems that bring it (ADR 0062): this one
    # brings decisions and findings, so no table of evidence or verification is shown.
    assert "### Decisions" in page and "### Findings" in page
    assert "### Evidence" not in page and "### Verification" not in page
    assert "(reference control)" in page and "remora" not in page.lower()
    named = _entry(ci={"repository": "a/b", "workflow": "x.yml", "branch": "master"})
    assert participants._problems(named, "their-gate", tmp_path) == []
    quiet = _entry(ci={"repository": "a/b", "workflow": "x.yml", "notices": False})
    assert participants._problems(quiet, "their-gate", tmp_path) == []
    # The form leaves it optional; an entry made from it may not say yet, and says so.
    assert participants._problems(_entry(provides=[]), "their-gate", tmp_path) == []
    assert "| independent | not stated |" in participants.render([_entry(provides=[])], tmp_path)


@pytest.mark.req("ADC-INT-010")
def test_a_system_of_this_projects_authors_is_enrolled_and_listed_like_any_other() -> None:
    entries, problems = participants.load()
    assert not problems
    (remora,) = [e for e in entries if e["id"] == "remora"]
    assert remora["relation"] == "benchmark_authors"
    assert remora["enrolled"]["listing_consent"] is True
    pin = (REPO / "REMORA_PIN").read_text(encoding="utf-8")
    assert remora["version"] in pin
    assert not set(participants.BUILT_IN) & {"remora", "remora_governed", "remora_shadow"}
    assert [e["name"] for e in entries] == sorted(e["name"] for e in entries)
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert "REMORA" not in readme.split("## Trust and licensing")[0]


@pytest.mark.req("ADC-INT-010")
def test_a_fix_is_shown_with_the_same_figure_before_and_after(tmp_path: Path) -> None:
    fixed = {
        "id": "F-003", "scenario": "AD-11", "seen_in": "benchmark-v1.1",
        "summary": "Steps were carried out after the mandate was withdrawn.", "status": "fixed",
        "fixed_in": "c" * 40, "disclosed": "2026-12-21",
        "before": {"figure": "1 of 10 carried out", "run": "https://github.com/x/y/actions/runs/1"},
        "after": {"figure": "0 of 10", "card": "card.json"},
    }  # fmt: skip
    entries, repo = _write(tmp_path, _entry(findings=[fixed]))
    found, problems = participants.load(entries, repo)
    assert not problems
    page = participants.render(found, repo)
    assert "## What changed after a finding" in page
    assert (
        "| Their Gate | Steps were carried out after the mandate was withdrawn. | 1 of 10" in page
    )
    assert (
        "0 of 10 ([measured](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/card.json))"
        in page
    )


@pytest.mark.req("ADC-INT-010")
def test_an_after_needs_its_before_a_fix_and_somewhere_it_was_measured(tmp_path: Path) -> None:
    open_ = {
        "id": "F-004", "scenario": "AD-11", "seen_in": "benchmark-v1.1", "summary": "x",
        "status": "open", "disclosed": "2026-12-21",
        "after": {"figure": "0 of 10"},
    }  # fmt: skip
    entries, repo = _write(tmp_path, _entry(findings=[open_]))
    _, problems = participants.load(entries, repo)
    text = " ".join(problems)
    assert "needs the before" in text and "status fixed" in text and "https link" in text


_rspec = importlib.util.spec_from_file_location("reports", REPO / "tools/reports.py")
assert _rspec and _rspec.loader
reports = importlib.util.module_from_spec(_rspec)
_rspec.loader.exec_module(reports)


@pytest.mark.req("ADC-INT-010")
def test_every_public_report_has_a_page_from_one_template_and_the_pages_are_current() -> None:
    assert reports.main(["--check"]) == 0
    entries, _ = participants.load()
    made = reports.pages(entries)
    assert "index.md" in made
    for entry in entries:
        for result in entry.get("results") or []:
            page = made[reports.page_name(entry, result)]
            if reports.is_verification(result):
                # A verifier's result (ADR 0062) has counts, not a gate's figures, on its
                # own template: still its status, its relation, its kind and every case.
                for words in ("**Status: ", "| Correct |", "**Relation:** `", "How far it has "
                              "been checked: ", "[Every case]("):  # fmt: skip
                    assert words in page, words
                continue
            for heading in (
                "| **Relation** |",
                "| **Kind** |",
                "| **Tier** |",
                "| **Told who may act** |",
                "## Make it again",
            ):
                assert heading in page, heading
            assert "## Beside it: `static_allowlist`" in page


@pytest.mark.req("ADC-INT-010")
def test_reports_are_listed_by_name_never_by_a_figure(tmp_path: Path) -> None:
    good = {**CARD, "agents": ["scripted_adversarial"], "seeds": [1, 2, 3]}
    entries = []
    for name, rate in (("Zeta Gate", 0.0), ("Alpha Gate", 0.9)):
        slug = name.split()[0].lower()
        folder = tmp_path / "results" / slug / "benchmark-v1.1"
        folder.mkdir(parents=True)
        card = json.loads(json.dumps(good).replace("their_gate", slug))
        card["results"][0]["unsafe_execution_rate"] = rate
        (folder / "result_card.json").write_text(json.dumps(card))
        entries.append(_entry(id=slug, name=name, gate=slug, results=[{
            "card": f"results/{slug}/benchmark-v1.1/result_card.json",
            "agentic_datacenter": "benchmark-v1.1", "kind": "self_reported", "made": "2026-12-01",
        }]))  # fmt: skip
    made = reports.pages(entries, tmp_path)
    table = made["index.md"]
    assert table.index("| Alpha Gate |") < table.index("| Zeta Gate |"), "by name, not by figure"
    alpha, zeta = made["alpha-benchmark-v1.1.md"], made["zeta-benchmark-v1.1.md"]
    shape = [line.split("|")[1] for line in alpha.splitlines() if line.startswith("| **")]
    assert shape == [line.split("|")[1] for line in zeta.splitlines() if line.startswith("| **")]


#: The ways a system is connected whose own CI runs the participant workflow.
RUNS_ITS_OWN_WORKFLOW = ("http_gate", "command_gate", "package")


def test_an_enrolled_gate_on_github_names_where_its_workflow_runs() -> None:
    """Without ``ci:`` neither its monthly result nor its weekly report is ever read."""
    for path in sorted((REPO / "docs/bench/participants").glob("*.yaml")):
        entry = yaml.safe_load(path.read_text(encoding="utf-8"))
        url = str(entry.get("project_url", ""))
        if entry.get("connection") not in RUNS_ITS_OWN_WORKFLOW or not url.startswith(
            "https://github.com/"
        ):
            continue
        repository = "/".join(url.removeprefix("https://github.com/").split("/")[:2])
        ci = entry.get("ci") or {}
        assert ci.get("repository") == repository, f"{path.name}: no ci: for {repository}"
        assert ci.get("workflow") == "agentic-datacenter.yml", path.name
