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
    shutil.copytree(REPO / "results/canonical", tmp_path / "results/canonical")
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


SIGNER = (
    "https://github.com/agentic-datacenter/agentic-datacenter/.github/workflows/"
    "bench-runner.yml@refs/heads/main"
)


def _attested(run: str, commit: str, signer: str = SIGNER) -> Any:
    def verify(path: Path, repository: str) -> list[dict[str, Any]]:
        assert repository == "agentic-datacenter/agentic-datacenter"
        cert = {"runInvocationURI": f"{run}/attempts/1", "sourceRepositoryDigest": commit,
                "buildSignerURI": signer}  # fmt: skip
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


def test_an_attestation_counts_only_when_signed_by_the_workflow_on_main(copy: Path) -> None:
    """Audit K3: an attestation made from another branch or by another workflow is refused."""
    branch = SIGNER.replace("@refs/heads/main", "@refs/heads/try-again")
    assert tool.attestation(_result(), copy, _attested(RUN, COMMIT, branch))
    tag = SIGNER.replace("@refs/heads/main", "@refs/tags/v1")
    assert tool.attestation(_result(), copy, _attested(RUN, COMMIT, tag))
    # This project's own season run at the tag of the version it is of.
    frozen_tag = SIGNER.replace("@refs/heads/main", "@refs/tags/benchmark-v1.7")
    assert tool.attestation(_result(), copy, _attested(RUN, COMMIT, frozen_tag)) == []
    other = SIGNER.replace("bench-runner.yml", "mine.yml")
    assert tool.attestation(_result(), copy, _attested(RUN, COMMIT, other))
    assert tool.attestation(_result(), copy, _attested(RUN, COMMIT, "")), "no signer named"
    # A participant's own workflow, as its entry names it.
    assert tool.attestation(_result(), copy, _attested(RUN, COMMIT, other), "mine.yml") == []
    assert tool.attestation(_result(), copy, _attested(RUN, COMMIT), "mine.yml")
