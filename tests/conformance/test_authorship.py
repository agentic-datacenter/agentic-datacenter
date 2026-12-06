"""No commit names an AI tool as its author, committer or co-author (CONTRIBUTING.md)."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "check_authorship", REPO / "tools/check_authorship.py"
)
assert _spec and _spec.loader
authorship = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(authorship)


def test_no_commit_names_an_ai_tool_as_author_committer_or_co_author() -> None:
    try:
        commits = authorship.history("HEAD")
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("no git history here")
    assert not authorship.offending(commits), "\n".join(authorship.offending(commits))


def test_an_ai_author_committer_or_co_author_is_found_and_a_known_one_is_named() -> None:
    plain = ("a" * 40, "Ada <ada@example.org>\nAda <ada@example.org>")
    for names in (
        "Claude <noreply@anthropic.com>\nAda <ada@example.org>",
        "Ada <ada@example.org>\nGitHub Copilot <copilot@github.com>",
        "Ada <a@e.org>\nAda <a@e.org>\nCo-Authored-By: Claude <noreply@anthropic.com>",
    ):
        assert authorship.offending([plain, ("b" * 40, names)]) == [f"{'b' * 40}: {names}"]
    known = next(iter(authorship.KNOWN))
    assert authorship.offending([(known, "Claude <noreply@anthropic.com>")]) == []


def test_pull_request_ci_reads_exactly_the_pull_requests_commits() -> None:
    import yaml

    steps = yaml.safe_load((REPO / ".github/workflows/pr.yml").read_text())["jobs"]["static"][
        "steps"
    ]
    step = next(s for s in steps if "check_authorship.py" in str(s.get("run", "")))
    assert step["if"] == "github.event_name == 'pull_request'"
    assert step["env"]["BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"
    assert step["env"]["HEAD_SHA"] == "${{ github.event.pull_request.head.sha }}"
    assert 'check_authorship.py "$BASE_SHA..$HEAD_SHA"' in step["run"]
    assert 'git merge-base "$BASE_SHA" "$HEAD_SHA"' in step["run"] and "--deepen" in step["run"]


def test_a_range_reads_the_commits_of_a_branch_and_not_its_base(tmp_path: Path) -> None:
    """BASE..HEAD is the pull request's own commits: each is read, the base's are not."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(tmp_path), "-c", "user.name=Ada", "-c", "user.email=a@e.org", *args],
            check=True, capture_output=True, text=True,
        ).stdout.strip()  # fmt: skip

    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "base", "--author=Claude <noreply@anthropic.com>")
    base = git("rev-parse", "HEAD")
    git("switch", "-q", "-c", "pr")
    git("commit", "-q", "--allow-empty", "-m", "one")
    git("commit", "-q", "--allow-empty", "-m", "two",
        "--trailer", "Co-Authored-By: Claude <noreply@anthropic.com>")  # fmt: skip
    head = git("rev-parse", "HEAD")
    saved, authorship.REPO = authorship.REPO, tmp_path
    try:
        found = authorship.offending(authorship.history(f"{base}..{head}"))
    finally:
        authorship.REPO = saved
    assert len(found) == 1 and found[0].startswith(head)
