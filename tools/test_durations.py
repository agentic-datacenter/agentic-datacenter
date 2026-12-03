"""Write ``tests/durations.json``: how long each test file took, for ``--shard`` (conftest.py).

    uv run pytest -n auto --dist loadfile --junitxml build/junit.xml tests/conformance
    uv run python tools/test_durations.py build/junit.xml

The times only balance the parts of a sharded run; they never decide what runs. A file
not in the list is given the median time and still runs in exactly one part.
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET  # noqa: S405 - our own pytest output
from collections.abc import Sequence
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "tests/durations.json"


def durations(junit: Path, repo: Path = REPO) -> dict[str, int]:
    """Seconds per test file, from a pytest JUnit report, rounded up to a whole second."""
    found: dict[str, float] = {}
    for case in ET.parse(junit).iter("testcase"):  # noqa: S314
        parts = str(case.get("classname") or "").split(".")
        # A class inside the file adds a part: take the longest prefix that is a file.
        for end in range(len(parts), 0, -1):
            path = "/".join(parts[:end]) + ".py"
            if (repo / path).is_file():
                found[path] = found.get(path, 0.0) + float(case.get("time") or 0)
                break
    return {path: int(seconds) + 1 for path, seconds in sorted(found.items())}


def main(argv: Sequence[str] | None = None) -> int:
    """Merge the times of a JUnit report into ``tests/durations.json``."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("junit", type=Path)
    args = parser.parse_args(argv)
    known = json.loads(OUT.read_text(encoding="utf-8")) if OUT.is_file() else {}
    known.update(durations(args.junit))
    known = {p: s for p, s in sorted(known.items()) if (REPO / p).is_file()}
    OUT.write_text(json.dumps(known, indent=1) + "\n", encoding="utf-8")
    print(f"written: {OUT} ({len(known)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
