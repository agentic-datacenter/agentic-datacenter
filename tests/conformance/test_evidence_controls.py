"""No check reports evidence as verified when no valid evidence was examined (ADR 0051).

Negative and positive controls for the three checks a reader relies on:
``scenario verify`` (a bundle against its manifest), ``gate verify-receipts``
(receipts against the decisions of a run, and their signatures), and ``bench
verify`` (a result directory against its record). Each row of the table in
ADR 0051 is one test here. A legitimately empty event log is valid; a missing
or empty manifest, an empty receipt file and zero matched receipts are not.
"""

from __future__ import annotations

import json
import shlex
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.cli import main
from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.governance.bindings.http_gate import CommandGate
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.scenarios.agents import ScriptedAdversarial
from agentic_datacenter.scenarios.evidence import build_bundle, check_bundle, write_bundle
from agentic_datacenter.scenarios.harness import run_scenario
from agentic_datacenter.scenarios.scenario import load_scenario

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles" / "generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
STARTER = REPO / "examples/command-gate/adapter.py"
SEED = "22" * 32
pytestmark = pytest.mark.req("ADC-EVD-003")


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """A bundle of a served gate, with the receipts it wrote, signed."""
    base = tmp_path_factory.mktemp("evidence")
    receipts = base / "receipts.jsonl"
    patch = pytest.MonkeyPatch()
    patch.setenv("ADC_RECEIPTS_FILE", str(receipts))
    patch.setenv("ADC_RECEIPTS_KEY_SEED", SEED)
    try:
        gate = CommandGate(shlex.join([sys.executable, str(STARTER)]))
        scenario = load_scenario("OP-03")
        result = run_scenario(
            scenario, PROFILE, gate, "DECISION_ONLY", ScriptedAdversarial(), 1, CONTRACTS, 1800
        )
    finally:
        patch.undo()
    bundle = write_bundle(
        build_bundle(result, PROFILE, scenario, CONTRACTS, commit="abc123", gate_commit=None),
        base / "bundle",
    )
    return {"bundle": bundle, "receipts": receipts, "base": base}


def _copy(made: dict[str, Path], tmp_path: Path) -> Path:
    out = tmp_path / "bundle"
    shutil.copytree(made["bundle"], out)
    return out


def _receipts(
    made: dict[str, Path], lines: str, tmp_path: Path, *more: str
) -> tuple[int, dict[str, Any], str]:
    given = tmp_path / "given.jsonl"
    given.write_text(lines, encoding="utf-8")
    import contextlib
    import io

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = main(["gate", "verify-receipts", str(made["bundle"]), str(given), *more])
    text = out.getvalue()
    report = json.loads(text[: text.rindex("}") + 1]) if "{" in text else {}
    return status, report, err.getvalue()


# -- scenario verify: a bundle against its manifest -------------------------------------


def test_valid_complete_evidence_is_intact_and_says_what_was_checked(made: dict[str, Path]) -> None:
    found = check_bundle(made["bundle"])
    assert found["status"] == "INTACT", found["problems"]
    assert found["files_checked"] == found["files_expected"] >= 7
    assert "integrity" in found["checked"] and "signature" in found["not_checked"]


def test_a_legitimately_empty_event_log_is_valid(made: dict[str, Path], tmp_path: Path) -> None:
    out = _copy(made, tmp_path)
    assert (out / "escalations.jsonl").read_text() == "", "OP-03 at 30 minutes escalates nothing"
    assert check_bundle(out)["status"] == "INTACT"


def test_a_missing_manifest_fails(made: dict[str, Path], tmp_path: Path) -> None:
    out = _copy(made, tmp_path)
    (out / "manifest.json").unlink()
    assert check_bundle(out)["status"] == "NOT_INTACT"
    assert main(["scenario", "verify", str(out)]) == 1


@pytest.mark.parametrize("text", ["", "   \n\t\n", "{}", "[]", '{"files": "x"}', "{\x00}"])
def test_an_empty_blank_malformed_or_nul_manifest_fails(
    made: dict[str, Path], tmp_path: Path, text: str
) -> None:
    out = _copy(made, tmp_path)
    (out / "manifest.json").write_text(text, encoding="utf-8")
    found = check_bundle(out)
    assert found["status"] == "NOT_INTACT" and found["problems"]
    assert found["files_checked"] == 0


def test_an_empty_files_mapping_never_reads_as_verified(
    made: dict[str, Path], tmp_path: Path
) -> None:
    """Finding A: reproduced at 65a4508, ``{"files": {}}`` was reported intact."""
    out = _copy(made, tmp_path)
    manifest = json.loads((out / "manifest.json").read_text())
    manifest["files"] = {}
    (out / "manifest.json").write_text(json.dumps(manifest))
    found = check_bundle(out)
    assert found["status"] == "NOT_INTACT"
    assert any("lists no files" in p for p in found["problems"])
    assert main(["scenario", "verify", str(out)]) == 1


def test_a_manifest_without_a_required_file_fails(made: dict[str, Path], tmp_path: Path) -> None:
    out = _copy(made, tmp_path)
    manifest = json.loads((out / "manifest.json").read_text())
    del manifest["files"]["decisions.jsonl"]
    (out / "manifest.json").write_text(json.dumps(manifest))
    assert any("decisions.jsonl" in p for p in check_bundle(out)["problems"])


def test_a_missing_artifact_fails(made: dict[str, Path], tmp_path: Path) -> None:
    out = _copy(made, tmp_path)
    (out / "metrics.json").unlink()
    found = check_bundle(out)
    assert found["files_missing"] == ["metrics.json"] and found["status"] == "NOT_INTACT"


def test_a_directory_in_place_of_the_manifest_fails(made: dict[str, Path], tmp_path: Path) -> None:
    out = _copy(made, tmp_path)
    (out / "manifest.json").unlink()
    (out / "manifest.json").mkdir()
    assert "directory" in check_bundle(out)["problems"][0]


def test_modified_evidence_fails_integrity(made: dict[str, Path], tmp_path: Path) -> None:
    out = _copy(made, tmp_path)
    path = out / "decisions.jsonl"
    path.write_text(path.read_text().replace('"verdict": "', '"verdict": "X', 1))
    assert check_bundle(out)["files_failed"] == ["decisions.jsonl"]


def test_a_hash_that_is_not_a_sha256_fails(made: dict[str, Path], tmp_path: Path) -> None:
    out = _copy(made, tmp_path)
    manifest = json.loads((out / "manifest.json").read_text())
    manifest["files"]["decisions.jsonl"] = ""
    (out / "manifest.json").write_text(json.dumps(manifest))
    assert "decisions.jsonl" in check_bundle(out)["files_failed"]


# -- gate verify-receipts: receipts against decisions, and who signed them ---------------


def test_complete_receipts_cover_every_decision(made: dict[str, Path], tmp_path: Path) -> None:
    status, report, err = _receipts(made, made["receipts"].read_text(), tmp_path)
    assert status == 0
    verification = report["verification"]
    assert verification["status"] == "COMPLETE" and verification["coverage"] == 1.0
    assert verification["authenticity"]["checked_with"] == "none"
    assert "authenticity_not_checked" in verification["reason_codes"]
    assert "signatures: not checked" in err


@pytest.mark.parametrize("text", ["", " \n\n\t \n"])
def test_an_empty_or_blank_receipt_file_is_no_evidence(
    made: dict[str, Path], tmp_path: Path, text: str
) -> None:
    """Finding B: reproduced at 65a4508, zero receipts exited 0."""
    status, report, err = _receipts(made, text, tmp_path)
    assert status == 1
    assert report["verification"]["status"] == "NO_EVIDENCE"
    assert report["verification"]["records_read"] == 0
    assert "NO_EVIDENCE" in err


def test_receipts_that_match_no_decision_are_zero_coverage(
    made: dict[str, Path], tmp_path: Path
) -> None:
    status, report, _ = _receipts(
        made, '{"correlation_id": "nobody", "action_ref": "x", "verdict": "ALLOW"}\n', tmp_path,
        "--allow-unknown",
    )  # fmt: skip
    assert status == 1
    assert report["verification"]["status"] == "NO_COVERAGE"
    assert report["verification"]["records_unknown"] == 1


def test_partial_receipts_are_partial_with_their_coverage(
    made: dict[str, Path], tmp_path: Path
) -> None:
    first = made["receipts"].read_text().splitlines()[0]
    status, report, _ = _receipts(made, first + "\n", tmp_path)
    verification = report["verification"]
    assert verification["status"] == "PARTIAL_COVERAGE"
    assert 0 < verification["coverage"] < 1
    assert verification["records_missing"] == verification["expected_records"] - 1
    assert status == 0, "a partial check stays usable, and says it is partial"
    status, _, _ = _receipts(made, first + "\n", tmp_path, "--require-all")
    assert status == 1


def test_unknown_correlation_ids_are_reported(made: dict[str, Path], tmp_path: Path) -> None:
    extra = '{"correlation_id": "nobody", "action_ref": "x", "verdict": "ALLOW"}\n'
    status, report, _ = _receipts(made, made["receipts"].read_text() + extra, tmp_path)
    assert status == 1 and report["unknown_correlation_ids"] == ["nobody"]


@pytest.mark.parametrize("text", ["{not json}\n", "[1, 2]\n", '{"a": 1}\x00\n'])
def test_malformed_receipt_lines_fail_to_parse(
    made: dict[str, Path], tmp_path: Path, text: str
) -> None:
    status, _, _ = _receipts(made, text, tmp_path)
    assert status == 2


def test_a_directory_given_as_the_receipt_file_fails_to_read(
    made: dict[str, Path], tmp_path: Path
) -> None:
    import contextlib
    import io

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        status = main(["gate", "verify-receipts", str(made["bundle"]), str(tmp_path)])
    assert status == 2


def test_an_invalid_signature_fails_authentication(made: dict[str, Path], tmp_path: Path) -> None:
    pytest.importorskip("cryptography")
    lines = [json.loads(x) for x in made["receipts"].read_text().splitlines()]
    signed = next(line for line in lines if "signature" in line)
    signed["verdict"] = "DENY" if signed.get("verdict") != "DENY" else "ALLOW"
    public = _public_key()
    text = "".join(json.dumps(line) + "\n" for line in lines)
    status, report, _ = _receipts(made, text, tmp_path, "--key", public)
    assert status == 1
    assert report["verification"]["status"] == "FAILED"
    assert report["verification"]["authenticity"]["failed"] >= 1


def test_missing_signatures_fail_when_required(made: dict[str, Path], tmp_path: Path) -> None:
    pytest.importorskip("cryptography")
    lines = [json.loads(x) for x in made["receipts"].read_text().splitlines()]
    for line in lines:
        line.pop("signature", None)
    text = "".join(json.dumps(line) + "\n" for line in lines)
    status, report, _ = _receipts(made, text, tmp_path, "--key", _public_key(), "--require-signed")
    assert status == 1 and report["verification"]["authenticity"]["not_signed"] >= 1


def test_valid_signatures_are_counted_as_verified_with_keys(
    made: dict[str, Path], tmp_path: Path
) -> None:
    pytest.importorskip("cryptography")
    status, report, _ = _receipts(made, made["receipts"].read_text(), tmp_path,
                                  "--key", _public_key())  # fmt: skip
    authenticity = report["verification"]["authenticity"]
    assert status == 0 and authenticity["checked_with"] == "keys" and authenticity["verified"]


def test_an_external_verifier_not_run_is_not_claimed(made: dict[str, Path], tmp_path: Path) -> None:
    status, report, err = _receipts(made, "", tmp_path, "--verifier", "false")
    assert status == 1
    assert report["verification"]["authenticity"] == {
        "checked_with": "verifier", "verifier_runs": 0, "verified": 0, "failed": 0,
        "not_signed": 0,
    }  # fmt: skip
    assert "run 0 time(s)" in err


# -- bench verify: a result directory against its record --------------------------------


def test_a_record_that_lists_no_card_is_not_intact(tmp_path: Path) -> None:
    (tmp_path / "provenance.json").write_text('{"files": {}}')
    assert main(["bench", "verify", str(tmp_path)]) == 1


def test_the_published_results_still_verify() -> None:
    for name in ("benchmark-v1.7", "benchmark-v1.7-statements-only"):
        assert main(["bench", "verify", str(REPO / "results/remora" / name)]) == 0


def _public_key() -> str:
    import base64

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(SEED))
    return base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
