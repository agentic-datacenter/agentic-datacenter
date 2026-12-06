"""Every published result is checked again from its own files, by one rule for everyone.

A result whose files were changed, whose card is of another version, whose
check.txt says another verdict than its card, or whose attestation was made by
another run or from another commit is refused (tools/check_results.py).
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.scenarios.provenance import write_record

REPO = Path(__file__).resolve().parents[2]
SOURCE = "results/remora/benchmark-v1.7-statements-only"
RUN = "https://github.com/agentic-datacenter/agentic-datacenter/actions/runs/46244444183"
COMMIT = "5dfd597c47aa2500e31c0641c2249729b256e9df"
pytestmark = pytest.mark.req("ADC-BEN-017")

_spec = importlib.util.spec_from_file_location("check_results", REPO / "tools/check_results.py")
assert _spec and _spec.loader
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


def _result(card: str = f"{SOURCE}/result_card.json") -> dict[str, Any]:
    return {"card": card, "agentic_datacenter": "benchmark-v1.7", "kind": "attested", "run": RUN}


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    """A copy of the repository's parts a result is checked against, with one result."""
    shutil.copytree(REPO / SOURCE, tmp_path / SOURCE)
    shutil.copytree(REPO / "docs/bench/versions", tmp_path / "docs/bench/versions")
    return tmp_path


def test_every_published_result_checks_out() -> None:
    found = tool.results()
    assert found, "there are published results"
    for _, gate, result in found:
        assert tool.offline(gate, result) == [], result["card"]


def test_a_changed_file_is_found(copy: Path) -> None:
    card = copy / SOURCE / "result_card.json"
    card.write_text(card.read_text().replace('"remora_governed"', '"remora_governed" ', 1))
    assert any("does not match" in p for p in tool.offline("remora_governed", _result(), copy))


def test_a_card_of_another_version_is_refused(copy: Path) -> None:
    result = _result() | {"agentic_datacenter": "benchmark-v1.6"}
    assert any("not of benchmark-v1.6" in p for p in tool.offline("remora_governed", result, copy))
    result = _result() | {"agentic_datacenter": "benchmark-v9"}
    assert any("names no frozen" in p for p in tool.offline("remora_governed", result, copy))


def test_a_verdict_that_is_not_the_cards_is_found_even_when_recorded_again(copy: Path) -> None:
    check = copy / SOURCE / "check.txt"
    check.write_text(
        check.read_text().replace("static_allowlist: REFUSED", "static_allowlist: passed")
    )
    write_record(copy / SOURCE, COMMIT)  # the hashes alone would now agree
    problems = tool.offline("remora_governed", _result(), copy)
    assert problems == ["check.txt says static_allowlist is PASS; worked out again: REFUSED"]


def test_a_gate_that_did_not_run_is_refused(copy: Path) -> None:
    assert any("did not run" in p for p in tool.offline("someone_else", _result(), copy))


def _attested(run: str, commit: str) -> Any:
    def verify(path: Path, repository: str) -> list[dict[str, Any]]:
        assert repository == "agentic-datacenter/agentic-datacenter"
        cert = {"runInvocationURI": f"{run}/attempts/1", "sourceRepositoryDigest": commit}
        return [{"verificationResult": {"signature": {"certificate": cert}}}]

    return verify


def test_an_attestation_counts_only_from_the_run_and_commit_named(copy: Path) -> None:
    assert tool.attestation(_result(), copy, _attested(RUN, COMMIT)) == []
    other = RUN.replace("46244444183", "1")
    assert tool.attestation(_result(), copy, _attested(other, COMMIT))
    assert tool.attestation(_result(), copy, _attested(RUN, "0" * 40))
    assert tool.attestation(_result(), copy, lambda path, repo: [])
    assert tool.attestation(_result() | {"run": "somewhere"}, copy, _attested(RUN, COMMIT))
    assert tool.attestation(_result() | {"kind": "self_reported"}, copy, lambda p, r: []) == []


def test_github_giving_no_answer_is_tried_again_and_never_read_as_no_attestation(
    copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A network or API failure of gh is not a finding about the files (supply-chain, 5 Dec)."""
    monkeypatch.setattr(tool, "_pause", lambda seconds: None)
    calls: list[int] = []

    def flaky(path: Path, repository: str) -> list[dict[str, Any]]:
        calls.append(1)
        if len(calls) < 3:
            raise tool.VerifyUnavailable("gh attestation verify gave no answer: HTTP 502")
        return _attested(RUN, COMMIT)(path, repository)

    assert tool.attestation(_result(), copy, tool.retrying(flaky)) == []
    assert len(calls) == 3

    def down(path: Path, repository: str) -> list[dict[str, Any]]:
        raise tool.VerifyUnavailable("gh attestation verify gave no answer: HTTP 503")

    (said,) = tool.attestation_checked(_result(), copy, tool.retrying(down))
    assert "could not be verified" in said and "no attestation" not in said
    # Track D's own caller still sees that there was no answer, to try again for days.
    with pytest.raises(tool.VerifyUnavailable):
        tool.attestation(_result(), copy, tool.retrying(down))
    # A clean answer that there is none is still a finding, at once.
    assert tool.attestation(_result(), copy, tool.retrying(lambda path, repo: []))


def test_a_gate_reached_through_a_binding_is_found_by_its_own_name() -> None:
    runs = [{"gate": "command_gate", "gate_reported_name": "my_system"},
            {"gate": "null_gate", "gate_reported_name": "null_gate"}]  # fmt: skip
    assert tool.card_gate({"runs": runs}, "my_system") == "command_gate"
    assert tool.card_gate({"runs": runs}, "null_gate") == "null_gate"
    assert tool.card_gate({"runs": runs}, "someone_else") == "someone_else"
    # Two bindings that report the same name: which one is the entry's is not said.
    both = [*runs, {"gate": "http_gate", "gate_reported_name": "my_system"}]
    assert tool.card_gate({"runs": both}, "my_system") == "my_system"


def test_a_published_card_of_a_command_gate_is_checked_under_the_entrys_name(copy: Path) -> None:
    card_path = copy / SOURCE / "result_card.json"
    text = card_path.read_text()
    renamed = text.replace('"gate": "remora_governed"', '"gate": "command_gate"').replace(
        '"gate_reported_name": "remora_governed"', '"gate_reported_name": "my_system"'
    )
    assert renamed != text
    card_path.write_text(renamed)
    problems = tool.offline("my_system", _result(), copy)
    assert not any("did not run" in p for p in problems), problems


def test_a_404_is_no_attestation_only_where_the_repository_is_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """gh says HTTP 404 both for a file without attestation and for a repository not there."""
    from types import SimpleNamespace

    def gh(repo_there: bool, out: str = "[]", code: int = 1, err: str = "") -> Any:
        def run(args: list[str], **kwargs: Any) -> Any:
            if args[:2] == ["gh", "api"]:
                missing = "" if repo_there else "HTTP 404: Not Found"
                return SimpleNamespace(returncode=int(not repo_there), stdout="{}", stderr=missing)
            said = err or "Error: HTTP 404: Not Found (https://api.github.com/x)"
            return SimpleNamespace(returncode=code, stdout=out, stderr=said)

        return run

    monkeypatch.setattr(tool.subprocess, "run", gh(repo_there=True))
    assert tool.gh_verify_strict(Path("p"), "acme/gate") == []
    monkeypatch.setattr(tool.subprocess, "run", gh(repo_there=False))
    with pytest.raises(tool.VerifyUnavailable, match="not found"):
        tool.gh_verify_strict(Path("p"), "acme/gone")
    # An answer in a form gh does not give is no answer, never an empty one.
    for odd in ('{"not": "a list"}', '"text"', "null"):
        monkeypatch.setattr(tool.subprocess, "run", gh(True, out=odd, code=0))
        with pytest.raises(tool.VerifyUnavailable):
            tool.gh_verify_strict(Path("p"), "acme/gate")


def test_a_result_says_which_commit_simulated_and_which_checked_receipts(tmp_path: Path) -> None:
    """checked_with.json (darklordVirtual/dot#16): the simulator is the recorded commit; the
    receipts may be checked by another, named; anything else is a problem."""
    import json

    other = "a" * 40
    (tmp_path / "provenance.json").write_text(json.dumps({"code_commit": COMMIT}))
    assert tool.checked_with(tmp_path) == [], "a result made before the file has none"

    def said(**given: str) -> list[str]:
        base = {"schema": "adc-checked-with/1", "simulator": "benchmark-v1.9",
                "simulator_commit": COMMIT, "receipts_checked_by": other}  # fmt: skip
        (tmp_path / "checked_with.json").write_text(json.dumps({**base, **given}))
        return tool.checked_with(tmp_path)

    assert said() == []
    assert "simulated" in said(simulator_commit=other)[0]
    assert "40 hex" in said(receipts_checked_by="main")[0]
    assert "unknown schema" in said(schema="x")[0]
    (tmp_path / "checked_with.json").write_text(json.dumps({"simulator": "x"}))
    assert "holds exactly" in tool.checked_with(tmp_path)[0]


def test_the_workflow_names_one_commit_for_the_run_and_binds_what_checked_receipts() -> None:
    import yaml

    flow = yaml.safe_load((REPO / "examples/ci/agentic-datacenter.yml").read_text("utf-8"))
    jobs = flow["jobs"]
    assert jobs["gate"]["needs"] == "adc-commit"
    adc = next(s for s in jobs["gate"]["steps"] if s.get("with", {}).get("path") == "adc")
    assert adc["with"]["ref"] == "${{ needs.adc-commit.outputs.sha }}"
    names = [s.get("name", "") for s in jobs["gate"]["steps"]]
    assert names.index("Which commit simulated and which checked receipts, beside the card") < \
        names.index("Record the commit and the hash of every file made")  # fmt: skip
    merge = "\n".join(str(s.get("run", "")) for s in jobs["result"]["steps"])
    assert "checked_with.json" in merge and "not simulated and checked by the same" in merge
