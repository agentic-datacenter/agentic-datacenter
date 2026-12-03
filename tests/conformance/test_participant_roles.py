"""Each system is shown for its role, what it declares apart from what is shown (ADR 0062).

A system that only verifies is never shown as a gate without results. The
version it registered and the version a result tested are shown apart. A
capability may say what is declared, integrated, measured and independently
verified, each apart; the first form of an entry is shown as declared, never as a bare yes. A
registration of a verifier becomes an entry of one, and is told to set
ADC_VERIFIER, never to install a gate.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.req("ADC-INT-020")
sys.path.insert(0, str(REPO / "tools"))


def _load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, REPO / f"tools/{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


participants, enroll = _load("participants"), _load("enroll")
ISSUE = "https://github.com/agentic-datacenter/agentic-datacenter/issues/"


def _verifier(**changes: Any) -> dict[str, Any]:
    entry = {"id": "checker", "name": "Checker", "gate": "checker", "version": "c" * 40,
             "connection": "offline_verification", "relation": "independent",
             "provides": ["verification"],
             "capabilities": {"receipt_linkage": {"declared": "native", "integrated": "not_tested",
                                                  "measured": "not_tested"},
                              "authenticity": {"declared": "unsupported"}},
             "enrolled": {"issue": ISSUE + "9", "date": "2026-12-01", "listing_consent": True},
             "results": [], "findings": []}  # fmt: skip
    entry.update(changes)
    return entry


def test_a_verifier_is_shown_in_its_role_and_never_as_a_gate() -> None:
    page = participants.render([_verifier()], REPO)
    results = page.split("## Results", 1)[1].split("## What each system brings", 1)[0]
    rows = [line for line in results.splitlines() if line.startswith("|")]
    assert not any("Checker" in row for row in rows), "never a gate without results"
    # Said below the table, so that a reader does not take it for a system left out.
    assert "do not decide (ADR 0062): [Checker](" in results
    assert "(no verification result yet)" in results
    assert "### Verification" in page and "### Decisions" not in page
    assert (
        "| Links a decision to its outcome record | declared yes; integrated not tested; "
        "measured not tested |" in page
    )
    assert "| Checks who made the evidence (signatures, issuer authority) | declared no |" in page
    assert "offline verification (no live gate)" in page


def test_the_registered_and_the_tested_version_are_shown_apart() -> None:
    entries, problems = participants.load()
    assert not problems
    remora = next(e for e in entries if e["id"] == "remora")
    page = participants.render(entries, REPO)
    row = next(
        line for line in page.splitlines() if line.startswith("| [REMORA]") and "PASS" in line
    )
    cells = [c.strip() for c in row.split("|")]
    assert cells[4] == f"`{remora['version'][:12]}`", "the registered version is the entry's"
    assert cells[5] == f"`{remora['results'][-1]['version'][:12]}`", (
        "the tested one is the result's"
    )


def test_every_capability_belongs_to_one_role_and_values_are_checked() -> None:
    keys = [k for role in participants.ROLES.values() for k in role]
    assert len(keys) == len(set(keys)) == len(participants.CAPABILITIES)
    assert participants.capability_problem("uses") == ""
    assert participants.capability_problem({"declared": "native", "measured": "passed"}) == ""
    assert participants.capability_problem({"measured": "passed"})
    assert participants.capability_problem({"declared": "certified"})
    assert participants.capability_problem({"declared": "native", "trusted": "yes"})
    problems = participants._problems(
        _verifier(capabilities={"receipt_linkage": {"declared": "proven"}}), "checker", REPO
    )
    assert problems


def _cell(page: str, role: str, capability: str, system: str) -> str:
    """The cell of *system* in the row of *capability*, in the table of *role*."""
    table = page[page.index(f"### {role}\n") :].split("\n\n")[1].splitlines()
    head = [c.strip() for c in table[0].strip("|").split("|")]
    for row in table[2:]:
        cells = [c.strip() for c in row.strip("|").split("|")]
        if cells[0] == capability:
            return cells[head.index(system)]
    raise AssertionError(f"no row {capability!r} in {role}")


def test_entries_of_gates_render_as_declared() -> None:
    """The first form is what the maintainers declare: a bare "yes" read as measured misleads."""
    entries, _ = participants.load()
    page = participants.render(entries, REPO)
    # By column, so that a system enrolled later does not change what is asserted of these.
    assert _cell(page, "Decisions", "Allows and denies", "NTI TrustEngine") == "declared yes"
    assert _cell(page, "Decisions", "Allows and denies", "REMORA") == "declared yes"
    assert _cell(page, "Evidence", "Signs its receipts", "NTI TrustEngine") == "declared yes"
    assert _cell(page, "Evidence", "Signs its receipts", "REMORA") == "declared partly"
    assert participants.cell("not_used") == "declared no" and participants.cell("nonsense") == ""
    assert "attested, benchmark-v1.7, 3 seeds, full length" in page


def _verifier_form() -> str:
    return f"""### 01 · Project / gate name

Checker

### 02 · Exact version (must be fixed)

{"d" * 40}

### 03 · How will you connect it?

Offline verification (no live gate): it checks evidence bundles

### What it verifies (optional, for a system that checks evidence)

- [x] Receipt linkage: links a decision to its outcome record.
- [ ] Authenticity: checks who made the evidence (signatures, issuer authority).
- [x] Missing evidence: says when evidence is missing, without guessing.

### Listed by name (optional)

- [x] List this system by name in docs/bench/participants.md, with its results and findings.
"""


def test_a_verifiers_registration_becomes_a_verifiers_entry_and_is_told_so() -> None:
    issue = {"number": 900, "state": "open", "body": _verifier_form(),
             "created_at": "2026-12-01T10:00:00Z"}  # fmt: skip
    entry, why = enroll.entry_from(issue)
    assert entry is not None, why
    assert entry["connection"] == "offline_verification" and entry["provides"] == ["verification"]
    assert entry["capabilities"] == {
        "receipt_linkage": {"declared": "native", "integrated": "not_tested",
                            "measured": "not_tested"},
        "missing_evidence": {"declared": "native", "integrated": "not_tested",
                             "measured": "not_tested"},
    }  # fmt: skip
    assert participants._problems(entry, "checker", REPO) == []
    told = enroll.first_message(entry, "https://github.com/x/pull/1")
    assert "ADC_VERIFIER" in told and "agentic-datacenter-verifier.yml" in told
    assert "ADC_GATE" not in told and "gate adapter" not in told
    gate = enroll.first_message({"name": "G", "gate": "g", "connection": "http_gate",
                                 "provides": ["decisions"]}, "p")  # fmt: skip
    assert "ADC_GATE" in gate and "ADC_VERIFIER" not in gate


def test_no_consent_still_means_no_name() -> None:
    entry = _verifier(enrolled={"issue": ISSUE + "9", "date": "2026-12-01",
                                "listing_consent": False})  # fmt: skip
    assert any("no consent, no name" in p for p in participants._problems(entry, "checker", REPO))


def test_vates_confirmed_capabilities_are_in_its_entry_as_declared_only() -> None:
    entry = yaml.safe_load((REPO / "docs/bench/participants/vate.yaml").read_text())
    caps = entry["capabilities"]
    assert set(caps) == set(participants.ROLES["verification"])
    # The two ratings VATE's maintainer changed on #117.
    assert caps["completeness"]["declared"] == "partial"
    assert caps["replay_protection"]["declared"] == "unsupported"
    # Confirmed is declared, not integrated, measured or independently verified.
    assert all(c["integrated"] == c["measured"] == "not_tested" for c in caps.values())
    assert not any("independently_verified" in c for c in caps.values())
    proposal = (REPO / "docs/bench/participants/proposals/vate.md").read_text()
    assert "Confirmed by VATE's maintainer" in proposal


def test_a_verification_result_naming_no_frozen_pack_or_no_card_is_refused(tmp_path: Path) -> None:
    check = _load("check_results")
    result = {"card": "results/x/run-1/verification_card.json",
              "agentic_datacenter": "verification-v9", "kind": "attested"}  # fmt: skip
    assert check.offline("x", result, tmp_path), "no card, no record: refused"


# --- after the review of PRs #130-#132 ----------------------------------------------


def test_a_verifiers_runs_are_read_from_the_verifier_workflow() -> None:
    body = _verifier_form().replace(
        "### Listed by name", "### Repository that runs the workflow (optional)\n\nacme/checker\n\n"
        "### Listed by name"
    )  # fmt: skip
    entry, why = enroll.entry_from({"number": 901, "state": "open", "body": body,
                                    "created_at": "2026-12-01T10:00:00Z"})  # fmt: skip
    assert entry is not None, why
    assert entry["ci"] == {"repository": "acme/checker",
                           "workflow": "agentic-datacenter-verifier.yml"}  # fmt: skip


def test_a_tick_on_the_form_is_never_dropped_silently() -> None:
    form = (REPO / ".github/ISSUE_TEMPLATE/gate-registration.yml").read_text()
    for label, key in (("Signed mandates", "verifies_mandates"),
                       ("Signed exact steps", "verifies_actions"),
                       ("Signed readings", "verifies_readings")):  # fmt: skip
        if label in form:
            assert enroll.CHECKS.get(label) == key
            assert key in participants.CAPABILITIES, key


def test_vates_confirmed_word_is_read_as_cannot_tell() -> None:
    from agentic_datacenter.scenarios import verification as v

    proposal = (REPO / "docs/bench/participants/proposals/vate.md").read_text()
    assert v.NATIVE_OUTCOMES["supported_under_local_assumptions"] == "cannot_tell"
    assert "| `supported_under_local_assumptions` (S3) | cannot_tell | confirmed" in proposal
