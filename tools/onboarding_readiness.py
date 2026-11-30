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
EQUIPMENT_PAGES = ("docs/guides/bring-your-own-equipment.md",
                   "docs/guides/how-contributions-are-handled.md",
                   "docs/reference/equipment-directory.md",
                   "docs/reference/contribution-emails.md",
                   ".github/ISSUE_TEMPLATE/equipment-registration.yml",
                   "outreach/README.md", "outreach/equipment.md", "README.md")  # fmt: skip

ITEMS: dict[str, list[Item]] = {
    "equipment": [
        ("site", "Documentation website is accessible", True,
         lambda: ("NOT_TESTED", "the pages build in CI (mkdocs --strict); the live site is "
                  "checked after merge")),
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
         lambda: ("BLOCKED", "no mailbox integration is configured: replies and ids are by "
                  "hand with tools/intake.py; no automated message was tested")),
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
         lambda: ("BLOCKED", "the process is written down; no private transfer channel, "
                  "retention procedure or NDA template is in place yet")),
        ("security", "Security tests pass", True,
         lambda: ("NOT_TESTED", "tests/conformance/test_onboarding_equipment.py runs them in "
                  "CI; this report does not run tests")),
        ("ci", "CI is green", True,
         lambda: ("NOT_TESTED", "known only from the pull request's checks")),
        ("claims", "No misleading manufacturer claims", True,
         lambda: _clean(EQUIPMENT_PAGES, MISLEADING, "a claim of partnership or endorsement")),
        ("promises", "No unsupported promises", True,
         lambda: _clean(EQUIPMENT_PAGES, OVERPROMISE, "a promise of something not set up")),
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
             "(a mailbox, a private channel, the live site, CI) is BLOCKED or NOT_TESTED until "
             "shown.", ""]  # fmt: skip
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
