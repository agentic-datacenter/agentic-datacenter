"""No commit names an AI tool as its author, committer or co-author (CONTRIBUTING.md).

    python tools/check_authorship.py                 # all history here
    python tools/check_authorship.py --last N SHA    # the N commits up to SHA (a pull request)

Pull-request CI fetches exactly the pull request's commits and runs the second form;
tests/conformance/test_authorship.py runs the first over the history it has.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
AI_TOOL = re.compile(
    r"anthropic|openai|claude|copilot|chatgpt|gemini|codex|cursor(?:\.sh|\s+agent)|devin",
    re.IGNORECASE,
)
#: Commits already on main that name an AI tool, kept because history is never rewritten
#: (no force-push). Each by its full SHA, the pull request that brought it, and why it is
#: here. A new one is never added to pass a check: it is refused before it merges.
KNOWN = {
    "2f6317f87579b40c22de1dd434de0d60ef666492": "#202, 2026-12-03: a documentation link, "
    "merged before the merge robot refused AI authors",
}
FORMAT = "--format=%H%x1f%an <%ae>%x1f%cn <%ce>%x1f%(trailers)%x1e"


def history(*revisions: str) -> list[tuple[str, str]]:
    """(full SHA, the names it carries) for each commit ``git log`` gives for *revisions*."""
    out = subprocess.run(["git", "-C", str(REPO), "log", FORMAT, *revisions],
                         check=True, capture_output=True, text=True).stdout  # fmt: skip
    commits = []
    for record in filter(lambda r: r.strip("\n"), out.split("\x1e")):
        sha, author, committer, trailers = record.strip("\n").split("\x1f")
        names = [author, committer]
        names += [line for line in trailers.splitlines() if re.match(r"(?i)co-authored-by:", line)]
        commits.append((sha, "\n".join(names)))
    return commits


def offending(commits: list[tuple[str, str]]) -> list[str]:
    """Each commit that names an AI tool, other than those KNOWN."""
    return [
        f"{sha}: {names}" for sha, names in commits if AI_TOOL.search(names) and sha not in KNOWN
    ]


def main(argv: list[str] | None = None) -> int:
    """Check the commits asked for; exit 1 when one names an AI tool."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--last", type=int, help="only the last N commits up to SHA")
    parser.add_argument("sha", nargs="?", default="HEAD")
    args = parser.parse_args(argv)
    revisions = [f"--max-count={args.last}", args.sha] if args.last else [args.sha]
    commits = history(*revisions)
    found = offending(commits)
    for line in found:
        print(f"::error title=A commit names an AI tool::{line.splitlines()[0]}")
    print(f"{len(commits)} commit(s) read; {len(found)} name an AI tool")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
