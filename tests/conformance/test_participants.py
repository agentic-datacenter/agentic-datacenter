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


# --- Levels: how far along the journey each system is, from evidence (ADR 0077) ---------


def _system(tmp_path: Path, **changes: Any) -> tuple[dict[str, Any], Path, Path]:
    """An entry with no result, and the folders its runs are kept in."""
    entry = _entry(results=[], findings=[], **changes)
    entries = tmp_path / "docs/bench/participants"
    entries.mkdir(parents=True, exist_ok=True)
    return entry, entries, tmp_path


def _first_run(tmp_path: Path, entry: dict[str, Any], gate: str = "http_gate") -> dict[str, Any]:
    """Keep a first run of *entry*, as tools/participant_report.py make keeps it."""
    summary = f"docs/bench/participants/{entry['id']}/runs/first-run-1.json"
    (tmp_path / summary).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / summary).write_text(json.dumps({
        "schema": "adc-participant-run/v1", "benchmark": "benchmark-v1.9", "gate": gate,
        "status": "PASS", "runs": 2, "runs_passed": 2, "figures": {}, "agents": [],
    }))  # fmt: skip
    return {"kind": "first_run", "summary": summary, "agentic_datacenter": "benchmark-v1.9",
            "run": "https://github.com/a/b/actions/runs/1", "made": "2026-12-01"}  # fmt: skip


def _seal(registry: Path, entry_id: str, week: str, counted: bool = True) -> None:
    """A seal as tools/weekly_seals.py writes it: from a counted run, or grey for none."""
    seal: dict[str, Any] = {"week": week, "status": "ORANGE" if counted else "GREY",
                            "issued_by": "Agentic-Datacenter, for an enrolled system"}  # fmt: skip
    if counted:
        seal["evidence"] = {"repository": "a/b", "run": "https://github.com/a/b/actions/runs/7",
                            "attested": True}  # fmt: skip
    else:
        seal["why_grey"] = f"did not take part in {week}: no run"
    (registry / "seals" / entry_id).mkdir(parents=True, exist_ok=True)
    (registry / "seals" / entry_id / f"{week}.json").write_text(json.dumps(seal))


def _monthly(tmp_path: Path, entry: dict[str, Any], kind: str = "self_reported") -> dict[str, Any]:
    """A month's result, with the summary kept when it was added."""
    label = "run-9"
    path = tmp_path / f"docs/bench/participants/{entry['id']}/runs/{label}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": "adc-participant-run/v1", "benchmark": "benchmark-v1.9",
                                "gate": "command_gate", "status": "PASS", "runs": 2,
                                "runs_passed": 2, "figures": {}, "agents": []}))  # fmt: skip
    return {"card": f"results/{entry['id']}/{label}/result_card.json",
            "agentic_datacenter": "benchmark-v1.9", "kind": kind, "made": "2026-12-02",
            "run": "https://github.com/a/b/actions/runs/9",
            "counted": {"month": "2026-12", "run_number": 9,
                        "result_runs_in_month": 1}}  # fmt: skip


def _passes(entry: Any, result: Any) -> list[str]:
    return []


@pytest.mark.req("ADC-INT-010")
def test_a_system_not_connected_has_no_level_and_one_that_names_how_is_l0(tmp_path: Path) -> None:
    entry, entries, repo = _system(tmp_path, connection="not_yet")
    reached, evidence = participants.level(entry, repo, entries)
    assert reached is None
    assert [e.said for e in evidence] == ["not connected yet"]
    entry, entries, repo = _system(tmp_path)
    reached, evidence = participants.level(entry, repo, entries)
    assert reached == "L0"
    assert evidence[0].said == "connected as command gate, as its entry says"
    assert evidence[-1].holds is False and evidence[-1].said == "no run kept yet"


@pytest.mark.req("ADC-INT-010")
def test_a_kept_run_is_l1_and_a_counted_weekly_run_is_l2(tmp_path: Path) -> None:
    entry, entries, repo = _system(
        tmp_path, ci={"repository": "a/b", "workflow": "agentic-datacenter.yml"}
    )
    entry["reports"] = [_first_run(tmp_path, entry)]
    reached, evidence = participants.level(entry, repo, entries)
    assert reached == "L1"
    assert participants.level_said(reached, evidence) == (
        "L1 (first run kept, 2026-12-01; weekly seals not read here)"
    )
    registry = tmp_path / "registry"
    _seal(registry, "their-gate", "2026-W50", counted=False)
    reached, evidence = participants.level(entry, repo, entries, registry)
    assert reached == "L1", "a grey seal for a week not taken part in is no run counted"
    assert evidence[-1].said == "no weekly run counted yet"
    _seal(registry, "their-gate", "2026-W51")
    reached, evidence = participants.level(entry, repo, entries, registry)
    assert reached == "L2"
    assert participants.level_said(reached, evidence) == (
        "L2 (weekly run counted 2026-W51; no result yet)"
    )


@pytest.mark.req("ADC-INT-010")
def test_a_counted_result_that_checks_out_is_l3_and_only_independent_verification_l4(
    tmp_path: Path,
) -> None:
    entry, entries, repo = _system(
        tmp_path, ci={"repository": "a/b", "workflow": "agentic-datacenter.yml"}
    )
    registry = tmp_path / "registry"
    _seal(registry, "their-gate", "2026-W50")
    entry["results"] = [_monthly(tmp_path, entry)]
    refused = participants.level(entry, repo, entries, registry, check=lambda e, r: ["no card"])
    assert refused[0] == "L2"
    assert refused[1][-1].said == "the result of 2026-12 does not check out: no card"
    reached, evidence = participants.level(entry, repo, entries, registry, check=_passes)
    assert reached == "L3"
    assert participants.level_said(reached, evidence) == (
        "L3 (result of 2026-12 checks out; no independent verification checked by "
        "Agentic-Datacenter)"
    )
    assert not participants.attested(evidence)
    # An attestation proves who made the files, not that someone independent verified
    # anything: still L3, with "attested" beside it.
    entry["results"] = [_monthly(tmp_path, entry, kind="attested")]
    reached, evidence = participants.level(entry, repo, entries, registry, check=_passes)
    assert reached == "L3" and participants.attested(evidence)
    standing = participants.standings([entry], repo, entries, registry, _passes)["their-gate"]
    assert standing.level == "L3" and standing.attested
    # A capability someone independent verified, with a link to the check and the version.
    verified = {
        "declared": "native",
        "independently_verified": "yes",
        "verified_by": "https://example.org/checks/1",
        "verified_version": "d" * 40,
    }
    entry["capabilities"] = {"allow_deny": verified}
    # Listed in the entry is not checked: nothing of Agentic-Datacenter's checks who verified
    # it or at which version yet, so it is shown beside the level and lifts no one to L4.
    reached, evidence = participants.level(entry, repo, entries, registry, check=_passes)
    assert reached == "L3"
    assert evidence[-1].said == "no independent verification checked by Agentic-Datacenter"
    standing = participants.standings([entry], repo, entries, registry, _passes)["their-gate"]
    assert standing.listed == [
        f"Allows and denies, verified at {'d' * 12} (https://example.org/checks/1)"
    ]
    table = "\n".join(participants._levels([entry], {"their-gate": standing}))
    assert "| L3, attested, independent verification listed, not checked |" in table
    own = participants.participant_report.pages([entry], entries, repo, {"their-gate": standing})
    text = own[entries / "their-gate" / "index.md"]
    assert "**Level L3**, attested, independent verification listed, not checked (" in text
    assert ("Independent verification listed in its entry, not checked: Allows and denies, "
            f"verified at {'d' * 12} (https://example.org/checks/1).") in text  # fmt: skip
    # L4 is reached only when a check of Agentic-Datacenter's own holds for it.
    reached, evidence = participants.level(entry, repo, entries, registry, check=_passes,
                                           independent=lambda e, key, value: True)  # fmt: skip
    assert reached == "L4"
    assert evidence[-1].said == (
        f"Allows and denies verified independently at {'d' * 12}, checked by Agentic-Datacenter"
    )


@pytest.mark.req("ADC-INT-010")
def test_independently_verified_yes_names_its_evidence(tmp_path: Path) -> None:
    (tmp_path / "card.json").write_text(json.dumps(CARD), encoding="utf-8")
    bare = {"declared": "native", "independently_verified": "yes"}
    for given, problem in (
        (bare, "independently_verified: yes names verified_by and verified_version"),
        ({**bare, "verified_by": "http://x", "verified_version": "1"},
         "independently_verified: yes names verified_by and verified_version"),
        ({**bare, "verified_by": "https://x.org/1"},
         "independently_verified: yes names verified_by and verified_version"),
        ({"declared": "native", "verified_by": "https://x.org/1", "verified_version": "1"},
         "verified_by and verified_version are for independently_verified: yes"),
    ):  # fmt: skip
        found = participants._problems(_entry(capabilities={"allow_deny": given}), "their-gate",
                                       tmp_path)  # fmt: skip
        assert any(problem in p for p in found), (given, found)
    good = {**bare, "verified_by": "https://x.org/1", "verified_version": "1.2.0"}
    assert participants._problems(_entry(capabilities={"allow_deny": good}), "their-gate",
                                  tmp_path) == []  # fmt: skip
    # Without its evidence it lifts no system to L4, even if the entry were not checked.
    entry, entries, repo = _system(
        tmp_path,
        connection="offline_verification",
        provides=["verification"],
        capabilities={"allow_deny": bare},
    )
    entry["results"] = [_monthly(tmp_path, entry)]
    assert participants.level(entry, repo, entries, check=_passes)[0] == "L3"


@pytest.mark.req("ADC-INT-010")
def test_levels_are_climbed_in_order_and_a_verifier_has_no_weekly_step(tmp_path: Path) -> None:
    """A result with no weekly run counted is not L3: a level is how far along, not a score."""
    entry, entries, repo = _system(
        tmp_path, ci={"repository": "a/b", "workflow": "agentic-datacenter.yml"}
    )
    entry["results"] = [_monthly(tmp_path, entry, kind="attested")]
    assert participants.level(entry, repo, entries, tmp_path / "none", check=_passes)[0] == "L1"
    verifier, entries, repo = _system(tmp_path, id="their-verifier", provides=["verification"],
                                      connection="offline_verification")  # fmt: skip
    verifier["results"] = [_monthly(tmp_path, verifier)]
    reached, evidence = participants.level(verifier, repo, entries, None, check=_passes)
    assert reached == "L3"
    weekly = [e for e in evidence if e.level == "L2"]
    assert weekly and weekly[0].holds is None, "the weekly step does not apply to a verifier"


@pytest.mark.req("ADC-INT-010")
def test_what_a_system_was_last_run_against_is_worked_out_from_its_newest_run(
    tmp_path: Path,
) -> None:
    entry, entries, repo = _system(tmp_path)
    assert participants.tested_against(entry, repo, entries) is None
    entry["reports"] = [_first_run(tmp_path, entry)]
    # Only what the kept run records itself: a summary records its benchmark, not the
    # version of the gate protocol it was run with, so that is unknown, never today's.
    assert participants.tested_against(entry, repo, entries) == {
        "agentic_datacenter": "benchmark-v1.9",
        "wire_format": "unknown",
    }
    assert participants.tested_said(participants.tested_against(entry, repo, entries)) == (
        "`benchmark-v1.9`, wire format unknown"
    )
    # A verifier's card records the mapping its answers were read with, and its pack.
    verifier, _, _ = _system(tmp_path, id="their-verifier", provides=["verification"],
                             connection="offline_verification")  # fmt: skip
    card = tmp_path / "results/their-verifier/run-1/verification_card.json"
    card.parent.mkdir(parents=True)
    card.write_text(
        json.dumps(
            {
                "pack": {"name": "verification-v1"},
                "mapping": {"native_outcomes": "adc-native-outcomes/1"},
            }
        )
    )
    verifier["results"] = [
        {
            "card": "results/their-verifier/run-1/verification_card.json",
            "agentic_datacenter": "typed-by-hand",
            "made": "2026-12-03",
        }
    ]
    assert participants.tested_against(verifier, repo, entries) == {
        "agentic_datacenter": "verification-v1",
        "wire_format": "adc-native-outcomes/1",
    }
    card.write_text(json.dumps({}))
    assert participants.tested_against(verifier, repo, entries) == {
        "agentic_datacenter": "unknown",
        "wire_format": "unknown",
    }
    # Written into the entry by the tool, never by hand: the rest of the file stays as it is.
    text = "id: x  # its own\nname: X\ntested_against: {agentic_datacenter: old}\nresults: []\n"
    written = participants.with_tested_against(text, {"agentic_datacenter": "benchmark-v1.9"})
    assert written == ("id: x  # its own\nname: X\nresults: []\n"
                       "tested_against:  # written by tools/participants.py from its newest run "
                       "kept\n  agentic_datacenter: benchmark-v1.9\n")  # fmt: skip
    assert (
        participants.with_tested_against(written, {"agentic_datacenter": "benchmark-v1.9"})
        == written
    ), "the same text every time"
    assert (
        participants.with_tested_against(written, None) == "id: x  # its own\nname: X\n"
        "results: []\n"
    )


@pytest.mark.req("ADC-INT-010")
def test_the_level_and_what_it_rests_on_are_on_the_page_and_each_systems_page(
    tmp_path: Path,
) -> None:
    entry, entries, repo = _system(tmp_path)
    entry["reports"] = [_first_run(tmp_path, entry)]
    page = participants.render([entry], repo, folder=entries)
    assert "## Levels" in page and "a level is not a ranking" in page
    assert ("| [Their Gate](https://github.com/agentic-datacenter/agentic-datacenter/issues/77)"
            " · [its page](participants/their-gate/index.md) | L1 | first run kept, 2026-12-01; "
            "no weekly run counted yet: its entry names no workflow | from main | "
            "`benchmark-v1.9`, wire format unknown |") in page  # fmt: skip
    own = participants.participant_report.pages(
        [entry], entries, repo, participants.standings([entry], repo, entries)
    )
    text = own[entries / "their-gate" / "index.md"]
    assert (
        "**Level L1** (first run kept, 2026-12-01; no weekly run counted yet: its entry "
        "names no workflow), read from main."
    ) in text
    # With the weekly registry, every level line says so: the site and the repository differ.
    registry = tmp_path / "registry"
    registry.mkdir()
    standing = participants.standings([entry], repo, entries, registry)
    assert "| from main and the weekly registry |" in participants.render(
        [entry], repo, entries, standing
    )
    text = participants.participant_report.pages([entry], entries, repo, standing)[
        entries / "their-gate" / "index.md"
    ]
    assert "), read from main and the weekly registry." in text
    assert "Last run against `benchmark-v1.9`, wire format unknown." in text


@pytest.mark.req("ADC-INT-010")
def test_every_enrolled_system_has_its_level_from_the_repository_alone() -> None:
    entries, problems = participants.load()
    assert not problems
    for entry in entries:
        reached, evidence = participants.level(entry)
        assert evidence, entry["id"]
        page = (REPO / "docs/bench/participants" / entry["id"] / "index.md").read_text()
        head = f"**Level {reached}**" if reached else "**No level yet**"
        attested = ", attested" if participants.attested(evidence) else ""
        assert (
            f"{head}{attested} ({participants.rests_on(reached, evidence)}), read from main."
            in page
        ), entry["id"]
        if entry["connection"] == "not_yet":
            assert reached is None
