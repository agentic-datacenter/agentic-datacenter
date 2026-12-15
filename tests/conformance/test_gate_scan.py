"""``agentic-datacenter gate scan``: read a system's code, never run it, and fit an adapter."""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import sys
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
    # As ADC reads a command back (shlex.split), on every system: a Windows path is quoted.
    assert shlex.split(said["settings"]["START_YOUR_SERVICE"]) == [
        "python",
        str(root / "gate/server.py"),
    ]


def test_a_verifier_goes_to_the_verification_track(tmp_path: Path) -> None:
    root = _tree(tmp_path / "v", {
        "verify.py": "import sys, json\nreq = json.load(sys.stdin)\n"
                     "assert req['schema'] == 'adc-verify-request/1'\n",
        "test_verify.py": "SCHEMA = 'adc-verify-request/1'\n",
    })  # fmt: skip
    said = sc.proposal(sc.scan(root))
    assert said["way_in"] == "existing_verifier"
    assert set(said["settings"]) == {"ADC_VERIFIER"}
    assert shlex.split(said["settings"]["ADC_VERIFIER"]) == ["python", str(root / "verify.py")]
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
    code = (
        "from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey\n"
        "def decide(r):\n    key.verify(signature, r['body'])\n"
        "    if r['delegation']:\n        return 'ABSTAIN'\n"
    )
    root = _tree(tmp_path / "c", {"pyproject.toml": "", "c/g.py": code, "c/h.py": code})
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
    # The settings name the folder written, not a fixed one (review in dot#32).
    env = dict(line.split("=", 1) for line in (out / "adc.env").read_text().splitlines())
    assert shlex.split(shlex.split(env["ADC_GATE_COMMAND"])[0]) == [
        "python",
        f"{out}/command-gate/adapter.py",
    ]
    entry = (out / "entry-draft.yaml").read_text()
    assert "declared: unknown" in entry and "native" not in entry.split("capabilities:")[1]
    assert "w/p.py:1" in (out / "ADAPTER.md").read_text()
    assert len(made) == 7  # with scan-provenance.json and adc.ps1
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


@pytest.mark.skipif(
    sys.platform == "win32", reason="on Windows, adc.ps1 is the way in (windows.yml)"
)
def test_the_settings_file_can_be_read_by_a_shell(tmp_path: Path) -> None:
    import subprocess

    root = _tree(tmp_path / "q", {"pyproject.toml": "", "q/p.py": "def decide(r):\n    pass\n"})
    out = tmp_path / "adc-adapter"
    sc.write(sc.scan(root), out, REPO / "examples")
    done = subprocess.run(["bash", "-c", f"set -a; . {out}/adc.env; set +a; "
                           'printf %s "$ADC_GATE_COMMAND"'],
                          capture_output=True, text=True, check=True)  # fmt: skip
    assert done.stdout == f"python {out}/command-gate/adapter.py"


def test_a_path_with_spaces_stays_one_argument_as_adc_reads_it(tmp_path: Path) -> None:
    """ADC splits ADC_GATE_COMMAND with shlex.split (review in darklordVirtual/dot#32)."""
    import shlex

    root = _tree(tmp_path / "with space", {"my gate/server.py": (
        "import sys, json\nreq = json.load(sys.stdin)\n"
        "# /evaluate: read the premises, answer a verdict\n"
    )})  # fmt: skip
    said = sc.proposal(sc.scan(root))
    assert said["way_in"] == "existing_command"
    assert shlex.split(said["settings"]["ADC_GATE_COMMAND"]) == [
        "python",
        str(root / "my gate/server.py"),
    ]
    starter = sc.proposal(sc.scan(_tree(tmp_path / "p", {"pyproject.toml": ""})),
                          out="my adapter")  # fmt: skip
    assert shlex.split(starter["settings"]["ADC_GATE_COMMAND"]) == [
        "python", "my adapter/command-gate/adapter.py"]  # fmt: skip


@pytest.mark.skipif(
    sys.platform == "win32", reason="on Windows, adc.ps1 is the way in (windows.yml)"
)
def test_the_settings_and_the_guide_point_at_the_folder_written(tmp_path: Path) -> None:
    import shlex
    import subprocess

    root = _tree(tmp_path / "w2", {"pyproject.toml": "", "w2/p.py": "def decide(r):\n    pass\n"})
    out = tmp_path / "the adapter"
    sc.write(sc.scan(root), out, REPO / "examples")
    done = subprocess.run(["bash", "-c", f"set -a; . {shlex.quote(str(out / 'adc.env'))}; "
                           'printf %s "$ADC_GATE_COMMAND"'],
                          capture_output=True, text=True, check=True)  # fmt: skip
    argv = shlex.split(done.stdout)
    assert argv[0] == "python" and Path(argv[1]) == out / "command-gate/adapter.py"
    assert Path(argv[1]).is_file(), "the command names the starter that was written"
    guide = (out / "ADAPTER.md").read_text(encoding="utf-8")
    assert shlex.quote(str(out / "adc.env")) in guide and "adc-adapter/" not in guide
    assert "static proposal" in guide


def test_the_draft_is_valid_yaml_whatever_the_folder_is_called(tmp_path: Path) -> None:
    import yaml

    code = "def decide(r):\n    return 'ABSTAIN'\n"
    # A name YAML must quote; on Windows a folder cannot hold ':', so '#' does the same.
    name = "acme # gate v2" if sys.platform == "win32" else "acme: gate v2"
    root = _tree(tmp_path / name, {"pyproject.toml": "", "a/g.py": code, "a/h.py": code})
    out = tmp_path / "o"
    sc.write(sc.scan(root), out, REPO / "examples")
    draft = yaml.safe_load((out / "entry-draft.yaml").read_text(encoding="utf-8"))
    assert draft["name"] == name
    assert draft["capabilities"]["abstains"] == {"declared": "unknown"}
    assert all(v == {"declared": "unknown"} for v in draft["capabilities"].values())


def test_the_command_writes_the_starter_from_the_repository_and_names_a_valid_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """As a participant runs it: from another folder, with spaces (the end-to-end check)."""
    import re

    from agentic_datacenter.scenarios.cli import gate as gate_cli

    root = _tree(
        tmp_path / "My Project", {"pyproject.toml": "", "m/p.py": "def decide(r):\n    pass\n"}
    )
    monkeypatch.chdir(tmp_path)
    assert gate_cli(["scan", "My Project", "--write", "my adapter"]) == 0
    assert (tmp_path / "my adapter/command-gate/adapter.py").is_file(), "the starter was copied"
    env = (tmp_path / "my adapter/adc.env").read_text(encoding="utf-8")
    name = re.search(r"^ADC_GATE_NAME=(.*)$", env, re.M)
    assert name and re.fullmatch(r"[a-z0-9][a-z0-9_]{0,63}", name.group(1)), env
    assert root.is_dir()


def test_an_adapter_in_a_sibling_clone_runs_from_the_clone_of_adc(tmp_path: Path) -> None:
    """Scanned from the ADC clone, a project beside it with spaces: the command names the
    project's own adapter by its full path, which exists (review in darklordVirtual/dot#32)."""
    import shlex

    sibling = _tree(tmp_path / "their project", {"gate dir/adapter.py": (
        "import sys, json\nreq = json.load(sys.stdin)\n# /evaluate: premises in, a verdict out\n"
    )})  # fmt: skip
    said = sc.proposal(sc.scan(sibling))
    argv = shlex.split(said["settings"]["ADC_GATE_COMMAND"])
    assert said["way_in"] == "existing_command" and said["starter"] == []
    assert Path(argv[1]).is_absolute() and Path(argv[1]).is_file()


def test_the_scan_fills_in_the_registration_form(tmp_path: Path) -> None:
    """From scan to registration in one step: name, exact version, way in, project URL."""
    import subprocess
    import urllib.parse

    root = _tree(
        tmp_path / "acme-gate", {"pyproject.toml": "", "a/p.py": "def decide(r):\n    pass\n"}
    )
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.org"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "remote", "add", "origin", "https://github.com/acme/acme-gate.git"],
                   check=True)  # fmt: skip
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()  # fmt: skip
    url = sc.registration(sc.scan(root))
    asked = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert url.startswith("https://github.com/agentic-datacenter/agentic-datacenter/issues/new?")
    assert asked == {"template": "gate-registration.yml", "title": "Gate registration: acme-gate",
                     "gate": "acme-gate", "version": head,
                     "attached": "Command per decision (command_gate)",
                     "project_url": "https://github.com/acme/acme-gate"}  # fmt: skip
    (root / "a/p.py").write_text("changed\n")
    assert "version=" not in sc.registration(sc.scan(root)), "no version from a changed tree"
    template = (REPO / ".github/ISSUE_TEMPLATE/gate-registration.yml").read_text(encoding="utf-8")
    for answer in sc.ATTACHED.values():
        assert f'"{answer}"' in template, answer


def test_a_word_in_one_file_or_in_tests_is_no_capability_and_one_policy_no_way_in(
    tmp_path: Path,
) -> None:
    """Words common in the field (budget, receipt) in one file, or in tests, say little; a
    single Cedar policy beside an engine in another language is not the way in."""
    root = _tree(tmp_path / "e", {
        "package.json": "{}",
        "src/engine.ts": "export function decide(r) { return r.budget }\n",
        "src/__tests__/a.ts": "const budget = 1\n", "src/__tests__/b.ts": "const budget = 2\n",
        "policies/one.cedar": "permit(principal, action, resource);\n",
    })  # fmt: skip
    found = sc.scan(root)
    assert "enforces_budget" not in found.signs, "one own file, and tests, are not enough"
    assert found.chosen == "node", "one policy file does not make it a Cedar gate"


def test_a_sign_in_a_comment_or_a_string_is_not_read() -> None:
    code = sc._code_only(
        "# rate limit per budget\nx = 'the budget is spent'\ndef f():\n    return 'ABSTAIN'\n"
    )
    assert "rate limit" not in code and "budget is spent" not in code and "'ABSTAIN'" in code


def test_the_decision_is_a_function_in_its_place_not_a_value_or_a_test(tmp_path: Path) -> None:
    """A value named like a decision, a test file, or an edge (a cli) is not where a
    system decides; its policy module is."""
    root = _tree(tmp_path / "d", {
        "package.json": "{}",
        "src/api/a.ts": "export function evaluateDomain(d) { return d }\n",
        "src/cli/run.ts": "const evaluatedAt = Date.now()\n",
        "src/policy/engine.ts": "export function decide(r) { return 'DENY' }\n",
        "src/policy/engine.test.ts": "function decideAll() {}\n",
    })  # fmt: skip
    found = sc.scan(root)
    assert [e.text for e in found.deciders][:1] == ["decide"]
    assert "evaluatedAt" not in {e.text for e in found.deciders}
    assert sc._noisy("src/policy/engine.test.ts") and sc._noisy("pkg/x_test.go")


def test_an_mcp_client_or_the_words_tools_call_passed_along_is_no_mcp_server(
    tmp_path: Path,
) -> None:
    """A system that calls MCP tools, or names "tools/call" in a record, does not answer
    tool calls; one that dispatches on the method does."""
    client = _tree(tmp_path / "c", {
        "pyproject.toml": "", "c/a.py": "from mcp.client import x\n",
        "c/d.py": "from mcp import ClientSession, StdioServerParameters\n",
        "c/e.py": "import mcp.client.stdio\n",
        "c/b.py": "ref = make('agent', \"tools/call\", [])\n",
    })  # fmt: skip
    assert "mcp" not in sc.scan(client).ways
    server = _tree(tmp_path / "s", {"pyproject.toml": "", "s/a.py": (
        "def handle(method):\n    if method == \"tools/call\":\n        return 1\n")})  # fmt: skip
    assert "mcp" in sc.scan(server).ways


def test_each_way_an_mcp_server_is_imported_counts() -> None:
    pattern = sc.WAYS["mcp"][1]
    for server in (
        "from mcp.server.fastmcp import FastMCP",
        "from mcp.server import Server",
        "from mcp import Server, types",
        "import mcp.server.stdio",
        "import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'",
    ):
        assert pattern.search(server), server
    for client in (
        "from mcp import ClientSession",
        "from mcp import ClientSession, types",
        "from mcp import ClientSession, StdioServerParameters",
        "import { Client } from '@modelcontextprotocol/sdk/client/index.js'",
    ):
        assert not pattern.search(client), client


def test_an_mcp_proposal_names_the_engine_command_and_a_comment_is_no_way_in(
    tmp_path: Path,
) -> None:
    """The tool-call starter needs ADC_TOOL_GATE_COMMAND; a scan that proposes it says so
    and where tools/call is handled. A server only in a comment, or only in samples, is
    not shown as the system's own."""
    root = _tree(tmp_path / "m", {
        "package.json": "{}",
        "src/gate.ts": "export function f(method) { if (method !== 'tools/call') { return 1 } }\n",
        "src/other.ts": "// const app = express()\n",
        "examples/x/app.py": "app = FastAPI()\n",
    })  # fmt: skip
    found = sc.scan(root)
    settings = sc.proposal(found)["settings"]
    assert "src/gate.ts" in settings["ADC_TOOL_GATE_COMMAND"]
    text = sc.report(found)
    assert "http (only in tests or samples)" in text and "express()" not in text


def test_a_specification_or_contracts_get_an_honest_answer(tmp_path: Path) -> None:
    """A folder with no gate's code is not proposed a Python command as if it had one."""
    spec = _tree(tmp_path / "s", {"README.md": "# A spec\n", "schema.json": "{}"})
    assert "specification" in sc.proposal(sc.scan(spec))["why"]
    chain = _tree(tmp_path / "c", {"src/Gate.sol": "contract Gate {}\n", "README.md": "x"})
    assert "Solidity" in sc.proposal(sc.scan(chain))["why"]


def test_the_language_most_of_the_code_is_in_is_chosen(tmp_path: Path) -> None:
    """A Go service with a small web dashboard is a Go service."""
    files = {"go.mod": "module x\n", "dashboard/package.json": "{}", "dashboard/a.js": "x\n"}
    files |= {f"pkg/f{i}.go": "package pkg\n" for i in range(5)}
    assert sc.scan(_tree(tmp_path / "g", files)).chosen == "go"


def test_a_method_of_a_class_is_a_decision() -> None:
    text = "class Engine {\n  async evaluate(req: Request): Promise<Decision> {\n  }\n}\n"
    assert [m.group(1) or m.group(2) for m in sc.DECIDER[".ts"].finditer(text)] == ["evaluate"]


def test_importing_a_key_type_is_no_sign_of_verifying() -> None:
    pattern = sc.SIGNS["verifies_mandates"]
    assert not pattern.search(
        "from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey"
    )
    assert pattern.search("public_key.verify(signature, payload)")


_ASK = {"jsonrpc": "2.0", "id": "p1", "method": "tools/call", "params": {
    "name": "t", "arguments": {}, "_meta": {"agentic_datacenter": {
        "limit_errors": [], "bound_errors": [],
        "premises": [{"expr": "a", "holds": True}]}}}}  # fmt: skip


def _ask(argv: list[str], held: bool = True) -> subprocess.CompletedProcess[str]:
    request = json.loads(json.dumps(_ASK))
    request["params"]["_meta"]["agentic_datacenter"]["premises"][0]["holds"] = held
    return subprocess.run(argv, input=json.dumps(request), capture_output=True, text=True,
                          timeout=60, check=False)  # fmt: skip


def test_the_written_python_engine_asks_the_decision_found_and_answers(tmp_path: Path) -> None:
    """A proposal for the tool-call starter writes an engine that asks the function the
    scan found; an answer it cannot read is no answer, never an ALLOW."""
    root = _tree(tmp_path / "p", {
        "pyproject.toml": "", "src/acme/__init__.py": "",
        "src/acme/server.py": "from mcp.server import Server\n",
        "src/acme/policy/__init__.py": "",
        "src/acme/policy/gate.py": (
            "def decide(params):\n"
            "    w = params['_meta']['agentic_datacenter']\n"
            "    if not all(p['holds'] for p in w['premises']):\n"
            "        return {'decision': 'deny', 'reason': 'premise'}\n"
            "    return params['arguments'].get('odd', True)\n"),
    })  # fmt: skip
    found = sc.scan(root)
    assert sc.proposal(found)["settings"]["ADC_TOOL_GATE_COMMAND"] == "python adc-adapter/engine.py"
    sc.write(found, root / "adc-adapter", REPO / "examples")
    engine = [sys.executable, str(root / "adc-adapter" / "engine.py")]
    assert json.loads(_ask(engine).stdout)["result"]["decision"] == "allow"
    assert json.loads(_ask(engine, held=False).stdout)["result"] == {
        "decision": "deny",
        "reason": "premise",
    }
    odd = json.loads(json.dumps(_ASK))
    odd["params"]["arguments"]["odd"] = 42
    assert subprocess.run(engine, input=json.dumps(odd), capture_output=True, text=True,
                          check=False).returncode != 0  # fmt: skip


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_the_written_node_engine_asks_a_method_of_the_class_found(tmp_path: Path) -> None:
    root = _tree(tmp_path / "n", {
        "package.json": '{"type": "module"}',
        "src/server.js": "import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'\n",
        "src/policy/engine.js": (
            "export class PolicyEngine {\n"
            "  async evaluate(params) {\n"
            "    const w = params._meta.agentic_datacenter\n"
            "    return { allowed: w.premises.every(p => p.holds) }\n"
            "  }\n}\n"),
    })  # fmt: skip
    found = sc.scan(root)
    assert sc.proposal(found)["settings"]["ADC_TOOL_GATE_COMMAND"] == "node adc-adapter/engine.mjs"
    assert "asks evaluate (src/policy/engine.js:2)" in sc.report(found)
    sc.write(found, root / "adc-adapter", REPO / "examples")
    engine = ["node", str(root / "adc-adapter" / "engine.mjs")]
    assert json.loads(_ask(engine).stdout)["result"]["decision"] == "allow"
    assert json.loads(_ask(engine, held=False).stdout)["result"]["decision"] == "deny"


def test_a_scan_ties_its_proposal_to_the_commit_and_the_files_it_read(tmp_path: Path) -> None:
    """--write records the commit scanned and the SHA-256 of each file its evidence
    cites; the proposal names the gate's own source, so each run records its commit."""
    import hashlib

    root = _tree(
        tmp_path / "g", {"pyproject.toml": "", "g/gate.py": "def decide(r):\n    return 1\n"}
    )
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-qam", "x", "--allow-empty"], check=True)  # fmt: skip
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-qm", "code"], check=True)  # fmt: skip
    found = sc.scan(root)
    assert sc.proposal(found)["settings"]["ADC_GATE_SOURCE"] == "."
    sc.write(found, tmp_path / "out", REPO / "examples")
    record = json.loads((tmp_path / "out" / "scan-provenance.json").read_text())
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()  # fmt: skip
    assert record["scanned_commit"] == head
    gate = (root / "g" / "gate.py").read_bytes()
    assert record["evidence_files"]["g/gate.py"] == hashlib.sha256(gate).hexdigest()


def test_the_engine_command_survives_spaces_in_every_path(tmp_path: Path) -> None:
    """The written command is read back as the adapter reads it (shlex.split), from a
    project and an adapter folder whose names have spaces, and the engine answers."""
    import shlex

    root = _tree(tmp_path / "acme gate project", {
        "pyproject.toml": "", "src/acme/__init__.py": "",
        "src/acme/server.py": "from mcp.server import Server\n",
        "src/acme/policy/__init__.py": "",
        "src/acme/policy/gate.py": "def decide(params):\n    return {'decision': 'deny'}\n",
    })  # fmt: skip
    found = sc.scan(root)
    sc.write(found, root / "my adapter", REPO / "examples")
    # adc.env holds KEY=<shell-quoted value>; the adapter then splits the value itself.
    lines = (root / "my adapter" / "adc.env").read_text().splitlines()
    env = {k: shlex.split(v)[0] for k, v in (line.split("=", 1) for line in lines)}
    argv = shlex.split(env["ADC_TOOL_GATE_COMMAND"])
    assert argv[0] == "python" and argv[1].endswith("my adapter/engine.py")
    answer = _ask([sys.executable, *argv[1:]])
    assert answer.returncode == 0, answer.stderr
    assert json.loads(answer.stdout)["result"]["decision"] == "deny"


def test_json_output_is_json_alone_and_powershell_gets_its_own_settings(tmp_path: Path) -> None:
    """With --json, standard output parses whole, --write included; adc.ps1 holds the
    settings single-quoted for PowerShell, a quote doubled, a space kept."""
    import re

    root = _tree(
        tmp_path / "it's a project",
        {"pyproject.toml": "", "a/g.py": "def decide(r):\n    return 1\n"},
    )
    out = root / "my adapter"
    done = subprocess.run(
        [sys.executable, "-c",
         "import sys, pathlib; from agentic_datacenter.scenarios import scan; "
         "sys.exit(scan.main(sys.argv[1:2], as_json=True, out=sys.argv[2], "
         "examples=pathlib.Path(sys.argv[3])))",
         str(root), str(out), str(REPO / "examples")],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    json.loads(done.stdout)
    assert "wrote" in done.stderr and "wrote" not in done.stdout
    env = (out / "adc.env").read_text().splitlines()
    settings = {k: shlex.split(v)[0] for k, v in (line.split("=", 1) for line in env)}
    lines = (out / "adc.ps1").read_text().splitlines()
    parsed = dict(re.fullmatch(r"\$env:(\w+) = '((?:[^']|'')*)'", line).groups() for line in lines)
    assert {k: v.replace("''", "'") for k, v in parsed.items()} == settings


def test_the_commit_is_read_before_the_adapter_is_written_into_the_clone(tmp_path: Path) -> None:
    """A clean source stays clean in the record: the default out folder sits inside the
    clone, and writing it must not make the scanned commit read as +dirty."""
    root = _tree(
        tmp_path / "g", {"pyproject.toml": "", "g/gate.py": "def decide(r):\n    return 1\n"}
    )
    for args in (
        ["init", "-q"],
        ["add", "-A"],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "gate"],
    ):
        subprocess.run(["git", "-C", str(root), *args], check=True)  # fmt: skip
    sc.write(sc.scan(root), root / "adc-adapter", REPO / "examples")
    record = json.loads((root / "adc-adapter" / "scan-provenance.json").read_text())
    assert record["scanned_commit"] and not record["scanned_commit"].endswith("+dirty")


def test_unknown_project_does_not_write_an_adapter(tmp_path: Path, capsys) -> None:
    root = _tree(tmp_path / "just docs", {"README.md": "# A specification"})
    out = tmp_path / "no adapter"
    assert sc.main([str(root)], as_json=True, out=str(out), examples=REPO / "examples") == 2
    printed = capsys.readouterr()
    assert json.loads(printed.out)["proposal"]["way_in"] == "unknown"
    assert "no adapter written" in printed.err
    assert not out.exists()


def _declared_fixture(root: Path) -> Path:
    return _tree(root, {
        "pyproject.toml": '[tool.agentic-datacenter]\ndecision-callable = "sample_gate:evaluate"\n',
        "sample_gate.py": (
            "print('fixture import note')\n"
            "def evaluate(request):\n"
            "    print('fixture decision note')\n"
            "    return {'schema': request['schema'], 'verdict': request['test_verdict'], "
            "'reasons': ['fixture']}\n"
        ),
    })  # fmt: skip


def _declared_request(verdict: str) -> str:
    return json.dumps(
        {
            "endpoint": "/evaluate",
            "request": {"schema": "agentic_datacenter.gate.http/1", "test_verdict": verdict},
        }
    )


@pytest.mark.parametrize("verdict", ["ALLOW", "DENY", "VERIFY", "ABSTAIN", "invalid"])
def test_declared_adapter_calls_the_selected_function(tmp_path: Path, monkeypatch, verdict) -> None:
    root = _declared_fixture(tmp_path / "participant project")
    out = tmp_path / "adapter's folder"
    found = sc.scan(root)
    assert found.chosen == "declared_python"
    sc.write(found, out, REPO / "examples")
    settings = sc.proposal(found, str(out))["settings"]
    assert "ADC_GATE_VERIFIES_MANDATES" not in settings
    monkeypatch.setenv("PYTHONPATH", str(root))
    monkeypatch.setenv("ADC_DECISION_CALLABLE", settings["ADC_DECISION_CALLABLE"])
    script = out / "declared-python-gate" / "adc_declared_gate.py"
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=_declared_request(verdict),
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    if verdict == "invalid":
        assert proc.returncode != 0 and not proc.stdout
    else:
        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout)["verdict"] == verdict
    assert "fixture import note" in proc.stderr
    assert "fixture decision note" in proc.stderr


@pytest.mark.skipif(sys.platform != "win32", reason="runs the generated PowerShell on Windows")
def test_declared_adapter_works_with_powershell_settings(tmp_path: Path, monkeypatch) -> None:
    root = _declared_fixture(tmp_path / "participant project")
    out = tmp_path / "adapter's folder"
    sc.write(sc.scan(root), out, REPO / "examples")
    monkeypatch.setenv("PYTHONPATH", str(root))
    monkeypatch.delenv("ADC_DECISION_CALLABLE", raising=False)
    monkeypatch.setenv("ADC_TEST_SETTINGS", str(out / "adc.ps1"))
    monkeypatch.setenv("ADC_TEST_PYTHON", sys.executable)
    monkeypatch.setenv("ADC_TEST_REQUEST", _declared_request("DENY"))
    command = (
        "$ErrorActionPreference = 'Stop'; . $env:ADC_TEST_SETTINGS; "
        "$env:ADC_TEST_REQUEST | & $env:ADC_TEST_PYTHON -c "
        "'import os,shlex,subprocess; "
        'raise SystemExit(subprocess.call(shlex.split(os.environ["ADC_GATE_COMMAND"])))\'; '
        "exit $LASTEXITCODE"
    )
    proc = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["verdict"] == "DENY"


# Issue 299, reported by aeoess (APS): the scan of the APS adapter for ADC took the copy
# kept for SDK 9.0.4 instead of 9.0.5, and did not see the delegation chain verifier that
# the adapter reaches through an import. The trees below have the shape of
# agent-passport-system/aps-adc-adapter at a8188df, with the code cut to what is read.
_ADAPTER = (
    '// one JSON envelope on standard input, {"endpoint": "/evaluate"}; answers a verdict\n'
    'import { fromRequest as mandateFromStatements } from "./aps-mandates.mjs";\n'
    "const chunks = []; for await (const c of process.stdin) chunks.push(c);\n"
    "const request = JSON.parse(Buffer.concat(chunks));\n"
    "function decide(request) { return mandateFromStatements(request) ?? 'ALLOW' }\n"
    "const premises = request.premises; const verdict = decide(request);\n"
)
_MANDATES = (
    'import * as AD from "agent-passport-system";\n'
    "export function fromRequest(request) {\n"
    "  const v = AD.verifyAuthorityDelegationChain(chain, { now });\n"
    "  return v.valid ? null : 'DENY'\n}\n"
)


def _copy(version: str, spec: str, lock: str | None) -> dict[str, str]:
    files = {"aps-adapter.mjs": _ADAPTER, "aps-mandates.mjs": _MANDATES,
             "package.json": json.dumps({"dependencies": {"agent-passport-system": spec,
                                                          "tsx": "^4.23.15"}})}  # fmt: skip
    if lock:
        files["package-lock.json"] = json.dumps({"lockfileVersion": 3, "packages": {
            "": {}, "node_modules/agent-passport-system": {"version": lock},
            "node_modules/tsx": {"version": "4.23.15"}}})  # fmt: skip
    return files


def _aps(tmp_path: Path, copies: dict[str, dict[str, str]]) -> Path:
    return _tree(tmp_path / "aps-adc-adapter", {
        f"{folder}/{name}": text for folder, files in copies.items() for name, text in files.items()
    })  # fmt: skip


def test_of_copies_of_one_adapter_the_newest_sdk_is_chosen_not_the_first_path(
    tmp_path: Path,
) -> None:
    # The 9.0.4 copy sorts first by path, as in the APS adapter's evidence/ folder.
    root = _aps(tmp_path, {
        "evidence/2026-11-29/adapter": _copy("9.0.4", "^9.0.4", "9.0.4"),
        "evidence/2026-12-12-reproduction/sdk-9.0.5/adapter": _copy("9.0.5", "9.0.5", "9.0.5"),
    })  # fmt: skip
    found = sc.scan(root)
    newest = "evidence/2026-12-12-reproduction/sdk-9.0.5/adapter/aps-adapter.mjs"
    assert found.chosen == "existing_command" and found.existing[0].path == newest
    choice = found.adapter_choice
    assert choice["chosen"] == newest and choice["differ_in"] == ["agent-passport-system"]
    assert "agent-passport-system 9.0.5" in choice["why"] and "package-lock.json" in choice["why"]
    versions = {c["path"]: c["dependencies"]["agent-passport-system"]["version"]
                for c in choice["candidates"]}  # fmt: skip
    assert versions == {"evidence/2026-11-29/adapter/aps-adapter.mjs": "9.0.4", newest: "9.0.5"}
    said = sc.proposal(found)
    assert shlex.split(said["settings"]["ADC_GATE_COMMAND"]) == ["node", str(root / newest)]
    text = sc.report(found)
    assert "chosen: " + newest in text and "also: evidence/2026-11-29" in text


@pytest.mark.parametrize(
    ("older", "newer", "why"),
    [
        (("^9.0.4", None), ("9.0.5", None), "not fixed"),  # a range with no lockfile
        (("9.0.5", "9.0.5"), ("9.0.5", "9.0.5"), "same dependencies"),
    ],
)  # fmt: skip
def test_copies_nothing_read_tells_apart_are_ambiguous_and_the_settings_name_none(
    tmp_path: Path, older: tuple[str, str | None], newer: tuple[str, str | None], why: str
) -> None:
    root = _aps(tmp_path, {"a/adapter": _copy("x", *older), "b/adapter": _copy("y", *newer)})
    found = sc.scan(root)
    assert found.adapter_choice["chosen"] is None and why in found.adapter_choice["ambiguous"]
    said = sc.proposal(found)
    assert said["settings"]["ADC_GATE_COMMAND"].startswith("<choose one of the adapters")
    assert "a/adapter/aps-adapter.mjs" in said["settings"]["ADC_GATE_COMMAND"]
    assert "Ambiguous: " in sc.report(found)


def test_copies_newer_in_different_dependencies_are_ambiguous(tmp_path: Path) -> None:
    one, two = _copy("x", "9.0.5", "9.0.5"), _copy("y", "9.0.4", "9.0.4")
    two["package.json"] = json.dumps({"dependencies": {"agent-passport-system": "9.0.4",
                                                       "tsx": "4.24.0"}})  # fmt: skip
    two.pop("package-lock.json")
    one["package.json"] = json.dumps({"dependencies": {"agent-passport-system": "9.0.5",
                                                       "tsx": "4.23.15"}})  # fmt: skip
    one.pop("package-lock.json")
    found = sc.scan(_aps(tmp_path, {"a/adapter": one, "b/adapter": two}))
    assert found.adapter_choice["chosen"] is None
    assert "newer in different dependencies" in found.adapter_choice["ambiguous"]


def test_one_adapter_alone_and_different_adapters_are_chosen_as_before(tmp_path: Path) -> None:
    root = _aps(tmp_path, {"adapter": _copy("9.0.5", "9.0.5", "9.0.5")})
    assert sc.scan(root).adapter_choice is None
    other = _tree(tmp_path / "two", {
        "a/gate.py": "import sys\nreq = sys.stdin.read()\n# /evaluate premises verdict\n",
        "b/other.py": "import sys\nreq = sys.stdin.read()\n# /evaluate premises verdict\n",
    })  # fmt: skip
    found = sc.scan(other)
    assert found.adapter_choice is None and found.existing[0].path == "a/gate.py"


def test_a_delegation_chain_verifier_reached_through_an_import_is_found(tmp_path: Path) -> None:
    root = _aps(tmp_path, {"adapter": _copy("9.0.5", "9.0.5", "9.0.5")})
    found = sc.scan(root)
    check, step = found.delegation_verifier
    assert (check.path, check.line) == ("adapter/aps-mandates.mjs", 3)
    assert "verifyAuthorityDelegationChain" in check.text
    assert (step.path, step.line) == ("adapter/aps-adapter.mjs", 2)
    # One file, but on the adapter's own path: it counts, proposed and never declared.
    assert found.signs["verifies_mandates"][0] == check
    said = sc.proposal(found)
    assert said["settings"]["ADC_GATE_VERIFIES_MANDATES"] == "1"
    assert said["verifies_delegation_in"][0].startswith("adapter/aps-mandates.mjs:3:")
    assert "proposed, not declared" in sc.report(found)


def test_a_verifier_two_imports_away_in_python_is_found_and_never_run(tmp_path: Path) -> None:
    sentinel = tmp_path / "ran"
    root = _tree(tmp_path / "pygate", {
        "gate/adapter.py": "import sys, json\nfrom .authority import check\n"
                           "req = json.load(sys.stdin)  # /evaluate premises verdict\n",
        "gate/__init__.py": "",
        "gate/authority.py": f"open({str(sentinel)!r}, 'w')\nfrom gate.chain import walk\n"
                             "def check(r):\n    return walk(r)\n",
        "gate/chain.py": f"open({str(sentinel)!r}, 'w')\n"
                         "def walk(r):\n    return lib.verify_delegation_chain(r['chain'])\n",
    })  # fmt: skip
    found = sc.scan(root)
    assert [e.path for e in found.delegation_verifier] == [
        "gate/chain.py", "gate/authority.py", "gate/adapter.py"]  # fmt: skip
    assert not sentinel.exists(), "the scan read the files; it ran none"


def test_a_delegation_check_only_in_a_comment_or_off_the_path_is_no_verifier(
    tmp_path: Path,
) -> None:
    root = _tree(tmp_path / "c", {
        "adapter.mjs": "// later: verifyAuthorityDelegationChain(chain)\n"
                       "const r = JSON.parse(process.stdin)  // /evaluate premises verdict\n",
        "unused/other.mjs": "AD.verifyAuthorityDelegationChain(chain)\n",
    })  # fmt: skip
    found = sc.scan(root)
    assert found.delegation_verifier == []
    assert "verifies_mandates" not in found.signs, "one file off the path is not enough"


def test_a_delegation_chain_check_is_a_sign_of_verifying_mandates() -> None:
    pattern = sc.SIGNS["verifies_mandates"]
    for call in ("AD.verifyAuthorityDelegationChain(chain, opts)", "verify_delegation_chain(c)",
                 "verifyMandate(m)", "verifyDelegation(parent, revocation)"):  # fmt: skip
        assert pattern.search(call), call
    assert not pattern.search("verifyReceiptChain(r)") and not pattern.search("delegationVerified")


def test_a_pinned_python_requirement_chooses_among_copies(tmp_path: Path) -> None:
    gate = "import sys\nreq = sys.stdin.read()\n# /evaluate premises verdict\n"
    root = _tree(tmp_path / "py", {
        "v1/gate.py": gate, "v1/requirements.txt": "aps-sdk==1.4.0\n",
        "v2/gate.py": gate, "v2/requirements.txt": "aps-sdk==1.10.0  # newer\n",
    })  # fmt: skip
    found = sc.scan(root)
    assert found.adapter_choice["chosen"] == "v2/gate.py", "1.10 is newer than 1.4, not older"


def test_written_files_record_the_choice_and_where_versions_were_read(tmp_path: Path) -> None:
    root = _aps(tmp_path, {
        "old/adapter": _copy("9.0.4", "^9.0.4", "9.0.4"),
        "new/adapter": _copy("9.0.5", "9.0.5", "9.0.5"),
    })  # fmt: skip
    out = tmp_path / "out"
    sc.write(sc.scan(root), out, REPO / "examples")
    record = json.loads((out / "scan-provenance.json").read_text(encoding="utf-8"))
    assert record["adapter_choice"]["chosen"] == "new/adapter/aps-adapter.mjs"
    assert {"new/adapter/package-lock.json", "old/adapter/package-lock.json",
            "new/adapter/aps-mandates.mjs"} <= set(record["evidence_files"])  # fmt: skip
    guide = (out / "ADAPTER.md").read_text(encoding="utf-8")
    assert "Delegation chain verified" in guide and "chosen: new/adapter" in guide
