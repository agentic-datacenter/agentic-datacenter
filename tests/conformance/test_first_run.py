"""First-run measurements execute only the explicit commands, without shell interpretation."""

import importlib.util
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("first_run", REPO / "tools/first_run.py")
assert _spec and _spec.loader
first_run = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(first_run)


def test_clone_uses_an_option_boundary_and_steps_do_not_need_a_shell(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[list[str], dict[str, Any]]] = []
    server_calls: list[dict[str, Any]] = []
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")

    def run(args: list[str], **kwargs: Any) -> CompletedProcess[str]:
        calls.append((args, kwargs))
        return CompletedProcess(args, 0, "abc", "")

    class Server:
        def terminate(self) -> None:
            pass

    monkeypatch.setattr(first_run.subprocess, "run", run)

    def popen(args: list[str], **kwargs: Any) -> Server:
        server_calls.append(kwargs)
        return Server()

    monkeypatch.setattr(first_run.subprocess, "Popen", popen)
    monkeypatch.setattr(first_run.tempfile, "mkdtemp", lambda **k: str(tmp_path))
    monkeypatch.setattr(first_run.time, "sleep", lambda _: None)
    first_run.run("-local-repository", "main", tmp_path / "out")
    assert calls[0][0][-3:] == ["--", "-local-repository", str(tmp_path)]
    for args, kwargs in calls[2:]:
        assert isinstance(args, list) and args[0] == "uv"
        assert not kwargs.get("shell", False)
    assert len(server_calls) == 1
    assert "OPENAI_API_KEY" not in server_calls[0]["env"]
