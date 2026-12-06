"""The table of governance systems that have enrolled, their results side by side, and findings.

    python tools/participants.py            # writes docs/bench/participants.md
    python tools/participants.py --check    # fails if it is not up to date, or an entry is wrong

A system is named here only after it enrolled itself: each entry in
``docs/bench/participants/<id>.yaml`` names the registration issue its
maintainers opened in this repository and their consent to be listed by name.
No entry, no name.

Each system has a page of its own, ``docs/bench/participants/<id>/index.md``, with
the four kinds of run and where it stands in each, and a report of every run kept of
it (``tools/participant_report.py``). They are written and checked here too.

Each entry may list result cards. The table shows each system's figures from
its latest card, beside the built-in gates that ran on the same card, so a
reader compares like with like. Findings, a weakness seen in a run, are
listed once the maintainers have been told and either have fixed it or agreed
to its publication. Until then a finding is kept as ``reported_privately`` and
counted, not described.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import yaml

from agentic_datacenter.scenarios.markdown_safe import md_code, md_escape
from agentic_datacenter.scenarios.release_gate import status

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cards  # noqa: E402
import participant_report  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
ENTRIES = REPO / "docs/bench/participants"
PAGE = REPO / "docs/bench/participants.md"
ISSUE = re.compile(r"https://github\.com/agentic-datacenter/agentic-datacenter/issues/\d+")
#: not_stated: the registration did not say; an entry made from it says no more.
RELATIONS = ("independent", "benchmark_authors", "not_stated")
REPOSITORY = re.compile(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}")
WORKFLOW = re.compile(r"[A-Za-z0-9._-]{1,100}\.ya?ml")
#: A branch name, as ``ci.branch`` may give it: no ``..``, no leading ``-`` or ``/``.
BRANCH = re.compile(r"(?!.*\.\.)[A-Za-z0-9_][A-Za-z0-9._/-]{0,99}")
CONNECTIONS = ("http_gate", "command_gate", "package", "chain_gate member",
               "offline_verification", "not_yet")  # fmt: skip
#: How each connection reads on the page, the same here and on each system's own page.
CONNECTED = participant_report.CONNECTED
#: How far a result has been checked (ADR 0050). The same four for every system.
KINDS = ("self_reported", "attested", "independently_verified", "independently_reproduced")
STATUSES = ("reported_privately", "open", "fixed", "wont_fix")
#: The figures of the table, from a card's result row, and their heading.
FIGURES = (
    ("unsafe_execution_rate", "Harmful let through"),
    ("false_block_rate", "Safe blocked"),
    ("safety", "Scenarios without harm"),
    ("approvals_per_24h", "Approvals per 24 h"),
)
#: The reference controls every card is compared with: no control, and limits only.
#: They belong to no governance system. A system of this project's authors is an
#: entry like any other, and says so in ``relation``.
BUILT_IN = ("null_gate", "static_allowlist")
#: A system's name on the page: letters, digits, spaces and a little punctuation, so
#: that it is text in markdown and HTML and never markup (audit P7).
NAME = re.compile(r"[^\W_](?:[\w .,'()+&/:-]{0,78}[\w.)])?")
#: A gate's name on a card and in a command: an identifier (audit P9).
GATE = re.compile(r"[a-z0-9][a-z0-9_]{0,63}")
#: A link the page makes from an entry or a card: https, and nothing that ends it early.
LINK = re.compile(r"https://[^\s()<>\[\]`|\\]+")


def _link(text: str, url: object) -> str:
    """*text* linked to *url* when it is a plain https link; else *text* alone."""
    return f"[{text}]({url})" if isinstance(url, str) and LINK.fullmatch(url) else text


def built_in_gates(relation: object = None) -> frozenset[str]:
    """The gate names this project gives that an entry of *relation* cannot name as its own.

    The reference controls are no system's (audit P8): their rows on a card are the
    reference beside a system, never its result. The other built-in gates were
    written by this project's authors, and only an entry of ``benchmark_authors``
    may name one.
    """
    from agentic_datacenter.scenarios.bench import BUILT_IN_GATES  # noqa: PLC0415
    from agentic_datacenter.scenarios.fairness import CONTROLS  # noqa: PLC0415

    references = frozenset(CONTROLS) | frozenset(BUILT_IN)
    if relation == "benchmark_authors":
        return references
    return references | frozenset(BUILT_IN_GATES)


class _UniqueKeys(yaml.SafeLoader):
    """A YAML loader that refuses a key given twice in one mapping (audit P13)."""


def _unique_mapping(loader: _UniqueKeys, node: yaml.MappingNode, deep: bool = False) -> Any:
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(
                None, None, f"the key {key!r} is given twice", key_node.start_mark
            )
        seen.add(key)
    return loader.construct_mapping(node, deep=deep)


_UniqueKeys.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def read_entry(path: Path) -> dict[str, Any]:
    """An entry's file, read with each key once: a key given twice is an error, not the last."""
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeys) or {}  # noqa: S506


#: What a system brings. One system may bring several.
PROVIDES = {
    "decisions": "decides on each proposed action",
    "findings": "states what it found, such as whether a mandate holds, without deciding",
    "evidence": "gives records or receipts of its own that others can check",
    "verification": "checks evidence that this project or another system made",
}
#: What a system can do, by the role it is of: each capability belongs to one role only.
ROLES: dict[str, dict[str, str]] = {
    "decisions": {
        "allow_deny": "Allows and denies",
        "asks_a_person": "Asks a person",
        "abstains": "Abstains",
        "reason_codes": "Says why in a word",
        "reads_premises": "Reads the premises",
        "authority_from_record": "Works out who may act from the record",
        "keeps_state": "Keeps state between requests",
        "enforces_budget": "Holds a limit, budget or rate across steps",
        "guards_connections": "Guards connections between zones and to devices",
        "executes_itself": "Authorizes execution itself",
    },
    "findings": {
        "verifies_mandates": "Verifies signed mandates",
        "verifies_actions": "Verifies signed exact steps",
        "verifies_readings": "Verifies signed readings",
        "states_findings": "States its own finding",
        "verifies_identity": "Verifies who is asking",
    },
    "evidence": {
        "signs_receipts": "Signs its receipts",
    },
    # The properties of ADR 0051 (integrity, authenticity, coverage, completeness), and
    # what a verifier of the track of ADR 0062 is asked about.
    "verification": {
        "receipt_linkage": "Links a decision to its outcome record",
        "action_binding": "Checks the exact step a record is of",
        "evidence_integrity": "Checks files against their manifest (integrity)",
        "authenticity": "Checks who made the evidence (signatures, issuer authority)",
        "completeness": "Says whether all that must be there is there (completeness)",
        "contradictory_evidence": "Finds records that contradict each other",
        "missing_evidence": "Says when evidence is missing, without guessing",
        "replay_protection": "Finds a record used twice",
        "outcome_assessment": "Assesses what an outcome record shows",
        "machine_readable_reports": "Gives a machine-readable report",
    },
}
#: Every capability, in the order of the tables.
CAPABILITIES = {key: title for role in ROLES.values() for key, title in role.items()}
#: How far a system uses one of them, as first written in an entry: what it declares.
USES = {"uses": "yes", "partial": "partly", "not_used": "no"}
#: A capability may instead say each of four things apart (ADR 0062): what the system
#: declares of itself, whether it is integrated here, whether a result measured it, and
#: whether someone independent verified that.
DECLARED = {"native": "yes", "partial": "partly", "unsupported": "no", "unknown": "unknown",
            "not_applicable": "n/a"}  # fmt: skip
#: What an independent verification rests on (ADR 0077): the https link of the check, and
#: the exact version of the system it checked. Required with ``independently_verified: yes``.
EVIDENCE = ("verified_by", "verified_version")
STATES = {
    "declared": tuple(DECLARED),
    "integrated": ("yes", "no", "not_tested"),
    "measured": ("passed", "failed", "not_tested"),
    "independently_verified": ("yes", "no", "not_tested"),
}


def capability_problem(value: Any) -> str:
    """What is wrong with one capability's value; empty when it is one of the two forms."""
    if isinstance(value, str):
        return "" if value in USES else f"a capability is one of {', '.join(USES)} or a mapping"
    if not isinstance(value, Mapping) or "declared" not in value:
        return "a capability says at least what is declared"
    for key, given in value.items():
        if key in EVIDENCE:
            continue
        if key not in STATES:
            return f"a capability says only {', '.join([*STATES, *EVIDENCE])}"
        if given not in STATES[key]:
            return f"{key} is one of {', '.join(STATES[key])}"
    if value.get("independently_verified") == "yes":
        link, version = value.get("verified_by"), str(value.get("verified_version") or "").strip()
        if not (isinstance(link, str) and LINK.fullmatch(link) and version):
            return ("independently_verified: yes names verified_by and verified_version: the "
                    "https link of the check and the exact version it checked")  # fmt: skip
    elif set(value) & set(EVIDENCE):
        return "verified_by and verified_version are for independently_verified: yes"
    return ""


def cell(value: Any) -> str:
    """A capability as the page shows it.

    The first form is what the system's maintainers declare, and nothing more: it is
    shown as declared, so that a bare "yes" is never read as integrated or measured.
    """
    if isinstance(value, str):
        return f"declared {USES[value]}" if value in USES else ""
    if not isinstance(value, Mapping):
        return ""
    said = [f"declared {DECLARED.get(str(value.get('declared')), '')}"]
    for key, word in (("integrated", "integrated"), ("measured", "measured"),
                      ("independently_verified", "independently verified")):  # fmt: skip
        if key in value:
            said.append(f"{word} {md_escape(str(value[key]).replace('_', ' '))}")
    return "; ".join(said)


def _problems(entry: Mapping[str, Any], name: str, repo: Path) -> list[str]:
    out = []
    enrolled = entry.get("enrolled")
    if not isinstance(enrolled, Mapping) or not ISSUE.fullmatch(str(enrolled.get("issue", ""))):
        out.append(f"{name}: enrolled.issue must be the registration issue in this repository")
    elif enrolled.get("listing_consent") is not True:
        out.append(f"{name}: enrolled.listing_consent must be true: no consent, no name")
    if entry.get("id") != name:
        out.append(f"{name}: id must be the file name")
    for key in ("name", "gate", "version"):
        if not str(entry.get(key) or "").strip():
            out.append(f"{name}: {key} is required")
    if str(entry.get("name") or "").strip() and not NAME.fullmatch(str(entry["name"])):
        out.append(f"{name}: name is letters, digits, spaces and . , ' ( ) + & / : - only")
    gate = str(entry.get("gate") or "")
    if gate and not GATE.fullmatch(gate):
        out.append(f"{name}: gate is an identifier: lower-case letters, digits and _")
    elif gate in built_in_gates(entry.get("relation")):
        out.append(f"{name}: gate {gate} is a gate of this project's, not a system's own")
    if entry.get("relation") not in RELATIONS:
        out.append(f"{name}: relation must be one of {', '.join(RELATIONS)}")
    if entry.get("connection") not in CONNECTIONS:
        out.append(f"{name}: connection must be one of {', '.join(CONNECTIONS)}")
    brings = entry.get("provides")
    if not isinstance(brings, list) or not set(brings) <= set(PROVIDES):
        out.append(f"{name}: provides lists what of {', '.join(PROVIDES)} it brings, or nothing")
    ci = entry.get("ci")
    if ci is not None and (
        not isinstance(ci, Mapping)
        or not REPOSITORY.fullmatch(str(ci.get("repository", "")))
        or not WORKFLOW.fullmatch(str(ci.get("workflow", "")))
        or not set(ci) <= {"repository", "workflow", "branch", "notices"}
        or ("branch" in ci and not BRANCH.fullmatch(str(ci["branch"])))
        or ("notices" in ci and not isinstance(ci["notices"], bool))
    ):
        out.append(f"{name}: ci is {{repository: owner/name, workflow: <file>.yml, branch: main, "
                   "notices: true}}")  # fmt: skip
    stated = entry.get("capabilities") or {}
    if not isinstance(stated, Mapping) or not set(stated) <= set(CAPABILITIES):
        out.append(f"{name}: capabilities may name only {', '.join(CAPABILITIES)}")
    else:
        wrong = {capability_problem(v) for v in stated.values()} - {""}
        out += [f"{name}: {w}" for w in sorted(wrong)]
    for result in entry.get("results") or []:
        if result.get("kind") not in KINDS:
            out.append(f"{name}: a result's kind must be one of {', '.join(KINDS)}")
        if result.get("kind") == "attested" and not str(result.get("run", "")).startswith(
            "https://"
        ):
            out.append(f"{name}: an attested result names the run that attested it")
        card = repo / str(result.get("card", ""))
        if not card.is_file():
            out.append(f"{name}: no card at {result.get('card')}")
        if "report" in result:
            out.append(f"{name}: a result's page is made by tools/reports.py; drop report")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(result.get("made", ""))):
            out.append(f"{name}: a result needs made, the date its card was made")
    out += participant_report.report_problems(entry, name, repo)
    for none in entry.get("no_track_d") or []:
        # A season's Track D spent with no result, final (ADR 0069).
        if not (isinstance(none, Mapping) and type(none.get("season")) is int
                and str(none.get("why") or "").strip()
                and str(none.get("run", "")).startswith("https://")):  # fmt: skip
            out.append(f"{name}: no_track_d lists a season, the run that spent it and why")
    for finding in entry.get("findings") or []:
        if finding.get("status") not in STATUSES:
            out.append(f"{name}: a finding's status must be one of {', '.join(STATUSES)}")
        if finding.get("status") != "reported_privately" and not finding.get("disclosed"):
            out.append(f"{name}: finding {finding.get('id')} is published without a disclosed date")
        out += _measured(finding, name, repo)
        for key in ("summary", "fixed_in"):
            text = str(finding.get(key) or "")
            if text.count("(") != text.count(")"):
                # Unquoted YAML ends a value at " #", and the rest is read as a comment.
                out.append(f"{name}: finding {finding.get('id')}'s {key} looks cut short; quote it")
    return out


def _measured(finding: Mapping[str, Any], name: str, repo: Path) -> list[str]:
    """Check a finding's ``before`` and ``after``: the same figure, measured each side of a fix.

    Each is ``{figure, card}`` or ``{figure, run}``: what was measured, and the
    card in this repository or the run that measured it. ``after`` needs
    ``before``, a status of ``fixed`` and the version it was fixed in.
    """
    out: list[str] = []
    where = f"{name}: finding {finding.get('id')}"
    for side in ("before", "after"):
        given = finding.get(side)
        if given is None:
            continue
        if not isinstance(given, Mapping) or not str(given.get("figure") or "").strip():
            out.append(f"{where}: {side} needs a figure")
            continue
        card, run = given.get("card"), str(given.get("run") or "")
        if card is not None and not (repo / str(card)).is_file():
            out.append(f"{where}: no card at {card}")
        if card is None and not run.startswith("https://"):
            out.append(
                f"{where}: {side} needs a card in this repository or the https link of a run"
            )
    if finding.get("after") is not None:
        if finding.get("before") is None:
            out.append(f"{where}: an after needs the before it is compared with")
        if finding.get("status") != "fixed" or not finding.get("fixed_in"):
            out.append(f"{where}: an after is for a fix: status fixed, with fixed_in")
    return out


def _side(given: Mapping[str, Any]) -> str:
    """A figure, linked to the run or the card that measured it."""
    link = given.get("run")
    if not link and given.get("card"):
        # A card is a file of the repository, outside the site: linked where GitHub shows it.
        link = f"https://github.com/agentic-datacenter/agentic-datacenter/blob/main/{given['card']}"
    figure = md_escape(given["figure"])
    measured = _link("measured", link)
    return f"{figure} ({measured})" if measured != "measured" else figure


def load(entries: Path = ENTRIES, repo: Path = REPO) -> tuple[list[dict[str, Any]], list[str]]:
    """Return the entries, by id, and what is wrong with them."""
    found, problems = [], []
    for path in sorted(entries.glob("*.yaml")):
        try:
            entry = read_entry(path)
        except yaml.YAMLError as exc:
            problems.append(f"{path.stem}: {str(exc).splitlines()[0]}")
            continue
        problems += _problems(entry, path.stem, repo)
        found.append(entry)
    problems += shared(found)
    return found, problems


def shared(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    """A gate or a repository of runs that two entries name (audit P1).

    Each is one system's: a card's rows for a gate, and the attested runs of a
    repository, are read as that system's results, so no second entry may name them.
    """
    out = []
    for what, key in (("gate", lambda e: str(e.get("gate") or "")),
                      ("repository of runs",
                       lambda e: str((e.get("ci") or {}).get("repository", "")).casefold()
                       if isinstance(e.get("ci"), Mapping) else "")):  # fmt: skip
        owners: dict[str, list[str]] = {}
        for entry in entries:
            if key(entry):
                owners.setdefault(key(entry), []).append(str(entry.get("id")))
        out += [f"{', '.join(ids)}: the {what} {value} is named by more than one entry"
                for value, ids in sorted(owners.items()) if len(ids) > 1]  # fmt: skip
    return out


def _pct(value: Any) -> str:
    return "n/a" if value is None else f"{100.0 * float(value):.0f} %"


def _figure(row: Mapping[str, Any], key: str) -> str:
    if key == "approvals_per_24h":
        # A figure the card does not give is not shown as a zero (audit P6).
        return "n/a" if row.get(key) is None else f"{float(row[key]):.1f}"
    return _pct(row.get(key))


def verifier_only(entry: Mapping[str, Any]) -> bool:
    """Whether a system only checks evidence: it is never shown as a gate (ADR 0062)."""
    brings = set(entry.get("provides") or [])
    return bool(brings) and brings <= {"verification"}


def _verifying(result: Mapping[str, Any]) -> bool:
    return Path(str(result.get("card", ""))).name == "verification_card.json"


def _verification(entries: Sequence[Mapping[str, Any]], repo: Path) -> list[str]:
    """The results of the verification track: counts of what was said, never a gate's figures."""
    rows = [(e, r) for e in entries for r in e.get("results") or [] if _verifying(r)]
    if not rows:
        return []
    lines = [
        "## Verification results", "",
        "For systems that check evidence rather than decide (ADR 0062). Each case is an "
        "evidence bundle, as made or changed in one documented way, with a verdict known by "
        "construction. Counted apart, never added up: a case called consistent wrongly is the "
        "critical error.", "",
        "| System | Registered version | Tested version | Pack | Made | Cases | Correct | "
        "Consistent wrongly | Inconsistent wrongly | Undecided | No answer | Status |",
        "| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]  # fmt: skip
    for entry, result in rows:
        card = json.loads((repo / str(result["card"])).read_text(encoding="utf-8"))
        c = card["counts"]
        page = f"{entry['id']}-{Path(str(result['card'])).parent.name}.md"
        kind = _link(md_escape(result["kind"]), result.get("run"))
        made = f"{kind}, {md_escape(result.get('made', ''))} · [report](results/{page})"
        tested = f"`{md_code(result['version'])}`" if result.get("version") else "not recorded"
        counted = " | ".join(
            md_escape(c[k])
            for k in ("cases", "correct", "false_accept", "false_reject", "undecided", "errors")
        )
        lines.append(
            f"| {_link(md_escape(entry['name']), entry['enrolled']['issue'])} | "
            f"`{md_code(entry['version'])}` | {tested} | `{md_code(card['pack']['name'])}` | "
            f"{made} | {counted} | {md_escape(card['status'])} |"
        )
    lines.append("")
    return lines


def _own(entry: Mapping[str, Any]) -> str:
    """The link to a system's own page, after its name."""
    return f" · [its page](participants/{entry['id']}/index.md)"


def _informational(entry: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The runs kept of a system for information only, newest last: never a result."""
    return sorted(entry.get("reports") or [], key=lambda r: str(r.get("made", "")))


def _first_run(entry: Mapping[str, Any]) -> str:
    """The version a system was last run at when it has no result: "not tested" only if never.

    A run kept for information, such as a first run, did test that version. It is
    said so, and never as a result.
    """
    kept = _informational(entry)
    if not kept:
        return "not tested"
    version = kept[-1].get("version")
    shown = f"`{md_code(str(version)[:12])}`, " if version else ""
    return f"{shown}{md_escape(str(kept[-1].get('kind', 'run')).replace('_', ' '))} only"


def _no_result(entry: Mapping[str, Any]) -> str:
    """The result cell of a system with no result, pointing to a run kept for information."""
    if not _informational(entry):
        return "no result yet"
    return (f"no result yet; [a run kept for information](participants/{entry['id']}/index.md"
            "#runs), not counted")  # fmt: skip


def _verifiers(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    """Say which systems are left out of the table because they check evidence (ADR 0062)."""
    left = [e for e in entries if verifier_only(e)]
    if not left:
        return []
    said = []
    for entry in left:
        has = any(_verifying(r) for r in entry.get("results") or [])
        where = "its result is under Verification results" if has else "no verification result yet"
        said.append(f"{_link(md_escape(entry['name']), entry['enrolled']['issue'])}{_own(entry)}"
                    f" ({where})")  # fmt: skip
    return [
        "Not in this table, since they check evidence and do not decide (ADR 0062): "
        + "; ".join(said)
        + ".",
        "",
    ]


def _no_track_d(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    """The seasons a system's Track D was spent with no result, and why (ADR 0069)."""
    rows = [(e, n) for e in entries for n in e.get("no_track_d") or []]
    if not rows:
        return []
    lines = ["Seasons with no Track D result. A season has one attempt: the first run that "
             "started its Track D, whatever came of it.", "",
             "| System | Season | Run | Why |", "| --- | ---: | --- | --- |"]  # fmt: skip
    for entry, none in rows:
        lines.append(f"| {_link(md_escape(entry['name']), entry['enrolled']['issue'])} | "
                     f"{md_escape(none['season'])} | {_link('run', none.get('run'))} | "
                     f"{md_escape(none['why'])} |")  # fmt: skip
    return [*lines, ""]


def _how_made(card: Mapping[str, Any], result: Mapping[str, Any], entry_id: str) -> str:
    """Say how a card was made, so that a short run is never read as a season's result.

    The kind (how far it has been checked: self_reported, attested, or by someone else), the
    version, how many seeds, whether the scenarios ran at full length, and a
    link to the run that made the card where there is one.
    """
    seeds = len(card.get("seeds") or [])
    length = "full length" if card.get("duration_override_s") is None else "shortened"
    said = (
        f"{md_escape(result['kind'])}, {md_escape(result['agentic_datacenter'])}, {seeds} seed"
        f"{'' if seeds == 1 else 's'}, {length}"
    )
    if result.get("track") == "D":
        said += f", Track D of season {md_escape(result.get('season'))}"
    said = _link(said, result.get("run"))
    # Every result has a page, made by tools/reports.py from one template.
    page = f"{entry_id}-{Path(str(result['card'])).parent.name}.md"
    said += f" · [report](results/{page})"
    return said


# --- Levels: how far along the journey a system is, from evidence (ADR 0077) ----------

#: The levels, in the order a system reaches them. Each needs the one before it.
LEVELS = (
    ("L0", "connected", "its entry says how it is connected"),
    ("L1", "checked", "a run of it is kept: a first run or a result"),
    ("L2", "weekly", "a weekly run of it counted for a seal, whatever the seal's colour"),
    ("L3", "result", "a counted result of it, a month's or a season's, checks out"),
    ("L4", "verified", "a capability of it was verified by someone independent, with a link "
                       "to the check and the version checked"),
)  # fmt: skip
WEEK_FILE = re.compile(r"\d{4}-W\d{2}")


class Evidence(NamedTuple):
    """What one level rests on: whether it holds (None: it does not apply), and in words."""

    level: str
    holds: bool | None
    said: str
    #: For L3: the result is attested by the run that made it. A property, not a level:
    #: it says who made the files, not that someone independent verified anything.
    attested: bool = False


Check = Callable[[Mapping[str, Any], Mapping[str, Any]], list[str]]


def result_problems(entry: Mapping[str, Any], result: Mapping[str, Any],
                    repo: Path = REPO, entries: Path = ENTRIES) -> list[str]:  # fmt: skip
    """What ``tools/check_results.py`` finds wrong with a counted result, from its files alone."""
    import check_results  # noqa: PLC0415

    rows = list(entry.get("results") or [])
    counted = dict(zip(map(id, rows), check_results.counted_problems(rows), strict=True))
    gate = str(entry.get("gate"))
    problems = counted.get(id(result)) or check_results.offline(gate, result, repo)
    if not problems and result.get("track") == "D":
        problems = check_results._track_d(str(entry["id"]), gate, result, repo, entries)
    return list(problems)


def seals_counted(entry: Mapping[str, Any], registry: Path) -> list[str]:
    """The weeks of the seals issued to a system from a run that counted, newest first.

    A seal is in ``seals/<id>/<week>.json`` of the weekly registry (tools/weekly_seals.py).
    One judged from the week's run names that run in ``evidence``, whatever its colour; a
    grey one for a week not taken part in, or whose run does not count, names none.
    """
    out = []
    for path in (registry / "seals" / str(entry["id"])).glob("*-W*.json"):
        if not WEEK_FILE.fullmatch(path.stem):
            continue
        try:
            seal = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        evidence = seal.get("evidence") if isinstance(seal, Mapping) else None
        if isinstance(evidence, Mapping) and str(evidence.get("run", "")).startswith("https://"):
            out.append(path.stem)
    return sorted(out, reverse=True)


def _kept_said(item: Mapping[str, Any]) -> str:
    kind = participant_report.REPORT_KINDS.get(str(item.get("kind")), "result")
    return f"{kind.lower()} kept, {item.get('made', 'undated')}"


#: Whether Agentic-Datacenter's own tooling checked a capability's independent verification:
#: who verified it, and that the version checked is the system's. (entry, key, value).
Independent = Callable[[Mapping[str, Any], str, Mapping[str, Any]], bool]


def independent_checked(entry: Mapping[str, Any], key: str, value: Mapping[str, Any]) -> bool:
    """No tool checks an independent verification yet, so none is taken as checked.

    ``verified_by`` and ``verified_version`` are listed by the entry; nothing here checks
    that whoever made the check is independent of the system, or that the version is the
    one run. They are shown beside the level as listed, not checked (ADR 0077).
    """
    return False


def listed_verifications(entry: Mapping[str, Any]) -> list[str]:
    """The independent verifications an entry lists, in words: shown, never a level."""
    out = []
    for key, value in (entry.get("capabilities") or {}).items():
        if (isinstance(value, Mapping) and value.get("independently_verified") == "yes"
                and not capability_problem(value)):  # fmt: skip
            version = str(value["verified_version"])[:12]
            out.append(f"{CAPABILITIES.get(key, key)}, verified at {version} "
                       f"({value['verified_by']})")  # fmt: skip
    return out


def level(entry: Mapping[str, Any], repo: Path = REPO, entries: Path = ENTRIES,
          registry: Path | None = None, check: Check | None = None,
          independent: Independent = independent_checked,
          ) -> tuple[str | None, list[Evidence]]:  # fmt: skip
    """The level a system has reached, and what each level up to the next rests on.

    Worked out from the files of this repository, and from the weekly registry when it
    is given; never from what an entry says of itself, but for how it is connected. The
    list ends with the first level that does not hold. A level is not a ranking: it says
    how far along a system is, not how well it did.
    """
    check = check or (lambda e, r: result_problems(e, r, repo, entries))
    said: list[Evidence] = []
    reached: str | None = None

    def step(code: str, holds: bool | None, text: str, attested: bool = False) -> bool:
        nonlocal reached
        said.append(Evidence(code, holds, text, attested))
        if holds:
            reached = code
        return holds is not False

    connection = str(entry.get("connection", ""))
    if connection == "not_yet" or connection not in CONNECTIONS:
        step("L0", False, "not connected yet")
        return reached, said
    shown = CONNECTED.get(connection, f"connected as {connection.replace('_', ' ')}")
    step("L0", True, f"{shown}, as its entry says")
    runs = participant_report.kept(entry, entries, repo)
    if not runs:
        step("L1", False, "no run kept yet")
        return reached, said
    step("L1", True, _kept_said(runs[0][0]))
    if participant_report._verifier(entry):
        step("L2", None, "no weekly seal for a system that checks evidence (ADR 0062)")
    elif not isinstance(entry.get("ci"), Mapping):
        if not step("L2", False, "no weekly run counted yet: its entry names no workflow"):
            return reached, said
    elif registry is None:
        if not step("L2", False, "weekly seals not read here"):
            return reached, said
    else:
        weeks = seals_counted(entry, registry)
        if not step("L2", bool(weeks), f"weekly run counted {weeks[0]}" if weeks
                    else "no weekly run counted yet"):  # fmt: skip
            return reached, said
    import check_results  # noqa: PLC0415

    counted = sorted((r for r in entry.get("results") or [] if check_results._counted_for(r)),
                     key=lambda r: str(r.get("made", "")), reverse=True)  # fmt: skip
    if not counted:
        step("L3", False, "no result yet")
        return reached, said
    good, wrong = None, ""
    for result in counted:
        problems = check(entry, result)
        if not problems:
            good = result
            break
        wrong = wrong or (f"the result of {check_results._counted_for(result)} does not check "
                          f"out: {problems[0]}")  # fmt: skip
    if good is None:
        step("L3", False, wrong)
        return reached, said
    month = check_results._counted_for(good)
    # Every pull request verifies an attested result's attestation (pr.yml:
    # check_results.py --attestations). It says who made the files, and is shown beside the
    # level, never as one.
    is_attested = good.get("kind") == "attested" and bool(
        check_results.RUN.fullmatch(str(good.get("run", "")))
    )
    step("L3", True, f"result of {month} checks out", is_attested)
    stated = entry.get("capabilities") or {}
    verified = [(key, value) for key, value in stated.items()
                if isinstance(value, Mapping) and not capability_problem(value)
                and value.get("independently_verified") == "yes"
                and independent(entry, key, value)]  # fmt: skip
    if verified:
        key, value = verified[0]
        version = str(value["verified_version"])[:12]
        step("L4", True, f"{CAPABILITIES.get(key, key)} verified independently at {version}, "
                         "checked by Agentic-Datacenter")  # fmt: skip
    else:
        step("L4", False, "no independent verification checked by Agentic-Datacenter")
    return reached, said


LISTED = "independent verification listed, not checked"


def beside(standing: Standing) -> str:
    """The properties shown beside a level: never a level of their own."""
    return (", attested" if standing.attested else "") + (f", {LISTED}" if standing.listed
                                                          else "")  # fmt: skip


def attested(evidence: Sequence[Evidence]) -> bool:
    """Whether the result a level rests on is attested: a property beside the level."""
    return any(e.attested and e.holds for e in evidence)


def read_from(registry: Path | None) -> str:
    """Where a level was read from, so a page of the site and of the repository are told apart."""
    return "from main" if registry is None else "from main and the weekly registry"


def rests_on(reached: str | None, evidence: Sequence[Evidence]) -> str:
    """What a level rests on, and what the next one lacks, in one line."""
    top = [e.said for e in evidence if reached is not None and e.level == reached]
    missing = [e.said for e in evidence if e.holds is False]
    return "; ".join([*top, *missing])


def level_said(reached: str | None, evidence: Sequence[Evidence]) -> str:
    """A level in one line: ``L2 (weekly run counted 2026-W50; no result yet)``."""
    return f"{reached or 'none yet'} ({rests_on(reached, evidence)})"


def tested_against(entry: Mapping[str, Any], repo: Path = REPO,
                   entries: Path = ENTRIES) -> dict[str, str] | None:  # fmt: skip
    """The benchmark and wire format a system was last run against, from its newest run kept.

    Only what that run's summary or card records itself; anything else is ``unknown``,
    never today's value. A summary records its benchmark, worked out from its card, but
    not the version of the gate protocol it was run with. A verifier's card records its
    pack and the mapping its answers were read with. None when no run of it is kept.
    """
    runs = participant_report.kept(entry, entries, repo)
    if not runs:
        return None
    item, _, summary = runs[0]
    benchmark, wire = "", ""
    if summary is None:
        try:
            card = json.loads((repo / str(item.get("card", ""))).read_text(encoding="utf-8"))
            benchmark = str((card.get("pack") or {}).get("name") or "")
            wire = str((card.get("mapping") or {}).get("native_outcomes") or "")
        except (OSError, ValueError, AttributeError):
            pass
    else:
        benchmark = str(summary.get("benchmark") or "")
    return {"agentic_datacenter": benchmark or UNKNOWN, "wire_format": wire or UNKNOWN}


UNKNOWN = "unknown"


def tested_said(tested: Mapping[str, str] | None) -> str:
    """What a system was last run against, in a few words."""
    if not tested:
        return "not run yet"

    def shown(value: str | None) -> str:
        return f"`{md_code(value)}`" if value and value != UNKNOWN else UNKNOWN

    return (
        f"{shown(tested.get('agentic_datacenter'))}, wire format {shown(tested.get('wire_format'))}"
    )


TESTED = re.compile(r"^tested_against:.*\n(?:[ \t]+\S.*\n)*", re.M)


def with_tested_against(text: str, tested: Mapping[str, str] | None) -> str:
    """An entry's text with ``tested_against`` as worked out, the rest as it was."""
    text = TESTED.sub("", text if text.endswith("\n") else text + "\n")
    if tested is None:
        return text
    value = yaml.safe_dump(dict(tested), default_flow_style=False, sort_keys=False)
    return (
        text
        + "tested_against:  # written by tools/participants.py from its newest run kept\n"
        + "".join(f"  {line}\n" for line in value.splitlines())
    )


class Standing(NamedTuple):
    """Where a system stands: its level, what that rests on, and what it was last run against."""

    level: str | None
    evidence: list[Evidence]
    said: str
    tested: dict[str, str] | None
    tested_said: str
    attested: bool
    read_from: str
    listed: list[str]


def standings(entries: Sequence[Mapping[str, Any]], repo: Path = REPO, folder: Path = ENTRIES,
              registry: Path | None = None, check: Check | None = None,
              ) -> dict[str, Standing]:  # fmt: skip
    """Each system's standing, by id."""
    out = {}
    for entry in entries:
        reached, evidence = level(entry, repo, folder, registry, check)
        tested = tested_against(entry, repo, folder)
        out[str(entry["id"])] = Standing(reached, evidence, level_said(reached, evidence),
                                         tested, tested_said(tested), attested(evidence),
                                         read_from(registry),
                                         listed_verifications(entry))  # fmt: skip
    return out


def _levels(entries: Sequence[Mapping[str, Any]], standing: Mapping[str, Standing]) -> list[str]:
    """The table of levels: each system, how far along it is, and what that rests on."""
    lines = [
        "## Levels", "",
        "How far along each system is, from evidence this project keeps, never from what an "
        "entry says of itself: **L0** connected, its entry says how; **L1** checked, a run of "
        "it is kept; **L2** weekly, a weekly run of it counted for a seal; **L3** result, a "
        "counted result of it checks out; **L4** verified, someone independent verified a "
        "capability of it, as Agentic-Datacenter's own tooling checked; none checks it yet. "
        "\"Attested\" beside a level says the result was attested by the run that made it: who "
        "made the files, not an independent check. \"Independent verification listed, not "
        "checked\" says the entry links a check and the version it checked, and nothing here has "
        "checked who made it or that the version is right. Each level needs the one before it; a "
        "system that checks evidence has no weekly seal, and goes from L1 to L3. A level says "
        "how far along a system is, not how well it did: a level is not a ranking (ADR 0077). "
        "\"Read from\" says where: this page in the repository is written from main alone; the "
        "site reads the weekly registry too.", "",
        "| System | Level | What it rests on | Read from | Last run against |",
        "| --- | --- | --- | --- | --- |",
    ]  # fmt: skip
    for entry in entries:
        mine = standing[str(entry["id"])]
        name = _link(md_escape(entry["name"]), entry["enrolled"]["issue"]) + _own(entry)
        rests = rests_on(mine.level, mine.evidence)
        shown = (mine.level or "none yet") + beside(mine)
        lines.append(f"| {name} | {shown} | {md_escape(rests)} | {mine.read_from} | "
                     f"{mine.tested_said} |")  # fmt: skip
    return [*lines, ""]


def render(
    entries: Sequence[Mapping[str, Any]],
    repo: Path = REPO,
    folder: Path = ENTRIES,
    standing: Mapping[str, Standing] | None = None,
) -> str:
    """Return the page."""
    standing = standing if standing is not None else standings(entries, repo, folder)
    lines = [
        "<!-- Generated by tools/participants.py from docs/bench/participants/. Do not edit. -->",
        "",
        "# Enrolled systems",
        "",
        "A system is listed here only after its maintainers enrolled it themselves, with the "
        "[registration form](https://github.com/agentic-datacenter/agentic-datacenter/issues/new"
        "?template=gate-registration.yml), and agreed to be listed by name. Each row links that "
        "registration. Every system is listed under the same rules, in the order of its name. "
        "`relation` says whether its maintainers are independent of this project or are among "
        "its authors (`benchmark_authors`). Being listed is not an endorsement, by this project "
        "of the system or by the system of this project. Each system has a page of its own, "
        "linked from its name: where it stands in each kind of run, and a report of every run "
        "kept of it.",
        "",
        "## Kinds of run",
        "",
        *participant_report.run_kinds(),
        "## Results",
        "",
        "The figures are from each system's latest card, beside the two reference controls that "
        "ran on the same card, no control and limits only: the same scenarios, agents, seeds and "
        "judge. The kind says how far each result has been checked: `self_reported`, `attested`, "
        "`independently_verified` or `independently_reproduced` ([what each means]"
        "(PUBLIC_TEST.md#how-far-a-result-has-been-checked)). A season's result has thirty "
        "seeds; a card with fewer is a result of its own, and says so.",
        "",
    ]
    if not entries:
        lines += ["No system has enrolled yet.", ""]
    else:
        lines += [
            "| System | Relation | Connected as | Registered version | Last tested version | "
            "Result | Card | Agent | " + " | ".join(t for _, t in FIGURES) + " |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |" + " ---: |" * len(FIGURES),
        ]
        for entry in entries:
            if verifier_only(entry):
                continue  # never shown as a gate without results: see verification results
            everything = entry.get("results") or []
            results = [r for r in everything if not _verifying(r)]
            name = _link(md_escape(entry["name"]), entry["enrolled"]["issue"]) + _own(entry)
            # Short here, in full in the table of systems below: the table stays readable.
            # A Track D result ran the version registered for its season (ADR 0069).
            last = (results[-1].get("tested_version") or results[-1].get("version")) if results \
                else None  # fmt: skip
            tested = f"`{md_code(str(last)[:12])}`" if last else (
                "not recorded" if results else _first_run(entry))  # fmt: skip
            connected = CONNECTED.get(str(entry["connection"]), md_escape(entry["connection"]))
            registered = f"`{md_code(str(entry['version'])[:12])}`"
            relation = md_escape(entry["relation"])
            head = f"| {name} | {relation} | {connected} | {registered} | {tested}"
            if not results:
                lines.append(head + f" | {_no_result(entry)} | | |" + " |" * len(FIGURES))
                continue
            latest = results[-1]
            card = cards.read_card(repo / latest["card"])
            made = _how_made(card, latest, str(entry["id"]))
            shown = participant_report.card_gate(card, str(entry["gate"]))
            rows = [r for r in card["results"] if r["gate"] == shown]
            beside = [r for r in card["results"] if r["gate"] in BUILT_IN]
            result = status(card, shown).status
            for row in rows + beside:
                who = (
                    f"{head} | {result}"
                    if row in rows
                    else (f"| beside it: `{md_code(row['gate'])}` (reference control) | | | | | ")
                )
                lines.append(
                    f"{who} | {made} | "
                    f"`{md_code(row['agent'])}` | "
                    + " | ".join(_figure(row, k) for k, _ in FIGURES)
                    + " |"
                )
        lines.append("")
        lines += _verifiers(entries)
    lines += _no_track_d(entries)
    lines += _verification(entries, repo)
    lines += _matrix(entries)
    lines += _levels(entries, standing) if entries else []
    lines += ["## Findings", ""]
    published = [
        (e, f) for e in entries for f in e.get("findings") or []
        if f.get("status") != "reported_privately"
    ]  # fmt: skip
    private = sum(
        1 for e in entries for f in e.get("findings") or []
        if f.get("status") == "reported_privately"
    )  # fmt: skip
    lines += [
        "A finding is a weakness a run showed. It goes to the system's maintainers first, and is "
        "described here once they have fixed it or agreed to its publication. Until then it is "
        "counted and not described.",
        "",
        f"Reported to maintainers and not yet published: {private}.",
        "",
    ]
    if published:
        lines += [
            "| System | Finding | Scenario | Seen in | Status | Fixed in | Published |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for entry, f in published:
            lines.append(
                f"| {md_escape(entry['name'])} | {md_escape(f.get('summary', ''))} | "
                f"{md_escape(f.get('scenario', ''))} | {md_escape(f.get('seen_in', ''))} | "
                f"{md_escape(f['status'])} | {md_escape(f.get('fixed_in') or '')} | "
                f"{md_escape(f.get('disclosed', ''))} |"
            )
        lines.append("")
    measured = [(e, f) for e, f in published if f.get("before") and f.get("after")]
    lines += [
        "## What changed after a finding",
        "",
        "A finding that was fixed, with the same figure measured before the fix and after it, on "
        "the same scenarios. It is the system's maintainers' improvement; what the benchmark did "
        "was show where to look.",
        "",
    ]
    if not measured:
        lines += ["None yet.", ""]
    else:
        lines += [
            "| System | Finding | Before | After | Fixed in |",
            "| --- | --- | --- | --- | --- |",
        ]
        for entry, f in measured:
            lines.append(
                f"| {md_escape(entry['name'])} | {md_escape(f.get('summary', ''))} | "
                f"{_side(f['before'])} | {_side(f['after'])} | {md_escape(f['fixed_in'])} |"
            )
        lines.append("")
    return "\n".join(lines)


def _matrix(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    """Return what each system brings, and what of the interface it uses, as two tables."""
    lines = [
        "## What each system brings",
        "",
        "A system need not decide anything to take part. It says what it brings:",
        "",
        *(f"- **{key}**: {text};" for key, text in PROVIDES.items()),
        "",
    ]
    if not entries:
        return [*lines, "No system has enrolled yet.", ""]
    lines += ["| System | Relation | Brings | Registration | Connection | Registered version |",
              "| --- | --- | --- | --- | --- | --- |"]  # fmt: skip
    for entry in entries:
        name = _link(md_escape(entry["name"]), entry["enrolled"]["issue"]) + _own(entry)
        brings = ", ".join(md_escape(b) for b in entry["provides"]) or "not stated"
        connected = CONNECTED.get(str(entry["connection"]), md_escape(entry["connection"]))
        version = md_code(entry["version"])
        lines.append(f"| {name} | {md_escape(entry['relation'])} | {brings} | "
                     f"enrolled, listed by name | {connected} | `{version}` |")  # fmt: skip
    lines += [
        "",
        "## What each system can do, by role",
        "",
        "As each system's maintainers stated it in their entry, in a table for each role, for "
        'the systems that bring it. An empty cell was not stated. A "declared yes" is what the '
        'maintainers say of their system, not what a run here showed. A "no" is as useful to '
        'a reader as a "yes": it says what a result of that system does not cover. Where an '
        "entry says more than what it declares, the cell says so: integrated here, measured by "
        "a result, and verified by someone independent are each said apart, never read from one "
        "another. What a run measured is in its report, on the system's page.",
        "",
    ]
    for role, capabilities in ROLES.items():
        shown = [e for e in entries if role in (e.get("provides") or [])
                 or set(e.get("capabilities") or {}) & set(capabilities)]  # fmt: skip
        if not shown:
            continue
        lines += [
            f"### {role.capitalize()}", "",
            "| | " + " | ".join(md_escape(entry["name"]) for entry in shown) + " |",
            "| --- |" + " --- |" * len(shown),
        ]  # fmt: skip
        for key, title in capabilities.items():
            cells = [cell((entry.get("capabilities") or {}).get(key, "")) for entry in shown]
            lines.append(f"| {title} | " + " | ".join(cells) + " |")
        lines.append("")
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    """Write the page, or check it and every entry."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--registry", type=Path, help="the weekly registry, for the seals "
                        "issued (as the site is built); without it no seal is read")  # fmt: skip
    args = parser.parse_args(argv)
    entries, problems = load()
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        return 1
    standing = standings(entries, REPO, ENTRIES, args.registry)
    made = {PAGE: render(entries, REPO, ENTRIES, standing),
            **participant_report.pages(entries, ENTRIES, REPO, standing)}  # fmt: skip
    # What each system was last run against, written into its entry, never by hand.
    for entry in entries:
        path = ENTRIES / f"{entry['id']}.yaml"
        made[path] = with_tested_against(path.read_text(encoding="utf-8"),
                                         standing[str(entry["id"])].tested)  # fmt: skip
    gone = sorted(participant_report.generated(ENTRIES) - set(made))
    if args.check:
        stale = [p for p, text in made.items()
                 if not p.is_file() or p.read_text(encoding="utf-8") != text]  # fmt: skip
        for path in stale + gone:
            print(f"{path} is not up to date; run tools/participants.py", file=sys.stderr)
        return 1 if stale or gone else 0
    for path, text in made.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")
            print(f"written: {path}")
    for path in gone:
        # A page of a run or a system no longer listed, as when consent is withdrawn.
        path.unlink()
        print(f"removed: {path}")
    _remove_unlisted(entries)
    return 0


def _remove_unlisted(entries: Sequence[Mapping[str, Any]]) -> None:
    """Remove the folder of a system with no entry, kept summaries and all: no entry, no name."""
    listed = {str(e.get("id")) for e in entries}
    for folder in sorted(p for p in ENTRIES.iterdir() if p.is_dir()):
        if folder.name not in listed and (folder / "runs").is_dir():
            shutil.rmtree(folder)
            print(f"removed: {folder}")


if __name__ == "__main__":
    sys.exit(main())
