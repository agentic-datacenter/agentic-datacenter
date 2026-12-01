"""Whether onboarding is ready to invite anyone: a gate, item by item (ADR 0059).

    python tools/onboarding_readiness.py           # write the report
    python tools/onboarding_readiness.py --check   # fail if it is not current

Writes ``docs/reference/onboarding-readiness.json`` and ``.md``. Each item is
PASS, FAIL, BLOCKED (waiting for something outside the code, such as a mailbox)
or NOT_TESTED, and says on what evidence. An item is PASS only when the evidence
is here and shows it; what cannot be seen from the repository is never PASS.
The whole is PASS only when every mandatory item is.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
STATUSES = ("PASS", "FAIL", "BLOCKED", "NOT_TESTED")
#: Words a page meant for makers or grid actors must not use of them.
MISLEADING = re.compile(r"\b(partner(ed|ship)?s?|endorse[sd]?|certif(y|ied|ication) (of|by) the|"
                        r"approved by the manufacturer|official(ly)? recogni[sz]ed)\b",
                        re.I)  # fmt: skip
#: Promises of operation that is not set up.
OVERPROMISE = re.compile(r"\b(automatic(ally)? (reply|replies|acknowledg)|we reply within|"
                         r"secure upload portal|encrypted upload)\b", re.I)  # fmt: skip

Item = tuple[str, str, bool, Callable[[], tuple[str, str]]]


OPERATIONS = "docs/reference/onboarding-operations.yaml"


#: What a CI run must not have changed since, for its record to speak for the code here.
#: Every input of the gate (audit 2, I4): a change to the tests, the requirements, the
#: equipment or the locked dependencies makes the record stale as much as one to the code.
CODE = ("tools", "examples/onboarding", "packages", ".github", "profiles", "contracts",
        "tests", "grid", "equipment", "uv.lock", "pyproject.toml", "conftest.py",
        "REMORA_PIN", "SHIRUDO_PIN", "modules.lock.yaml")  # fmt: skip


def _git(*args: str) -> tuple[int, str]:
    import subprocess  # noqa: PLC0415

    try:
        done = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True,  # noqa: S603, S607
                              check=False, timeout=30)  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return done.returncode, done.stdout


def _record(key: str) -> dict[str, object] | None:
    import yaml  # noqa: PLC0415

    text = _read(OPERATIONS)
    found = ((yaml.safe_load(text) or {}).get("records") or {}).get(key) if text else None
    return found if isinstance(found, dict) and found.get("date") else None


def _problem(key: str, record: dict[str, object], track: str | None) -> str:
    """What makes a record not show what it is for; empty when it does."""
    tracks = record.get("tracks")
    if track is not None and (not isinstance(tracks, list) or track not in tracks):
        return f"it does not name the {track} track"
    if key == "email_intake":
        missing = [n for n in ("mailbox", "test", "operated") if not record.get(n)]
        return f"it lacks {', '.join(missing)}" if missing else ""
    if key == "private_channel":
        if record.get("permissions_checked") is not True:
            return "the channel's permissions were not checked"
        if record.get("shared_with") != []:
            return "the channel is shared beyond its owner"
        return "" if record.get("procedure") else "it names no procedure"
    if key == "ci":
        if record.get("conclusion") != "success":
            return f"the run's conclusion is {record.get('conclusion')!r}, not success"
        commit = str(record.get("commit") or "")
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            return "it names no full commit"
        if _git("merge-base", "--is-ancestor", commit, "HEAD")[0] != 0:
            return f"{commit[:7]} is not in the history of what is checked here"
        if _git("diff", "--quiet", commit, "HEAD", "--", *CODE)[0] != 0:
            return f"the code changed after {commit[:7]}, the commit the run checked"
        return ""
    if key == "live_site":
        pages = record.get("pages")
        if not isinstance(pages, list) or not pages:
            return "it lists no page checked"
        bad = [str(p.get("url")) for p in pages
               if not isinstance(p, dict) or p.get("status") != 200]  # fmt: skip
        return f"not answered with 200: {', '.join(bad)}" if bad else ""
    return f"no rule for {key}"


NOT_LIVE = ("NOT_TESTED", "the live site is checked after merge, and recorded")
NO_MAILBOX = ("BLOCKED", "no mailbox is set up for intake, and no message was tested")
NO_CHANNEL = ("BLOCKED", "no private transfer channel is set up and checked")
NO_CI = ("NOT_TESTED", "known only from a recorded CI run on the main branch")


def _ops(key: str, otherwise: tuple[str, str], track: str | None = None) -> tuple[str, str]:
    """PASS from a dated record that shows what it is for; *otherwise* without one."""
    record = _record(key)
    if record is None:
        return otherwise
    problem = _problem(key, record, track)
    if problem:
        return ("FAIL", f"the record {key} in {OPERATIONS}: {problem}")
    return ("PASS", f"{OPERATIONS}: {key}, {record['date']}")


def _read(path: str) -> str:
    target = REPO / path
    return target.read_text("utf-8") if target.is_file() else ""


def _form(path: str, most_required: int) -> tuple[str, str]:
    text = _read(path)
    if not text:
        return "FAIL", f"{path} is missing"
    form = yaml.safe_load(text)
    required = [b["id"] for b in form.get("body", [])
                if b.get("validations", {}).get("required")]  # fmt: skip
    if len(required) > most_required:
        return "FAIL", f"{len(required)} required fields; at most {most_required}"
    if "public" not in text.lower():
        return "FAIL", "it does not say that issues are public"
    return "PASS", f"valid; {len(required)} required fields ({', '.join(required)})"


def _page_links(path: str, needles: tuple[str, ...]) -> tuple[str, str]:
    text = _read(path)
    if not text:
        return "FAIL", f"{path} is missing"
    absent = [n for n in needles if n not in text]
    if absent:
        return "FAIL", f"{path} lacks {', '.join(absent)}"
    return "PASS", f"{path} has the email link, the form link and the advanced path"


FIXTURES = "examples/onboarding/run_fixtures.py --check"


def _report(path: str, must: tuple[str, ...], must_not: tuple[str, ...] = (),
            by: str = FIXTURES) -> tuple[str, str]:  # fmt: skip
    text = _read(path)
    if not text:
        return "FAIL", f"{path} is missing"
    absent = [m for m in must if m not in text]
    present = [m for m in must_not if m in text]
    if absent or present:
        return "FAIL", f"{path}: lacks {absent}, has {present}"
    return "PASS", f"{path}, kept current by {by} in the tests"


NEGATION = re.compile(r"\b(no|not|none|never|nothing|without|cannot|isn't|is not)\b", re.I)


#: "not only", "not just": the word after it is asserted, not denied (audit P16).
NOT_DENIED = re.compile(r"\s+(only|just|merely|simply|solely)\b", re.I)
#: A verb that a negation directly before it turns into an assertion (audit 2, P16 and
#: its review): "we never stop saying it is our partner", "there is no doubt it is",
#: "we will never deny it". A verb of saying is not one of them: "we do not claim it is
#: our partner" and "no maker has said it is" deny it.
TURNED = re.compile(
    r"(stop|stops|stopped|stopping|cease|ceases|ceased|fail|fails|failed|forget|forgets|"
    r"forgot|hesitate|hesitates|hesitated|doubt|doubts|doubted|deny|denies|denied|tire|"
    r"tires|tired|question|questions|questioned|wonder|wonders|wondered)",
    re.I,
)
#: Words that may stand between a negation and the verb it negates.
BETWEEN = {"do", "does", "did", "have", "has", "had", "be", "been", "is", "was", "ever",
           "once", "will", "would", "can", "could", "should", "really", "even", "any",
           "a", "the"}  # fmt: skip


def _turned(window: str, end: int) -> bool:
    """Whether the verb a negation ending at *end* negates is one that turns it."""
    for word in re.findall(r"[A-Za-z']+", window[end:]):
        if word.lower() in BETWEEN:
            continue
        return bool(TURNED.fullmatch(word))
    return False


def _denied(sentence: str, start: int) -> bool:
    """Whether a word at *start* is denied in its own clause ("no maker is a partner").

    A negation followed by "only", "just", "merely", "simply" or "solely" does not
    deny: "not only our partner" says it is one. Nor does one whose verb is one of
    stopping, failing or doubting: "we never stop saying it is our partner" says it is
    one, while "we do not claim it is our partner" denies it.
    """
    clause = re.split(r"[,;:\u2014\u2013(]|\bbut\b", sentence[:start])[-1]
    window = " ".join(clause.split()[-8:])
    return any(
        not NOT_DENIED.match(window, m.end()) and not _turned(window, m.end())
        for m in NEGATION.finditer(window)
    )


#: The id of the fixtures' requirements files, without their version.
GRID_FILE = "example-land-fictional-system-operator-synthetic"


def _provenance(folder: str, source: str) -> tuple[str, str]:
    """The file's digest is the SHA-256 of the authority's document, and it cites its sections."""
    import hashlib  # noqa: PLC0415

    document = REPO / folder / source
    text = _read(f"{folder}/{GRID_FILE}-v1.yaml")
    if not document.is_file() or not text:
        return "FAIL", f"{folder} lacks {source} or its requirements file"
    data = yaml.safe_load(text)
    digest = (data.get("source") or {}).get("digest")
    if digest != "sha256:" + hashlib.sha256(document.read_bytes()).hexdigest():
        return "FAIL", f"the digest is not the SHA-256 of {source}"
    if not (data.get("source") or {}).get("sections") or not data.get("contribution"):
        return "FAIL", "the file cites no sections or no contribution"
    return "PASS", f"{folder}: the digest is the SHA-256 of {source}, the document itself"


def _clean(paths: tuple[str, ...], pattern: re.Pattern[str], what: str) -> tuple[str, str]:
    """No sentence asserts *pattern*.

    A word is denied only in its own clause, before it ("no maker is named a partner"), or
    by a question answered with a no ("Is this a partnership? No."). A denial elsewhere in
    the sentence ("our partner, not a reseller") does not count.
    """
    for path in paths:
        text = _read(path)
        sentences = re.split(r"(?<=[.!?])\s+|(?<=[.!?]\*\*)\s+|\n", text)
        for i, sentence in enumerate(sentences):
            following = sentences[i + 1].strip(" *_") if i + 1 < len(sentences) else ""
            answered = sentence.rstrip(" *_").endswith("?") and NEGATION.match(following)
            for found in pattern.finditer(sentence):
                if not answered and not _denied(sentence, found.start()):
                    return "FAIL", f"{path} says {found.group(0)!r}: {what}"
    return "PASS", f"no sentence asserts it, in {len(paths)} pages"


EQ = "examples/onboarding/equipment"
GR = "examples/onboarding/grid"
GRID_PAGES = ("docs/guides/bring-your-grid-requirements.md",
              "docs/reference/grid-capabilities.md",
              ".github/ISSUE_TEMPLATE/grid-requirements.yml", "outreach/grid.md",
              "docs/guides/confidential-contributions.md")  # fmt: skip
EQUIPMENT_PAGES = ("docs/guides/bring-your-own-equipment.md",
                   "docs/guides/how-contributions-are-handled.md",
                   "docs/reference/equipment-directory.md",
                   "docs/reference/contribution-emails.md",
                   ".github/ISSUE_TEMPLATE/equipment-registration.yml",
                   "outreach/README.md", "outreach/equipment.md", "README.md",
                   "docs/guides/confidential-contributions.md")  # fmt: skip

ITEMS: dict[str, list[Item]] = {
    "equipment": [
        ("site", "Documentation website is accessible", True,
         lambda: _ops("live_site", NOT_LIVE)),
        ("links", "All submission links work", True,
         lambda: _page_links("docs/guides/bring-your-own-equipment.md",
                             ("mailto:support@luftfiber.no?subject=Equipment%20Contribution",
                              "template=equipment-registration.yml", "#advanced-contribution"))),
        ("form", "GitHub registration form works", True,
         lambda: _form(".github/ISSUE_TEMPLATE/equipment-registration.yml", 3)),
        ("email_documented", "Email intake process is documented", True,
         lambda: ("PASS", "docs/guides/how-contributions-are-handled.md, for maintainers")
         if "tools/intake.py new" in _read("docs/guides/how-contributions-are-handled.md")
         else ("FAIL", "not documented")),
        ("email_operational", "Email intake is operational and tested", True,
         lambda: _ops("email_intake", NO_MAILBOX,
                      "equipment")),
        ("demonstrated", "One complete contribution is demonstrated", True,
         lambda: _report(f"{EQ}/a-simple/report.md",
                         ("PASS: the registry's checks", "Example simulation"))),
        ("rights", "Rights review prevents unauthorized publication", True,
         lambda: _report(f"{EQ}/c-incomplete/report.md", ("approval refused, as it must be",))),
        ("validation", "Equipment validation works", True,
         lambda: _report(f"{EQ}/b-curve/report.md", ("PASS: the registry's checks",
                                                     "against a tolerance of 1 %: PASS"))),
        ("facility", "Facility integration works", True,
         lambda: _report(f"{EQ}/a-simple/report.md", ("facility energy",))),
        ("report", "Contributor feedback report works", True,
         lambda: _report(f"{EQ}/c-incomplete/report.md", ("NOT_TESTED: no entry could be made",),
                         ("PASS: the registry's checks",))),
        ("attribution", "Manufacturer attribution is correct", True,
         lambda: _report("docs/reference/equipment-directory.md", ("named as a data source",),
                         by="tools/onboarding_pages.py --check")
         if _clean(("docs/reference/equipment-directory.md",), MISLEADING, "")[0] == "PASS"
         else ("FAIL", "the directory claims a partnership")),
        ("confidential", "Confidential data handling is established", True,
         lambda: _ops("private_channel", NO_CHANNEL)
         if "## Keeping and deleting" in _read("docs/guides/confidential-contributions.md")
         else ("FAIL", "no procedure for keeping and deleting confidential data")),
        ("security", "Security tests pass", True,
         lambda: _ops("ci", ("NOT_TESTED", "tests/conformance/test_onboarding_equipment.py "
                             "runs them in CI; known only from a recorded CI run"))),
        ("ci", "CI is green", True,
         lambda: _ops("ci", NO_CI)),
        ("claims", "No misleading manufacturer claims", True,
         lambda: _clean(EQUIPMENT_PAGES, MISLEADING, "a claim of partnership or endorsement")),
        ("promises", "No unsupported promises", True,
         lambda: _clean(EQUIPMENT_PAGES, OVERPROMISE, "a promise of something not set up")),
    ],
    "grid": [
        ("site", "Landing page works", True,
         lambda: _ops("live_site", NOT_LIVE)),
        ("links", "Submission links work", True,
         lambda: _page_links("docs/guides/bring-your-grid-requirements.md",
                             ("mailto:support@luftfiber.no?subject=Grid%20Contribution",
                              "template=grid-requirements.yml", "#advanced-contribution"))),
        ("form", "GitHub form works", True,
         lambda: _form(".github/ISSUE_TEMPLATE/grid-requirements.yml", 2)),
        ("no_account", "No GitHub account is needed for email contributions", True,
         lambda: ("PASS", "the landing page and the form say so")
         if "no GitHub account is needed" in _read(".github/ISSUE_TEMPLATE/grid-requirements.yml")
         and "no GitHub account" in _read("docs/guides/bring-your-grid-requirements.md")
         else ("FAIL", "the landing page or the form does not say so")),
        ("email_operational", "Email intake works", True,
         lambda: _ops("email_intake", NO_MAILBOX,
                      "grid")),
        ("ingestion", "Document ingestion is demonstrated", True,
         lambda: _report(f"{GR}/a-public-document/report.md",
                         ("made: requirements file", "Result: "))),
        ("provenance", "Source provenance is preserved", True,
         lambda: _provenance(f"{GR}/a-public-document", "requirements-issue-1.pdf")),
        ("status", "Regulatory status is correctly classified", True,
         lambda: _report(f"{GR}/a-public-document/{GRID_FILE}-v1.yaml",
                         ("status: proposed", "As the document states: consultation"))),
        ("versions", "Requirements are versioned", True,
         lambda: _report(f"{GR}/b-revised/report.md", (f"supersedes `{GRID_FILE}-v1`",
                                                      "both are kept: PASS"))),
        ("validation", "Validation works", True,
         lambda: _report(f"{GR}/b-revised/report.md", ("PASS: the requirements file is valid",))),
        ("simulation", "Simulation integration works", True,
         lambda: _report(f"{GR}/b-revised/report.md", ("Result: 4 met", "Result: 4 too close"))),
        ("report", "Contributor feedback works", True,
         lambda: _report(f"{GR}/c-unclear/report.md", ("NOT_TESTED: no requirements file",),
                         ("PASS: the requirements file",))),
        ("confidential", "Confidentiality controls are established", True,
         lambda: _ops("private_channel", NO_CHANNEL)
         if "## Keeping and deleting" in _read("docs/guides/confidential-contributions.md")
         else ("FAIL", "no procedure for keeping and deleting confidential data")),
        ("negative", "Negative controls pass", True,
         lambda: _ops("ci", ("NOT_TESTED", "tests/conformance/test_onboarding_grid.py runs them in "
                       "CI; known only from a recorded CI run"))),
        ("doc_links", "Documentation links work", True,
         lambda: _ops("live_site", NOT_LIVE)),
        ("ci", "CI is green", True,
         lambda: _ops("ci", NO_CI)),
        ("claims", "No misleading compliance or endorsement claims", True,
         lambda: _clean(GRID_PAGES, re.compile(MISLEADING.pattern + r"|\bcomplies\b|"
                                               r"\bcompliant\b", re.I),
                        "a claim of compliance or endorsement")),
    ],
}  # fmt: skip


def assess() -> dict[str, object]:
    """Every item's status, and the whole."""
    out: dict[str, object] = {"schema": "agentic_datacenter.onboarding-readiness/1"}
    for track, items in ITEMS.items():
        rows = []
        for key, label, mandatory, check in items:
            status, evidence = check()
            assert status in STATUSES
            rows.append({"id": key, "item": label, "mandatory": mandatory, "status": status,
                         "evidence": evidence})  # fmt: skip
        worst = [r["status"] for r in rows if r["mandatory"] and r["status"] != "PASS"]
        overall = "PASS" if not worst else ("FAIL" if "FAIL" in worst else "BLOCKED"
                                            if "BLOCKED" in worst else "NOT_TESTED")  # fmt: skip
        out[track] = {"overall": overall, "items": rows}
    return out


def render(found: dict[str, object]) -> str:
    """The checklist, for people."""
    lines = ["# Onboarding readiness", "",
             "Generated by `tools/onboarding_readiness.py`. Nobody is invited until a track is "
             "PASS. An item is PASS only on evidence in the repository; what is outside it "
             "(a mailbox, a private channel, the live site, CI) is PASS only from a dated record "
             f"in `{OPERATIONS}` of what was set up and checked.", ""]  # fmt: skip
    for track, body in found.items():
        if track == "schema":
            continue
        assert isinstance(body, dict)
        lines += [
            f"## {track.capitalize()}: **{body['overall']}**",
            "",
            "| Item | Status | Evidence |",
            "| --- | --- | --- |",
        ]
        for row in body["items"]:
            lines.append(f"| {row['item']} | {row['status']} | {row['evidence']} |")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Write or check the report."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    found = assess()
    texts = {"docs/reference/onboarding-readiness.json": json.dumps(found, indent=2) + "\n",
             "docs/reference/onboarding-readiness.md": render(found)}  # fmt: skip
    stale = []
    for path, text in texts.items():
        if args.check:
            if _read(path) != text:
                stale.append(path)
        else:
            (REPO / path).write_text(text, "utf-8")
            print(f"wrote {path}")
    if stale:
        print(f"not current: {', '.join(stale)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
