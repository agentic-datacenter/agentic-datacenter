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


def _own(tmp_path: Path) -> str:
    """The starter, copied out of this repository as a participant's own verifier would be."""
    import shutil

    mine = tmp_path / "mine" / "verify.py"
    mine.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "examples/verifier/adapter.py", mine)
    return f"{sys.executable} {mine}"


def test_a_verification_result_is_recorded_and_checked_again(tmp_path: Path) -> None:
    out = tmp_path / "results/vate/run-1"
    assert main(["verify", "run", "--pack", "verification-v1", "--verifier", _own(tmp_path),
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
    expected, hashes = _drawn(cases[:4])
    good = v.run(STARTER, index, cases[:4], tmp_path / "a", timeout_s=30)
    bad = v.run(_control(tmp_path, "consistent"), index, cases[:4], tmp_path / "b", timeout_s=30)
    assert v.judge_week(good, expected, hashes) == "GREEN"
    assert v.judge_week(bad, expected, hashes) == "ORANGE"
    assert v.judge_week(None, expected, hashes) == "GREY"


def _drawn(cases: list[v.Case]) -> tuple[dict[str, str], dict[str, str]]:
    return {c.id: c.expected for c in cases}, {c.id: v.case_hash(c) for c in cases}


def test_a_week_with_a_case_left_out_or_given_twice_is_not_green(
    pack: tuple, tmp_path: Path
) -> None:
    index, cases = pack
    expected, hashes = _drawn(cases[:4])
    good = v.run(STARTER, index, cases[:4], tmp_path / "a", timeout_s=30)
    fewer = json.loads(json.dumps(good))
    fewer["cases"] = fewer["cases"][:3]
    fewer["counts"], fewer["failures"] = v.counts(fewer["cases"]), v.failures(fewer["cases"])
    fewer["controls"] = v.controls(fewer["cases"])
    assert fewer["status"] == v.status(fewer["counts"]) == "PASS", "alone it looks whole"
    assert v.judge_week(fewer, expected, hashes) == "ORANGE"
    assert any("leaves out" in p for p in v.recheck(fewer, expected, hashes))
    twice = json.loads(json.dumps(good))
    twice["cases"][1] = dict(twice["cases"][0])
    twice["counts"], twice["failures"] = v.counts(twice["cases"]), v.failures(twice["cases"])
    twice["controls"] = v.controls(twice["cases"])
    problems = v.recheck(twice, expected, hashes)
    assert any("more than once" in p for p in problems)
    assert v.judge_week(twice, expected, hashes) == "ORANGE"
    assert v.judge_week(good, {}, {}) == "ORANGE", "never green without the drawn pack"


def test_a_duplicate_row_with_a_wrong_hash_first_is_found(pack: tuple, tmp_path: Path) -> None:
    index, cases = pack
    kept = json.loads((REPO / "docs/bench/versions/verification-v1.json").read_text())
    card = v.run(_own(tmp_path), index, cases, tmp_path / "own", timeout_s=30)
    forged = json.loads(json.dumps(card))
    first = dict(forged["cases"][0], bundle_sha256="0" * 64)
    forged["cases"].insert(0, first)  # a dict of rows would keep only the last, good one
    forged["counts"], forged["failures"] = v.counts(forged["cases"]), v.failures(forged["cases"])
    forged["controls"], forged["status"] = v.controls(forged["cases"]), v.status(forged["counts"])
    problems = v.recheck(forged, kept["expected"], kept["case_hashes"])
    assert any("more than once" in p for p in problems)
    assert any("hash differs" in p for p in problems)
    assert v.recheck(card, kept["expected"], kept["case_hashes"]) == []


@pytest.mark.parametrize("expected", v.VERDICTS)
@pytest.mark.parametrize("given", [*v.VERDICTS, None, "", "banana"])
def test_every_pair_of_expected_and_given_has_one_status(expected: str, given: str | None) -> None:
    found = v.counts([{"expected": expected, "given": given}])
    if given == expected:
        want = "PASS"
    elif given in (None, "", "banana") or given == "cannot_tell":
        want = "INCOMPLETE"
    else:
        want = "REFUSED"  # a false accept, a false reject or an overstated verdict
    assert v.status(found) == want
    assert (v.status(found) == "PASS") == (found["correct"] == found["cases"])


def test_an_overstated_verdict_is_refused_not_passed() -> None:
    rows = [{"expected": "consistent", "given": "consistent"},
            {"expected": "cannot_tell", "given": "inconsistent"}]  # fmt: skip
    found = v.counts(rows)
    assert found["overstated"] == 1
    assert v.status(found) == "REFUSED"
    assert v.status(v.counts([])) == "INCOMPLETE"


def test_the_verifier_workflow_has_one_setting_and_attests_the_monthly_result() -> None:
    import yaml

    flow = yaml.safe_load((REPO / "examples/ci/agentic-datacenter-verifier.yml").read_text())
    assert "adc/examples/verifier/adapter.py" in flow["env"]["ADC_VERIFIER"]
    steps = flow["jobs"]["verify"]["steps"]
    runs = " ".join(str(s.get("run", "")) for s in steps)
    assert "verify run --pack verification-v1" in runs and "verify run --week" in runs
    assert "bench record ../result/verify" in runs
    # Signed in a job of its own, which runs no code of this project's (audit).
    signing = flow["jobs"]["attest"]["steps"]
    assert any("actions/attest@" in str(s.get("uses", "")) for s in signing)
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


# --- after the review of PRs #130-#132 ----------------------------------------------


def _script(tmp_path: Path, name: str, body: str) -> str:
    path = tmp_path / f"{name}.py"
    path.write_text(body)
    return f"{sys.executable} {path}"


def test_a_verifier_that_never_decides_is_not_green(tmp_path: Path, pack: tuple) -> None:
    index, cases = pack
    undecided = v.run(
        _control(tmp_path, "cannot_tell"), index, cases, tmp_path / "ct", timeout_s=30
    )
    assert undecided["status"] == "INCOMPLETE"
    assert v.judge_week(undecided, *_drawn(cases)) == "ORANGE", "GREEN only when PASS"


def test_a_fabricated_card_is_refused(tmp_path: Path, pack: tuple) -> None:
    index, cases = pack
    kept = json.loads((REPO / "docs/bench/versions/verification-v1.json").read_text())
    card = v.run(_own(tmp_path), index, cases, tmp_path / "own", timeout_s=30)
    assert v.recheck(card, kept["expected"], kept["case_hashes"]) == []
    banana = json.loads(json.dumps(card))
    for row in banana["cases"]:
        row["given"] = "banana"
    banana["counts"], banana["failures"] = v.counts(banana["cases"]), v.failures(banana["cases"])
    banana["controls"], banana["status"] = v.controls(banana["cases"]), v.status(banana["counts"])
    assert banana["status"] == "INCOMPLETE", "a word that is not a verdict is no answer"
    assert any("not verdicts" in p for p in v.recheck(banana, kept["expected"]))
    other = json.loads(json.dumps(card))
    other["cases"][0]["bundle_sha256"] = "0" * 64
    assert any("hash differs" in p for p in v.recheck(other, kept["expected"], kept["case_hashes"]))
    old = dict(card, schema="adc-verification-card/1")
    assert any("not a adc-verification-card/2" in p for p in v.recheck(old, kept["expected"]))


def test_the_starter_or_our_checkout_is_not_a_participants_verifier() -> None:
    assert v.not_the_participants(STARTER)
    assert v.not_the_participants("python /home/runner/work/x/x/adc/tools/look.py")
    assert not v.not_the_participants("python /home/runner/work/x/x/verifier/check.py")


@pytest.mark.parametrize(
    "runtime, script, rejected",
    [
        ("/jobs/adc/.venv/bin/python", "/jobs/participant/verify.py", False),
        ("'/jobs/my project/adc/.venv/bin/python3.12'", "'/jobs/my project/verify.py'", False),
        ('"C:/Work Area/adc/.venv/Scripts/python.exe"', '"C:/Work Area/own/verify.py"', False),
        ("/jobs/adc/.venv/bin/python", "/jobs/adc/examples/verifier/adapter.py", True),
        ("/jobs/adc/.venv/bin/python", "'/jobs/adc/a folder/verify.py'", True),
    ],
)
def test_the_runtime_location_is_not_the_verifier_location(
    runtime: str, script: str, rejected: bool
) -> None:
    assert bool(v.not_the_participants(f"{runtime} {script}")) is rejected


def test_a_verifier_is_not_told_the_cases_number_in_the_pack(tmp_path: Path, pack: tuple) -> None:
    index, cases = pack
    seen = tmp_path / "seen.jsonl"
    body = (
        f"import json, sys\nr = json.load(sys.stdin)\nopen({str(seen)!r}, 'a')"
        ".write(json.dumps(r) + '\\n')\nprint(json.dumps({'verdict': 'consistent'}))\n"
    )
    v.run(_script(tmp_path, "peek", body), index, cases[:3], tmp_path / "peek", timeout_s=30)
    told = [json.loads(t) for t in seen.read_text().splitlines()]
    assert {t["case"] for t in told}.isdisjoint({c.id for c in cases})
    assert all(c.id not in t["bundle"] for t, c in zip(told, cases[:3], strict=True))


@pytest.mark.parametrize(
    "body",
    ["import sys; sys.stdin.read(); print('[' * 100000 + ']' * 100000)",
     "import sys; sys.stdin.read(); sys.stdout.buffer.write(b'\\xff\\xfe{}')",
     "import sys; sys.stdin.read(); sys.stdout.write('x' * 2_000_000)",
     "import json, sys; sys.stdin.read(); print(json.dumps({'verdict': 'consistent', "
     "'native': {'a': 'x' * 200000}}))"],
)  # fmt: skip
def test_whatever_a_verifier_prints_does_not_stop_the_run(
    tmp_path: Path, pack: tuple, body: str
) -> None:
    index, cases = pack
    answer = v.ask(_script(tmp_path, "odd", body), cases[0], 30)
    if answer.verdict is None:
        assert answer.error_kind == "verifier_execution" and answer.error
    else:
        assert len(json.dumps(answer.native)) <= v.MAX_NATIVE + 100


@pytest.mark.parametrize("command", ["", "'unclosed", "/etc/hosts"])
def test_a_command_that_cannot_be_run_is_an_error_not_a_crash(command: str, pack: tuple) -> None:
    answer = v.ask(command, pack[1][0], 10)
    assert answer.verdict is None and answer.error_kind == "verifier_execution"


def test_a_bundle_integrity_answer_is_read_as_inconsistent() -> None:
    read = v.read_answer({"error": {"kind": "bundle_integrity", "detail": "manifest"}})
    assert read.verdict == "inconsistent" and not read.error
    mapping = v.read_answer({"error": {"kind": "evidence_mapping"}})
    assert mapping.verdict is None and mapping.error_kind == "evidence_mapping"


def test_supported_under_local_assumptions_never_counts_toward_pass() -> None:
    assert v.read_answer({"native_outcome": "supported_under_local_assumptions"}).verdict == (
        "cannot_tell"
    )


def test_missing_outcome_evidence_is_what_our_own_check_says(pack: tuple) -> None:
    from agentic_datacenter.scenarios.records import check_records

    index, cases = pack
    missing = [c for c in cases if c.change == "outcome_evidence_missing"]
    assert missing
    for case in missing:
        folder = REPO / "docs/bench/verification/verification-v1/cases" / case.id
        assert case.expected == "cannot_tell"
        assert check_records(folder)["status"] == "NOT_CHECKED", case.id
        assert main(["scenario", "verify", str(folder)]) == 0, case.id


def test_the_verifier_workflow_publishes_a_result_whatever_its_status() -> None:
    text = (REPO / "examples/ci/agentic-datacenter-verifier.yml").read_text()
    assert "sys.exit(c['status'] != 'PASS')" not in text
    assert text.count("--verifier-version") == 2 and "rev-parse HEAD" in text
    runs = [
        t.split("\n      - ", 1)[0] for t in text.split("uv run agentic-datacenter verify run")[1:]
    ]
    # REFUSED and INCOMPLETE are published like PASS; a crash of the run is not.
    assert len(runs) == 2 and not any("|| true" in r for r in runs)
    assert all("|| status=$?" in r and "0:PASS | 1:REFUSED | 1:INCOMPLETE" in r for r in runs)


def test_the_site_draws_each_report_from_its_card(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("reports", REPO / "tools/reports.py")
    assert spec and spec.loader
    reports = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reports)
    card = REPO / "results/remora/benchmark-v1.7/result_card.json"
    from agentic_datacenter.scenarios.bench import render_report

    assert reports.drawn_page(card) == render_report(json.loads(card.read_text()))
    assert reports.main(["--site", str(tmp_path)]) == 0
    drawn = tmp_path / "results/remora/benchmark-v1.7/report.html"
    assert drawn.read_text() == reports.drawn_page(card)


# --- after VATE's questions on #117 ---------------------------------------------------


def test_the_guide_says_what_each_change_touches() -> None:
    guide = (REPO / "docs/guides/verify-evidence.md").read_text()
    table = guide.split("### What each change touches", 1)[1].split("###", 1)[0]
    rows = {line.split("`", 2)[1] for line in table.splitlines() if line.startswith("| `")}
    assert rows == set(v.CHANGES), "one row per change, and no other"
    for kind, (verdict, _) in v.CHANGES.items():
        assert f"| `{kind}` |" in table and table.split(f"| `{kind}` |", 1)[1].split("\n", 1)[
            0
        ].rstrip().endswith(f"| {verdict} |"), kind


def test_a_finding_about_the_gate_is_consistent_as_made(pack: tuple) -> None:
    # An applied step over a limit is the gate's finding (INV-GOV-6), not a contradiction:
    # the guide says the frozen pack's consistent cases hold such steps; they do.
    _, cases = pack
    over = [
        c.id
        for c in cases
        if c.expected == "consistent"
        and any(
            json.loads(line).get("limit_errors") and json.loads(line).get("outcome") == "APPLIED"
            for line in c.files["decisions.jsonl"].splitlines()
            if line.strip()
        )
    ]
    assert len(over) == 2, over
    assert all(".null_gate." in c.source for c in cases if c.id in over), "both under null_gate"


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_a_verifier_that_never_stops_writing_is_cut_off(
    tmp_path: Path, pack: tuple, stream: str
) -> None:
    # Read whole before the cap was applied, an endless writer held the run until its
    # timeout and all it wrote in memory (audit). It is stopped once past the cap.
    from agentic_datacenter.core.clock import wall_seconds

    body = (
        f"import sys\nwhile True:\n    sys.{stream}.write('x' * 65536)\n    sys.{stream}.flush()\n"
    )
    started = wall_seconds()
    answer = v.ask(_script(tmp_path, f"endless_{stream}", body), pack[1][0], 20)
    assert wall_seconds() - started < 15
    assert answer.verdict is None and answer.error_kind == "verifier_execution"
    assert "longer than" in (answer.error or "")


def test_a_pack_and_a_copied_case_keep_the_bytes_that_were_hashed(
    tmp_path: Path, pack: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where text mode writes CRLF, the bundle a verifier is given must not change."""

    def windows_write_text(self: Path, text: str, encoding: str | None = None, **_: object) -> int:
        return self.write_bytes(text.replace("\n", "\r\n").encode(encoding or "utf-8"))

    monkeypatch.setattr(Path, "write_text", windows_write_text)
    _, cases = pack
    v.write_pack(cases, tmp_path / "pack", "verification-v1")
    for case in cases:
        for name, text in case.files.items():
            assert (tmp_path / "pack" / "cases" / case.id / name).read_bytes() == text.encode()
    copied = v.copy_case(cases[0], tmp_path / "one")
    for name, text in cases[0].files.items():
        assert (copied / name).read_bytes() == text.encode()
