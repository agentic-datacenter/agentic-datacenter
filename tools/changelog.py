"""One file per change, collected into CHANGELOG.md, so that no two pull requests conflict.

Every pull request that users will notice adds one file, ``changes/<short-name>.md``,
holding one paragraph that starts with ``- ``, written as the lines under "Recent
changes" in CHANGELOG.md are. Two pull requests then never edit the same lines, and
merging one never forces the other to be updated and checked again.

    python tools/changelog.py check      # every change file is one entry
    python tools/changelog.py collect    # move them, oldest first, under "Recent changes"

``collect`` is run on a release, or by a maintainer, in a pull request of its own. The
order is the order the files were added on the main branch (git), then by name.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHANGES = "changes"
ANCHOR = "### Recent changes\n\n"
NAME = re.compile(r"[a-z0-9][a-z0-9-]{2,80}\.md")


def entries(repo: Path = REPO) -> list[Path]:
    """The change files, without the folder's README."""
    folder = repo / CHANGES
    return (
        sorted(p for p in folder.glob("*.md") if p.name != "README.md") if folder.is_dir() else []
    )


def problems(path: Path) -> list[str]:
    """What is wrong with one change file, if anything."""
    out = []
    if not NAME.fullmatch(path.name):
        out.append(f"{path.name}: name it <short-name>.md in lower case, digits and dashes")
    text = path.read_text(encoding="utf-8").strip()
    if not text.startswith("- "):
        out.append(f"{path.name}: one entry, starting with '- '")
    if "\n\n" in text or re.search(r"^#", text, re.M) or re.search(r"^- ", text[2:], re.M):
        out.append(f"{path.name}: one paragraph, no heading and no second entry")
    return out


def _added(path: Path, repo: Path) -> str:
    """When the file was added, as git knows it; empty when it is not committed yet."""
    done = subprocess.run(
        ["git", "log", "--diff-filter=A", "--format=%cI", "--", str(path.relative_to(repo))],
        cwd=repo, capture_output=True, text=True, check=False,
    )  # fmt: skip
    dates = done.stdout.split()
    return dates[-1] if dates else ""


def collect(repo: Path = REPO) -> list[str]:
    """Put every change under "Recent changes", newest at the top, and remove the files."""
    found = entries(repo)
    bad = [p for path in found for p in problems(path)]
    if bad:
        raise ValueError("; ".join(bad))
    oldest_first = sorted(found, key=lambda p: (_added(p, repo) or "9", p.name))
    log = repo / "CHANGELOG.md"
    text = log.read_text(encoding="utf-8")
    if ANCHOR not in text:
        raise ValueError(f"CHANGELOG.md has no {ANCHOR.strip()!r}")
    block = "".join(p.read_text(encoding="utf-8").strip() + "\n" for p in reversed(oldest_first))
    log.write_text(text.replace(ANCHOR, ANCHOR + block, 1), encoding="utf-8")
    for path in found:
        path.unlink()
    return [p.name for p in oldest_first]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("action", choices=["check", "collect"])
    args = parser.parse_args(argv)
    if args.action == "check":
        bad = [p for path in entries() for p in problems(path)]
        for line in bad:
            print(line, file=sys.stderr)
        print(f"{len(entries())} change file(s), {len(bad)} problem(s)")
        return 1 if bad else 0
    moved = collect()
    print(f"collected {len(moved)} change file(s) into CHANGELOG.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
