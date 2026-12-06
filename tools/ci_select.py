"""Which tests a pull request needs, from the files it changes (the ``plan`` job of ``pr``).

A pull request that changes only the light paths below (the tools, the documentation,
the workflows, the examples, tests/conformance and the like) cannot change what the
packages do. For it the whole of tests/conformance still runs, as do the other test
files that changed or that name a changed file. The rest of the suite is not run
again: its requirement reports are taken from the run of ``pr`` on the main branch at
the pull request's base commit, if it passed; else everything runs. The main branch
runs every test on every change, so whatever this
choice misses is found there. Everything else runs the whole suite, and so does
anything this tool is not sure of.

Prints ``key=value`` lines for ``$GITHUB_OUTPUT``:

- ``mode``: ``full`` or ``light``;
- ``files``: in light mode, the test files outside tests/conformance to run, by spaces;
- ``parts``: the parts of the suite to run them in, as a JSON list, ``[]`` for none;
- ``baseline``: in light mode, the run on the main branch whose reports stand in.

Only the standard library: it runs before the project is installed.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import os
import re
import subprocess
import sys
import urllib.request
import zipfile
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
#: Paths that cannot change what the packages do. tests/conformance runs whole anyway.
LIGHT_PREFIXES = (
    "docs/", "tools/", "tests/conformance/", "examples/", ".github/", "results/",
    "outreach/", "findings/", "interop/", ".devcontainer/", ".githooks/", "changes/",
)  # fmt: skip
LIGHT_FILES = {"mkdocs.yml", ".gitignore", "tests/durations.json"}
#: The machinery of this choice: a change to it is checked by a whole run.
ALWAYS_FULL = {".github/workflows/pr.yml", "tools/ci_select.py", "tools/traceability.py"}
#: The suite's parts: full mode runs all of them; light mode as many as its files need.
PARTS = 6
#: Seconds of tests (tests/durations.json, the hosted runners' times) a light part holds.
PER_PART = 1500
SHA = re.compile(r"[0-9a-f]{40}")
SAFE_PATH = re.compile(r"[\w./-]+")


def _light(path: str) -> bool:
    if path in ALWAYS_FULL:
        return False
    if path in LIGHT_FILES or path.startswith(LIGHT_PREFIXES):
        return True
    if "/" not in path and path.endswith(".md"):
        return True
    # A test file of its own outside tests/conformance: it is run, being changed.
    return path.startswith("tests/") and Path(path).name.startswith("test_")


#: Names too common to say that a file reads one changed file.
GENERIC = {"__init__.py", "conftest.py", "README.md", "index.md", "LICENSE"}


def _needles(changed: Iterable[str]) -> list[re.Pattern[str]]:
    """How a file that reads or imports a changed file names it.

    Markdown is documentation: code names a page in its text, it does not read one, so a
    page is looked for in the test files only (``docs`` below). A module is named by its
    file or by an import; a data file by its path or its file name.
    """
    found: list[re.Pattern[str]] = []
    for path in changed:
        name, stem = Path(path).name, Path(path).stem
        found.append(re.compile(re.escape(path)))
        if name not in GENERIC:
            found.append(re.compile(rf"(?<![\w.-]){re.escape(name)}\b"))
        if path.endswith(".py") and name not in GENERIC:
            found.append(re.compile(rf"\b(?:import|from)\s+{re.escape(stem)}\b"))
    return found


def _tests(repo: Path) -> list[str]:
    files = [*repo.glob("tests/**/test_*.py"), *repo.glob("packages/*/tests/**/test_*.py")]
    return sorted(
        str(f.relative_to(repo))
        for f in files
        if not str(f.relative_to(repo)).startswith("tests/conformance/")
    )


def _shared(repo: Path) -> list[Path]:
    """Code a test file may use without naming what it reads: helpers and the packages."""
    helpers = [
        f
        for f in repo.glob("tests/**/*.py")
        if not f.name.startswith("test_")
        and not str(f.relative_to(repo)).startswith("tests/conformance/")
    ]
    return [*helpers, repo / "conftest.py", *repo.glob("packages/*/src/**/*.py")]


def plan(changed: Sequence[str], repo: Path = REPO) -> dict[str, object]:
    """The mode, and in light mode the test files outside tests/conformance to run."""
    changed = [c for c in changed if c]
    full: dict[str, object] = {"mode": "full", "files": [], "parts": list(range(1, PARTS + 1))}
    if not changed or not all(_light(c) for c in changed):
        return full
    code = _needles(c for c in changed if not c.endswith(".md"))
    docs = _needles(changed)

    def names(path: Path, needles: list[re.Pattern[str]]) -> bool:
        text = path.read_text(encoding="utf-8", errors="replace")
        return any(n.search(text) for n in needles)

    if any(names(f, code) for f in _shared(repo) if f.is_file()):
        return full
    files = [t for t in _tests(repo) if t in changed or names(repo / t, docs)]
    times = json.loads((repo / "tests/durations.json").read_text(encoding="utf-8"))
    known = sorted(times.values()) or [1]
    median = known[len(known) // 2]
    seconds = sum(times.get(f, median) for f in files)
    count = min(PARTS, math.ceil(seconds / PER_PART)) if files else 0
    return {"mode": "light", "files": files, "parts": list(range(1, count + 1))}


def _changed(base: str) -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD"],
        capture_output=True, text=True, check=True, cwd=REPO,
    )  # fmt: skip
    return out.stdout.split()


def _api(url: str, token: str) -> object:
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}",
    })  # fmt: skip
    with urllib.request.urlopen(request, timeout=30) as answer:  # noqa: S310 - api.github.com
        return json.load(answer)


def baseline(repository: str, token: str, base: str,
             get: Callable[[str, str], object] = _api) -> str:  # fmt: skip
    """The run of ``pr`` on the main branch at *base*, the pull request's base commit.

    Only a run of that very commit that passed and kept all six of the suite's reports
    stands in for the rest of the suite; any other gives none, and the run is whole.
    """
    api = f"https://api.github.com/repos/{repository}/actions"
    runs = get(f"{api}/workflows/pr.yml/runs?branch=main&event=push&status=success"
               f"&head_sha={base}&per_page=5", token)  # fmt: skip
    for run in (runs or {}).get("workflow_runs", []) if isinstance(runs, dict) else []:
        if run.get("head_sha") != base:
            continue
        found = get(f"{api}/runs/{int(run['id'])}/artifacts?per_page=100", token)
        listed = found.get("artifacts", []) if isinstance(found, dict) else []
        names = {a.get("name") for a in listed if isinstance(a, dict) and not a.get("expired")}
        if all(f"requirements-suite-{n}" in names for n in range(1, PARTS + 1)):
            return str(int(run["id"]))
    return ""


def _download(url: str, token: str) -> bytes:
    """An artifact's zip.

    GitHub answers with a redirect to signed storage; the token is for GitHub only, so it
    is not sent on (an unredirected header).
    """
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310 - api.github.com
        return bytes(answer.read())


def times(repository: str, token: str, base: str, out: Path,
          get: Callable[[str, str], object] = _api,
          download: Callable[[str, str], bytes] = _download) -> str:  # fmt: skip
    """Write the test files' times of the run of ``pr`` at *base* into *out*.

    The run at the base commit is the same for every part of one run, so every part shares
    its files out by the same times; and they are the hosted runners' own, taken a run ago,
    so they cannot drift as a committed list does. Each time of a ``junit-*`` report of that
    run replaces the committed one (tools/test_durations.py). Returns the run's id, or ""
    when there is none, and then *out* is left as it is.
    """
    sys.path.insert(0, str(REPO / "tools"))
    import test_durations  # noqa: PLC0415 - the standard library only, as this tool

    api = f"https://api.github.com/repos/{repository}/actions"
    runs = get(f"{api}/workflows/pr.yml/runs?event=push&branch=main&status=completed"
               f"&head_sha={base}&per_page=10", token)  # fmt: skip
    for run in (runs or {}).get("workflow_runs", []) if isinstance(runs, dict) else []:
        if run.get("head_sha") != base or run.get("conclusion") == "cancelled":
            continue
        found = get(f"{api}/runs/{int(run['id'])}/artifacts?per_page=100", token)
        listed = found.get("artifacts", []) if isinstance(found, dict) else []
        reports = [
            a
            for a in listed
            if isinstance(a, dict)
            and not a.get("expired")
            and str(a.get("name", "")).startswith(("junit-suite-", "junit-conformance-"))
        ]
        if not reports:
            continue
        known = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {}
        for artifact in sorted(reports, key=lambda a: str(a["name"])):
            with zipfile.ZipFile(io.BytesIO(download(str(artifact["archive_download_url"]),
                                                     token))) as archive:  # fmt: skip
                for name in sorted(n for n in archive.namelist() if n.endswith(".xml")):
                    report = out.parent / f".junit-{artifact['id']}.xml"
                    report.write_bytes(archive.read(name))
                    try:
                        known.update(test_durations.durations(report))
                    finally:
                        report.unlink()
        out.write_text(json.dumps(dict(sorted(known.items())), indent=1) + "\n",
                       encoding="utf-8")  # fmt: skip
        return str(int(run["id"]))
    return ""


def _list(value: object) -> list[object]:
    return list(value) if isinstance(value, list) else []


def main(argv: Sequence[str] | None = None) -> int:
    """Print the plan of a run of ``pr`` for ``$GITHUB_OUTPUT``.

    With ``--times``, take the test files' times from the run at ``--base`` instead.
    """
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--event", default="")
    parser.add_argument("--base", default="")
    parser.add_argument("--times", type=Path, help="write the times of the run at --base here")
    args = parser.parse_args(argv)
    if args.times:
        run = ""
        if SHA.fullmatch(args.base):
            try:
                run = times(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"], args.base,
                            args.times)  # fmt: skip
            except (KeyError, OSError, ValueError, zipfile.BadZipFile) as exc:
                print(f"no fresh times: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(f"times: {'run ' + run if run else 'the committed ones'}", file=sys.stderr)
        return 0
    if not args.event:
        parser.error("--event is required")
    result = plan(_changed(args.base)) if (
        args.event == "pull_request" and SHA.fullmatch(args.base)
    ) else plan([])  # fmt: skip
    base_run = ""
    if result["mode"] == "light":
        try:
            base_run = baseline(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"], args.base)
        except (KeyError, OSError, ValueError) as exc:
            print(f"no baseline: {type(exc).__name__}: {exc}", file=sys.stderr)
        if not base_run:
            print("no passed run of the main branch at the base commit: a whole run",
                  file=sys.stderr)  # fmt: skip
            result = plan([])
    files = [str(f) for f in _list(result["files"])]
    parts = _list(result["parts"])
    assert all(SAFE_PATH.fullmatch(f) for f in files), files
    print(f"mode={result['mode']}")
    print(f"files={' '.join(files)}")
    print(f"parts={json.dumps(parts)}")
    print(f"baseline={base_run}")
    print(f"{result['mode']}: {len(files)} file(s) outside tests/conformance, "
          f"{len(parts)} part(s)", file=sys.stderr)  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
