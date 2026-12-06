"""A participant's gate is tied to the commit of its own source (ADC_GATE_SOURCE)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from agentic_datacenter.governance.bindings import http_gate


def _repo(path: Path) -> Path:
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    (path / "gate.py").write_text("x = 1\n")
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-qm", "gate"], check=True)  # fmt: skip
    return path


def test_the_commit_is_read_from_the_source_and_a_change_marks_it_dirty(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "gate")
    clean = http_gate.source_commit(str(repo))
    assert clean is not None and len(clean) == 40
    (repo / "gate.py").write_text("x = 2\n")
    assert http_gate.source_commit(str(repo)) == clean + "+dirty"
    assert http_gate.source_commit(str(tmp_path)) is None
    assert http_gate.source_commit("") is None


def test_a_command_gate_names_its_source_commit_and_how_it_is_known(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "gate")
    gate = http_gate.command_from_environment(
        {"ADC_GATE_COMMAND": "python g.py", "ADC_GATE_SOURCE": str(repo)}
    )
    assert gate.installed_commit() == http_gate.source_commit(str(repo))
    assert gate.commit_known_by == "source_read_here"
    unnamed = http_gate.command_from_environment({"ADC_GATE_COMMAND": "python g.py"})
    assert unnamed.installed_commit() is None


def test_the_record_says_the_commit_was_read_here_not_verified() -> None:
    """A source a gate names is read, not verified: what runs could be other code."""
    from types import SimpleNamespace

    from agentic_datacenter.scenarios import evidence

    told = SimpleNamespace(agent="none", gate="acme", gate_commit="a" * 40,
                           gate_commit_known_by="source_read_here")  # fmt: skip
    gate = evidence._identity(told, "none", None, told.gate_commit)["gate"]
    assert gate == {"name": "acme", "commit": "a" * 40, "known_by": "source_read_here"}
    plain = SimpleNamespace(agent="none", gate="remora", gate_commit="b" * 40,
                            gate_commit_known_by=None)  # fmt: skip
    assert evidence._identity(plain, "none", None, plain.gate_commit)["gate"]["known_by"] == (
        "verified_here"
    )
