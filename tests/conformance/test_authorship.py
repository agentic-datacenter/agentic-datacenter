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
    assert step["env"] == {
        "HEAD_SHA": "${{ github.event.pull_request.head.sha }}",
        "COMMITS": "${{ github.event.pull_request.commits }}",
    }
    assert '--depth="$((COMMITS + 1))"' in step["run"] and '--last "$COMMITS"' in step["run"]
