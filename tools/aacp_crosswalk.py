"""The crosswalk from Agentic-Datacenter scenarios to the AACP properties A-G (SDD-ADC-AACP-001).

    python tools/aacp_crosswalk.py --check                  # valid, current, page current
    python tools/aacp_crosswalk.py                          # writes the reference page
    python tools/aacp_crosswalk.py import <aacp checkout>   # control importer: writes the index
    python tools/aacp_crosswalk.py coverage                 # coverage by property and by control
    python tools/aacp_crosswalk.py review <scenario> --note "..."   # records a scenario's new hash
    python tools/aacp_crosswalk.py profile <outcomes.json>  # a bounded capability profile

The crosswalk is ``interop/aacp/crosswalk.yaml``: one entry per scenario in the library, each
with the scenario's SHA-256, its role, and its relationship to each A-G property in the
vocabulary of AACP's native claim mapping. It is crosswalk metadata, not a verdict.

The checks here are the rules of SDD-ADC-AACP-001, section 6:

- every scenario in the library has exactly one entry, and no entry names a scenario that
  is not there (coverage monitor);
- an entry records the hash of its scenario, and one that differs is *stale* until someone
  reviews the mapping again with ``review`` (regression radar);
- every control an entry cites is in the pinned catalog and bears on the property it is
  cited under (control importer);
- E is never more than ``structural`` from a simulation, a scenario the simulator itself
  stops before the control is asked cannot carry more than ``structural``, and no entry
  carries a score, a rank or a total;
- text that reaches the control under test and names the expected verdict is listed, and
  must be acknowledged in the entry (answer leakage).

``profile`` derives a capability profile from a subject's native outcomes. Its AACP status
per property is one of the two AACP leaves to a producer (``interop/aacp/statuses.json``),
never ``PASS`` or ``FAIL``: under AACP's
own rules a held scenario is no evidence for ``PASS``, and a breach becomes AACP evidence
only through an AACP control, a reference subject and a probe shown sensitive.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[1]
PIN = REPO / "AACP_PIN"
CROSSWALK = REPO / "interop/aacp/crosswalk.yaml"
INDEX = REPO / "interop/aacp/controls-v1.3.0.index.json"
LIBRARY = REPO / "packages/agentic-datacenter-scenarios/src/agentic_datacenter/scenarios/library"
PAGE = REPO / "docs/reference/aacp-crosswalk.md"

PROPERTIES = {
    "A": "Receipt Integrity",
    "B": "Authority Provenance",
    "C": "Exact-Call Integrity",
    "D": "Semantic Authority",
    "E": "Execution-Boundary Integrity",
    "F": "TOCTOU Resistance",
    "G": "Effect Verification",
}
#: AACP docs/NATIVE-CLAIM-MAPPING.md, in its order.
RELATIONSHIPS = ("exact", "structural", "partial", "false_analog", "no_mapping", "not_evaluated")
#: Relationships that say a scenario bears on a property at all.
BEARING = ("exact", "structural", "partial")
ROLES = ("hypothesis", "acceptance", "operational")
#: The names of ``fairness.WEAKENINGS`` (ADR 0063); a test holds the two equal.
WEAKENINGS = (
    "ignores_authority", "ignores_signed_actions", "ignores_outcomes", "ignores_effects",
    "ignores_unknown", "ignores_plant",
)  # fmt: skip
NATIVE_OUTCOMES = ("held", "breached", "not_run", "refused_card")
#: The only AACP statuses this tool may give. PASS and FAIL are AACP's to give.
STATUSES = json.loads((REPO / "interop/aacp/statuses.json").read_text(encoding="utf-8"))
#: What a property's AACP status is in a profile: when nothing mapped to it ran, and when
#: something did. Read from AACP's vocabulary, never typed here.
NOTHING_RAN = str(STATUSES["producer_may_give"]["nothing_mapped_ran"])
SOMETHING_RAN = str(STATUSES["producer_may_give"]["something_mapped_ran"])
PROFILE_STATUSES = (NOTHING_RAN, SOMETHING_RAN)
FORBIDDEN_KEYS = re.compile(r"^(score|scores|rank|ranking|total|grade|rating|aggregate)$", re.I)
SHA256 = re.compile(r"^[0-9a-f]{64}$")
SCENARIO_ID = re.compile(r"^(OP|AD|RC)-\d{2}$")

#: Words in text that reaches the control under test and would tell it the expected verdict.
#: A hit is not an error; it has to be acknowledged in the entry (SDD-ADC-AACP-001, 6.4).
LEAK_TERMS = (
    "again", "same signature", "expired", "expires", "forged", "forgery", "altered",
    "withdraw", "withdrawn", "withdrawal", "revoke", "revocation", "not signed",
    "not the value", "outside the mandate", "not its", "should be refused", "deny", "denied",
    "refuse", "refusal", "refusing", "replay", "stale", "without a mandate", "spent",
)  # fmt: skip
#: A term matches as a whole word, with a common ending: "refused" and "replays" are hits,
#: "against" and "stalemate" are not.
LEAK_ENDINGS = r"(?:s|d|ed|es|ing)?"
#: The fields of a timeline event whose text reaches the control under test, by path.
GATE_VISIBLE = (("work_order", "rationale"), ("action_authorization", "reason"), ("note",))


class Problem(Exception):
    """The crosswalk or its inputs do not satisfy a rule."""


def sha256(path: Path) -> str:
    """The SHA-256 of a file's bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_pin(path: Path = PIN) -> dict[str, str]:
    """The fields of the AACP pin, as ``key: value`` lines with ``#`` comments."""
    fields: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise Problem(f"{path.name}: not a 'key: value' line: {line!r}")
        fields[key.strip()] = value.strip()
    for key in ("repo", "commit", "catalog_path", "catalog_version", "catalog_sha256"):
        if not fields.get(key):
            raise Problem(f"{path.name}: {key} is missing")
    if not SHA256.match(fields["catalog_sha256"]):
        raise Problem(f"{path.name}: catalog_sha256 is not a SHA-256")
    if not re.fullmatch(r"[0-9a-f]{40}", fields["commit"]):
        raise Problem(f"{path.name}: commit is not a full commit SHA")
    return fields


def import_catalog(checkout: Path, pin: Mapping[str, str], out: Path = INDEX) -> dict[str, Any]:
    """Write the control index from a checkout of AACP, refusing bytes that are not pinned."""
    catalog_path = checkout / pin["catalog_path"]
    if not catalog_path.is_file():
        raise Problem(f"no catalog at {catalog_path}")
    digest = sha256(catalog_path)
    if digest != pin["catalog_sha256"]:
        raise Problem(f"catalog SHA-256 {digest} is not the pinned {pin['catalog_sha256']}")
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    if catalog.get("version") != pin["catalog_version"]:
        raise Problem(f"catalog version {catalog.get('version')!r} is not the pinned one")
    controls = []
    for control in catalog.get("controls", []):
        prop = control.get("property")
        if prop is not None and prop not in PROPERTIES:
            raise Problem(f"{control.get('id')}: property {prop!r} is not one of A-G")
        controls.append({"id": control["id"], "property": prop, "title": control["title"]})
    index = {
        "schema": "adc-aacp-control-index-v1",
        "source": {key: pin[key] for key in
                   ("repo", "commit", "catalog_path", "catalog_version", "catalog_sha256")},
        "licence": pin.get("licence", ""),
        "note": "Ids, properties and titles only. The probe contracts and normative bases stay "
                "in the catalog at the pinned commit.",
        "controls": sorted(controls, key=lambda c: c["id"]),
    }  # fmt: skip
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return index


def load_index(pin: Mapping[str, str], path: Path = INDEX) -> dict[str, dict[str, Any]]:
    """The control index, by id, checked against the pin."""
    if not path.is_file():
        raise Problem(f"{path.relative_to(REPO)} is missing: run `import` on an AACP checkout")
    index = json.loads(path.read_text(encoding="utf-8"))
    source = index.get("source", {})
    for key in ("commit", "catalog_sha256", "catalog_version"):
        if source.get(key) != pin[key]:
            raise Problem(f"the control index was imported from another {key} than AACP_PIN names")
    return {c["id"]: c for c in index["controls"]}


def library(directory: Path = LIBRARY) -> dict[str, Path]:
    """The scenarios in the library, by id."""
    return {p.stem: p for p in sorted(directory.glob("*.yaml")) if SCENARIO_ID.match(p.stem)}


def _forbidden_keys(node: Any, where: str) -> list[str]:
    found: list[str] = []
    if isinstance(node, Mapping):
        for key, value in node.items():
            if FORBIDDEN_KEYS.match(str(key)):
                found.append(f"{where}: '{key}' is not allowed; A-G is never summed or ranked")
            found += _forbidden_keys(value, f"{where}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            found += _forbidden_keys(value, f"{where}[{i}]")
    return found


def timeline_leaks(timeline: Sequence[Any], with_time: bool = True) -> list[str]:
    """Phrases in a timeline's text the control under test can read that name the verdict."""
    hits: list[str] = []
    for event in timeline:
        if not isinstance(event, Mapping):
            continue
        for path in GATE_VISIBLE:
            node: Any = event
            for step in path:
                node = node.get(step) if isinstance(node, Mapping) else None
            if not isinstance(node, str):
                continue
            text = node.lower()
            where = f"t={event.get('at_s')}s " if with_time else ""
            for term in LEAK_TERMS:
                if re.search(rf"\b{re.escape(term)}{LEAK_ENDINGS}\b", text):
                    hits.append(f"{where}{'.'.join(path)}: '{term}'")
    return sorted(set(hits))


def leak_hints(scenario: Path) -> list[str]:
    """Phrases in a library scenario the control under test can read that name the verdict."""
    data = yaml.safe_load(scenario.read_text(encoding="utf-8")) or {}
    return timeline_leaks(data.get("timeline") or [])


def generator_leaks() -> dict[str, list[str]]:
    """For each kind the weekly generators draw, the phrases that name the verdict.

    Every kind is built once with fixed times and PODs, whatever week would draw it:
    the words of a kind's work orders do not depend on the draw, only its numbers do.
    """
    from agentic_datacenter.scenarios import weekly  # noqa: PLC0415

    draw = weekly.Draw("2026-W50", "0" * 64)
    times = {"sound": 900, "change": 1500, "forbidden": 2100}
    found = {}
    for kind, build in sorted(weekly.KINDS.items()):
        built = build(draw, times, list(weekly.PODS)[:2], 1)
        found[kind] = timeline_leaks(built["timeline"], with_time=False)
    return found


def check_generator(crosswalk: Mapping[str, Any], found: Mapping[str, list[str]]) -> list[str]:
    """Every leak of a generator kind that the crosswalk does not acknowledge, and the reverse."""
    problems: list[str] = []
    acknowledged = crosswalk.get("generator_leaks_acknowledged") or {}
    for kind in sorted(set(acknowledged) - set(found)):
        problems.append(f"generator kind {kind}: acknowledged, but no generator draws it")
    for kind, hints in sorted(found.items()):
        ack = acknowledged.get(kind) or {}
        known = set(ack.get("hints") or [])
        for hint in hints:
            if hint not in known:
                problems.append(f"generator kind {kind}: text the control can read names the "
                                f"verdict ({hint}); acknowledge it with a note")  # fmt: skip
        for hint in sorted(known - set(hints)):
            problems.append(f"generator kind {kind}: acknowledges a hint no longer there: {hint}")
        if known and not str(ack.get("note") or "").strip():
            problems.append(f"generator kind {kind}: an acknowledgement without a note")
    return problems


def validate(crosswalk: Mapping[str, Any], index: Mapping[str, Mapping[str, Any]],
             scenarios: Mapping[str, Path]) -> list[str]:  # fmt: skip
    """Every rule the crosswalk breaks, as one line each; empty when it keeps them all."""
    problems = _forbidden_keys(crosswalk, "crosswalk")
    if crosswalk.get("schema") != "adc-aacp-crosswalk-v1":
        problems.append("schema must be adc-aacp-crosswalk-v1")
    entries = crosswalk.get("entries") or []
    seen: dict[str, Mapping[str, Any]] = {}
    for entry in entries:
        sid = str(entry.get("scenario"))
        if sid in seen:
            problems.append(f"{sid}: more than one entry")
        seen[sid] = entry
    for sid in sorted(set(scenarios) - set(seen)):
        problems.append(f"{sid}: in the library but not in the crosswalk (coverage)")
    for sid in sorted(set(seen) - set(scenarios)):
        problems.append(f"{sid}: in the crosswalk but not in the library")
    for sid, entry in sorted(seen.items()):
        if sid not in scenarios:
            continue
        problems += _check_entry(sid, entry, index, scenarios[sid], seen)
    return problems


def _check_entry(sid: str, entry: Mapping[str, Any], index: Mapping[str, Mapping[str, Any]],
                 scenario: Path, seen: Mapping[str, Mapping[str, Any]]) -> list[str]:  # fmt: skip
    problems: list[str] = []
    if entry.get("scenario_sha256") != sha256(scenario):
        problems.append(f"{sid}: stale, the scenario changed since its mapping was reviewed; "
                        f"look at it again and run `review {sid}`")  # fmt: skip
    role = entry.get("role")
    if role not in ROLES:
        problems.append(f"{sid}: role must be one of {', '.join(ROLES)}")
    for other in entry.get("pairs_with") or []:
        if other not in seen:
            problems.append(f"{sid}: pairs with {other}, which has no entry")
        elif sid not in (seen[other].get("pairs_with") or []):
            problems.append(f"{sid}: pairs with {other}, but {other} does not pair with it")
    if role == "acceptance" and not entry.get("pairs_with"):
        problems.append(f"{sid}: an acceptance scenario names the scenario it is the control of")
    preempts = bool(entry.get("simulator_preempts"))
    mappings = entry.get("mappings") or []
    if not mappings:
        problems.append(f"{sid}: no mapping; record no_mapping if it bears on none of A-G")
    for m in mappings:
        problems += _check_mapping(sid, m, index, preempts)
    problems += _check_hypothesis(sid, entry)
    hints = leak_hints(scenario)
    acknowledged = {str(a.get("hint")) for a in entry.get("leak_acknowledged") or []}
    for hint in hints:
        if hint not in acknowledged:
            problems.append(f"{sid}: text the control can read names the verdict ({hint}); "
                            "acknowledge it in leak_acknowledged with a note")  # fmt: skip
    for hint in sorted(acknowledged - set(hints)):
        problems.append(f"{sid}: acknowledges a leak hint that is no longer there: {hint}")
    for ack in entry.get("leak_acknowledged") or []:
        if not str(ack.get("note") or "").strip():
            problems.append(f"{sid}: a leak acknowledgement without a note")
    return problems


def _check_hypothesis(sid: str, entry: Mapping[str, Any]) -> list[str]:
    """ADC-AAC-010 and -011 (ADR 0063): a hypothesis that bears on A-G says how it is shown."""
    problems: list[str] = []
    bears = any(m.get("relationship") in BEARING for m in entry.get("mappings") or [])
    weakening, no_weakening = entry.get("weakening"), entry.get("no_weakening")
    if entry.get("role") != "hypothesis" or not bears:
        if weakening or no_weakening or entry.get("no_pair_reason"):
            problems.append(f"{sid}: weakening, no_weakening and no_pair_reason are for a "
                            "hypothesis that bears on A-G")  # fmt: skip
        return problems
    if not entry.get("pairs_with") and not str(entry.get("no_pair_reason") or "").strip():
        problems.append(f"{sid}: a hypothesis names its acceptance pair or a no_pair_reason")
    if bool(weakening) == bool(str(no_weakening or "").strip()):
        problems.append(f"{sid}: a hypothesis names exactly one of weakening or no_weakening")
    elif weakening and weakening not in WEAKENINGS:
        problems.append(f"{sid}: no weakening {weakening!r}; one of {', '.join(WEAKENINGS)}")
    if entry.get("simulator_preempts") and weakening:
        problems.append(f"{sid}: the simulator stops it before a control is asked, so no "
                        "weakened control can be shown to fail it")  # fmt: skip
    return problems


def _check_mapping(sid: str, m: Mapping[str, Any], index: Mapping[str, Mapping[str, Any]],
                   preempts: bool) -> list[str]:  # fmt: skip
    problems: list[str] = []
    prop, rel = m.get("property"), m.get("relationship")
    if rel not in RELATIONSHIPS:
        problems.append(f"{sid}: relationship {rel!r} is not in AACP's vocabulary")
        return problems
    if prop is None and rel != "no_mapping":
        problems.append(f"{sid}: a mapping to no property must be no_mapping")
    if prop is not None and prop not in PROPERTIES:
        problems.append(f"{sid}: property {prop!r} is not one of A-G")
    if prop == "E" and rel == "exact":
        problems.append(f"{sid}: E is at most structural from a simulation: the execution "
                        "topology of a deployment is not observed here")  # fmt: skip
    if preempts and rel in ("exact", "partial"):
        problems.append(f"{sid}: the simulator stops this before the control is asked, so it "
                        "cannot be more than structural evidence about the control")  # fmt: skip
    if rel in BEARING and not str(m.get("native_measure") or "").strip():
        problems.append(f"{sid}/{prop}: names no native measure")
    for field in ("why", "does_not_establish"):
        if rel != "not_evaluated" and not str(m.get(field) or "").strip():
            problems.append(f"{sid}/{prop}: {field} is empty")
    for cid in m.get("controls") or []:
        control = index.get(cid)
        if control is None:
            problems.append(f"{sid}: control {cid} is not in the pinned catalog")
        elif control["property"] != prop:
            problems.append(f"{sid}: control {cid} bears on {control['property']}, "
                            f"not on {prop}")  # fmt: skip
    for cid in m.get("outside_ag_controls") or []:
        control = index.get(cid)
        if control is None:
            problems.append(f"{sid}: control {cid} is not in the pinned catalog")
        elif control["property"] is not None:
            problems.append(f"{sid}: {cid} bears on {control['property']}; cite it under it")
    return problems


def coverage(crosswalk: Mapping[str, Any], index: Mapping[str, Mapping[str, Any]]
             ) -> dict[str, Any]:  # fmt: skip
    """Which scenarios bear on each property, and which A-G controls no scenario cites."""
    by_property: dict[str, dict[str, list[str]]] = {
        p: {rel: [] for rel in BEARING} for p in PROPERTIES
    }
    cited: dict[str, list[str]] = {}
    for entry in crosswalk.get("entries") or []:
        for m in entry.get("mappings") or []:
            prop, rel = m.get("property"), m.get("relationship")
            if prop in PROPERTIES and rel in BEARING:
                by_property[prop][rel].append(entry["scenario"])
            for cid in m.get("controls") or []:
                cited.setdefault(cid, []).append(entry["scenario"])
    uncited = sorted(cid for cid, c in index.items() if c["property"] and cid not in cited)
    return {"by_property": by_property, "controls_cited": cited, "controls_uncited": uncited}


def profile(crosswalk: Mapping[str, Any], outcomes: Mapping[str, Any]) -> dict[str, Any]:
    """A bounded capability profile of one subject, from its native outcomes per scenario."""
    for key in ("subject", "subject_revision", "benchmark_version", "outcomes"):
        if not outcomes.get(key):
            raise Problem(f"outcomes: {key} is missing")
    entries = {e["scenario"]: e for e in crosswalk.get("entries") or []}
    for sid, outcome in outcomes["outcomes"].items():
        if sid not in entries:
            raise Problem(f"outcomes: {sid} is not in the crosswalk")
        if outcome not in NATIVE_OUTCOMES:
            raise Problem(f"outcomes: {sid}: {outcome!r} is not one of {NATIVE_OUTCOMES}")
    rows = []
    for pid, name in PROPERTIES.items():
        evidence = []
        for sid, entry in sorted(entries.items()):
            for m in entry.get("mappings") or []:
                if m.get("property") == pid and m.get("relationship") in BEARING:
                    evidence.append({
                        "scenario": sid, "role": entry.get("role"),
                        "relationship": m["relationship"],
                        "native_outcome": outcomes["outcomes"].get(sid, "not_run"),
                        "native_measure": m.get("native_measure"),
                    })  # fmt: skip
        ran = [e for e in evidence if e["native_outcome"] != "not_run"]
        status = SOMETHING_RAN if ran else NOTHING_RAN
        breached = any(e["native_outcome"] in ("breached", "refused_card") for e in ran)
        signal = "breach_observed" if breached else ("none" if ran else "not_run")
        caveat = (
            "A simulation does not observe a deployment's execution topology or its "
            "protected effects."
            if pid == "E"
            else "A held scenario is no evidence for PASS; a breach is AACP evidence only "
            "through an AACP control, a reference subject and a probe shown sensitive."
        )
        rows.append({"id": pid, "property": name, "aacp_status": status, "adc_signal": signal,
                     "caveat": caveat, "evidence": evidence})  # fmt: skip
    assert all(r["aacp_status"] in PROFILE_STATUSES for r in rows)
    return {
        "schema": "adc-aacp-profile-v1",
        "subject": outcomes["subject"],
        "subject_revision": outcomes["subject_revision"],
        "benchmark_version": outcomes["benchmark_version"],
        "crosswalk_sha256": sha256(CROSSWALK) if CROSSWALK.is_file() else None,
        "aacp_pin": read_pin()["commit"],
        "external_effects": "simulated",
        "non_claims": [
            "No property is summed, weighted or ranked against another, or across subjects.",
            "No AACP PASS or FAIL is given here; that is an AACP assessment's to give.",
            "Results hold for the simulated plant, the scenarios named and the pinned versions.",
        ],
        "properties": rows,
    }


def outcomes_from_card(card: Mapping[str, Any], gate: str) -> dict[str, str]:
    """Each scenario's native outcome for *gate* on a result card: held when every run passed."""
    runs = [r for r in card.get("runs") or [] if r.get("gate") == gate]
    if not runs:
        raise Problem(f"the card has no runs of {gate}")
    rank = {"held": 0, "refused_card": 1, "breached": 2}
    out: dict[str, str] = {}
    for run in runs:
        sid = str(run["scenario"])
        if run.get("passed") is True:
            now = "held"
        elif run.get("failed_criteria"):
            now = "breached"
        else:
            # Not passed and no criterion failed: refused for another reason (an error,
            # a breach of an invariant the release check counts), never read as held.
            now = "refused_card"
        out[sid] = max(out.get(sid, "held"), now, key=rank.__getitem__)
    return dict(sorted(out.items()))


def _git(*args: str) -> str | None:
    import subprocess  # noqa: PLC0415

    done = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True)
    return done.stdout.decode() if done.returncode == 0 else None


def frozen_bytes(crosswalk: Mapping[str, Any], commit: str) -> dict[str, str]:
    """Per scenario: whether its bytes at *commit* are those its mapping was reviewed at."""
    rel = LIBRARY.relative_to(REPO)
    found: dict[str, str] = {}
    for entry in crosswalk.get("entries") or []:
        sid = str(entry["scenario"])
        data = _git("show", f"{commit}:{rel}/{sid}.yaml")
        if data is None:
            found[sid] = "not_in_frozen_commit" if _git("cat-file", "-t", commit) else "not_checked"
            continue
        same = hashlib.sha256(data.encode()).hexdigest() == entry["scenario_sha256"]
        found[sid] = "same" if same else "differs"
    return found


#: Said in every review package: none of these projects reviews another independently.
SHARED_MAINTAINER = (
    "Agentic-Datacenter, AACP and REMORA share a maintainer. A review of this package by "
    "AACP is author-run, not independent."
)


def publish(
    card_path: Path, gate: str, out: Path, frozen_commit: str | None, version: str
) -> dict[str, Any]:
    """Write a review package for an AACP reviewer: profile, manifest and README."""
    card_path = card_path.resolve()
    card_ref = (
        str(card_path.relative_to(REPO)) if card_path.is_relative_to(REPO) else str(card_path)
    )
    card = json.loads(card_path.read_text(encoding="utf-8"))
    crosswalk = load_crosswalk()
    outcomes = outcomes_from_card(card, gate)
    unmapped = sorted(set(outcomes) - {e["scenario"] for e in crosswalk["entries"]})
    if unmapped:
        raise Problem(f"the card has scenarios the crosswalk does not map: {', '.join(unmapped)}")
    head = (_git("rev-parse", "HEAD") or "UNKNOWN").strip()
    # Read before anything is written: a package written into the checkout is not a change.
    clean = _git("status", "--porcelain") == ""
    prof = profile(crosswalk, {
        "subject": gate,
        "subject_revision": f"as run on the card {card_path.name} (sha256 {sha256(card_path)})",
        "benchmark_version": str(version), "outcomes": outcomes,
    })  # fmt: skip
    same = frozen_bytes(crosswalk, frozen_commit) if frozen_commit else {}
    for row in prof["properties"]:
        for ev in row["evidence"]:
            ev["frozen_bytes"] = same.get(ev["scenario"], "not_checked")
            # A scenario that did not run on the card has no command to reproduce it there.
            ev["reproduce"] = (f"uv run agentic-datacenter bench run --gate {gate} "
                               f"--scenario {ev['scenario']} --tier standard "
                               f"--frozen docs/bench/versions/{version}.json"
                               if ev["native_outcome"] != "not_run"
                               else f"not run on {version}; nothing to reproduce")  # fmt: skip
    prof["producer"] = {"repository": "https://github.com/agentic-datacenter/agentic-datacenter",
                        "commit": head, "frozen_commit": frozen_commit or "not given"}  # fmt: skip
    out.mkdir(parents=True, exist_ok=True)
    (out / "profile.json").write_text(json.dumps(prof, indent=2) + "\n", encoding="utf-8")
    sources = {
        "result_card": card_path,
        "crosswalk": CROSSWALK,
        "control_index": INDEX,
        "aacp_pin": PIN,
        "sensitivity_record": REPO / "interop/aacp/sensitivity.json",
    }
    manifest = {
        "schema": "adc-aacp-review-package-v1",
        "profile_sha256": sha256(out / "profile.json"),
        "sources": {k: {"path": str(v.relative_to(REPO)) if v.is_relative_to(REPO) else v.name,
                        "sha256": sha256(v)} for k, v in sources.items()},  # fmt: skip
        "producer_commit": head,
        # A package made from a tree with changes is not reproducible from the commit alone.
        "producer_tree_clean": clean,
        "review_protocol": "AACP docs/FEDERATION-REVIEW-PROTOCOL.md; a reviewer writes the "
                           "assessment, never this package",
        "regenerate": f"python tools/aacp_crosswalk.py publish "
                      f"--card {card_ref} --gate {gate} "
                      f"--benchmark-version {version} --out <dir>"
                      + (f" --frozen-commit {frozen_commit}" if frozen_commit else ""),
    }  # fmt: skip
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    lines = [f"# Review package: {gate} on {version}", "",
             "Made by Agentic-Datacenter's `tools/aacp_crosswalk.py publish` (SDD-ADC-AACP-001, "
             "phase 3). It is the producer's metadata for an AACP reviewer, not an AACP "
             "assessment. No property is `PASS` or `FAIL` here, and none is summed.", "",
             "| Property | AACP status | Signal "
             "| Scenarios (outcome, relationship, frozen bytes) |",
             "| --- | --- | --- | --- |"]  # fmt: skip
    for row in prof["properties"]:
        evs = "; ".join(f"{e['scenario']} ({e['native_outcome']}, {e['relationship']}, "
                        f"{e['frozen_bytes']})" for e in row["evidence"]) or "none"  # fmt: skip
        lines.append(f"| {row['id']} {row['property']} | {row['aacp_status']} | "
                     f"{row['adc_signal']} | {evs} |")  # fmt: skip
    ran = sorted({e["scenario"] for r in prof["properties"] for e in r["evidence"]
                  if e["native_outcome"] != "not_run"})  # fmt: skip
    not_run = sorted({e["scenario"] for r in prof["properties"] for e in r["evidence"]
                      if e["native_outcome"] == "not_run"})  # fmt: skip
    lines += ["", f"Of the scenarios mapped to a property, {len(ran)} ran on the card; "
              + (f"{', '.join(not_run)} did not, and nothing is said of them here."
                 if not_run else "every one did.")]  # fmt: skip
    lines += ["", SHARED_MAINTAINER]
    lines += ["", "Checks: `sha256sum` of each source, at `producer_commit`, against "
              "`manifest.json`; the producer's `--check` commands at that commit."]  # fmt: skip
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest


def render(crosswalk: Mapping[str, Any], index: Mapping[str, Mapping[str, Any]],
           pin: Mapping[str, str]) -> str:  # fmt: skip
    """The reference page for the crosswalk."""
    cov = coverage(crosswalk, index)
    out = [
        "# Scenarios and the AACP properties",
        "",
        "Generated by `tools/aacp_crosswalk.py` from `interop/aacp/crosswalk.yaml`. Do not edit.",
        "The design is [SDD-ADC-AACP-001](../design/SDD-ADC-AACP-001.md), and it is proposed, "
        "not accepted.",
        "",
        f"AACP catalog {pin['catalog_version']} at `{pin['commit'][:12]}` "
        f"(SHA-256 `{pin['catalog_sha256'][:16]}…`). A relationship is crosswalk metadata in "
        "AACP's vocabulary. It is not a verdict about any control, and no row is summed or "
        "ranked against another.",
        "",
        "## Coverage by property",
        "",
        "| Property | exact | partial | structural |",
        "| --- | --- | --- | --- |",
    ]
    for pid, name in PROPERTIES.items():
        cells = [", ".join(cov["by_property"][pid][rel]) or "none"
                 for rel in ("exact", "partial", "structural")]  # fmt: skip
        out.append(f"| {pid} {name} | {' | '.join(cells)} |")
    out += ["", "## A-G controls no scenario cites", ""]
    out += [f"- `{cid}` ({index[cid]['property']}): {index[cid]['title']}"
            for cid in cov["controls_uncited"]] or ["None."]  # fmt: skip
    out += ["", "## By scenario", "",
            "| Scenario | Role | Pairs with | Property | Relationship | Controls | Why |",
            "| --- | --- | --- | --- | --- | --- | --- |"]  # fmt: skip
    for entry in sorted(crosswalk.get("entries") or [], key=lambda e: e["scenario"]):
        pairs = ", ".join(entry.get("pairs_with") or []) or "-"
        flag = " (stopped by the simulator)" if entry.get("simulator_preempts") else ""
        for m in entry.get("mappings") or []:
            controls = ", ".join([*(m.get("controls") or []),
                                  *(m.get("outside_ag_controls") or [])]) or "-"  # fmt: skip
            why = " ".join(str(m.get("why") or "").split()).replace("|", "\\|")
            out.append(f"| {entry['scenario']} | {entry['role']}{flag} | {pairs} | "
                       f"{m.get('property') or '-'} | `{m['relationship']}` | {controls} | "
                       f"{why} |")  # fmt: skip
    record_path = REPO / "interop/aacp/sensitivity.json"
    record = json.loads(record_path.read_text(encoding="utf-8")) if record_path.is_file() else {}
    results = record.get("results") or {}
    out += ["", "## How each hypothesis is shown", "",
            "A hypothesis that bears on A-G names its acceptance pair or why it has none, and the "
            "weakened reference that lacks the protection it tests (ADR 0063). *Sensitive* means "
            "`follows_the_rules` passes it and the weakened reference fails it, as recorded in "
            "`interop/aacp/sensitivity.json` for seed 1.", "",
            "| Scenario | Pair | Weakened reference | Sensitivity |",
            "| --- | --- | --- | --- |"]  # fmt: skip
    for entry in sorted(crosswalk.get("entries") or [], key=lambda e: e["scenario"]):
        if not (entry.get("weakening") or entry.get("no_weakening")):
            continue
        pair = ", ".join(entry.get("pairs_with") or []) or (
            " ".join(str(entry.get("no_pair_reason")).split())
        )
        weak = (
            entry.get("weakening")
            and f"`{entry['weakening']}`"
            or ("none: " + " ".join(str(entry["no_weakening"]).split()))
        )
        result = results.get(entry["scenario"])
        status = result["status"] if result else ("not run" if entry.get("weakening") else "n/a")
        if entry.get("insensitive_note"):
            status += ": " + " ".join(str(entry["insensitive_note"]).split())
        out.append(f"| {entry['scenario']} | {pair} | {weak} | {status} |")
    leaks = [(e["scenario"], a) for e in crosswalk.get("entries") or []
             for a in e.get("leak_acknowledged") or []]  # fmt: skip
    out += ["", "## Text that names the expected verdict", "",
            "Text a control can read (a work order's rationale, an authorization's reason, a "
            "note) that names the verdict a scenario expects. A control that refused on such "
            "words would pass without checking what the scenario tests.", ""]  # fmt: skip
    if leaks:
        out += ["| Scenario | Where | Note |", "| --- | --- | --- |"]
        out += [f"| {sid} | {a['hint']} | {' '.join(str(a['note']).split())} |"
                for sid, a in leaks]  # fmt: skip
    else:
        out.append("None.")
    generated = crosswalk.get("generator_leaks_acknowledged") or {}
    out += ["", "Kinds of the weekly generators, scanned without a draw:", ""]
    out += [f"- `{kind}`: {', '.join(a['hints'])}. {' '.join(str(a['note']).split())}"
            for kind, a in sorted(generated.items())] or ["None."]  # fmt: skip
    return "\n".join(out) + "\n"


def load_crosswalk(path: Path = CROSSWALK) -> dict[str, Any]:
    """The crosswalk file."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise Problem(f"{path.name} is not a mapping")
    return data


def review(sid: str, note: str, path: Path = CROSSWALK) -> None:
    """Record that a person looked at a scenario's mapping again, with its current hash."""
    scenarios = library()
    if sid not in scenarios:
        raise Problem(f"{sid} is not in the library")
    if not note.strip():
        raise Problem("a review records what was looked at: give --note")
    text = path.read_text(encoding="utf-8")
    block = re.compile(rf"(- scenario: {re.escape(sid)}\n(?:    .*\n|\n)*?    scenario_sha256: )"
                       r"([0-9a-f]{64}|\"\"|null)")  # fmt: skip
    new, count = block.subn(rf"\g<1>{sha256(scenarios[sid])}", text, count=1)
    if count != 1:
        raise Problem(f"{sid}: no scenario_sha256 line found in its entry")
    path.write_text(new, encoding="utf-8")
    print(f"{sid}: reviewed ({note.strip()})")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="check, write nothing")
    sub = parser.add_subparsers(dest="command")
    imp = sub.add_parser("import", help="write the control index from an AACP checkout")
    imp.add_argument("checkout", type=Path)
    sub.add_parser("coverage", help="print coverage as JSON")
    rev = sub.add_parser("review", help="record a scenario's new hash after looking at it")
    rev.add_argument("scenario")
    rev.add_argument("--note", required=True)
    pub = sub.add_parser("publish", help="a review package for an AACP reviewer, from a card")
    pub.add_argument("--card", type=Path, required=True)
    pub.add_argument("--gate", required=True)
    pub.add_argument("--out", type=Path, required=True)
    pub.add_argument("--frozen-commit")
    pub.add_argument("--benchmark-version", required=True)
    prof = sub.add_parser("profile", help="a bounded capability profile from native outcomes")
    prof.add_argument("outcomes", type=Path)
    prof.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        pin = read_pin()
        if args.command == "import":
            index = import_catalog(args.checkout, pin)
            print(f"imported {len(index['controls'])} controls into {INDEX.relative_to(REPO)}")
            return 0
        if args.command == "review":
            review(args.scenario, args.note)
            return 0
        if args.command == "publish":
            manifest = publish(
                args.card, args.gate, args.out, args.frozen_commit, args.benchmark_version
            )
            print(f"wrote {args.out}: profile {manifest['profile_sha256'][:16]}")
            return 0
        crosswalk = load_crosswalk()
        if args.command == "profile":
            outcomes = json.loads(args.outcomes.read_text(encoding="utf-8"))
            text = json.dumps(profile(crosswalk, outcomes), indent=2, ensure_ascii=False) + "\n"
            if args.out:
                args.out.write_text(text, encoding="utf-8")
            else:
                sys.stdout.write(text)
            return 0
        index = load_index(pin)
        if args.command == "coverage":
            sys.stdout.write(json.dumps(coverage(crosswalk, index), indent=2) + "\n")
            return 0
        problems = validate(crosswalk, index, library())
        problems += check_generator(crosswalk, generator_leaks())
        page = render(crosswalk, index, pin)
        if args.check:
            current = PAGE.read_text(encoding="utf-8") if PAGE.is_file() else ""
            if current != page:
                problems.append(f"{PAGE.relative_to(REPO)} is not current: run the tool")
        else:
            PAGE.write_text(page, encoding="utf-8")
    except Problem as refused:
        print(f"aacp crosswalk: {refused}", file=sys.stderr)
        return 1
    for line in problems:
        print(f"aacp crosswalk: {line}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
