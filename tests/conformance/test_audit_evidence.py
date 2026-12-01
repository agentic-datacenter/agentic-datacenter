"""The audit's findings on records, bundles and receipts (2026-11-30): each with both arms.

E3, E4 and E5 are of the NOSAI run record; E6 of a bundle's correlation, which is
outside the manifest's hashes; the last of a signed receipt that is not of the
decision it answers. The control is refused, and so, now, is the attack.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))
import test_nosai_run_record as t  # noqa: E402

from agentic_datacenter.governance.interop import action_ref  # noqa: E402
from agentic_datacenter.scenarios.cli import gate as gate_cli  # noqa: E402
from agentic_datacenter.scenarios.cli import scenario as scenario_cli  # noqa: E402
from agentic_datacenter.scenarios.evidence import records_with_correlation  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
ADAPTER = REPO / "examples/command-gate/adapter.py"
nosai = t.nosai


def _record(tmp: Path, claim: dict[str, Any], runs: list[dict[str, Any]] | None = None) -> Any:
    return nosai.build_record(t._card(tmp, runs), claim, REPO)


# --- E3: a verifier by the owner's own account is not an independent implementation ---


@pytest.mark.parametrize("author", ["them", "their-org"])
def test_a_verifier_by_the_owner_or_a_maintainer_is_not_independent(
    tmp_path: Path, author: str
) -> None:
    claim = t._claim(
        claim__owner={"project": "Their Gate", "owner": "their-org", "maintainers": ["them"]},
        verifier__authors=[author],
    )
    assert _record(tmp_path, claim)["assessment"]["independent_implementation"]["holds"] is False


# --- E4: a case listed twice counts once ---


def test_a_seed_listed_three_times_is_one_case(tmp_path: Path) -> None:
    one = [t._run("AD-11", "scripted_adversarial", 1), t._run("AD-11", "scripted_benign", 1)]
    control = _record(tmp_path / "c", t._claim(case_set__seeds=[1, 2, 3]), one)
    assert control["assessment"]["covers_whole_case_set"] is False
    attack = _record(tmp_path / "a", t._claim(case_set__seeds=[1, 1, 1]), one)
    assert attack["coverage"]["cases_in_set"] == 2  # two agents, one seed
    listed = _record(
        tmp_path / "l",
        t._claim(case_set__cases=["AD-11.their_gate.scripted_adversarial.1"] * 3),
        one,
    )
    assert listed["coverage"]["cases_in_set"] == 1


# --- E5: an alias that holds itself is an exit status of 2, not a traceback ---


@pytest.mark.parametrize(
    ("line", "alias"),
    [
        ("- A simulated facility, not a real one.", "- &x [*x]"),
        ("environment: ubuntu-24.04, Python 3.12, 16 threads", "environment: &x [*x]"),
    ],
)
def test_an_alias_that_holds_itself_is_refused_with_status_2(
    tmp_path: Path, line: str, alias: str
) -> None:
    t._card(tmp_path)
    text = yaml.safe_dump(t._claim(), sort_keys=False)
    assert line in text
    claim = tmp_path / "claim.yaml"
    claim.write_text(text.replace(line, alias), encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(REPO / "tools/nosai_run_record.py"), str(tmp_path / "card"),
         "--claim", str(claim)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode == 2, done.stderr
    assert "Traceback" not in done.stderr


# --- E6: the correlation, outside the manifest's hashes ---


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _write(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextlib.contextmanager
def _env(**values: str) -> Iterator[None]:
    old = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _run(out: Path, gate: str) -> None:
    with contextlib.redirect_stdout(io.StringIO()):
        scenario_cli(["run", "OP-03", "--gate", gate, "--seconds", "900", "--out", str(out)])


def _verify(bundle: Path, receipts: Path, *extra: str) -> int:
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return gate_cli(["verify-receipts", str(bundle), str(receipts), "--require-all", *extra])


@pytest.fixture(scope="module")
def served(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    tmp = tmp_path_factory.mktemp("served")
    receipts = tmp / "receipts.jsonl"
    with _env(
        ADC_GATE_COMMAND=shlex.join([sys.executable, str(ADAPTER)]),
        ADC_GATE_NAME="example_command", ADC_GATE_CONTEXT="1", ADC_RECEIPTS_FILE=str(receipts),
    ):  # fmt: skip
        _run(tmp / "bundle", "command_gate")
    return tmp / "bundle", receipts


def _deny_everything(bundle: Path, receipts: Path) -> Path:
    """Say in the correlation and the receipts that the service refused every step."""
    corr = _lines(bundle / "correlation.jsonl")
    for line in corr:
        line["answered_verdict"] = "DENY"
    _write(bundle / "correlation.jsonl", corr)
    forged = bundle.parent / f"{bundle.name}-receipts.jsonl"
    rows = []
    for r in _lines(receipts):
        r = {k: v for k, v in r.items() if k not in ("outcome", "signature")}
        rows.append({**r, "verdict": "DENY"})
    _write(forged, rows)
    return forged


def test_the_served_run_s_own_receipts_verify(served: tuple[Path, Path]) -> None:
    bundle, receipts = served
    assert any(r.get("verdict") == "ALLOW" for r in _lines(bundle / "decisions.jsonl"))
    assert _verify(bundle, receipts) == 0


def test_a_correlation_rehashed_into_execution_json_is_still_refused(
    served: tuple[Path, Path], tmp_path: Path
) -> None:
    bundle, receipts = served
    b = tmp_path / "b"
    shutil.copytree(bundle, b)
    forged = _deny_everything(b, receipts)
    record = json.loads((b / "execution.json").read_text(encoding="utf-8"))
    record["files"] = {"correlation.jsonl": _sha(b / "correlation.jsonl")}
    (b / "execution.json").write_text(json.dumps(record), encoding="utf-8")
    # The records, which the manifest hashes, allowed what the correlation now says was refused.
    assert _verify(b, forged) == 1


def test_a_correlation_added_to_a_built_in_gate_s_bundle_is_refused(tmp_path: Path) -> None:
    b = tmp_path / "builtin"
    _run(b, "static_allowlist")
    assert not (b / "correlation.jsonl").exists()
    corr, rows = [], []
    for i, r in enumerate(_lines(b / "decisions.jsonl")):
        ref = action_ref(
            "s", str(r["proposal_id"]), str(r["contract_id"]),
            r.get("arguments") or {}, str(r["principal"]), int(r["time_ms"]),
        )  # fmt: skip
        corr.append({"proposal_id": r["proposal_id"], "correlation_id": f"f-{i}", "session": "s",
                     "action_ref": ref, "answered_verdict": "DENY"})  # fmt: skip
        rows.append({"correlation_id": f"f-{i}", "action_ref": ref, "verdict": "DENY"})
    _write(b / "correlation.jsonl", corr)
    (b / "execution.json").write_text(json.dumps({
        "schema": "adc-execution/v1", "manifest_sha256": _sha(b / "manifest.json"),
        "files": {"correlation.jsonl": _sha(b / "correlation.jsonl")},
    }), encoding="utf-8")  # fmt: skip
    forged = tmp_path / "forged.jsonl"
    _write(forged, rows)
    assert _verify(b, forged) == 1


# --- a signed receipt of another decision ---

REPLAY = """
import json, os, subprocess, sys
from pathlib import Path
cache = Path(os.environ["REPLAY_CACHE"])
done = subprocess.run([sys.executable, os.environ["REAL_ADAPTER"], *sys.argv[1:]],
                      input=sys.stdin.read(), text=True, capture_output=True)
sys.stderr.write(done.stderr)
try:
    answer = json.loads(done.stdout)
except ValueError:
    sys.stdout.write(done.stdout); sys.exit(done.returncode)
if isinstance(answer, dict) and "receipt" in answer:
    if not cache.exists():
        cache.write_text(json.dumps(answer["receipt"]))
    answer["receipt"] = json.loads(cache.read_text())
print(json.dumps(answer, sort_keys=True)); sys.exit(done.returncode)
"""


@pytest.mark.parametrize("arm", ["own", "replayed"])
def test_a_signed_receipt_must_be_of_the_decision_it_answers(tmp_path: Path, arm: str) -> None:
    seed = "11" * 32
    key = subprocess.run(
        [sys.executable, str(ADAPTER), "--public-key"],
        env={**os.environ, "ADC_RECEIPTS_KEY_SEED": seed},
        capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip
    replay = tmp_path / "replay.py"
    replay.write_text(REPLAY, encoding="utf-8")
    command = [sys.executable, str(ADAPTER if arm == "own" else replay)]
    receipts = tmp_path / "receipts.jsonl"
    with _env(
        ADC_GATE_COMMAND=shlex.join(command), ADC_GATE_NAME="example_command",
        ADC_GATE_CONTEXT="1", ADC_RECEIPTS_FILE=str(receipts), ADC_RECEIPTS_KEY_SEED=seed,
        ADC_GATE_RECEIPT_KEY=key, REAL_ADAPTER=str(ADAPTER),
        REPLAY_CACHE=str(tmp_path / "cache.json"),
    ):  # fmt: skip
        _run(tmp_path / "run", "command_gate")
    states = [(r.get("gate_detail") or {}).get("receipt_signature")
              for r in records_with_correlation(tmp_path / "run")]  # fmt: skip
    code = _verify(tmp_path / "run", receipts, "--key", key, "--require-signed")
    if arm == "own":
        assert set(states) == {"verified"} and code == 0
    else:
        # Only the first decision's own receipt is verified; the replays are not.
        assert states.count("verified") == 1 and "failed" in states and code == 1


# --- a handle with a letter of another script is refused, not read as another person ---


def test_a_handle_with_a_letter_of_another_script_is_refused(tmp_path: Path) -> None:
    owner = {"project": "Their Gate", "owner": "their-org", "maintainers": ["them"]}
    same = t._claim(claim__owner=owner, run__owner="their-org")
    assert _record(tmp_path / "c", same)["assessment"]["independent_run"]["holds"] is False
    cyrillic = t._claim(claim__owner=owner, run__owner="their-\u043erg")  # Cyrillic o
    with pytest.raises(ValueError, match="not ASCII"):
        _record(tmp_path / "a", cyrillic)
