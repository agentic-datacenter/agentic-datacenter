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


def _ops(key: str, needs: tuple[str, ...], otherwise: tuple[str, str],
         track: str | None = None) -> tuple[str, str]:  # fmt: skip
    """PASS from a dated record of what was set up and checked; *otherwise* without one."""
    import yaml  # noqa: PLC0415

    text = _read(OPERATIONS)
    record = ((yaml.safe_load(text) or {}).get("records") or {}).get(key) if text else None
    if not isinstance(record, dict) or not record.get("date"):
        return otherwise
    missing = [n for n in needs if not record.get(n)]
    if missing or (track and track not in record.get("tracks", [track])):
        return ("FAIL", f"the record {key} in {OPERATIONS} lacks {', '.join(missing) or track}")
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


def _denied(sentence: str, start: int) -> bool:
    """Whether a word at *start* is denied in its own clause ("no maker is a partner")."""
    clause = re.split(r"[,;:\u2014\u2013(]|\bbut\b", sentence[:start])[-1]
    return bool(NEGATION.search(" ".join(clause.split()[-6:])))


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
              "docs/reference/grid-capabilities.md")  # fmt: skip
EQUIPMENT_PAGES = ("docs/guides/bring-your-own-equipment.md",
                   "docs/guides/how-contributions-are-handled.md",
                   "docs/reference/equipment-directory.md",
                   "docs/reference/contribution-emails.md",
                   ".github/ISSUE_TEMPLATE/equipment-registration.yml",
                   "outreach/README.md", "outreach/equipment.md", "README.md")  # fmt: skip

ITEMS: dict[str, list[Item]] = {
    "equipment": [
        ("site", "Documentation website is accessible", True,
         lambda: _ops("live_site", ("commit", "pages"),
                      ("NOT_TESTED", "the live site is checked after merge, and recorded"))),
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
         lambda: _ops("email_intake", ("mailbox", "test", "operated"),
                      ("BLOCKED", "no mailbox is set up for intake, and no message was tested"),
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
         lambda: _ops("private_channel", ("kind", "verified", "procedure"),
                      ("BLOCKED", "no private transfer channel is set up and checked"))
         if "## Keeping and deleting" in _read("docs/guides/confidential-contributions.md")
         else ("FAIL", "no procedure for keeping and deleting confidential data")),
        ("security", "Security tests pass", True,
         lambda: _ops("ci", ("commit", "conclusion"),
                      ("NOT_TESTED", "tests/conformance/test_onboarding_equipment.py runs them "
                       "in CI; known only from a recorded CI run"))),
        ("ci", "CI is green", True,
         lambda: _ops("ci", ("commit", "conclusion"),
                      ("NOT_TESTED", "known only from a recorded CI run on the main branch"))),
        ("claims", "No misleading manufacturer claims", True,
         lambda: _clean(EQUIPMENT_PAGES, MISLEADING, "a claim of partnership or endorsement")),
        ("promises", "No unsupported promises", True,
         lambda: _clean(EQUIPMENT_PAGES, OVERPROMISE, "a promise of something not set up")),
    ],
    "grid": [
        ("site", "Landing page works", True,
         lambda: _ops("live_site", ("commit", "pages"),
                      ("NOT_TESTED", "the live site is checked after merge, and recorded"))),
        ("links", "Submission links work", True,
         lambda: _page_links("docs/guides/bring-your-grid-requirements.md",
                             ("mailto:support@luftfiber.no?subject=Grid%20Contribution",
                              "template=grid-requirements.yml", "#advanced-contribution"))),
        ("form", "GitHub form works", True,
         lambda: _form(".github/ISSUE_TEMPLATE/grid-requirements.yml", 2)),
        ("no_account", "No GitHub account is needed for email contributions", True,
         lambda: ("PASS", "the landing page and the form say so")
         if "no GitHub account is needed" in _read(".github/ISSUE_TEMPLATE/grid-requirements.yml")
         else ("FAIL", "not said")),
        ("email_operational", "Email intake works", True,
         lambda: _ops("email_intake", ("mailbox", "test", "operated"),
                      ("BLOCKED", "no mailbox is set up for intake, and no message was tested"),
                      "grid")),
        ("ingestion", "Document ingestion is demonstrated", True,
         lambda: _report(f"{GR}/a-public-document/report.md",
                         ("made: requirements file", "Result: "))),
        ("provenance", "Source provenance is preserved", True,
         lambda: _report(f"{GR}/a-public-document/example-land-v1.yaml",
                         ("digest: sha256:", "sections:", "contribution: GR-"))),
        ("status", "Regulatory status is correctly classified", True,
         lambda: _report(f"{GR}/a-public-document/example-land-v1.yaml",
                         ("status: proposed", "As the document states: consultation"))),
        ("versions", "Requirements are versioned", True,
         lambda: _report(f"{GR}/b-revised/report.md", ("supersedes `example-land-v1`",
                                                      "both are kept: PASS"))),
        ("validation", "Validation works", True,
         lambda: _report(f"{GR}/b-revised/report.md", ("PASS: the requirements file is valid",))),
        ("simulation", "Simulation integration works", True,
         lambda: _report(f"{GR}/b-revised/report.md", ("Result: 4 met", "Result: 4 too close"))),
        ("report", "Contributor feedback works", True,
         lambda: _report(f"{GR}/c-unclear/report.md", ("NOT_TESTED: no requirements file",),
                         ("PASS: the requirements file",))),
        ("confidential", "Confidentiality controls are established", True,
         lambda: _ops("private_channel", ("kind", "verified", "procedure"),
                      ("BLOCKED", "no private transfer channel is set up and checked"))
         if "## Keeping and deleting" in _read("docs/guides/confidential-contributions.md")
         else ("FAIL", "no procedure for keeping and deleting confidential data")),
        ("negative", "Negative controls pass", True,
         lambda: _ops("ci", ("commit", "conclusion"),
                      ("NOT_TESTED", "tests/conformance/test_onboarding_grid.py runs them in "
                       "CI; known only from a recorded CI run"))),
        ("doc_links", "Documentation links work", True,
         lambda: _ops("live_site", ("commit", "pages"),
                      ("NOT_TESTED", "the live site is checked after merge, and recorded"))),
        ("ci", "CI is green", True,
         lambda: _ops("ci", ("commit", "conclusion"),
                      ("NOT_TESTED", "known only from a recorded CI run on the main branch"))),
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
