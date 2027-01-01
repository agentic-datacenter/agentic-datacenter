"""Read a participant's code, and say how to connect it, with an adapter made to fit.

``agentic-datacenter gate scan PATH`` reads the files under *PATH* and never runs them:
no import, no build, no network. It finds what the system is written in, how it
decides (a function, an HTTP service, a policy language, a tool-call server, a hook
that answers by exit status, a package gate), and signs of the capabilities of
``tools/participants.py``. Each finding names the file and line it rests on.

From that it picks one way in, with the starter of ``examples/`` to begin from and the
settings to run it with. ``--write DIR`` copies that starter into *DIR*, fitted to what
was found: the command or URL to reach the system, the function it calls, and a draft
entry whose capabilities are proposed, never declared. What the system does is for its
maintainers to say (ADR 0062); the scan says only what its files suggest, and which
scenarios would show it (``capability_map.DISTINGUISHES``).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tomllib
import urllib.parse
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

#: Folders that are not the system's own code.
SKIPPED = {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "env", "__pycache__",
           "dist", "build", "target", ".tox", ".mypy_cache", ".pytest_cache", "vendor",
           ".next", ".cache", "site-packages"}  # fmt: skip
#: Files read for code and for what a project depends on.
#: Folders whose files say less of how the system runs: tests, documents, recorded
#: artefacts, experiments, samples. Read, but a way in found only there is not chosen,
#: and evidence from them comes after the system's own.
NOISE = {"test", "tests", "spec", "docs", "doc", "artifacts", "artefacts", "experiments",
         "bench", "benchmarks", "fixtures", "examples", "example", "samples", "reference",
         "datasets", "data", "conformance", "notebooks", "scripts", "demo", "demos",
         "__tests__", "testing", "fuzz", "labs", "interop", "e2e", "mocks",
         "__mocks__", "evaluation", "audit", "archive", "formal"}  # fmt: skip
#: An integration with Agentic-Datacenter that is already there: the wire format's
#: envelope, its settings, or its gate protocol.
EXISTING = re.compile(
    r"ADC_GATE(?:_COMMAND)?\b|agentic[-_]datacenter|\"endpoint\"\s*:\s*\"/evaluate\"|"
    r"[\"']/evaluate[\"'].*[\"']/outcome[\"']|agentic_datacenter\.gates"
)
#: A verifier of the verification track (ADR 0062), rather than a gate.
VERIFIER = re.compile(r"adc-verify-request/1")
#: A long-lived HTTP service, in the file of an integration.
SERVES = re.compile(
    r"BaseHTTPRequestHandler|HTTPServer\(|FastAPI\(|Flask\(|express\(\)|"
    r"http\.createServer|uvicorn\.run\("
)
CODE = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".go", ".rs", ".java", ".kt", ".cs",
        ".rb", ".sh", ".cedar", ".rego", ".toml", ".json", ".yaml", ".yml", ".txt",
        ".mod", ".sol"}  # fmt: skip
MAX_FILES = 5000
MAX_BYTES = 512 * 1024


@dataclass(frozen=True)
class Evidence:
    """One line a finding rests on."""

    path: str
    line: int
    text: str

    def __str__(self) -> str:
        """``path:line: text``."""
        return f"{self.path}:{self.line}: {self.text}"


@dataclass
class Finding:
    """What was found of one kind, and where."""

    kind: str
    evidence: list[Evidence] = field(default_factory=list)


#: What a project is written in, from the files that say how it is built.
LANGUAGE_FILES = {
    "python": ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Pipfile"),
    "node": ("package.json",),
    "go": ("go.mod",),
    "rust": ("Cargo.toml",),
}
#: How a system decides, by the patterns that show it. Each: (suffixes, pattern).
WAYS: dict[str, tuple[tuple[str, ...], re.Pattern[str]]] = {
    "package_gate": ((".toml", ".cfg", ".py"), re.compile(r"agentic_datacenter\.gates")),
    "cedar": (
        (".cedar", ".py", ".toml", ".json", ".txt"),
        re.compile(r"\bcedarpy\b|@cedar-policy|^\s*(permit|forbid)\s*\(", re.M),
    ),
    # A .rego file is found by its suffix; elsewhere, only a call of the opa binary.
    "rego": (
        (".py", ".go", ".sh", ".yaml", ".yml", ".js", ".ts"),
        re.compile(r"\bopa\s+eval\b|open-policy-agent/opa|\bopa\.rego\b"),
    ),
    "mcp": (
        (".py", ".js", ".mjs", ".ts", ".json", ".toml", ".txt"),
        re.compile(
            # a server only: its import (mcp.server, or Server from mcp), never a client's
            # (ClientSession, mcp.client); and "tools/call" where a request is dispatched
            # on it, not where the words are only passed along
            r"\b(?:from|import) mcp\.server\b|\bfrom mcp import\b[^\n]*\bServer\b|"
            r"@modelcontextprotocol/sdk/server|"
            r"(?:[!=]=\s*|case\s+)[\"']tools/call[\"']|[\"']tools/call[\"']\s*:|FastMCP\("
        ),
    ),
    "http": (
        (".py", ".js", ".mjs", ".ts", ".go", ".rs", ".java", ".kt", ".cs", ".rb"),
        re.compile(
            r"\bFastAPI\(|\bFlask\(|@app\.(post|route)\(|aiohttp\.web|"
            r"\bexpress\(\)|\bfastify\(|http\.createServer|http\.HandleFunc|"
            r"\bgin\.Default\(|\baxum::|\bactix_web::|@PostMapping|MapPost\(|"
            r"BaseHTTPRequestHandler|ThreadingHTTPServer\(|uvicorn\.run\("
        ),
    ),
    # A hook: a shell script that refuses with exit 2, or a hook configuration.
    "exit_code_hook": (
        (".sh", ".json"),
        re.compile(r"^\s*(?:sys\.)?exit[\s(]+2\b|\"PreToolUse\"", re.M),
    ),
}
#: A function that decides, by its name.
DECIDER = {
    ".py": re.compile(
        r"^\s*(?:async\s+)?def\s+((?:decide|evaluate|authori[sz]e|check_action|"
        r"is_allowed|allow|policy|judge|gate)\w*)\s*\(",
        re.M,
    ),
    ".js": re.compile(
        r"(?:function\s+|const\s+|export\s+(?:async\s+)?function\s+)"
        r"((?:decide|evaluate|authori[sz]e|isAllowed|allow|checkAction)\w*)"
        # a function, not a value named like one (evaluatedAt = ...)
        r"(?=\s*(?:<[^>]*>\s*)?\(|\s*=\s*(?:async\s*)?(?:\(|function\b|\w+\s*=>))"
        # or a method of a class: name(args) { or name(args): Type {
        r"|^[ \t]+(?:(?:public|private|protected|static|async|override)\s+)*"
        r"((?:decide|evaluate|authori[sz]e|isAllowed|allow|checkAction)\w*)"
        r"\s*\([^)]*\)\s*(?::\s*[^{;=]+)?\{",
        re.M,
    ),
    ".go": re.compile(
        r"^func\s+(?:\([^)]*\)\s*)?((?:Decide|Evaluate|Authori[sz]e|Allow)\w*|"
        r"Check(?:Action|Access|Permission|Polic)?\w*?)\(",
        re.M,
    ),
    ".rs": re.compile(
        r"\bfn\s+((?:decide|evaluate|authori[sz]e|allow)\w*|"
        r"check_(?:action|access|permission|polic)\w*|check)\s*[(<]"
    ),
}
DECIDER[".mjs"] = DECIDER[".ts"] = DECIDER[".js"]
#: Signs of a capability: what a scan proposes, for the maintainers to declare or not.
SIGNS: dict[str, re.Pattern[str]] = {
    # A signature checked, not only the word: what makes ADC_GATE_VERIFIES_MANDATES apt.
    "verifies_mandates": re.compile(
        # a check made, not a key type imported: importing Ed25519PublicKey verifies nothing
        r"\bed25519\.Verify\(|\bverify_signature\(|\bverify_strict\(|"
        r"\.verify\(\s*\w*sig|\bjwt\.decode\(|\bjose\.jws|"
        r"\bcrypto\.verify\(|\bsign\.detached\.verify\(|\bverifyAsync\(|"
        # a delegation or mandate chain verified by a library's call
        # (verifyAuthorityDelegationChain, verify_delegation_chain, verifyMandate)
        r"\bverify\w*?(?:delegation|mandate)\w*\s*\(",
        re.I,
    ),
    "verifies_actions": re.compile(r"action_binding|action_authori[sz]ation|exact[_ ]step", re.I),
    "signs_receipts": re.compile(r"Ed25519PrivateKey|ed25519\.Sign|\breceipt", re.I),
    "asks_a_person": re.compile(
        r"human[_-]?in[_-]?the[_-]?loop|require[sd]?_approval|"
        r"\bapprov(al|er)s?\b|\bescalat",
        re.I,
    ),
    "abstains": re.compile(r"\bABSTAIN\b|\babstain|\bdefer(red)?\b", re.I),
    "reason_codes": re.compile(r"reason_codes?\b|\breasonCode", re.I),
    "keeps_state": re.compile(r"\bnonce\b|\breplay|idempoten|seen_ids|\bjti\b", re.I),
    "enforces_budget": re.compile(r"rate[_-]?limit|\bbudget\b|\bquota\b|max_per_", re.I),
    "reads_premises": re.compile(r"\bpremises?\b|precondition", re.I),
    "authority_from_record": re.compile(r"\bdelegat|\bauthority\b|\bprincipal\b|\bmandate", re.I),
    "guards_connections": re.compile(r"\bconduit\b|\bzone[s]?\b.*\b(allow|deny)|egress", re.I),
}
#: The starter for each way in, and what it is set with.
STARTERS: dict[str, dict[str, Any]] = {
    "package_gate": {
        "copy": ["python-gate"],
        "binding": "package",
        "why": "it already registers a gate under agentic_datacenter.gates",
    },
    "cedar": {
        "copy": ["cedar-gate"],
        "binding": "command",
        "argv": ["python", "{dir}/cedar-gate/adapter.py"],
        "why": "its rules are Cedar policies",
    },
    "rego": {
        "copy": ["rego-gate"],
        "binding": "command",
        "argv": ["python", "{dir}/rego-gate/adapter.py"],
        "why": "its rules are Rego policies",
    },
    "mcp": {
        "copy": ["tool-call-gate"],
        "binding": "command",
        "argv": ["python", "{dir}/tool-call-gate/adapter.py"],
        "why": "it answers tool calls (MCP)",
    },
    "http": {"copy": ["http-gate"], "binding": "http", "why": "it is a long-lived HTTP service"},
    "exit_code_hook": {
        "copy": ["command-gate-exit-code"],
        "binding": "command",
        "argv": ["sh", "{dir}/command-gate-exit-code/hook.sh"],
        "env": {"ADC_GATE_EXIT_CODES": "1"},
        "why": "it answers as a hook does, by exit status",
    },
    "python": {
        "copy": ["command-gate", "mandate-verifier"],
        "binding": "command",
        "argv": ["python", "{dir}/command-gate/adapter.py"],
        "why": "it is written in Python",
    },
    "node": {
        "copy": ["command-gate-node"],
        "binding": "command",
        "argv": ["node", "{dir}/command-gate-node/adapter.mjs"],
        "why": "it is written in JavaScript or TypeScript",
    },
    "go": {
        "copy": ["command-gate-go"],
        "binding": "command",
        "argv": ["go", "run", "{dir}/command-gate-go"],
        "why": "it is written in Go",
    },
    "rust": {
        "copy": ["command-gate-rust"],
        "binding": "command",
        "argv": ["{dir}/command-gate-rust/adapter"],
        "why": "it is written in Rust (build main.rs first: rustc -O main.rs -o adapter)",
    },
}
STARTERS["declared_python"] = {
    "copy": ["declared-python-gate"],
    "binding": "command",
    "argv": ["python", "{dir}/declared-python-gate/adc_declared_gate.py"],
    "why": "the project explicitly declares its Python decision function",
}
STARTERS["existing_command"] = {
    "copy": [],
    "binding": "command",
    "why": "it already has an adapter for Agentic-Datacenter",
}
STARTERS["existing_http"] = {
    "copy": [],
    "binding": "http",
    "why": "it already serves Agentic-Datacenter's gate protocol",
}
STARTERS["existing_verifier"] = {
    "copy": [],
    "binding": "verifier",
    "why": "it already answers the verification track (ADR 0062)",
}
#: The connection an entry names (tools/participants.py CONNECTIONS), by binding.
CONNECTION = {
    "command": "command_gate",
    "http": "http_gate",
    "package": "package",
    "verifier": "offline_verification",
}  # fmt: skip
#: How a file is run, by its suffix.
RUNNER: dict[str, list[str]] = {
    ".py": ["python"],
    ".js": ["node"],
    ".mjs": ["node"],
    ".ts": ["npx", "tsx"],
    ".sh": ["sh"],
    ".go": ["go", "run"],
}
#: The order a way in is chosen in: the most specific first.
PREFERENCE = ("package_gate", "cedar", "rego", "mcp", "exit_code_hook", "http",
              "python", "node", "go", "rust")  # fmt: skip
PORT = re.compile(r"(?:port\s*[=:]\s*|listen\(\s*|:)(\d{4,5})\b", re.I)


@dataclass
class Scan:
    """What a scan found, and the way in it proposes."""

    root: str
    files_read: int = 0
    languages: dict[str, list[Evidence]] = field(default_factory=dict)
    ways: dict[str, list[Evidence]] = field(default_factory=dict)
    deciders: list[Evidence] = field(default_factory=list)
    signs: dict[str, list[Evidence]] = field(default_factory=dict)
    port: int | None = None
    existing: list[Evidence] = field(default_factory=list)
    chosen: str = "unknown"
    decision_callable: str | None = None
    truncated: bool = False
    #: The system's own source files per language, outside tests and samples.
    sources: dict[str, int] = field(default_factory=dict)
    #: Where the adapter's code verifies a delegation or mandate chain: the call, then
    #: each local import that leads to it from the adapter's entry file.
    delegation_verifier: list[Evidence] = field(default_factory=list)
    #: Copies of one adapter in several folders: the dependency versions each resolves,
    #: the one chosen and why, or why none could be (``ambiguous``).
    adapter_choice: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        """The scan as JSON."""
        out = asdict(self)
        out["proposal"] = proposal(self)
        return out


def _files(root: Path) -> Iterator[Path]:
    for here, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED and not d.startswith("."))
        for name in sorted(names):
            path = Path(here) / name
            if (
                path.is_symlink()
                or path.suffix not in CODE
                and name not in {n for files in LANGUAGE_FILES.values() for n in files}
            ):
                continue
            yield path


def _lines(path: Path) -> list[str]:
    try:
        if path.stat().st_size > MAX_BYTES:
            return []
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _verifier(text: str) -> bool:
    """It answers a case of the verification track: the request's schema, or its verdicts."""
    return ("adc-verify-request/1" in text or ("ADC_VERIFIER" in text and _reads_stdin(text))
            or all(w in text for w in ('"consistent"', '"cannot_tell"', "bundle")))  # fmt: skip


def _reads_stdin(text: str) -> bool:
    return bool(re.search(r"sys\.stdin|process\.stdin|os\.Stdin|io::stdin", text))


def _integration(text: str) -> re.Match[str] | None:
    """Where a file handles the protocol itself, not only names it.

    The gate's endpoint with the request's premises and the answer's verdict, a package
    gate, or a verifier.
    """
    if _verifier(text):
        return (
            VERIFIER.search(text)
            or re.search(r"ADC_VERIFIER", text)
            or re.search(r"cannot_tell", text)
        )
    if "agentic_datacenter.gates" in text:
        return re.search(r"agentic_datacenter\.gates", text)
    if "/evaluate" in text and "premises" in text and "verdict" in text:
        return re.search(r"/evaluate", text)
    return None


#: A comment line, in the languages read; and a string literal on one line.
_COMMENT = re.compile(r"^\s*(#|//|/\*|\*|--|\"\"\"|\'\'\')")
_STRING = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`[^`\n]*`")


def _prose_blank(match: re.Match[str]) -> str:
    """A string of three words or more is prose and blanked; a value such as 'ABSTAIN' stays."""
    return '""' if len(match.group(0).split()) >= 3 else match.group(0)


def _code_only(text: str) -> str:
    """The text with comment lines and prose strings blanked, line for line.

    A sign is then read from the code itself, and not from prose about it.
    """
    out = []
    in_doc = False
    for line in text.splitlines():
        stripped = line.strip()
        quotes = stripped.count('"""') + stripped.count("'''")
        if in_doc or _COMMENT.match(line):
            out.append("")
            if quotes % 2 == 1:
                in_doc = not in_doc
            continue
        out.append(_STRING.sub(_prose_blank, line))
    return "\n".join(out)


#: The language of a source file, by its suffix.
_LANGUAGE_OF = {".py": "python", ".js": "node", ".mjs": "node", ".cjs": "node", ".ts": "node",
                ".tsx": "node", ".go": "go", ".rs": "rust", ".sol": "solidity"}  # fmt: skip
#: Source files, read as code (comments and prose blanked) for ways and signs.
_SOURCE = (".py", ".js", ".mjs", ".ts", ".go", ".rs", ".java", ".kt", ".cs", ".rb")
#: A file of tests, by its own name, in the languages read.
_TEST_FILE = re.compile(r"(^test_.*\.py|_test\.(py|go)|\.(test|spec)\.[mc]?[jt]sx?)$")


def _noisy(rel: str) -> bool:
    parts = Path(rel).parts
    return bool(_TEST_FILE.search(parts[-1])) or any(
        part.lower() in NOISE or part.lower().endswith(("-tests", "_tests")) for part in parts[:-1]
    )


#: Where a system keeps its decision, by the words in a path, and where it seldom does.
_DECISION_PLACE = re.compile(r"polic|authori|decision|decide|gate|enforce|admission|engine", re.I)
_EDGE_PLACE = {"cli", "bin", "api", "bindings", "integrations", "ui", "web", "scripts", "tools"}


def _decider_rank(e: Evidence) -> tuple[bool, int, str]:
    """Own source first; then a decision's place before the edges; then by name."""
    parts = [p.lower() for p in Path(e.path).parts]
    score = 2 * bool(_DECISION_PLACE.search(e.path)) + ("core" in parts)
    score -= 2 * bool(_EDGE_PLACE.intersection(parts[:-1]))
    score += e.text.lower().startswith(("decide", "evaluate", "authori"))
    score -= e.text.lower().endswith(("version", "_at", "at", "ed"))
    return (_noisy(e.path), -score, e.path)


def _short(line: str) -> str:
    line = line.strip()
    return line if len(line) <= 120 else line[:117] + "..."


def _declared_callable(root: Path) -> str | None:
    """Read only a small, local project manifest; never import participant code here."""
    manifest = root / "pyproject.toml"
    try:
        if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > MAX_BYTES:
            return None
        config = tomllib.loads(manifest.read_text(encoding="utf-8"))
        target = config["tool"]["agentic-datacenter"]["decision-callable"]
    except (OSError, UnicodeError, KeyError, TypeError, tomllib.TOMLDecodeError):
        return None
    if not isinstance(target, str):
        return None
    pattern = r"[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)*:[A-Za-z_][A-Za-z_0-9]*"
    return target if re.fullmatch(pattern, target) else None


def _read_json(path: Path) -> Any:
    """A small JSON file of the project, read as data; None if it is not one."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 8 * MAX_BYTES:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None


#: An exact version, as a manifest pins it (``9.0.5``, ``==9.0.5``, ``v1.2``).
_EXACT = re.compile(r"\s*(?:==|=|v)?\s*(\d+(?:\.\d+){0,3})\s*")
#: A pinned requirement on one line of requirements.txt or a pyproject dependency.
_PY_PIN = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*==\s*(\d+(?:\.\d+){0,3})\s*$")


def _version(text: str) -> tuple[int, ...] | None:
    match = _EXACT.fullmatch(text)
    return tuple(int(n) for n in match.group(1).split(".")) if match else None


def _dependencies(root: Path, rel: str) -> tuple[str | None, dict[str, dict[str, str]]]:
    """The versions the folder of *rel* depends on, as its nearest manifest resolves them.

    For each dependency: the version, and the file that fixes it. A version is taken only
    where it is fixed: from a lockfile, or an exact pin. A range (``^9.0.4``) without a
    lockfile fixes nothing, so it is kept as written and marked ``resolved: no``.
    """
    here = (root / rel).parent
    while True:
        manifest = here / "package.json"
        data = _read_json(manifest)
        if isinstance(data, dict):
            lock = _read_json(here / "package-lock.json")
            locked = lock.get("packages", {}) if isinstance(lock, dict) else {}
            out: dict[str, dict[str, str]] = {}
            for name, spec in {**data.get("devDependencies", {}),
                               **data.get("dependencies", {})}.items():  # fmt: skip
                entry = locked.get(f"node_modules/{name}", {})
                if isinstance(entry, dict) and isinstance(entry.get("version"), str):
                    source = (here / "package-lock.json").relative_to(root).as_posix()
                    out[name] = {"version": entry["version"], "from": source, "resolved": "yes"}
                elif isinstance(spec, str):
                    out[name] = {"version": spec, "from": manifest.relative_to(root).as_posix(),
                                 "resolved": "yes" if _version(spec) else "no"}  # fmt: skip
            return manifest.relative_to(root).as_posix(), out
        requirements = here / "requirements.txt"
        if requirements.is_file() and not requirements.is_symlink():
            source = requirements.relative_to(root).as_posix()
            out = {}
            for line in _lines(requirements):
                pin = _PY_PIN.match(line.split("#", 1)[0])
                if pin:
                    out[pin.group(1).lower()] = {"version": pin.group(2), "from": source,
                                                 "resolved": "yes"}  # fmt: skip
            return source, out
        if here == root or root not in here.parents:
            return None, {}
        here = here.parent


def _choose_adapter(root: Path, candidates: list[Evidence]) -> dict[str, Any]:
    """Among copies of one adapter, the one whose dependencies are newest, or none.

    A copy is chosen only when what its folder fixes says so: for every dependency the
    copies differ in, its version is the newest, and for one of them newer than the rest.
    Where a version is not fixed, or the copies differ the other way round in another
    dependency, or in nothing read, the choice is left to the maintainers (``ambiguous``).
    """
    read: list[dict[str, Any]] = []
    for e in candidates:
        manifest, deps = _dependencies(root, e.path)
        read.append({"path": e.path, "line": e.line, "manifest": manifest, "dependencies": deps})
    names = sorted({n for r in read for n in r["dependencies"]})
    differ = [n for n in names
              if len({r["dependencies"].get(n, {}).get("version") for r in read}) > 1]  # fmt: skip
    choice: dict[str, Any] = {"candidates": read, "differ_in": differ, "chosen": None}
    if not differ:
        choice["ambiguous"] = ("the copies' folders fix the same dependencies, so nothing "
                               "read tells which one applies")  # fmt: skip
        return choice
    unfixed = [f"{r['path']} ({n} {r['dependencies'].get(n, {}).get('version', 'absent')})"
               for r in read for n in differ
               if r["dependencies"].get(n, {}).get("resolved") != "yes"]  # fmt: skip
    if unfixed:
        choice["ambiguous"] = "a version is not fixed for " + ", ".join(unfixed)
        return choice
    versions = [[_version(r["dependencies"][n]["version"]) or () for n in differ] for r in read]
    best = [i for i, mine in enumerate(versions)
            if all(all(a >= b for a, b in zip(mine, other, strict=True)) for other in versions)
            and any(mine != other for other in versions)]  # fmt: skip
    if len(best) != 1:
        choice["ambiguous"] = ("the copies are newer in different dependencies ("
                               + ", ".join(differ) + ")")  # fmt: skip
        return choice
    chosen = read[best[0]]
    choice["chosen"] = chosen["path"]
    choice["why"] = "newest " + ", ".join(
        f"{n} {chosen['dependencies'][n]['version']} ({chosen['dependencies'][n]['from']})"
        for n in differ
    )
    return choice


#: A local import, by the path or module it names: JavaScript or TypeScript, and Python.
_JS_IMPORT = re.compile(
    r"""(?:\bimport\s[^;'"]*?\bfrom\s*|\bimport\s*\(\s*|\brequire\(\s*|^\s*import\s*)"""
    r"""["'](\.{1,2}/[^"']+)["']""",
    re.M,
)
_PY_IMPORT = re.compile(r"^\s*(?:from\s+(\.*[\w.]*)\s+import\b|import\s+([\w.]+))", re.M)
#: A delegation or mandate chain verified: the call the verifier sign reads for.
_DELEGATION_CHECK = re.compile(r"\bverify\w*?(?:delegation|mandate)\w*\s*\(", re.I)


def _local_imports(root: Path, rel: str) -> list[tuple[str, int]]:
    """The project files *rel* imports, with the line of each import; read, never run."""
    path = root / rel
    text = _code_only_keeping_imports(path)
    found: list[tuple[Path, int]] = []
    if path.suffix in (".js", ".mjs", ".cjs", ".ts", ".tsx"):
        for match in _JS_IMPORT.finditer(text):
            base = path.parent / match.group(1)
            suffixed = [base.with_name(base.name + s) for s in (".mjs", ".js", ".ts", ".cjs")]
            options = [base, *suffixed, base / "index.js", base / "index.ts"]
            if base.suffix == ".js":  # TypeScript imports its .ts file as .js
                options.append(base.with_suffix(".ts"))
            target = next((p for p in options if p.is_file() and not p.is_symlink()), None)
            if target is not None:
                found.append((target, text.count("\n", 0, match.start()) + 1))
    elif path.suffix == ".py":
        for match in _PY_IMPORT.finditer(text):
            name = match.group(1) or match.group(2)
            dots = len(name) - len(name.lstrip("."))
            parts = [p for p in name.lstrip(".").split(".") if p]
            if dots:
                bases = [path.parents[dots - 1] if dots <= len(path.parents) else root]
            else:
                bases = [path.parent, root, root / "src"]
            for base in bases:
                stem = base.joinpath(*parts) if parts else base
                target = next((p for p in (stem.with_suffix(".py"), stem / "__init__.py")
                               if parts and p.is_file() and not p.is_symlink()), None)  # fmt: skip
                if target is not None:
                    found.append((target, text.count("\n", 0, match.start()) + 1))
                    break
    out: list[tuple[str, int]] = []
    for file, line in found:
        resolved = file.resolve()
        if resolved == path.resolve() or root not in resolved.parents:
            continue  # only the project's own files, never one outside it
        out.append((resolved.relative_to(root).as_posix(), line))
    return out


def _code_only_keeping_imports(path: Path) -> str:
    """The code of *path*, comments blanked; strings kept, since an import names a path."""
    lines = _lines(path)
    return "\n".join("" if _COMMENT.match(line) else line for line in lines)


def _trace_verifier(root: Path, entry: str, depth: int = 3) -> list[Evidence]:
    """From *entry*, through the project's own imports, the first delegation check made.

    The evidence is the check, then each import that leads to it back to the entry, so a
    verifier reached only indirectly (an adapter that imports a module that calls the
    library) is found and its path shown. Files are read as text; none is imported.
    """
    seen = {entry}
    frontier: list[tuple[str, list[Evidence]]] = [(entry, [])]
    for _ in range(depth + 1):
        following: list[tuple[str, list[Evidence]]] = []
        for rel, path in frontier:
            lines = _lines(root / rel)
            code = _code_only("\n".join(lines))
            hit = _DELEGATION_CHECK.search(code)
            if hit:
                line = code.count("\n", 0, hit.start()) + 1
                return [Evidence(rel, line, _short(lines[line - 1])), *reversed(path)]
            for target, line in _local_imports(root, rel):
                if target not in seen:
                    seen.add(target)
                    step = Evidence(rel, line, _short(lines[line - 1]))
                    following.append((target, [*path, step]))
        frontier = following
    return []


def scan(root: Path) -> Scan:
    """Read the files under *root*, without running any, and say what they show."""
    root = root.resolve()
    found = Scan(root=str(root))
    for count, path in enumerate(_files(root)):
        if count >= MAX_FILES:
            found.truncated = True
            break
        found.files_read += 1
        # POSIX on every system: an evidence path, a module name and a record read the
        # same on Windows as on Linux.
        rel = path.relative_to(root).as_posix()
        lang = _LANGUAGE_OF.get(path.suffix)
        if lang and not _noisy(rel):
            found.sources[lang] = found.sources.get(lang, 0) + 1
        for language, names in LANGUAGE_FILES.items():
            if path.name in names:
                found.languages.setdefault(language, []).append(Evidence(rel, 1, path.name))
        lines = _lines(path)
        text = "\n".join(lines)
        if path.suffix in (".py", ".js", ".mjs", ".ts", ".go", ".rs", ".sh"):
            hit = _integration(text)
            if hit:
                line = text.count("\n", 0, hit.start()) + 1
                kind = ("verifier" if _verifier(text)
                        else "http" if SERVES.search(text) else "command")  # fmt: skip
                runs = "runs" if _reads_stdin(text) or SERVES.search(text) else "names"
                found.existing.append(
                    Evidence(rel, line, f"[{kind}, {runs}] {_short(lines[line - 1])}")
                )
        # In source, a way is read from code: a commented-out server is not one.
        source = _code_only(text) if path.suffix in _SOURCE else text
        for way, (suffixes, pattern) in WAYS.items():
            if path.suffix in suffixes:
                for match in pattern.finditer(source):
                    line = source.count("\n", 0, match.start()) + 1
                    found.ways.setdefault(way, []).append(
                        Evidence(rel, line, _short(lines[line - 1]))
                    )
                    break
        if path.suffix in (".cedar", ".rego"):
            found.ways.setdefault(path.suffix[1:], []).append(Evidence(rel, 1, path.name))
        decider = DECIDER.get(path.suffix)
        if decider:
            for match in decider.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                found.deciders.append(Evidence(rel, line, match.group(1) or match.group(2)))
        if path.suffix in _SOURCE:
            code = source
            # Only the system's own code, and only until a sign has its three pieces of
            # evidence: a search not made is the cheapest one.
            for capability, pattern in SIGNS.items() if not _noisy(rel) else ():
                if len(found.signs.get(capability, [])) >= 3:
                    continue
                hit = pattern.search(code)
                if hit:
                    line = code.count("\n", 0, hit.start()) + 1
                    found.signs.setdefault(capability, []).append(
                        Evidence(rel, line, _short(lines[line - 1]))
                    )
            if "http" in found.ways and found.port is None:
                port = PORT.search(text)
                if port and 1024 <= int(port.group(1)) <= 65535:
                    found.port = int(port.group(1))
    if not found.languages:
        by_suffix = {"python": (".py",), "node": (".js", ".mjs", ".cjs", ".ts", ".tsx"),
                     "go": (".go",), "rust": (".rs",)}  # fmt: skip
        counted = {lang: [e for e in found.deciders if e.path.endswith(sfx)]
                   for lang, sfx in by_suffix.items()}  # fmt: skip
        files = {lang: sorted({p.relative_to(root).as_posix() for p in _files(root)
                               if p.suffix in sfx})[:1]
                 for lang, sfx in by_suffix.items()}  # fmt: skip
        best = max(by_suffix, key=lambda lang: (len(counted[lang]), len(files[lang])))
        if files[best]:
            found.languages[best] = [Evidence(files[best][0], 1, f"{best} source, no build file")]
    # An exit-code hook is only a way in when nothing more specific is there.
    if "exit_code_hook" in found.ways and set(found.ways) - {"exit_code_hook"}:
        del found.ways["exit_code_hook"]
    # A word common in the field (a budget, a receipt) in one file says little: a sign
    # counts once the system's own code shows it in two files or more.
    found.signs = {c: ev for c, ev in found.signs.items() if len({e.path for e in ev}) >= 2}
    # Evidence from the system's own folders first, everywhere: what it is, before what
    # its tests and samples mention.
    for listing in (*found.ways.values(), *found.signs.values()):
        listing.sort(key=lambda e: _noisy(e.path))
    found.deciders.sort(key=_decider_rank)
    # An integration already there: the system's own folders first, and among them a file
    # that runs (a gate or a verifier) before one that only names the protocol.
    found.existing.sort(key=lambda e: (
        ", names]" in e.text, Path(e.path).name.startswith(("test_", "check_")), _noisy(e.path),
        e.path))  # fmt: skip
    if found.existing:
        _pick_among_copies(root, found)
    found.existing = found.existing[:5]
    # A delegation or mandate chain verified on the adapter's own path counts even in one
    # file: the adapter decides by it (an indirect entry point: it imports the verifier).
    entry = (found.existing[0].path if found.existing
             else next((e.path for e in found.deciders if not _noisy(e.path)), None))  # fmt: skip
    if entry:
        found.delegation_verifier = _trace_verifier(root, entry)
        if found.delegation_verifier:
            check = found.delegation_verifier[0]
            listed = found.signs.setdefault("verifies_mandates", [])
            others = [e for e in listed if (e.path, e.line) != (check.path, check.line)]
            listed[:] = [check, *others]
    if found.adapter_choice and found.adapter_choice["chosen"]:
        # Each sign's evidence from the copy chosen first, not from the one passed over.
        home = Path(found.adapter_choice["chosen"]).parent
        for listing in found.signs.values():
            listing.sort(key=lambda e: home not in Path(e.path).parents)
    if found.existing:
        first = found.existing[0]
        found.chosen = (
            "existing_verifier"
            if "[verifier" in first.text
            else "existing_http"
            if "[http" in first.text
            else "existing_command"
        )
        return found
    if target := _declared_callable(root):
        found.decision_callable = target
        found.chosen = "declared_python"
        return found
    own_ways = {w for w, ev in found.ways.items() if any(not _noisy(e.path) for e in ev)}
    # A policy language is the way in only when the system's own code uses it in more than
    # one file; a single policy beside an engine written in another language is not.
    for language in ("cedar", "rego"):
        if len({e.path for e in found.ways.get(language, []) if not _noisy(e.path)}) < 2:
            own_ways.discard(language)
    # A service or policy the system's own code shows comes first; else the language most
    # of its own source is written in, not the first in a fixed order (a Go service with a
    # small web dashboard is a Go service).
    service = next((w for w in PREFERENCE if w in own_ways), None)
    languages = sorted(found.languages, key=lambda lang: (-found.sources.get(lang, 0),
                                                         PREFERENCE.index(lang)))  # fmt: skip
    found.chosen = service or (languages[0] if languages else "unknown")
    return found


def _pick_among_copies(root: Path, found: Scan) -> None:
    """Where the adapter found first has copies (one file name, several folders), choose.

    Copies of one adapter kept for each version of what it depends on (an SDK 9.0.4 and a
    9.0.5 folder) differ in what their folders fix, not in their path; the order of paths
    chose the oldest. The copy chosen goes first; where none can be, the choice is
    reported as ambiguous and the settings name none (``proposal``).
    """
    first = found.existing[0]
    kind = first.text.split("]", 1)[0]
    name = Path(first.path).name
    copies = [e for e in found.existing
              if Path(e.path).name == name and e.text.split("]", 1)[0] == kind
              and ", runs]" in e.text and not _noisy(e.path)]  # fmt: skip
    if ", runs]" not in first.text or _noisy(first.path) or len(copies) < 2:
        return
    found.adapter_choice = _choose_adapter(root, copies)
    chosen = found.adapter_choice["chosen"]
    if chosen:
        found.existing.sort(key=lambda e: e.path != chosen)


def _command(argv: Sequence[str]) -> str:
    """One setting from an argument list, as ADC reads it back (``shlex.split``).

    A path with spaces then stays one argument, on every system (review in dot#32).
    """
    return shlex.join(argv)


#: The engine a scan writes for the tool-call starter: it asks the function the scan found
#: one tools/call and prints the answer. Values in {braces} are filled in by write().
_ENGINE_NODE = """// Made by agentic-datacenter gate scan: asks {name} in {file} one tools/call.
// A draft: if {name} takes other arguments than the tool call's params, change ask().
import {{ readFileSync }} from 'node:fs'
import path from 'node:path'
import {{ fileURLToPath, pathToFileURL }} from 'node:url'

const MODULE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), {rel})
const NAME = {name_js}
const CLASS = {cls_js}

const request = JSON.parse(readFileSync(0, 'utf8'))
const mod = await import(pathToFileURL(MODULE).href)
const target = CLASS ? new mod[CLASS]() : mod
const ask = (params) => target[NAME](params)

// Your function's answer, in the words the adapter reads; anything else is no answer,
// which is never an ALLOW.
function answer(out) {{
  if (typeof out === 'boolean') return {{ decision: out ? 'allow' : 'deny' }}
  if (typeof out === 'string') return {{ decision: out }}
  if (out && typeof out === 'object') {{
    let word = out.decision ?? out.action ?? out.verdict ?? out.effect ?? out.result
    if (word === undefined && typeof out.allowed === 'boolean') {{
      word = out.allowed ? 'allow' : 'deny'
    }}
    if (typeof word === 'string') {{
      return {{ decision: word, reason: String(out.reason ?? out.message ?? '') }}
    }}
  }}
  throw new Error('no decision word in the answer: map it in answer()')
}}

const out = await ask(request.params)
process.stdout.write(JSON.stringify({{ jsonrpc: '2.0', id: request.id, result: answer(out) }}))
"""
_ENGINE_PYTHON = """\"\"\"Made by agentic-datacenter gate scan: asks {name} in {file}.

A draft: if {name} takes other arguments than the tool call's params, change ask().
\"\"\"

import importlib
import json
import sys
from pathlib import Path

ROOT = (Path(__file__).resolve().parent / {rel}).resolve()
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
MODULE, NAME, CLASS = {module}, {name_py}, {cls_py}

request = json.load(sys.stdin)
mod = importlib.import_module(MODULE)
target = getattr(mod, CLASS)() if CLASS else mod


def ask(params):
    return getattr(target, NAME)(params)


def answer(out):
    \"\"\"Your function's answer, in the words the adapter reads; anything else is none.\"\"\"
    if isinstance(out, bool):
        return {{"decision": "allow" if out else "deny"}}
    if isinstance(out, str):
        return {{"decision": out}}
    if not isinstance(out, dict):
        out = getattr(out, "__dict__", {{}})
    word = next((out[k] for k in ("decision", "action", "verdict", "effect", "result")
                 if isinstance(out.get(k), str)), None)
    if word is None and isinstance(out.get("allowed"), bool):
        word = "allow" if out["allowed"] else "deny"
    if word is None:
        raise SystemExit("no decision word in the answer: map it in answer()")
    return {{"decision": word, "reason": str(out.get("reason") or out.get("message") or "")}}


result = answer(ask(request["params"]))
print(json.dumps({{"jsonrpc": "2.0", "id": request.get("id"), "result": result}}))
"""
_CLASS = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?class\s+(\w+)", re.M)


def _engine(found: Scan) -> Evidence | None:
    """The decision the tool-call engine asks.

    The first in the system's own code, in a language an engine can be written for.
    """
    return next((e for e in found.deciders if not _noisy(e.path)
                 and Path(e.path).suffix in (".py", ".js", ".mjs", ".ts")), None)  # fmt: skip


def _engine_command(found: Scan, out: str) -> str | None:
    decider = _engine(found)
    if decider is None:
        return None
    if decider.path.endswith(".py"):
        return _command(["python", f"{out}/engine.py"])
    if decider.path.endswith(".ts"):
        return _command(["npx", "--yes", "tsx", f"{out}/engine.mjs"])
    return _command(["node", f"{out}/engine.mjs"])


def _write_engine(found: Scan, out: Path) -> Path | None:
    """Write the engine for the decision found; the class it is a method of, if any."""
    decider = _engine(found)
    if decider is None:
        return None
    source = Path(found.root) / decider.path
    before = source.read_text(encoding="utf-8", errors="replace").splitlines()[: decider.line]
    indented = before and before[-1][:1] in (" ", "\t")
    classes = _CLASS.findall("\n".join(before)) if indented else []
    cls = classes[-1] if classes else None
    rel = os.path.relpath(source, out.resolve())
    if decider.path.endswith(".py"):
        module = decider.path[: -len(".py")].replace("/", ".").removeprefix("src.")
        engine = out / "engine.py"
        home = repr(os.path.relpath(found.root, out.resolve()))
        engine.write_text(_ENGINE_PYTHON.format(
            name=decider.text, file=decider.path, rel=home, module=repr(module),
            name_py=repr(decider.text), cls_py=repr(cls)), encoding="utf-8")  # fmt: skip
    else:
        engine = out / "engine.mjs"
        engine.write_text(_ENGINE_NODE.format(
            name=decider.text, file=decider.path, rel=json.dumps(rel),
            name_js=json.dumps(decider.text), cls_js=json.dumps(cls),
        ), encoding="utf-8")  # fmt: skip
    return engine


def _write_provenance(found: Scan, p: dict[str, Any], out: Path, scanned: str | None) -> Path:
    """Write what the proposal was made from.

    The commit scanned, the scanner, and the SHA-256 of each file its evidence cites, so a
    maintainer can tell later whether the code the adapter was fitted to has changed.
    """
    from importlib import metadata

    cited = (
        {e.path for e in found.deciders[:5]}
        | {e.path for ev in (*found.ways.values(), *found.signs.values()) for e in ev[:3]}
        | {e.path for e in found.delegation_verifier}
        | {
            d["from"]
            for c in (found.adapter_choice or {}).get("candidates", [])
            for d in c["dependencies"].values()
        }
    )
    files = {}
    for rel in sorted(cited):
        path = Path(found.root) / rel
        if path.is_file():
            files[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        scanner = metadata.version("agentic-datacenter-scenarios")
    except metadata.PackageNotFoundError:
        scanner = "unknown"
    record = {
        "schema": "adc-scan-provenance/1",
        "scanned_commit": scanned,
        "scanner": {"package": "agentic-datacenter-scenarios", "version": scanner},
        "files_read": found.files_read,
        "way_in": p["way_in"],
        "decides_in": p["decides_in"],
        "evidence_files": files,
        "adapter_choice": found.adapter_choice,
    }
    target = out / "scan-provenance.json"
    target.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


def _why(found: Scan, why: str) -> str:
    """Why this way in; and, where the folder holds no gate's code, that it does not."""
    if found.languages or found.ways or found.existing:
        return why
    contracts = found.sources.get("solidity", 0)
    if contracts:
        return (
            f"its code is {contracts} Solidity contracts, which decide on chain: a gate for "
            "Agentic-Datacenter runs off chain and asks the contract, so start from a "
            "command that does"
        )
    return (
        "no code of a gate was found: it reads as a specification, so scan an "
        "implementation of it, or select a starter manually"
    )


def proposal(found: Scan, out: str = "adc-adapter") -> dict[str, Any]:
    """The way in, the settings, and the proposed capabilities with what would show them.

    *out* is the folder the starter is written to (``--write``); the settings point there.
    """
    if found.chosen == "unknown":
        return {
            "way_in": "unknown",
            "why": _why(found, "no supported integration was identified"),
            "starter": [],
            "settings": {},
            "workflow": None,
            "register": None,
            "decides_in": [str(e) for e in found.deciders[:5]],
            "already_integrated": [],
            "capabilities": {k: [str(e) for e in v] for k, v in found.signs.items()},
        }
    starter = STARTERS[found.chosen]
    settings: dict[str, str] = {
        # A gate's name is an identifier (tools/check_results.py GATE): lower case, digits, _.
        "ADC_GATE_NAME": re.sub(r"[^a-z0-9_]+", "_", Path(found.root).name.lower()).strip("_")[:64]
        or "my_system"
    }
    if found.chosen.startswith("existing_"):
        rel = found.existing[0].path
        # The scanned project may be another clone: name its file by its full path, so the
        # command runs from the clone of Agentic-Datacenter too (review in dot#32).
        run = _command([*RUNNER.get(Path(rel).suffix, []), str(Path(found.root) / rel)])
        if found.chosen == "existing_verifier":
            settings = {"ADC_VERIFIER": run}
        elif found.chosen == "existing_http":
            settings["ADC_GATE"] = f"http://127.0.0.1:{found.port or 8080}"
            settings["START_YOUR_SERVICE"] = run
        else:
            settings["ADC_GATE_COMMAND"] = run
        if found.adapter_choice and not found.adapter_choice["chosen"]:
            # Copies of one adapter, and nothing read says which applies: name none.
            key = {"existing_verifier": "ADC_VERIFIER", "existing_http": "START_YOUR_SERVICE"}.get(
                found.chosen, "ADC_GATE_COMMAND"
            )
            settings[key] = ("<choose one of the adapters listed under adapter_choice: "
                             + ", ".join(c["path"] for c in found.adapter_choice["candidates"])
                             + ">")  # fmt: skip
    elif starter["binding"] == "http":
        settings["ADC_GATE"] = f"http://127.0.0.1:{found.port or 8080}"
    elif starter["binding"] == "package":
        settings["ADC_PACKAGE_GATE"] = "<the name your entry point registers>"
    else:
        settings["ADC_GATE_COMMAND"] = _command(
            [part.replace("{dir}", out) for part in starter["argv"]]
        )
    settings.update(starter.get("env", {}))
    if found.decision_callable:
        settings["ADC_DECISION_CALLABLE"] = found.decision_callable
    if starter["binding"] in ("command", "http"):
        # Each record then names the commit of the gate's own source that was tested.
        settings["ADC_GATE_SOURCE"] = "."
    if found.chosen == "mcp" and _engine_command(found, out):
        settings["ADC_TOOL_GATE_COMMAND"] = _engine_command(found, out) or ""
    elif found.chosen == "mcp":
        where = next((e.path for e in found.ways.get("mcp", []) if not _noisy(e.path)), None)
        settings["ADC_TOOL_GATE_COMMAND"] = (
            "<a command that reads one tools/call on standard input and prints your engine's"
            " answer" + (f": the engine that handles tools/call in {where}>" if where else ">")
        )
    if "verifies_mandates" in found.signs and found.chosen not in (
        "declared_python",
        "existing_verifier",
    ):
        settings["ADC_GATE_VERIFIES_MANDATES"] = "1"
    # The workflow is only named here, never read. Its path is put together so that the
    # selection of tests for a pull request (tools/ci_select.py) does not take this
    # module for one that reads it, and run the whole suite for a change to it.
    workflow = "examples/ci/agentic-datacenter" + (
        "-verifier.yml" if starter["binding"] == "verifier" else ".yml"
    )
    return {
        "way_in": found.chosen,
        "why": _why(found, starter["why"]),
        "starter": starter["copy"],
        "workflow": workflow,
        "settings": settings,
        "decides_in": [str(e) for e in found.deciders[:5]],
        "already_integrated": [str(e) for e in found.existing[:5]],
        "adapter_choice": found.adapter_choice,
        "verifies_delegation_in": [str(e) for e in found.delegation_verifier],
        "register": registration(found),
        "capabilities": {k: [str(e) for e in v] for k, v in sorted(found.signs.items())},
    }


def _shown_by(capability: str) -> list[str]:
    try:
        from agentic_datacenter.scenarios import capability_map as cm  # noqa: PLC0415
    except ImportError:  # pragma: no cover - the map is part of this package
        return []
    return sorted(sid for sid, c in cm.DISTINGUISHES if c == capability)


#: The registration form's answer for each way in (.github/ISSUE_TEMPLATE/gate-registration.yml).
ATTACHED = {
    "http": "HTTP service (http_gate)",
    "package": "Python package (entry point)",
    "command": "Command per decision (command_gate)",
    "verifier": "Offline verification (no live gate): it checks evidence bundles",
}
REGISTER = "https://github.com/agentic-datacenter/agentic-datacenter/issues/new"


def _git(root: Path, *args: str) -> str:
    """One git answer about the scanned clone; git runs no hook for these. Empty if none."""
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                              timeout=10, check=False)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def registration(found: Scan) -> str:
    """The registration form, filled in from the scan: name, exact version, way in, URL.

    The version is the clone's commit, and only when its tree is clean, since the form
    asks for a fixed version; else it is left for the maintainers to give.
    """
    root = Path(found.root)
    commit = _git(root, "rev-parse", "HEAD")
    clean = commit and not _git(root, "status", "--porcelain")
    remote = _git(root, "remote", "get-url", "origin")
    url = remote.removesuffix(".git") if remote.startswith("https://github.com/") else ""
    fields = {
        "template": "gate-registration.yml",
        "title": f"Gate registration: {root.name}",
        "gate": root.name,
        "version": commit if clean else "",
        "attached": ATTACHED.get(STARTERS[found.chosen]["binding"], ""),
        "project_url": url,
    }
    return REGISTER + "?" + urllib.parse.urlencode({k: v for k, v in fields.items() if v})


def report(found: Scan) -> str:
    """The scan in words, as a participant reads it."""
    p = proposal(found)
    lines = [
        f"Read {found.files_read} files under {found.root}; ran none of them."
        + (" Stopped at the limit of files." if found.truncated else ""),
        "",
    ]
    if found.chosen == "unknown":
        return "\n".join(lines) + f"No adapter proposed: {p['why']}.\n"
    lines.append(
        "Written in: "
        + (
            ", ".join(f"{k} ({v[0].path})" for k, v in sorted(found.languages.items()))
            or "not found"
        )
    )
    lines.append(
        "Decides: "
        + (
            ", ".join(
                f"{k} ({v[0]})" if not _noisy(v[0].path) else f"{k} (only in tests or samples)"
                for k, v in sorted(found.ways.items())
            )
            or "no service or policy found"
        )
    )
    if found.deciders:
        lines.append(
            "Functions that look like the decision: "
            + ", ".join(f"{e.text} ({e.path}:{e.line})" for e in found.deciders[:5])
            + (" (only in tests or samples)" if _noisy(found.deciders[0].path) else "")
        )
    if found.existing:
        lines += ["", "It already speaks to Agentic-Datacenter here; start from that, not a "
                  "new adapter:"] + [f"  {e}" for e in found.existing[:3]]  # fmt: skip
    lines += _choice_lines(found.adapter_choice)
    if found.delegation_verifier:
        check, *path = found.delegation_verifier
        lines += ["", f"Verifies a delegation or mandate chain at {check} (proposed, not "
                  "declared: a scenario run measures it)."]  # fmt: skip
        lines += [f"  reached from {e}" for e in path]
    lines += ["", f"Way in: {p['way_in']}, since {p['why']}."]
    if p["starter"]:
        lines.append(f"Start from: {', '.join('examples/' + c for c in p['starter'])}")
    lines += [
        f"Workflow to copy: {p['workflow']}",
        "Settings (in CI, a path starts with ${{ github.workspace }}/gate/):",
    ]
    lines += [f"  {k}={v}" for k, v in p["settings"].items()]
    asked = _engine(found) if found.chosen == "mcp" else None
    if asked:
        lines += [
            f"With --write, an engine is written that asks {asked.text} ({asked.path}:"
            f"{asked.line}) each tool call. Check that this is where your system decides;"
            " if not, name the right function in the engine file.",
        ]
    if found.signs:
        lines += [
            "",
            "Capabilities its code suggests (proposed, not declared: you say what it does):",
        ]
        for capability, evidence in sorted(found.signs.items()):
            shown = _shown_by(capability)
            told = (f"a result here shows it in {', '.join(shown)}" if shown
                    else "no scenario tells it apart yet")  # fmt: skip
            lines.append(f"  {capability}: {evidence[0]}  [{told}]")
    lines += ["", "Register it, the form filled in from this scan (check it before you send):",
              f"  {registration(found)}"]  # fmt: skip
    lines += [
        "",
        "Next: agentic-datacenter gate scan PATH --write adc-adapter, then "
        "agentic-datacenter gate check command_gate (or http_gate) with the settings above.",
    ]
    return "\n".join(lines) + "\n"


def _choice_lines(choice: dict[str, Any] | None) -> list[str]:
    """The copies of one adapter, what each folder fixes, and which was chosen or why none."""
    if not choice:
        return []
    out = ["", "Copies of this adapter, and the versions their folders fix:"]
    for c in choice["candidates"]:
        fixed = (
            ", ".join(
                f"{n} {c['dependencies'][n]['version']}"
                + ("" if c["dependencies"][n]["resolved"] == "yes" else " (not fixed)")
                for n in choice["differ_in"]
                if n in c["dependencies"]
            )
            or "nothing read"
        )
        mark = "chosen" if c["path"] == choice["chosen"] else "also"
        out.append(f"  {mark}: {c['path']} ({fixed}; from {c['manifest'] or 'no manifest'})")
    if choice["chosen"]:
        out.append(f"  Chosen for its {choice['why']}.")
    else:
        out.append(f"  Ambiguous: {choice['ambiguous']}. The settings name none; choose one.")
    return out


def write(found: Scan, out: Path, examples: Path) -> list[Path]:
    """Copy the starter into *out*, fitted to what was found. Never overwrites a file."""
    from agentic_datacenter.governance.bindings.http_gate import source_commit

    if found.chosen == "unknown":
        raise ValueError("No supported integration identified")
    p = proposal(found, str(out))
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} is not empty: choose a new folder")
    # Read before anything is written: the out folder is often inside the clone, and the
    # files written there must not make the scanned commit read as +dirty.
    scanned = source_commit(found.root)
    out.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []
    for name in p["starter"]:
        source = examples / name
        if source.is_dir():
            shutil.copytree(source, out / name, ignore=shutil.ignore_patterns("__pycache__"))
            made.append(out / name)
    if found.chosen == "mcp":
        engine = _write_engine(found, out)
        if engine:
            made.append(engine)
    made.append(_write_provenance(found, p, out, scanned))
    env = out / "adc.env"
    env.write_text("".join(f"{k}={shlex.quote(v)}\n" for k, v in p["settings"].items()),
                   encoding="utf-8")  # fmt: skip
    made.append(env)
    # The same settings for PowerShell: single-quoted, where nothing is interpreted and
    # a quote is written twice, so a path with spaces or $ stays as it is.
    ps1 = out / "adc.ps1"
    ps1.write_text("".join(f"$env:{k} = '{v.replace(chr(39), chr(39) * 2)}'\n"
                           for k, v in p["settings"].items()), encoding="utf-8")  # fmt: skip
    made.append(ps1)
    entry = out / "entry-draft.yaml"
    draft = {
        "name": Path(found.root).name,
        "connection": CONNECTION[STARTERS[found.chosen]["binding"]],
        "capabilities": {c: {"declared": "unknown"} for c in p["capabilities"]}
        or {"allow_deny": {"declared": "unknown"}},
    }
    evidence = "".join(f"#   {c}: {ev[0]}\n" for c, ev in p["capabilities"].items())
    entry.write_text(
        "# A draft of your entry (docs/bench/participants/<id>.yaml), from a scan of your\n"
        "# code. Each capability is proposed, not declared: set declared to native,\n"
        "# partial, unsupported or not_applicable for what your system really does.\n"
        + ("# What the code suggests, by file and line:\n" + evidence if evidence else "")
        + yaml.safe_dump(draft, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    made.append(entry)
    binding = {"http": "http_gate", "package": "<your gate's name>"}.get(
        STARTERS[found.chosen]["binding"], "command_gate"
    )
    guide = out / "ADAPTER.md"
    decides = "\n".join(f"- `{d}`" for d in p["decides_in"]) or "- none found by name"
    instruction = (
        f"The generated adapter calls `{found.decision_callable}`. "
        "Install your participant into the Python environment used for gate check. "
        "This adapter is decision-only and does not record outcomes.\n\n"
        if found.decision_callable
        else "Call that from the adapter's `decide()` (or point `ADC_GATE` at your service), "
        "and map its answer to ALLOW, DENY, VERIFY or ABSTAIN.\n\n"
    )
    guide.write_text(
        f"# Your adapter\n\nMade by `agentic-datacenter gate scan` from {found.files_read} "
        f"files of `{found.root}`. None of them was run: this is a static proposal. "
        "The interface is checked only when `gate check` passes, and the system is "
        "measured only by a scenario run.\n\n"
        f"**Way in:** {p['way_in']}, since {p['why']}. Started from "
        f"{', '.join('`examples/' + c + '`' for c in p['starter'])}.\n\n"
        f"**Where your system decides**, by the names in its code:\n\n{decides}\n\n"
        + (
            "\n".join(_choice_lines(found.adapter_choice)).strip() + "\n\n"
            if found.adapter_choice
            else ""
        )
        + (
            f"**Delegation chain verified** (proposed, not declared) at "
            f"`{found.delegation_verifier[0]}`"
            + "".join(f", reached from `{e}`" for e in found.delegation_verifier[1:])
            + ".\n\n"
            if found.delegation_verifier
            else ""
        )
        + f"{instruction}"
        "**Settings** are in `adc.env`:\n\n```sh\n"
        f"set -a; . {shlex.quote(str(out / 'adc.env'))}; set +a\n"
        f"uv run agentic-datacenter gate check {binding}\n"
        "```\n\nIn PowerShell, the same settings are in `adc.ps1`:\n\n```powershell\n"
        f". '{str(out / 'adc.ps1').replace(chr(39), chr(39) * 2)}'\n"
        f"uv run agentic-datacenter gate check {binding}\n"
        "```\n\n`entry-draft.yaml` proposes the capabilities your code suggests. Declare "
        "only what your system does.\n",
        encoding="utf-8",
    )
    made.append(guide)
    return made


def main(paths: Sequence[str], as_json: bool = False, out: str | None = None,
         examples: Path | None = None) -> int:  # fmt: skip
    """Scan one folder, print what it shows, and write the adapter if asked.

    With ``as_json``, standard output is the JSON alone, so all of it parses; what
    else is said goes to standard error.
    """
    import sys

    status = sys.stderr if as_json else sys.stdout
    root = Path(paths[0])
    if not root.is_dir():
        print(f"not a folder: {root}", file=status)
        return 2
    found = scan(root)
    print(json.dumps(found.as_dict(), indent=2, default=str) if as_json else report(found), end="")
    if as_json:
        print()
    if out:
        if found.chosen == "unknown":
            print("no supported integration identified; no adapter written", file=status)
            return 2
        # The starters are in the repository's examples/, beside packages/ (scan.py is
        # packages/<package>/src/agentic_datacenter/scenarios/scan.py); else from here.
        examples = examples or Path(__file__).resolve().parents[5] / "examples"
        if not examples.is_dir():
            examples = Path("examples")
        if not (examples / "command-gate").is_dir():
            print(
                "the starters (examples/) were not found: run this from a clone of "
                "agentic-datacenter, or give its path",
                file=status,
            )
            return 2
        for path in write(found, Path(out), examples):
            print(f"wrote {path}", file=status)
    return 0
