"""Python and the Node starter write signed authorizations as the same bytes (audit round 2, R9).

What one of them would write or sort otherwise is refused by both: an integer beyond
2**53 - 1, a number that would need an exponent, a key outside the Basic Multilingual
Plane. The vectors are docs/reference/canonical-vectors.json.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from agentic_datacenter.governance.action_authorizations import canonical

REPO = Path(__file__).resolve().parents[2]
VECTORS = REPO / "docs/reference/canonical-vectors.json"
NODE = shutil.which("node")
MANDATES = REPO / "examples/command-gate-node/mandates.mjs"


def _vectors() -> list[dict[str, str | None]]:
    return list(json.loads(VECTORS.read_text(encoding="utf-8"))["vectors"])


def _python(text: str) -> str | None:
    try:
        return canonical(json.loads(text)).decode("utf-8")
    except ValueError:
        return None


def test_python_writes_or_refuses_each_vector_as_it_says() -> None:
    wrong = [v["name"] for v in _vectors() if _python(str(v["json"])) != v["canonical"]]
    assert wrong == []


def test_the_vectors_hold_both_arms() -> None:
    kept = [v for v in _vectors() if v["canonical"] is not None]
    refused = [v for v in _vectors() if v["canonical"] is None]
    assert kept and refused
    # The attack the audit gave: two documents Python tells apart and JavaScript does not.
    assert _python("9007199254740993") is None and _python("9007199254740991") is not None


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_node_starter_writes_or_refuses_each_vector_as_python_does() -> None:
    script = (
        f"import {{ canonicalSigned }} from {json.dumps(MANDATES.as_uri())};\n"
        f"import {{ readFileSync }} from 'node:fs';\n"
        f"const vs = JSON.parse(readFileSync({json.dumps(str(VECTORS))}, 'utf8')).vectors;\n"
        "const out = vs.map((v) => { try { return canonicalSigned(JSON.parse(v.json)); }"
        " catch { return null; } });\n"
        "process.stdout.write(JSON.stringify(out));\n"
    )
    done = subprocess.run(
        [str(NODE), "--input-type=module", "-e", script],
        capture_output=True, text=True, check=True, encoding="utf-8",
    )  # fmt: skip
    node = json.loads(done.stdout)
    vectors = _vectors()
    wrong = [v["name"] for v, got in zip(vectors, node, strict=True) if got != v["canonical"]]
    assert wrong == []
    assert node == [_python(str(v["json"])) for v in vectors]
