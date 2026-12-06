"""Make a system's entry from its registration issue, so registering is all it takes.

    python tools/enroll.py sync [--issue N] [--dry-run]

For each issue labelled ``gate-registration``:

- Open, with the box "List this system by name" ticked, and no entry yet: an entry
  ``docs/bench/participants/<id>.yaml`` is made from the form, and proposed as a pull
  request for a maintainer to merge. The issue is told, once, what happens next.
- Closed, or the box unticked, with an entry: the entry is proposed for removal.
  "Untick it to be taken off", the form says; closing the issue is leaving.
- An entry that exists is otherwise left as it is: from then on it is the system's
  own to change, by pull request (docs/bench/participants/README.md).

Without the box ticked a system is never named: no entry, no page, no result. The
issue's text is read as data, through the GitHub API, and never run.

A system is enrolled in the name of a GitHub repository only by someone who may speak
for it (audit): the repository's owner, a public member of the organization that owns
it, or a person the repository names in ``.github/agentic-datacenter.claim``, one login
per line. A registration never takes over the id, gate or repository of an earlier one
still pending, an author has one pending registration at a time, and a run proposes at
most ``MAX_PROPOSALS`` entries, so the flow cannot be driven to open branches and runs
without end.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import github_api  # noqa: E402
import nosai_run_record  # noqa: E402
import participants  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
ENTRIES = REPO / "docs/bench/participants"
ISSUES = "https://github.com/agentic-datacenter/agentic-datacenter/issues/"
MARK = "<!-- agentic-datacenter:enrolled -->"
#: Entries proposed in one run at most; the rest wait for the next run.
MAX_PROPOSALS = 5
#: A file in a repository naming, one login per line, who may enrol a system in its name.
CLAIM = ".github/agentic-datacenter.claim"
GITHUB_URL = re.compile(
    r"https://github\.com/([A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100})(?:[/#?].*)?"
)
VERSION = re.compile(r"[0-9a-f]{40}|sha256:[0-9a-f]{64}")
REPOSITORY = re.compile(r"(?:https://github\.com/)?([A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100})/?")
CONNECTIONS = {
    "HTTP service": "http_gate",
    "Python package": "package",
    "Command per decision": "command_gate",
    "Offline verification": "offline_verification",
    "Not sure yet": "not_yet",
}
PROVIDES = {"Decisions": "decisions", "Findings": "findings", "Evidence": "evidence",
            "Verification": "verification"}  # fmt: skip
CHECKS = {"Signed mandates": "verifies_mandates", "Signed exact steps": "verifies_actions",
          "Signed readings": "verifies_readings"}  # fmt: skip
#: What a verifier ticks, and the capability of the verification role it is (ADR 0062).
VERIFIES = {"Receipt linkage": "receipt_linkage", "Action binding": "action_binding",
            "Evidence integrity": "evidence_integrity", "Authenticity": "authenticity",
            "Completeness": "completeness", "Contradictory evidence": "contradictory_evidence",
            "Missing evidence": "missing_evidence", "Replay protection": "replay_protection",
            "Outcome assessment": "outcome_assessment",
            "Machine-readable reports": "machine_readable_reports"}  # fmt: skip


def sections(body: str) -> dict[str, str]:
    """The answers of an issue form, by the heading of each field."""
    out: dict[str, str] = {}
    for part in re.split(r"^### ", body or "", flags=re.M)[1:]:
        head, _, rest = part.partition("\n")
        text = rest.strip()
        out[head.strip()] = "" if text == "_No response_" else text
    return out


def _field(form: Mapping[str, str], start: str) -> str:
    return next((v for k, v in form.items() if k.startswith(start) or start in k), "")


def ticked(text: str) -> list[str]:
    """The labels of the ticked boxes of a checkbox field."""
    return [m.group(1).strip() for m in re.finditer(r"^- \[[xX]\] (.+)$", text, re.M)]


def slug(name: str) -> str:
    """The id of a system: its name in lower case with hyphens."""
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", name.lower())).strip("-")[:40]


def consents(issue: Mapping[str, Any]) -> bool:
    """Whether the issue is open with the box for being listed by name ticked."""
    form = sections(str(issue.get("body") or ""))
    return issue.get("state") == "open" and bool(ticked(_field(form, "Listed by name")))


def withdrawn(issue: Mapping[str, Any]) -> bool:
    """Whether the issue says, beyond doubt, that the system is no longer to be named.

    Closed, or the field "Listed by name" there with its box unticked. A registration
    made with an earlier form, which said so in words, is never read as withdrawn.
    """
    if issue.get("state") == "closed":
        return True
    form = sections(str(issue.get("body") or ""))
    return any(k.startswith("Listed by name") for k in form) and not consents(issue)


def clean_name(text: str) -> str:
    """A system's name as the page shows it: text only, never markup (audit P7).

    Every character that is not a letter, a digit, a space or ``. , ' ( ) + & / : -``
    is dropped, so that ``<img src=x onerror=...>`` is words and not a tag.
    """
    kept = re.sub(r"[^\w .,'()+&/:-]|_", " ", text)
    return re.sub(r"\s+", " ", kept).strip(" .,'+&/:-")[:80].strip(" .,'+&/:-")


def _ours(*names: str) -> bool:
    """Whether any of *names* is of this project's owner, however it is spelled (audit P2)."""
    return any(name and nosai_run_record.same_owner(name, nosai_run_record.THIS_PROJECT)
               for name in names)  # fmt: skip


def entry_from(issue: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """The entry the issue's form gives, or None and why not."""
    form = sections(str(issue.get("body") or ""))
    name = clean_name(_field(form, "01 ·"))
    version = _field(form, "02 ·").strip().strip("`")
    if not name or not slug(name) or not participants.NAME.fullmatch(name):
        return None, "the form gives no name"
    if not VERSION.fullmatch(version):
        return None, "the exact version is not a 40-character commit SHA or sha256:<digest>"
    how = _field(form, "03 ·")
    card = re.sub(r"[^a-z0-9_]+", "_", _field(form, "Name on the card").lower()).strip("_")
    entry: dict[str, Any] = {
        "id": slug(name),
        "name": name,
        "gate": card or slug(name).replace("-", "_"),
        "version": version,
        "connection": next((v for k, v in CONNECTIONS.items() if how.startswith(k)), "not_yet"),
        "relation": "independent" if ticked(_field(form, "Independent gate")) else "not_stated",
        "provides": [
            v
            for k, v in PROVIDES.items()
            if any(t.startswith(k) for t in ticked(_field(form, "What does your")))
        ],  # fmt: skip
        "capabilities": {
            v: "uses"
            for k, v in CHECKS.items()
            if any(t.startswith(k) for t in ticked(_field(form, "What it checks")))
        },  # fmt: skip
        "enrolled": {
            "issue": f"{ISSUES}{issue['number']}",
            "date": str(issue.get("created_at", ""))[:10],
            "listing_consent": True,
        },
        "results": [],
        "findings": [],
    }
    url = _field(form, "Project URL").strip()
    if url.startswith("https://"):
        entry["project_url"] = url
    runs = REPOSITORY.fullmatch(_field(form, "Repository that runs").strip())
    if runs:
        entry["ci"] = {"repository": runs.group(1), "workflow": "agentic-datacenter.yml"}
    for tick in ticked(_field(form, "What it verifies")):
        found = next((v for k, v in VERIFIES.items() if tick.startswith(k)), None)
        if found:
            # Declared by the system; not integrated, measured or verified by anyone yet.
            entry["capabilities"][found] = {"declared": "native", "integrated": "not_tested",
                                            "measured": "not_tested"}  # fmt: skip
    if entry["connection"] == "offline_verification" and "verification" not in entry["provides"]:
        entry["provides"].append("verification")
    if "ci" in entry and (entry["connection"] == "offline_verification"
                          or set(entry["provides"]) == {"verification"}):  # fmt: skip
        # A verifier copies the verifier workflow, under its own name (ADR 0062).
        entry["ci"]["workflow"] = "agentic-datacenter-verifier.yml"
    if not entry["capabilities"]:
        del entry["capabilities"]
    try:
        # A name of this project's owner, however spelled, is never independent (audit P2).
        ours = _ours(name, entry["id"], entry.get("project_url", ""),
                     str((entry.get("ci") or {}).get("repository", "")))  # fmt: skip
    except ValueError as exc:
        return None, f"{exc}; a maintainer enrolls it by hand"
    if ours:
        entry["relation"] = "benchmark_authors"
    if not participants.GATE.fullmatch(str(entry["gate"])):
        return None, "the name on the card is not an identifier; a maintainer picks another"
    if entry["gate"] in participants.built_in_gates(entry["relation"]):
        return None, f"the name on the card, {entry['gate']}, is a gate of this project's"
    return entry, ""


def existing(entries: Path = ENTRIES) -> dict[str, tuple[Path, dict[str, Any]]]:
    """The entries there are, by the issue they were made from."""
    out = {}
    for path in sorted(entries.glob("*.yaml")):
        entry = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        out[str(entry.get("enrolled", {}).get("issue", ""))] = (path, entry)
    return out


def _owner_note(entry: Mapping[str, Any], issue: Mapping[str, Any]) -> str:
    """A note for the maintainer when the repository named for runs is not the registrant's."""
    ci = entry.get("ci")
    author = str((issue.get("user") or {}).get("login", ""))
    if not isinstance(ci, Mapping) or not author:
        return ""
    owner = str(ci.get("repository", "")).split("/")[0]
    if owner.lower() == author.lower():
        return ""
    where = ci["repository"]
    return (f"\n\n**Check before merging:** the repository named for its runs, `{where}`,"
            f" is owned by `{owner}`, not by the registrant `{author}`. Its results and seals"
            " would be read from there.")  # fmt: skip


def author_of(issue: Mapping[str, Any]) -> str:
    """The login of who opened the registration; empty if it is not known."""
    user = issue.get("user") or issue.get("author") or {}
    return str(user.get("login", "")) if isinstance(user, Mapping) else ""


def _claimed(author: str, repository: str) -> bool:
    """Whether *author* is a public member of the repository's owner, or named in its claim."""
    import base64  # noqa: PLC0415
    import urllib.error  # noqa: PLC0415

    owner = repository.split("/")[0]
    try:
        github_api.request("GET", f"/orgs/{owner}/public_members/{author}")
        return True
    except (urllib.error.HTTPError, urllib.error.URLError, OSError):
        pass
    try:
        found = github_api.get(f"/repos/{repository}/contents/{CLAIM}")
        text = base64.b64decode(str((found or {}).get("content", ""))).decode("utf-8", "replace")
    except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError):
        return False
    names = {line.split("#")[0].strip().lstrip("@").lower() for line in text.splitlines()}
    return author.lower() in names


def repositories(entry: Mapping[str, Any]) -> list[str]:
    """The GitHub repositories an entry is made in the name of: its runs' and its project's."""
    found = [str((entry.get("ci") or {}).get("repository", ""))]
    url = GITHUB_URL.fullmatch(str(entry.get("project_url", "")))
    if url:
        found.append(url.group(1))
    return list(dict.fromkeys(r for r in found if r))


def not_theirs(entry: Mapping[str, Any], author: str) -> list[str]:
    """The repositories *author* may not enrol the entry in the name of (audit)."""
    return [
        r
        for r in repositories(entry)
        if r.split("/")[0].casefold() != author.casefold() and not _claimed(author, r)
    ]


def render(entry: Mapping[str, Any]) -> str:
    """The text of an entry made from a registration."""
    head = (f"# Made from the registration {entry['enrolled']['issue']} by tools/enroll.py.\n"
            "# It is the system's own to change from here, by pull request.\n")  # fmt: skip
    return head + yaml.safe_dump(dict(entry), sort_keys=False, allow_unicode=True)


def write(entry: Mapping[str, Any], path: Path) -> None:
    """Write an entry made from a registration."""
    path.write_text(render(entry), encoding="utf-8")


def _existing_proposal(entry_id: str, text: str) -> str | None:
    """Return the URL of an open proposal on main that already has this exact entry."""
    import base64  # noqa: PLC0415
    import urllib.error  # noqa: PLC0415

    branch = f"enroll/{entry_id}"
    owner = github_api.REPOSITORY.split("/")[0]
    try:
        pulls = github_api.get(
            f"/repos/{github_api.REPOSITORY}/pulls?state=open&head={owner}:{branch}&base=main"
        )
        if not pulls:
            return None
        found = github_api.get(f"/repos/{github_api.REPOSITORY}/contents/docs/bench/participants/"
                               f"{entry_id}.yaml?ref={branch}")  # fmt: skip
        held = base64.b64decode(str((found or {}).get("content", ""))).decode("utf-8")
    except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError):
        return None
    number = pulls[0].get("number")
    if held != text or type(number) is not int or number < 1:
        return None
    return f"https://github.com/{github_api.REPOSITORY}/pull/{number}"


def _page(repo: Path) -> None:
    import subprocess

    subprocess.run([sys.executable, str(repo / "tools/participants.py")], check=True, cwd=repo)  # noqa: S603


def _told(number: int) -> bool:
    comments = github_api.get(
        f"/repos/{github_api.REPOSITORY}/issues/{number}/comments?per_page=100"
    )
    return any(MARK in str(c.get("body", "")) for c in comments or [])


def first_message(entry: Mapping[str, Any], pull: str) -> str:
    """What a registration is told once its entry is proposed: the next step for its role."""
    listed = (f"Thank you for registering. Your entry is made from this issue and proposed in "
              f"{pull}; a maintainer merges it, and then {entry['name']} is listed on the "
              "[page of enrolled systems](https://agentic-datacenter.github.io/"
              "agentic-datacenter/bench/participants/).")  # fmt: skip
    leave = 'Untick "Listed by name" or close this issue to be taken off.'
    brings = set(entry.get("provides") or [])
    if entry.get("connection") == "offline_verification" or (brings and brings <= {"verification"}):
        return f"""{MARK}
{listed}

Your system checks evidence; it needs no gate and no live service. **Next, and all there is to do:** copy [`examples/ci/agentic-datacenter-verifier.yml`](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/ci/agentic-datacenter-verifier.yml) into `.github/workflows/` of your repository and set `ADC_VERIFIER` to the command that answers one case: it is given the path of an evidence bundle and prints a verdict, or your own outcome word, as JSON ([how](https://agentic-datacenter.github.io/agentic-datacenter/guides/verify-evidence/)). As given it runs a starter verifier, so it is green before you change anything.

Every Monday it runs the week's new cases; on the first of each month, the frozen pack `verification-v1`. If this issue names the repository that runs it, that monthly result is read from your run's attested files, checked again here and added to your entry, in the verification section. A verifier is never ranked by a gate's figures. {leave}"""  # noqa: E501
    return f"""{MARK}
{listed}

**Next, and all there is to do:** copy [`examples/ci/agentic-datacenter.yml`](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/ci/agentic-datacenter.yml) into `.github/workflows/` of your repository and set `ADC_GATE` to the command that runs your gate (or its URL). The first run says, in your gate's own words, if it does not answer. Name the results `{entry["gate"]}` with `ADC_NAME`, or change `gate` in your entry.

Every month that workflow makes a result to report; if this issue names the repository that runs it, the result is read from that run's attested files, checked again here and added to your entry without you doing anything. {leave}"""  # noqa: E501


def _tell(number: int, entry: Mapping[str, Any], pull: str) -> None:
    body = first_message(entry, pull)
    github_api.request("POST", f"/repos/{github_api.REPOSITORY}/issues/{number}/comments",
                       {"body": body})  # fmt: skip


def sync(
    issues: Sequence[Mapping[str, Any]],
    repo: Path = REPO,
    dry_run: bool = False,
    only: int | None = None,
) -> list[str]:
    """Propose what the issues ask for; return what was proposed.

    Every registration is read, oldest first, so that an earlier one still pending keeps
    its id, gate and repository; with *only*, only that issue is acted on.
    """
    done = []
    have = existing(repo / "docs/bench/participants")
    taken = {entry.get("id") for _, entry in have.values()}
    # A gate or a repository of runs is one system's (audit P1).
    gates = {str(entry.get("gate")) for _, entry in have.values()}
    runs_in = {str((entry.get("ci") or {}).get("repository", "")).casefold()
               for _, entry in have.values() if isinstance(entry.get("ci"), Mapping)}  # fmt: skip
    #: What a pending registration asks for, by the issue that asked first.
    pending: dict[str, int] = {}
    waiting_by: dict[str, int] = {}
    proposed = 0
    for issue in sorted(issues, key=lambda i: int(i["number"])):
        number = int(issue["number"])
        acting = only is None or number == only
        key = f"{ISSUES}{number}"
        if key in have and withdrawn(issue):
            if not acting:
                continue
            path, entry = have[key]
            path.unlink()
            _page(repo)
            pull = github_api.propose(
                repo, f"enroll/{entry['id']}",
                ["docs/bench/participants", "docs/bench/participants.md"],
                f"Take {entry['name']} off the page of enrolled systems, as its registration asks",
                f"Its registration, {key}, is closed or no longer asks to be listed by name.",
                dry_run,
            )  # fmt: skip
            done.append(f"remove {entry['id']}: {pull}")
            continue
        if key in have or not consents(issue):
            continue
        made, why = entry_from(issue)

        def say(text: str, acting: bool = acting, number: int = number) -> None:
            if acting:
                print(f"#{number}: {text}")

        if made is None:
            say(f"no entry yet: {why}")
            continue
        ci = str((made.get("ci") or {}).get("repository", "")).casefold()
        if made["id"] in taken:
            say(f"the id {made['id']} is taken; a maintainer picks another")
            continue
        if made["gate"] in gates:
            say(f"the gate {made['gate']} is another system's; a maintainer picks another")
            continue
        if ci and ci in runs_in:
            say(f"the repository {ci} runs another system's results; a maintainer checks it")
            continue
        asks = [f"id:{made['id']}", f"gate:{made['gate']}", *([f"ci:{ci}"] if ci else [])]
        first = next((pending[a] for a in asks if a in pending), None)
        if first is not None:
            say(f"the pending registration #{first} asks for the same id, gate or repository;"
                " it is not taken over, and a maintainer picks another")  # fmt: skip
            continue
        author = author_of(issue)
        if not author:
            say("no entry: who registered it is not known")
            continue
        if author.casefold() in waiting_by:
            say(f"{author} already has a registration pending, "
                f"#{waiting_by[author.casefold()]}; one at a time")  # fmt: skip
            continue
        foreign = not_theirs(made, author)
        if foreign:
            say(f"no entry: {author} is not the owner of {', '.join(foreign)}, a public member "
                f"of its organization, or named in its {CLAIM}; add the claim and edit the "
                "issue to try again")  # fmt: skip
            continue
        for a in asks:
            pending[a] = number
        waiting_by[author.casefold()] = number
        if not acting:
            continue
        pull = _existing_proposal(str(made["id"]), render(made))
        if pull:
            # Do not re-push an unchanged branch, but recover a missing registration reply.
            say(f"the entry {made['id']} is proposed already, as it is")
            if not dry_run and not _told(number):
                _tell(number, made, pull)
            continue
        if proposed >= MAX_PROPOSALS:
            say(f"{MAX_PROPOSALS} entries proposed in this run; the rest wait for the next")
            continue
        proposed += 1
        write(made, repo / "docs/bench/participants" / f"{made['id']}.yaml")
        _page(repo)
        pull = github_api.propose(
            repo, f"enroll/{made['id']}", ["docs/bench/participants",
                                             "docs/bench/participants.md"],
            f"Enroll {made['name']}, from its registration",
            f"Made by `tools/enroll.py` from {key}, where the system asked to be listed by name."
            " Every field is from the form; nothing else is said of the system."
            + _owner_note(made, issue),
            dry_run,
        )  # fmt: skip
        done.append(f"enroll {made['id']}: {pull}")
        # Told only of a pull request that exists, never of a link to open one by hand.
        opened = bool(pull) and "/compare/" not in str(pull)
        if opened and not dry_run and not _told(number):
            _tell(number, made, pull)
    return done


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    actions = parser.add_subparsers(dest="action", required=True)
    one = actions.add_parser("sync")
    one.add_argument("--issue", type=int, help="Only this issue (default: every registration).")
    one.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    base = f"/repos/{github_api.REPOSITORY}/issues"
    if args.issue:
        one = github_api.get(f"{base}/{args.issue}")
        if "gate-registration" not in {label["name"] for label in one.get("labels", [])}:
            print(f"#{args.issue} is not a registration")
            return 0
    # Every registration, so that an earlier one still pending keeps what it asked for.
    issues = []
    for page in range(1, 11):
        batch = github_api.get(
            f"{base}?labels=gate-registration&state=all&per_page=100&page={page}"
        )
        issues += batch or []
        if len(batch or []) < 100:
            break
    found = [i for i in issues if "pull_request" not in i]
    for line in sync(found, dry_run=args.dry_run, only=args.issue):
        print(line)
    # A proposal GitHub refused fails the job, with the link to open it by hand.
    return 1 if github_api.refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
