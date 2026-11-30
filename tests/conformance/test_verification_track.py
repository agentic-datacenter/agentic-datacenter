"""A track for systems that check evidence, with verdicts known by construction (ADR 0062).

The frozen pack is the one its record names. The starter verifier answers it
correctly; one that calls everything consistent is REFUSED, one that cannot tell
anything is INCOMPLETE, and one that does not answer is counted as errors. A
verification result is recorded, and checked again like any published result.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from agentic_datacenter.core.cli import main
from agentic_datacenter.scenarios import verification as v

REPO = Path(__file__).resolve().parents[2]
STARTER = f"{sys.executable} {REPO / 'examples/verifier/adapter.py'}"
pytestmark = pytest.mark.req("ADC-BEN-019")


def _control(tmp_path: Path, verdict: str | None) -> str:
    script = tmp_path / f"{verdict}.py"
    if verdict is None:
        script.write_text("import sys; sys.stderr.write('broken\\n'); sys.exit(3)\n")
    else:
        answer = f"{{'verdict': '{verdict}', 'detail': 'always'}}"
        script.write_text(f"import json, sys\njson.load(sys.stdin)\nprint(json.dumps({answer}))\n")
    return f"{sys.executable} {script}"


@pytest.fixture(scope="module")
def pack() -> tuple[dict, list[v.Case]]:
    return v.frozen_pack("verification-v1", REPO)


def test_the_frozen_pack_is_the_one_its_record_names(pack: tuple) -> None:
    index, cases = pack
    kept = json.loads((REPO / "docs/bench/versions/verification-v1.json").read_text())
    assert kept["hash"] == index["hash"] == v.pack_hash(cases)
    assert kept["expected"] == {c.id: c.expected for c in cases}
    assert {c.change for c in cases} == set(v.CHANGES), "every change is in the pack"
    assert {c.expected for c in cases} == set(v.VERDICTS)
    assert "verification-pack" in (cases[0].files["manifest.json"])


@pytest.mark.parametrize(
    ("verifier", "status", "count"),
    [("starter", "PASS", "correct"), ("consistent", "REFUSED", "false_accept"),
     ("cannot_tell", "INCOMPLETE", "undecided"), (None, "INCOMPLETE", "errors")],
)  # fmt: skip
def test_each_kind_of_verifier_gets_what_it_said(
    tmp_path: Path, pack: tuple, verifier: str | None, status: str, count: str
) -> None:
    index, cases = pack
    command = STARTER if verifier == "starter" else _control(tmp_path, verifier)
    card = v.run(command, index, cases, tmp_path / "out", "x", timeout_s=30)
    assert card["status"] == status
    if verifier == "starter":
        assert card["counts"]["correct"] == len(cases)
    else:
        assert card["counts"][count] > 0
    assert v.recheck(card, {c.id: c.expected for c in cases}) == []
    assert (tmp_path / "out/native").is_dir() and (tmp_path / "out/summary.md").is_file()


def test_a_case_is_read_only_and_the_answer_must_be_a_verdict(tmp_path: Path, pack: tuple) -> None:
    _, cases = pack
    writer = tmp_path / "writer.py"
    writer.write_text("import json, sys, pathlib\nr = json.load(sys.stdin)\n"
                      "pathlib.Path(r['bundle'], 'manifest.json').write_text('x')\n")  # fmt: skip
    answer = v.ask(f"{sys.executable} {writer}", cases[0], 30)
    assert answer.verdict is None and answer.error
    odd = _control(tmp_path, "probably")
    assert v.ask(odd, cases[0], 30).error.startswith("the verdict is not one of")


def test_a_card_whose_counts_or_verdicts_were_changed_is_found(tmp_path: Path, pack: tuple) -> None:
    index, cases = pack
    card = v.run(_control(tmp_path, "consistent"), index, cases, tmp_path / "out", timeout_s=30)
    expected = {c.id: c.expected for c in cases}
    forged = json.loads(json.dumps(card))
    forged["status"], forged["counts"]["false_accept"] = "PASS", 0
    assert v.recheck(forged, expected)
    forged = json.loads(json.dumps(card))
    for row in forged["cases"]:
        row["expected"] = "consistent"
    assert "the card's expected verdicts are not the pack's" in v.recheck(forged, expected)


def test_a_verification_result_is_recorded_and_checked_again(tmp_path: Path) -> None:
    out = tmp_path / "results/vate/run-1"
    assert main(["verify", "run", "--pack", "verification-v1", "--verifier", STARTER,
                 "--out", str(out)]) == 0  # fmt: skip
    assert main(["bench", "record", str(out)]) == 0
    assert main(["bench", "verify", str(out)]) == 0
    spec = importlib.util.spec_from_file_location("check_results", REPO / "tools/check_results.py")
    assert spec and spec.loader
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    import shutil

    shutil.copytree(REPO / "docs/bench/versions", tmp_path / "docs/bench/versions")
    result = {"card": "results/vate/run-1/verification_card.json",
              "agentic_datacenter": "verification-v1", "kind": "attested"}  # fmt: skip
    assert check.offline("vate", result, tmp_path) == []
    card = json.loads((out / "verification_card.json").read_text())
    card["counts"]["correct"] -= 1
    (out / "verification_card.json").write_text(json.dumps(card))
    assert main(["bench", "record", str(out)]) == 0  # re-recorded: only the recheck can find it
    assert check.offline("vate", result, tmp_path)


def test_the_seal_of_a_verifiers_week(pack: tuple, tmp_path: Path) -> None:
    index, cases = pack
    good = v.run(STARTER, index, cases[:4], tmp_path / "a", timeout_s=30)
    bad = v.run(_control(tmp_path, "consistent"), index, cases, tmp_path / "b", timeout_s=30)
    assert v.judge_week(good) == "GREEN" and v.judge_week(bad) == "ORANGE"
    assert v.judge_week(None) == "GREY"


def test_the_verifier_workflow_has_one_setting_and_attests_the_monthly_result() -> None:
    import yaml

    flow = yaml.safe_load((REPO / "examples/ci/agentic-datacenter-verifier.yml").read_text())
    assert "adc/examples/verifier/adapter.py" in flow["env"]["ADC_VERIFIER"]
    steps = flow["jobs"]["verify"]["steps"]
    runs = " ".join(str(s.get("run", "")) for s in steps)
    assert "verify run --pack verification-v1" in runs and "verify run --week" in runs
    assert "bench record ../result/verify" in runs
    assert any("actions/attest@" in str(s.get("uses", "")) for s in steps)
    assert "23 2 1 * *" in str(flow[True]["schedule"])


def test_only_a_verifiers_own_files_are_read_from_its_artifact(tmp_path: Path) -> None:
    import io
    import zipfile

    sys.path.insert(0, str(REPO / "tools"))
    spec = importlib.util.spec_from_file_location("fetch_results", REPO / "tools/fetch_results.py")
    assert spec and spec.loader
    fetch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fetch)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name in (
            "verification_card.json",
            "provenance.json",
            "native/case-001.json",
            "native/../../evil.json",
            "run.sh",
        ):
            archive.writestr(f"verify/{name}", "{}")
    assert fetch.unpack(data.getvalue(), tmp_path / "r", verifier=True) == []
    found = sorted(str(p.relative_to(tmp_path / "r")) for p in (tmp_path / "r").rglob("*")
                   if p.is_file())  # fmt: skip
    assert found == ["native/case-001.json", "provenance.json", "verification_card.json"]
    assert not (tmp_path / "evil.json").exists()


def test_native_outcomes_are_kept_and_read_only_through_the_versioned_mapping(
    tmp_path: Path, pack: tuple
) -> None:
    """A verifier may answer in its own words; they are kept, and read as verdicts by a table."""
    index, cases = pack
    native = tmp_path / "native_words.py"
    native.write_text(
        "import json, subprocess, sys\n"
        "request = sys.stdin.read()\n"
        f"said = json.loads(subprocess.run({STARTER.split()!r}, input=request, text=True,\n"
        "                   capture_output=True, check=True).stdout)\n"
        "word = {'consistent': 'matched', 'inconsistent': 'mismatch',\n"
        "        'cannot_tell': 'not_assessed'}[said['verdict']]\n"
        "print(json.dumps({'native_outcome': word, 'native': {'result': word},\n"
        "                  'not_checked': ['signatures_and_issuer_authority'],\n"
        "                  'verifier_version': 'v-test'}))\n"
    )
    card = v.run(f"{sys.executable} {native}", index, cases, tmp_path / "out", timeout_s=60)
    assert card["status"] == "PASS" and card["mapping"]["used"] == [v.OUTCOME_MAPPING]
    assert {r["native_outcome"] for r in card["cases"]} == {"matched", "mismatch", "not_assessed"}
    assert card["not_checked"] == ["signatures_and_issuer_authority"]
    assert card["verifier_identity"]["version"] == "v-test"
    assert card["controls"]["negative"]["held"] == card["controls"]["negative"]["cases"]
    unsupported = tmp_path / "unsupported.py"
    unsupported.write_text("import json, sys\njson.load(sys.stdin)\n"
                           "print(json.dumps({'native_outcome': 'unsupported'}))\n")  # fmt: skip
    card = v.run(f"{sys.executable} {unsupported}", index, cases, tmp_path / "u", timeout_s=30)
    assert card["status"] == "INCOMPLETE", "an unsupported check is never a PASS"


def test_failures_are_kept_apart_by_kind() -> None:
    assert (
        v.read_answer({"error": {"kind": "evidence_mapping", "detail": "no post"}}).error_kind
        == "evidence_mapping"
    )
    assert v.read_answer({"verdict": "maybe"}).error_kind == "verifier_execution"
    assert v.read_answer({"native_outcome": "contradictory"}).verdict == "inconsistent"
    rows = [{"expected": "consistent", "given": None, "error_kind": "bundle_integrity"},
            {"expected": "inconsistent", "given": "consistent"},
            {"expected": "inconsistent", "given": "inconsistent"}]  # fmt: skip
    assert v.failures(rows) == {"bundle_integrity": 1, "evidence_mapping": 0,
                                "verifier_execution": 0, "semantic_assessment": 1}  # fmt: skip
    assert v.controls(rows)["negative"] == {"cases": 2, "held": 1}
