"""Change files, one per change, collected into CHANGELOG.md (tools/changelog.py)."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("changelog", REPO / "tools/changelog.py")
assert _spec and _spec.loader
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


def test_every_change_file_in_the_repository_is_one_entry() -> None:
    assert [p for path in tool.entries(REPO) for p in tool.problems(path)] == []


def test_a_file_that_is_not_one_entry_is_refused(tmp_path: Path) -> None:
    (tmp_path / "changes").mkdir()
    cases = {
        "good-one.md": "- One entry, in one paragraph.\n",
        "Bad_Name.md": "- Fine text.\n",
        "no-dash.md": "An entry without its dash.\n",
        "two-entries.md": "- One.\n- Two.\n",
        "heading.md": "- One.\n\n## A heading\n",
    }
    for name, text in cases.items():
        (tmp_path / "changes" / name).write_text(text, encoding="utf-8")
    said = {p.name: tool.problems(p) for p in tool.entries(tmp_path)}
    assert said["good-one.md"] == []
    assert all(said[name] for name in cases if name != "good-one.md")


def test_collect_puts_the_newest_on_top_and_removes_the_files(tmp_path: Path) -> None:
    shutil.copy(REPO / "CHANGELOG.md", tmp_path / "CHANGELOG.md")
    (tmp_path / "changes").mkdir()
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    for name, when in (
        ("older-change.md", "2026-12-01T10:00:00"),
        ("newer-change.md", "2026-12-02T10:00:00"),
    ):
        (tmp_path / "changes" / name).write_text(f"- The {name[:5]} one.\n", encoding="utf-8")
        subprocess.run([*git, "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run([*git, "commit", "-qm", name], cwd=tmp_path, check=True,
                       env={"GIT_COMMITTER_DATE": when, "PATH": "/usr/bin:/bin"})  # fmt: skip
    assert tool.collect(tmp_path) == ["older-change.md", "newer-change.md"]
    text = (tmp_path / "CHANGELOG.md").read_text(encoding="utf-8")
    top = text.split(tool.ANCHOR, 1)[1].splitlines()[:2]
    assert top == ["- The newer one.", "- The older one."]
    assert tool.entries(tmp_path) == []
