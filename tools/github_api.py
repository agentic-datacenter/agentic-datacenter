"""The few GitHub calls the automated flows make, and how they propose a change.

A flow never writes to the main branch. It proposes a change as a pull request from a
branch of its own (``enroll/<id>``, ``results/<id>-<run>``), starts the required checks
on it (a pull request opened with the job's token starts none by itself), and leaves
the merge to a maintainer. What it reads of a participant is data, never run.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import Any

API = "https://api.github.com"
REPOSITORY = os.environ.get("GITHUB_REPOSITORY", "agentic-datacenter/agentic-datacenter")
#: Read at most this much of anything fetched: what a participant made is not ours.
MAX_BYTES = 64 * 1024 * 1024
BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")


def _token() -> str:
    return os.environ.get("ADC_SEALS_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""


def request(method: str, url: str, body: Any = None) -> bytes:
    """One call to the GitHub API; *url* may be a path such as ``/repos/...``."""
    if url.startswith("/"):
        url = API + url
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "agentic-datacenter"}
    if _token():
        headers["Authorization"] = f"Bearer {_token()}"
    data = None if body is None else json.dumps(body).encode()
    if data is not None:
        headers["Content-Type"] = "application/json"
    call = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(call, timeout=60) as response:  # noqa: S310 - https only
        return bytes(response.read(MAX_BYTES + 1))


def get(url: str) -> Any:
    """GET and parse JSON."""
    return json.loads(request("GET", url) or b"null")


def _git(*args: str, cwd: Path) -> str:
    command = ["git", *args]  # a fixed program; the arguments are made here
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603
    return done.stdout


def propose(
    repo: Path, branch: str, paths: Sequence[str], title: str, body: str, dry_run: bool = False
) -> str | None:
    """Commit *paths* to *branch* from main and open (or update) its pull request.

    Return the pull request's URL, or None when the change is already on main.
    """
    if not re.fullmatch(r"(enroll|results)/[a-z0-9][a-z0-9-]{0,60}", branch):
        raise ValueError(f"a proposal is made only on a branch of its own, not {branch!r}")
    if not _git("status", "--porcelain", "--", *paths, cwd=repo).strip():
        return None
    if dry_run:
        print(f"would propose {branch}: {title}")
        return f"(dry run) {branch}"
    name, email = BOT
    _git("checkout", "-q", "-B", branch, cwd=repo)
    _git("add", "-A", "--", *paths, cwd=repo)
    _git("-c", f"user.name={name}", "-c", f"user.email={email}", "commit", "-q", "-m", title,
         cwd=repo)  # fmt: skip
    _git("push", "-q", "--force", "origin", f"HEAD:refs/heads/{branch}", cwd=repo)
    _git("checkout", "-q", "-", cwd=repo)
    owner = REPOSITORY.split("/")[0]
    found = get(f"/repos/{REPOSITORY}/pulls?state=open&head={owner}:{branch}")
    if found:
        url = str(found[0]["html_url"])
    else:
        asked = {"title": title, "head": branch, "base": "main", "body": body}
        made = json.loads(request("POST", f"/repos/{REPOSITORY}/pulls", asked))
        url = str(made["html_url"])
    # A pull request opened with the job's own token starts no workflow; this does.
    try:
        request("POST", f"/repos/{REPOSITORY}/actions/workflows/pr.yml/dispatches",
                {"ref": branch})  # fmt: skip
    except urllib.error.HTTPError as exc:
        print(f"{branch}: the checks could not be started ({exc.code}); start them by hand")
    return url
