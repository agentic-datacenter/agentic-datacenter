"""``agentic-datacenter gate scan``: read a system's code, never run it, and fit an adapter."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentic_datacenter.scenarios import scan as sc

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.req("ADC-INT-009")


def _tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


@pytest.mark.parametrize(
    ("example", "way"),
    [
        ("command-gate", "existing_command"), ("command-gate-node", "existing_command"),
        ("command-gate-go", "existing_command"), ("cedar-gate", "existing_command"),
        ("rego-gate", "existing_command"), ("tool-call-gate", "existing_command"),
        ("http-gate", "existing_http"), ("verifier", "existing_verifier"),
        ("command-gate-exit-code", "exit_code_hook"), ("python-gate", "package_gate"),
    ],
)  # fmt: skip
def test_each_starter_is_read_as_what_it_is(example: str, way: str) -> None:
    assert sc.scan(REPO / "examples" / example).chosen == way


def test_a_python_system_with_a_function_that_decides(tmp_path: Path) -> None:
    root = _tree(tmp_path / "acme", {
        "pyproject.toml": "[project]\nname = 'acme'\n",
        "acme/policy.py": "def evaluate_action(action):\n    return 'allow'\n",
        "tests/test_policy.py": "def decide_something():\n    pass\n",
    })  # fmt: skip
    found = sc.scan(root)
    assert found.chosen == "python" and "python" in found.languages
    assert found.deciders[0].path == "acme/policy.py", "the system's own code before its tests"
    said = sc.proposal(found)
    assert said["settings"]["ADC_GATE_COMMAND"] == "python adc-adapter/command-gate/adapter.py"
    assert "ADC_GATE_VERIFIES_MANDATES" not in said["settings"], "no signature is checked"


def test_an_http_service_that_already_speaks_the_protocol_is_used_as_it_is(tmp_path: Path) -> None:
    root = _tree(tmp_path / "svc", {"gate/server.py": (
        "from http.server import BaseHTTPRequestHandler\nPORT = 6500\n"
        "# POST /evaluate: read the premises, answer a verdict\n"
    )})  # fmt: skip
    said = sc.proposal(sc.scan(root))
    assert said["way_in"] == "existing_http" and said["starter"] == []
    assert said["settings"]["ADC_GATE"] == "http://127.0.0.1:6500"
    assert said["settings"]["START_YOUR_SERVICE"] == "python gate/server.py"


def test_a_verifier_goes_to_the_verification_track(tmp_path: Path) -> None:
    root = _tree(tmp_path / "v", {
        "verify.py": "import sys, json\nreq = json.load(sys.stdin)\n"
                     "assert req['schema'] == 'adc-verify-request/1'\n",
        "test_verify.py": "SCHEMA = 'adc-verify-request/1'\n",
    })  # fmt: skip
    said = sc.proposal(sc.scan(root))
    assert said["way_in"] == "existing_verifier"
    assert said["settings"] == {"ADC_VERIFIER": "python verify.py"}
    assert said["workflow"] == "examples/ci/agentic-datacenter-verifier.yml"


def test_a_word_in_a_comment_is_not_an_integration(tmp_path: Path) -> None:
    notes = "# see agentic-datacenter, ADR 0049\n"
    root = _tree(tmp_path / "x", {"pyproject.toml": "", "x/notes.py": notes})
    assert sc.scan(root).existing == []


def test_a_policy_only_in_samples_is_not_the_way_in(tmp_path: Path) -> None:
    root = _tree(tmp_path / "y", {"pyproject.toml": "",
                                  "datasets/rules/sample.rego": "package sample\n",
                                  "main.go": "package main\n"})  # fmt: skip
    found = sc.scan(root)
    assert "rego" in found.ways and found.chosen == "python"
    go = sc.scan(_tree(tmp_path / "z", {"go.mod": "module z\n", "main.go": "package main\n"}))
    assert go.chosen == "go", "a Go package line is not Rego"


def test_it_never_runs_the_code_nor_follows_a_link(tmp_path: Path) -> None:
    flag = tmp_path / "ran"
    root = _tree(tmp_path / "s", {
        "pyproject.toml": "",
        "setup.py": f"open({str(flag)!r}, 'w').write('ran')\n",
        "s/gate.py": f"open({str(flag)!r}, 'w').write('ran')\ndef decide(r):\n    pass\n",
    })  # fmt: skip
    outside = _tree(tmp_path / "outside", {"secret.py": "def decide_secret():\n    pass\n"})
    (root / "linked").symlink_to(outside, target_is_directory=True)
    found = sc.scan(root)
    assert not flag.exists()
    assert all("secret" not in e.text for e in found.deciders)


def test_capabilities_are_proposed_with_evidence_and_what_would_show_them(tmp_path: Path) -> None:
    root = _tree(tmp_path / "c", {"pyproject.toml": "", "c/g.py": (
        "from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey\n"
        "def decide(r):\n    if r['delegation']:\n        return 'ABSTAIN'\n"
    )})  # fmt: skip
    found = sc.scan(root)
    assert {"verifies_mandates", "abstains", "authority_from_record"} <= set(found.signs)
    text = sc.report(found)
    assert "ran none of them" in text and "proposed, not declared" in text
    assert "a result here shows it in AD-17, AD-19" in text or "no scenario tells it apart" in text
    assert sc.proposal(found)["settings"]["ADC_GATE_VERIFIES_MANDATES"] == "1"


def test_write_fits_the_starter_and_drafts_an_entry_without_declaring(tmp_path: Path) -> None:
    root = _tree(tmp_path / "w", {"pyproject.toml": "", "w/p.py": "def decide(r):\n    pass\n"})
    out = tmp_path / "adc-adapter"
    made = sc.write(sc.scan(root), out, REPO / "examples")
    assert (out / "command-gate/adapter.py").is_file() and (out / "mandate-verifier").is_dir()
    assert (
        "ADC_GATE_COMMAND='python adc-adapter/command-gate/adapter.py'"
        in (out / "adc.env").read_text()
    )
    entry = (out / "entry-draft.yaml").read_text()
    assert "declared: unknown" in entry and "native" not in entry.split("capabilities:")[1]
    assert "w/p.py:1" in (out / "ADAPTER.md").read_text()
    assert len(made) == 5
    with pytest.raises(FileExistsError):
        sc.write(sc.scan(root), out, REPO / "examples")


def test_the_command_prints_json_and_writes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from agentic_datacenter.scenarios.cli import gate as gate_cli

    root = _tree(
        tmp_path / "j", {"package.json": "{}", "index.mjs": "export function decide() {}\n"}
    )
    assert gate_cli(["scan", str(root), "--json"]) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["proposal"]["way_in"] == "node"


def test_the_drafted_entrys_connection_and_capabilities_are_ones_an_entry_may_name(
    tmp_path: Path,
) -> None:
    import sys

    import yaml

    sys.path.insert(0, str(REPO / "tools"))
    import participants  # noqa: PLC0415

    for example in ("command-gate", "http-gate", "verifier", "python-gate"):
        out = tmp_path / example
        sc.write(sc.scan(REPO / "examples" / example), out, REPO / "examples")
        draft = yaml.safe_load((out / "entry-draft.yaml").read_text(encoding="utf-8"))
        assert draft["connection"] in participants.CONNECTIONS, example
        assert set(draft["capabilities"]) <= set(participants.CAPABILITIES), example
        for value in draft["capabilities"].values():
            assert participants.capability_problem(value) == "", (example, value)


def test_the_settings_file_can_be_read_by_a_shell(tmp_path: Path) -> None:
    import subprocess

    root = _tree(tmp_path / "q", {"pyproject.toml": "", "q/p.py": "def decide(r):\n    pass\n"})
    out = tmp_path / "adc-adapter"
    sc.write(sc.scan(root), out, REPO / "examples")
    done = subprocess.run(["bash", "-c", f"set -a; . {out}/adc.env; set +a; "
                           'printf %s "$ADC_GATE_COMMAND"'],
                          capture_output=True, text=True, check=True)  # fmt: skip
    assert done.stdout == "python adc-adapter/command-gate/adapter.py"
