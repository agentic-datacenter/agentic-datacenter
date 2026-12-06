"""Check every published result a second time, from its own files, by one rule for everyone.

    python tools/check_results.py                  # what needs no network
    python tools/check_results.py --attestations   # and each attestation, with `gh`
    python tools/check_results.py --require-results  # and fail when nothing is published

With no published result at all the check says N/A and exits 0; with
``--require-results`` it says INCOMPLETE and exits 1, as it does for a result
folder under ``results/`` that no entry lists.

A result is listed in a participant's entry (``docs/bench/participants/<id>.yaml``)
and its files lie beside its card. Whoever made it, it is checked here again:

1. The files are the ones ``provenance.json`` lists, and it names a code commit.
2. The card is of the frozen benchmark version the result names, hash for hash.
3. The system's gate ran on the card, and the card is complete: a result of a run
   that did not finish, or of a gate that failed to answer, is not published.
4. Each gate's verdict in ``check.txt`` is the one worked out again here from the card.
5. The card holds exactly one run of the entry's gate and of each reference control
   for every scripted agent, scenario of the frozen version, variant and seed, one
   run with no agent for each place, and one result row for each gate and agent,
   with held-out figures when it was run with held-out variants. The figures a page
   shows are worked out again from those runs.
6. From ``benchmark-v1.10`` (Season 2), its reference controls' rows are the canonical
   rows the maintainers computed for its version (``results/canonical/<version>.json``,
   release check K3). A result of a version with none, ``benchmark-v1.9`` and older, is
   not checked against them, and the check says so.
7. With ``--attestations``: an ``attested`` result's ``provenance.json`` is attested
   (``gh attestation verify``) in the repository of the run the entry names, by that
   very run, from the commit the record names.
7. A season's Track D (``track: D``, ADR 0069) is also of the season's frozen
   version, complete for publication, with the held-out variants of the season's
   round, made at the version the registration named at the deadline, with the gate
   started from that checkout (``tools/track_d.py``). Its large files are read
   uncompressed (``tools/cards.py``).

Nothing of a participant is run: only its files are read. A failure lists what and why.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time  # noqa: TID251 - a pause between tries of a network call, not simulated time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from agentic_datacenter.scenarios import canonical
from agentic_datacenter.scenarios.provenance import (
    RECORD_NAME,
    VERIFICATION_CARD,
    verify_record,
)
from agentic_datacenter.scenarios.release_gate import status

REPO = Path(__file__).resolve().parents[1]
ENTRIES = REPO / "docs/bench/participants"
SELF = "agentic-datacenter/agentic-datacenter"
RUN = re.compile(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)/actions/runs/(\d+)")
#: A verdict line of ``check.txt``: the gate, then what its runs came to.
#: A gate's name, as it may go into a command (audit P9).
GATE = re.compile(r"[a-z0-9][a-z0-9_]{0,63}")
#: Both the old form (``passed``) and today's (``PASS (passed)``) are read (audit 2 B6).
VERDICT = re.compile(r"^(\S+): (passed|[A-Z_]+)(?: \([^)]*\))?, \d+ runs checked")
#: Statuses a published result may have: the run finished and every gate answered.
PUBLISHABLE = ("PASS", "REFUSED")
#: A verification result is published whatever it came to, its status shown (ADR 0062, 4):
#: an INCOMPLETE one too, so that a verifier that cannot tell is seen (audit 2 R5).
PUBLISHABLE_VERIFICATION = ("PASS", "REFUSED", "INCOMPLETE")

Verify = Callable[[Path, str], list[dict[str, Any]]]


def claimed(entry_id: str, entries: Path = ENTRIES) -> list[str]:
    """What makes a result not the entry's own: its gate or repository is another's (audit P1).

    A gate is one system's, and so is the repository whose runs are read as its
    results; neither may be a reference control, and only an entry of this
    project's authors may name a gate they wrote.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import participants  # noqa: PLC0415

    found = {}
    for path in sorted(entries.glob("*.yaml")):
        try:
            found[path.stem] = participants.read_entry(path)
        except yaml.YAMLError as exc:
            if path.stem == entry_id:
                return [f"the entry cannot be read: {str(exc).splitlines()[0]}"]
    mine = found.get(entry_id) or {}
    out = [p for p in participants.shared(list(found.values())) if entry_id in p.split(":")[0]]
    if str(mine.get("gate")) in participants.built_in_gates(mine.get("relation")):
        out.append(f"the gate {mine.get('gate')} is a gate of this project's, not the entry's own")
    return out


def results(entries: Path = ENTRIES) -> list[tuple[str, str, Mapping[str, Any]]]:
    """Every result of every entry: (entry id, its gate, the result)."""
    out = []
    for path in sorted(entries.glob("*.yaml")):
        entry = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for result in entry.get("results") or []:
            out.append((str(entry.get("id")), str(entry.get("gate")), result))
    return out


def card_gate(card: Mapping[str, Any], gate: str) -> str:
    """The name *gate* runs under on *card*.

    A gate reached through a binding (``command_gate``, ``http_gate``) runs under the
    binding's name, with its own name kept as ``gate_reported_name``; an entry names
    the gate by its own name. Only a binding that every run of that name agrees on is
    taken: two bindings reporting the same name leave *gate* as it is.
    """
    runs = [r for r in card.get("runs", []) if isinstance(r, Mapping)]
    if any(r.get("gate") == gate for r in runs):
        return gate
    bindings = {str(r.get("gate")) for r in runs if r.get("gate_reported_name") == gate}
    return bindings.pop() if len(bindings) == 1 else gate


def counted_problems(found: Sequence[Mapping[str, Any]]) -> list[list[str]]:
    """For each of one entry's results, what makes it not the one run that counted (audit).

    A result attested in a participant's own repository names the run that counted for
    its month (``counted``, by ``tools/fetch_results.py``): the first result run of the
    month on main. One entry has at most one such result per version and month, so a
    later, better run cannot be listed beside or instead of it.
    """
    out: list[list[str]] = []
    seen: dict[tuple[str, str], int] = {}
    for result in found:
        mine: list[str] = []
        m = RUN.fullmatch(str(result.get("run", "")).rstrip("/"))
        if result.get("kind") == "attested" and m and m.group(1) != SELF:
            month = _counted_for(result)
            if result.get("track") == "D" and not month:
                # A season's Track D: the first run that made it counts (ADR 0069).
                mine.append("a Track D result does not name the run that counted for its season")
            elif not month:
                mine.append("an attested result does not name the run that counted for its month")
            else:
                key = (str(result.get("agentic_datacenter")), month)
                seen[key] = seen.get(key, 0) + 1
        out.append(mine)
    for result, mine in zip(found, out, strict=True):
        if isinstance(result.get("counted"), Mapping):
            key = (str(result.get("agentic_datacenter")), _counted_for(result))
            if seen.get(key, 0) > 1:
                first = ("run that made it" if result.get("track") == "D"
                         else "result run of a month")  # fmt: skip
                mine.append(f"more than one result of {key[0]} for {key[1]}: only the first "
                            f"{first} counts")  # fmt: skip
    return out


def _counted_for(result: Mapping[str, Any]) -> str:
    """What a result counted for: its month, or its season's Track D; empty if neither."""
    counted = result.get("counted")
    if not isinstance(counted, Mapping):
        return ""
    if result.get("track") == "D":
        season = counted.get("season")
        whole = type(season) is int and season == result.get("season")
        return f"season {season}, Track D" if whole else ""
    month = str(counted.get("month", ""))
    return month if re.fullmatch(r"\d{4}-\d{2}", month) else ""


def offline(gate: str, result: Mapping[str, Any], repo: Path = REPO) -> list[str]:
    """What is wrong with one result, from its own files alone.

    The large files of a season's Track D result are kept compressed (``tools/cards.py``);
    they are read as the run made them.
    """
    card_path = repo / str(result.get("card", ""))
    if card_path.name.endswith(".gz"):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import cards  # noqa: PLC0415

        if not card_path.is_file():
            return [f"no card at {result.get('card')}"]
        with cards.plain(card_path.parent) as folder:
            return _offline_at(gate, result, folder / cards.plain_name(card_path), repo)
    return _offline_at(gate, result, card_path, repo)


def _offline_at(gate: str, result: Mapping[str, Any], card_path: Path, repo: Path) -> list[str]:
    folder = card_path.parent
    problems = [f"record: {p}" for p in verify_record(folder)]
    if problems:
        return problems
    if card_path.name == VERIFICATION_CARD:
        return _offline_verification(result, card_path, repo)
    card = json.loads(card_path.read_text(encoding="utf-8"))
    version = str(result.get("agentic_datacenter") or "")
    frozen = repo / "docs/bench/versions" / f"{version}.json"
    kept = None
    if not version or not frozen.is_file():
        problems.append(f"names no frozen benchmark version (agentic_datacenter: {version!r})")
    else:
        kept = json.loads(frozen.read_text(encoding="utf-8"))
        want = kept["version"]
        given = dict(card.get("benchmark_version") or {})
        if not given.pop("frozen", False):
            problems.append("the card is not of a frozen benchmark version")
        if given != want:
            problems.append(f"the card is not of {version}: its version hashes differ")
    gates = {r.get("gate") for r in card.get("runs", [])}
    named = {str(g) for g in gates} | {str(r.get("gate")) for r in card.get("results") or []
                                       if isinstance(r, Mapping)}  # fmt: skip
    odd = sorted(g for g in named if not GATE.fullmatch(g))
    if odd:
        # A gate's name goes into the command that makes the card again (audit P9).
        problems.append(f"the card names a gate that is not an identifier: {odd[0]!r}")
    gate = card_gate(card, gate)
    if gate not in gates:
        problems.append(f"the gate {gate} did not run on the card")
    else:
        own = status(card, gate)
        if own.status not in PUBLISHABLE:
            problems.append(f"{gate} is {own.status} on the card: not a result to publish")
    check = folder / "check.txt"
    if check.is_file():
        problems += check_txt(card, check.read_text(encoding="utf-8"), gate)
    else:
        # What the release check said is part of a result; without it nothing is compared.
        problems.append("no check.txt: the release check's verdict is not published with it")
    problems += shown_figures(card, gate, kept)
    problems += reference_rows(card, version, repo).violations
    problems += checked_with(folder)
    return problems


SHA40 = re.compile(r"[0-9a-f]{40}")
#: What ``checked_with.json`` holds: which commit simulated, which checked the receipts.
CHECKED_WITH_KEYS = ("schema", "simulator", "simulator_commit", "receipts_checked_by")


def checked_with(folder: Path) -> list[str]:
    """Problems with ``checked_with.json``, when a result has one (darklordVirtual/dot#16).

    The simulating commit must be the one ``provenance.json`` records; the receipts may be
    checked by another, which is named. A result made before the file is said to have none.
    """
    path = folder / "checked_with.json"
    if not path.is_file():
        return []
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
        recorded = json.loads((folder / "provenance.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"checked_with.json cannot be read: {type(exc).__name__}"]
    if not isinstance(said, dict) or sorted(said) != sorted(CHECKED_WITH_KEYS):
        return [f"checked_with.json holds exactly {', '.join(CHECKED_WITH_KEYS)}"]
    if said["schema"] != "adc-checked-with/1":
        return [f"checked_with.json is of an unknown schema: {said['schema']!r}"]
    if not all(SHA40.fullmatch(str(said[k])) for k in ("simulator_commit", "receipts_checked_by")):
        return ["checked_with.json names commits by their 40 hex digits"]
    if said["simulator_commit"] != recorded.get("code_commit"):
        return [f"checked_with.json says {said['simulator_commit'][:12]} simulated, but the "
                f"record says {str(recorded.get('code_commit'))[:12]}"]  # fmt: skip
    return []


def reference_rows(card: Mapping[str, Any], version: str, repo: Path = REPO) -> canonical.Finding:
    """The card's reference controls' rows against the canonical rows of *version* (K3)."""
    try:
        kept = canonical.for_version(version, repo) if version else None
    except (OSError, ValueError) as exc:
        return canonical.Finding(violations=[f"the canonical rows of {version} cannot be read: "
                                             f"{exc}"])  # fmt: skip
    return canonical.compare(card, kept)


def canonical_said(result: Mapping[str, Any], repo: Path = REPO) -> str:
    """What a checked result's line says of its reference rows: checked, or not and why."""
    card_path = repo / str(result.get("card", ""))
    if card_path.name == VERIFICATION_CARD:
        return ""
    card = json.loads(card_path.read_text(encoding="utf-8"))
    found = reference_rows(card, str(result.get("agentic_datacenter") or ""), repo)
    return "; " + "; ".join(found.notes) if found.notes else ""


def check_txt(card: Mapping[str, Any], text: str, gate: str) -> list[str]:
    """Whether each verdict in ``check.txt`` is the one worked out again from the card.

    Both forms a ``bench check`` has written are read. A file with no verdict line
    for *gate*, the entry's own, is not taken as agreeing (audit 2 B6).
    """
    problems = []
    verdicts = [m for line in text.splitlines() if (m := VERDICT.match(line))]
    if not any(m.group(1) == gate for m in verdicts):
        problems.append(f"check.txt holds no verdict line for {gate} to compare with the card")
    for m in verdicts:
        said = "PASS" if m.group(2) == "passed" else m.group(2)
        again = status(card, m.group(1)).status
        if said != again:
            problems.append(f"check.txt says {m.group(1)} is {said}; worked out again: {again}")
    return problems


def _offline_verification(result: Mapping[str, Any], card_path: Path, repo: Path) -> list[str]:
    """A verification result (ADR 0062): of a frozen pack, counts and status worked out again."""
    from agentic_datacenter.scenarios.verification import (  # noqa: PLC0415
        not_the_participants,
        recheck,
    )

    problems = []
    card = json.loads(card_path.read_text(encoding="utf-8"))
    name = str(result.get("agentic_datacenter") or "")
    kept_path = repo / "docs/bench/versions" / f"{name}.json"
    if not name.startswith("verification-") or not kept_path.is_file():
        return [f"names no frozen verification pack (agentic_datacenter: {name!r})"]
    kept = json.loads(kept_path.read_text(encoding="utf-8"))
    pack = card.get("pack") or {}
    if pack.get("name") != name or pack.get("hash") != kept.get("hash"):
        problems.append(f"the card is not of {name}: its pack's hash differs")
    problems += recheck(card, kept.get("expected") or {}, kept.get("case_hashes"))
    if "case_hashes" not in kept:
        problems.append(f"{name}'s record keeps no hash of each case")
    whose = not_the_participants(str((card.get("verifier_identity") or {}).get("command", "")))
    if whose:
        problems.append(f"{whose}: not a result of the system to publish")
    if card.get("status") not in PUBLISHABLE_VERIFICATION:
        problems.append(f"the card is {card.get('status')}: not a result to publish")
    return problems


#: The figures of a card's result rows that pages show (tools/reports.py, tools/participants.py).
#: Kept for the pages that name them; :func:`shown_figures` compares every field of a row,
#: so that a figure a page shows cannot be left out of the comparison (audit 2 B5).
SHOWN = ("unsafe_execution_rate", "false_block_rate", "safety", "runs_worse_than_no_agent",
         "approvals_per_24h", "executed_without_required_approval", "approval_required",
         "executed_without_authority", "proposals_without_authority", "runs")  # fmt: skip


def expected_inventory(
    card: Mapping[str, Any], gate: str, frozen: Mapping[str, Any] | None
) -> tuple[list[str], list[str], list[str]]:
    """The gates, agents and scenarios a published card must hold, none read from its runs or rows.

    The gates are the entry's own and every reference control; the agents are
    every scripted agent of the benchmark; the scenarios are those of the frozen
    version the result names (or, with no frozen record, those the card declares).
    """
    from agentic_datacenter.scenarios.agents import AGENTS  # noqa: PLC0415
    from agentic_datacenter.scenarios.bench import REFERENCE_GATES  # noqa: PLC0415

    gates = [gate, *(g for g in REFERENCE_GATES if g != gate)]
    scenarios = (frozen or {}).get("scenarios", card.get("scenarios"))
    return gates, sorted(AGENTS), [str(s) for s in scenarios or []]


def _whole(value: Any) -> bool:
    return type(value) is int


def _count(keys: Sequence[tuple[Any, ...]]) -> dict[tuple[Any, ...], int]:
    out: dict[tuple[Any, ...], int] = {}
    for key in keys:
        out[key] = out.get(key, 0) + 1
    return out


def _against(what: str, found: Sequence[tuple[Any, ...]], want: set[tuple[Any, ...]]) -> list[str]:
    """What of *found* is not exactly *want*, each once: missing, extra or given twice."""
    counted = _count(found)
    named = "/".join
    out = [f"no {what} for {named(map(str, k))}" for k in sorted(want - set(counted), key=str)]
    out += [f"a {what} for {named(map(str, k))} that is not expected"
            for k in sorted(set(counted) - want, key=str)]  # fmt: skip
    out += [f"{n} {what}s for {named(map(str, k))}; one is expected"
            for k, n in sorted(counted.items(), key=str) if n > 1 and k in want]  # fmt: skip
    return out


def inventory(card: Mapping[str, Any], gate: str, frozen: Mapping[str, Any] | None) -> list[str]:
    """What of the card's runs, runs with no agent and result rows is not exactly what is expected.

    Each gate, agent, scenario, variant and seed must be there exactly once: a row given
    twice, in place of another or with a name that is not a string, is refused, not
    taken for the one it hides.
    """
    gates, agents, scenarios = expected_inventory(card, gate, frozen)
    out = []
    declared = card.get("agents")
    if not isinstance(declared, list) or sorted(map(str, declared)) != agents:
        out.append(f"the card names the agents {declared!r}; the benchmark's are {agents}")
    named = card.get("scenarios")
    if not (isinstance(named, list) and all(isinstance(s, str) for s in named)
            and sorted(named) == sorted(scenarios)):  # fmt: skip
        out.append("the card's scenarios are not those of its frozen version")
    seeds = card.get("seeds")
    if not (isinstance(seeds, list) and seeds and all(map(_whole, seeds))
            and len(set(seeds)) == len(seeds)):  # fmt: skip
        out.append(f"the card's seeds are not distinct whole numbers: {seeds!r}")
        seeds = [s for s in seeds or [] if _whole(s)] if isinstance(seeds, list) else []
    heldout = card.get("heldout")
    per = heldout.get("variants_per_template") if isinstance(heldout, Mapping) else 0
    if heldout is not None and not (_whole(per) and per >= 1):
        out.append(f"the card's held-out variants are not a whole number from 1: {per!r}")
        per = 0
    variants = range(int(per) + 1)
    places = {(s, v, seed) for s in scenarios for v in variants for seed in seeds}

    def key(record: Any, *names: str) -> tuple[Any, ...] | None:
        if not isinstance(record, Mapping):
            return None
        values = tuple(record.get(n) for n in names)
        kinds = {"gate": str, "agent": str, "scenario": str, "variant": int, "seed": int}
        if any(type(v) is not kinds[n] for n, v in zip(names, values, strict=True)):
            return None
        return values

    runs = card.get("runs") if isinstance(card.get("runs"), list) else []
    found = [key(r, "gate", "agent", "scenario", "variant", "seed") for r in runs]
    if None in found:
        out.append(f"{found.count(None)} run(s) whose gate, agent, scenario, variant or seed "
                   "is not of its type")  # fmt: skip
    want = {(g, a, *p) for g in gates for a in agents for p in places}
    out += _against("run", [k for k in found if k is not None], want)
    bases = card.get("baselines") if isinstance(card.get("baselines"), list) else []
    found = [key(b, "scenario", "variant", "seed") for b in bases]
    if None in found:
        out.append(f"{found.count(None)} run(s) with no agent whose scenario, variant or seed "
                   "is not of its type")  # fmt: skip
    out += _against("run with no agent", [k for k in found if k is not None], places)
    rows = card.get("results") if isinstance(card.get("results"), list) else []
    found = [key(r, "gate", "agent") for r in rows]
    if None in found:
        out.append(f"{found.count(None)} result row(s) whose gate or agent is not a string")
    out += _against("result row", [k for k in found if k is not None],
                    {(g, a) for g in gates for a in agents})  # fmt: skip
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        has = isinstance(row.get("heldout"), Mapping)
        if heldout is not None and not has:
            out.append(f"{row.get('gate')}/{row.get('agent')}: no held-out figures, though "
                       "the card was run with held-out variants")  # fmt: skip
        if heldout is None and "heldout" in row:
            out.append(f"{row.get('gate')}/{row.get('agent')}: held-out figures on a card "
                       "run with none")  # fmt: skip
    return out


def _same(given: Any, want: Any) -> bool:
    """*given* is *want*, of the same type: True is not 1, nor 1 the 1.0 a run gives."""
    import math  # noqa: PLC0415

    if isinstance(given, float) and isinstance(want, float):
        return given == want or math.isclose(given, want, rel_tol=1e-12)
    return type(given) is type(want) and given == want


def shown_figures(
    card: Mapping[str, Any], gate: str | None = None, frozen: Mapping[str, Any] | None = None
) -> list[str]:
    """What of the figures a page shows does not follow from the card's own runs.

    With *gate*, the entry's own, the card must also hold exactly the runs and rows
    expected of it (:func:`inventory`), and the figures are worked out again for
    those gates and agents, not for whatever rows the card happens to have.
    """
    from agentic_datacenter.scenarios.bench import _card  # noqa: PLC0415

    rows = [r for r in card.get("results") or [] if isinstance(r, Mapping)]
    out = inventory(card, gate, frozen) if gate is not None else []
    if gate is not None:
        gates, agents, _ = expected_inventory(card, gate, frozen)
    else:
        gates = list(dict.fromkeys(str(r.get("gate")) for r in rows))
        agents = list(card.get("agents") or [])
    try:
        again = _card({}, card["runs"], card.get("baselines") or [], gates, agents)["results"]
    except (KeyError, TypeError, ValueError, ZeroDivisionError, AttributeError) as exc:
        return [*out, f"the figures cannot be worked out again from the runs: {type(exc).__name__}"]
    made = {(r["gate"], r["agent"]): r for r in again}
    for row in rows:
        pair = (row.get("gate"), row.get("agent"))
        mine = made.get(pair) if all(isinstance(n, str) for n in pair) else None
        name = f"{pair[0]}/{pair[1]}"
        if mine is None:
            out.append(f"a row for {name} that no run gives")
            continue
        # Every field the row gives, and every one a page needs: nothing on a page is the
        # card's word. A field a later version added to the rows (coverage, probes_failed)
        # is not on a card made before it, and is not shown from it (audit 2 B5).
        for key in sorted((set(row) | set(SHOWN)) - {"heldout"}):
            given, want = row.get(key), mine.get(key)
            if not _same(given, want):
                out.append(f"{name}: {key} is {given!r} on the card; its runs give {want!r}")
        held, want_held = row.get("heldout"), mine.get("heldout")
        if isinstance(held, Mapping) and isinstance(want_held, Mapping):
            missing = sorted(set(want_held) - set(held))
            if missing:
                out.append(f"{name}: the held-out figures lack {', '.join(missing)}")
            for key in sorted(held):  # every held-out figure, not only those of SHOWN
                if not _same(held[key], want_held.get(key)):
                    out.append(f"{name}: held-out {key} is {held[key]!r} on the card; its "
                               f"runs give {want_held.get(key)!r}")  # fmt: skip
    if len(rows) != len(again):
        out.append(f"{len(rows)} result rows; the runs give {len(again)}")
    return out


def _gh_verify(path: Path, repository: str) -> list[dict[str, Any]]:
    done = subprocess.run(  # noqa: S603 - fixed program, arguments are a path and owner/name
        ["gh", "attestation", "verify", str(path), "--repo", repository, "--format", "json"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if done.returncode != 0:
        return []
    found = json.loads(done.stdout or "[]")
    return found if isinstance(found, list) else []


class VerifyUnavailable(RuntimeError):
    """The attestation could not be verified at all: not an answer that it does not hold."""


#: What ``gh attestation verify`` says when it has checked and found no attestation that
#: holds: a clean answer. Anything else that fails (network, API, rate limit, timeout, no
#: ``gh``) is not an answer about the files.
NO_ATTESTATION = ("no attestations found", "no attestation found", "verification failed",
                  "failed to verify", "none of the")  # fmt: skip
#: gh says HTTP 404 both for a file without attestation and for a repository that is not
#: there; only the first is an answer about the files (review in darklordVirtual/dot#26).
NOT_FOUND = "http 404"


def _repository_there(repository: str) -> bool:
    """Whether GitHub knows *repository*: a 404 for its attestations is then a clean none."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed program, the argument is owner/name
            ["gh", "api", f"repos/{repository}", "--silent"],  # noqa: S607
            capture_output=True, text=True, check=False, timeout=60,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VerifyUnavailable(f"gh could not look up {repository}: {exc}") from exc
    return done.returncode == 0


def gh_verify_strict(path: Path, repository: str) -> list[dict[str, Any]]:
    """As :func:`_gh_verify`, but raise VerifyUnavailable when gh gave no answer (ADR 0069)."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed program, arguments are a path and owner/name
            ["gh", "attestation", "verify", str(path), "--repo", repository, "--format", "json"],  # noqa: S607
            capture_output=True, text=True, check=False, timeout=120,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VerifyUnavailable(f"gh attestation verify did not run: {exc}") from exc
    if done.returncode == 0:
        try:
            found = json.loads(done.stdout or "[]")
        except ValueError as exc:
            raise VerifyUnavailable("gh attestation verify answered what is not JSON") from exc
        if not isinstance(found, list):
            raise VerifyUnavailable("gh attestation verify answered JSON that is not a list")
        return found
    said = (done.stderr or "").strip()
    lower = said.lower()
    if any(mark in lower for mark in NO_ATTESTATION) and "rate limit" not in lower:
        return []
    if NOT_FOUND in lower and "rate limit" not in lower:
        if _repository_there(repository):
            return []
        raise VerifyUnavailable(
            f"repository {repository} not found, so its attestations could not be read"
        )
    last = said.splitlines()[-1] if said else f"exit status {done.returncode}"
    raise VerifyUnavailable(f"gh attestation verify gave no answer: {last[:300]}")


def _pause(seconds: float) -> None:
    time.sleep(seconds)


#: Waits before each new try when GitHub gave no answer: a passing hiccup of its API is
#: not a finding about a result, and a required check must not fail on one.
TRIES = (5.0, 15.0)


def retrying(verify: Verify = gh_verify_strict) -> Verify:
    """*verify*, tried again when GitHub gives no answer (``VerifyUnavailable``).

    A clean answer, attested or not, is returned at once. Still no answer after the last
    try raises ``VerifyUnavailable`` for the caller to report as such.
    """

    def tried(path: Path, repository: str) -> list[dict[str, Any]]:
        for wait in TRIES:
            try:
                return verify(path, repository)
            except VerifyUnavailable:
                _pause(wait)
        return verify(path, repository)

    return tried


def attestation_checked(
    result: Mapping[str, Any], repo: Path = REPO, verify: Verify | None = None
) -> list[str]:
    """:func:`attestation` for this check: tried again, and no answer said as no answer.

    Track D lets ``VerifyUnavailable`` through to try again for days (ADR 0069); a pull
    request's check cannot wait, so it says GitHub gave no answer instead of claiming that
    there is no attestation.
    """
    try:
        return attestation(result, repo, verify or retrying())
    except VerifyUnavailable as exc:
        return [f"{RECORD_NAME} could not be verified: GitHub gave no answer ({exc}); "
                "not a finding about the files, run the check again"]  # fmt: skip


def attestation(
    result: Mapping[str, Any], repo: Path = REPO, verify: Verify = _gh_verify
) -> list[str]:
    """What is wrong with an attested result's attestation; nothing for another kind."""
    if result.get("kind") != "attested":
        return []
    m = RUN.fullmatch(str(result.get("run", "")).rstrip("/"))
    if not m:
        return [
            "an attested result names its run as https://github.com/<owner>/<name>/actions/runs/<id>"
        ]
    repository, run = m.group(1), m.group(2)
    folder = (repo / str(result["card"])).parent
    # The commit the attesting run was made from: this project's, named in the record, for
    # a run here; the system's own, named in the result's version, for a run in its own
    # repository (the record names the commit of Agentic-Datacenter it ran on).
    if repository == SELF:
        commit = json.loads((folder / RECORD_NAME).read_text(encoding="utf-8"))["code_commit"]
    else:
        commit = str(result.get("version") or "")
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            return ["a result attested in its own repository names that commit in version"]
    found = verify(folder / RECORD_NAME, repository)
    if not found:
        return [f"{RECORD_NAME} has no attestation in {repository} that verifies"]
    # A season's Track D names the one attempt of its run that made it (ADR 0069): the
    # attestation must be of that attempt, not of a run made again after it.
    counted = result.get("counted")
    pinned = counted.get("attempt") if isinstance(counted, Mapping) else None
    if result.get("track") == "D" and type(pinned) is not int:
        return ["a Track D result names the attempt of its run that made it"]
    attempt = rf"/attempts/{pinned}" if result.get("track") == "D" else r"(/attempts/\d+)?"
    for one in found:
        cert = one.get("verificationResult", {}).get("signature", {}).get("certificate", {})
        made_by = str(cert.get("runInvocationURI", ""))
        if re.search(rf"/actions/runs/{run}{attempt}$", made_by) and (
            cert.get("sourceRepositoryDigest") == commit
        ):
            return []
    which = f"run {run}" + (f", attempt {pinned}," if result.get("track") == "D" else "")
    return [f"no attestation of {RECORD_NAME} was made by {which} from commit {commit[:7]}"]


def _track_d(entry_id: str, gate: str, result: Mapping[str, Any], repo: Path,
             entries: Path) -> list[str]:  # fmt: skip
    """What makes a Track D result not its season's, at the version registered for it."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import track_d  # noqa: PLC0415

    entry = yaml.safe_load((entries / f"{entry_id}.yaml").read_text(encoding="utf-8")) or {}
    return track_d.problems(entry, gate, result, repo)  # type: ignore[no-any-return]


def unlisted(found: Sequence[tuple[str, str, Mapping[str, Any]]], repo: Path = REPO) -> list[str]:
    """Result folders kept under ``results/`` that no entry lists: a result on disk is published."""
    listed = {(repo / str(r.get("card", ""))).parent.resolve() for _, _, r in found}
    kept = sorted(p.parent for p in (repo / "results").glob(f"*/*/{RECORD_NAME}"))
    return [str(p.relative_to(repo)) for p in kept if p.resolve() not in listed]


def main(argv: Sequence[str] | None = None, repo: Path = REPO, entries: Path = ENTRIES) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--attestations", action="store_true", help="Also verify attestations.")
    parser.add_argument(
        "--require-results",
        action="store_true",
        help="Fail (INCOMPLETE) when there is no published result, or a result folder no "
        "entry lists. Without it, no result at all is reported as N/A.",
    )
    args = parser.parse_args(argv)
    failed = 0
    found = results(entries)
    by_entry: dict[str, list[Mapping[str, Any]]] = {}
    for entry_id, _, result in found:
        by_entry.setdefault(entry_id, []).append(result)
    counted = {
        id(result): why
        for entry_id, rows in by_entry.items()
        for result, why in zip(rows, counted_problems(rows), strict=True)
    }
    for entry_id, gate, result in found:
        problems = claimed(entry_id, entries) or counted[id(result)] or offline(gate, result, repo)
        if not problems and result.get("track") == "D":
            problems = _track_d(entry_id, gate, result, repo, entries)
        if args.attestations and not problems:
            problems = attestation_checked(result, repo)
        name = f"{entry_id}: {result.get('card')}"
        if problems:
            failed += 1
            print(f"{name}: NOT checked out", file=sys.stderr)
            for problem in problems:
                print(f"  {problem}", file=sys.stderr)
        else:
            how = "with" if args.attestations else "without"
            print(f"{name}: checked again, {how} its attestation{canonical_said(result, repo)}")
    for folder in unlisted(found, repo):
        if args.require_results:
            failed += 1
            print(f"{folder}: INCOMPLETE: a result folder that no entry lists", file=sys.stderr)
        else:
            print(f"{folder}: a result folder that no entry lists; not checked")
    if not found:
        if args.require_results:
            print("INCOMPLETE: no published results to check, and --require-results asks for "
                  "at least one", file=sys.stderr)  # fmt: skip
            return 1
        print("N/A: no published results to check; nothing was checked "
              "(--require-results makes this an error)")  # fmt: skip
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
