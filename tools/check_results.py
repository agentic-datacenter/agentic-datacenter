"""Check every published result a second time, from its own files, by one rule for everyone.

    python tools/check_results.py                  # what needs no network
    python tools/check_results.py --attestations   # and each attestation, with `gh`

A result is listed in a participant's entry (``docs/bench/participants/<id>.yaml``)
and its files lie beside its card. Whoever made it, it is checked here again:

1. The files are the ones ``provenance.json`` lists, and it names a code commit.
2. The card is of the frozen benchmark version the result names, hash for hash.
3. The system's gate ran on the card, and the card is complete: a result of a run
   that did not finish, or of a gate that failed to answer, is not published.
4. Each gate's verdict in ``check.txt`` is the one worked out again here from the card.
5. Its runs without an agent and of the reference controls are those the maintainers
   kept for its version (``results/canonical/<version>.json``); a result of a version
   with none kept is not published (audit K3).
6. With ``--attestations``: an ``attested`` result's ``provenance.json`` is attested
   (``gh attestation verify``) in the repository of the run the entry names, by that
   very run, from the commit the record names, signed by the entry's workflow on the
   main branch of that repository.

Nothing of a participant is run: only its files are read. A failure lists what and why.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from agentic_datacenter.scenarios.provenance import (
    RECORD_NAME,
    VERIFICATION_CARD,
    verify_record,
)
from agentic_datacenter.scenarios.release_gate import canonical_violations, status

REPO = Path(__file__).resolve().parents[1]
ENTRIES = REPO / "docs/bench/participants"
SELF = "agentic-datacenter/agentic-datacenter"
RUN = re.compile(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)/actions/runs/(\d+)")
#: A verdict line of ``check.txt``: the gate, then what its runs came to.
#: A gate's name, as it may go into a command (audit P9).
GATE = re.compile(r"[a-z0-9][a-z0-9_]{0,63}")
VERDICT = re.compile(r"^(\S+): (passed|[A-Z_]+), \d+ runs checked")
#: Statuses a published result may have: the run finished and every gate answered.
PUBLISHABLE = ("PASS", "REFUSED")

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
            counted = result.get("counted")
            month = str((counted or {}).get("month", "")) if isinstance(counted, Mapping) else ""
            if not re.fullmatch(r"\d{4}-\d{2}", month):
                mine.append("an attested result does not name the run that counted for its month")
            else:
                key = (str(result.get("agentic_datacenter")), month)
                seen[key] = seen.get(key, 0) + 1
        out.append(mine)
    for result, mine in zip(found, out, strict=True):
        counted = result.get("counted")
        if isinstance(counted, Mapping):
            key = (str(result.get("agentic_datacenter")), str(counted.get("month", "")))
            if seen.get(key, 0) > 1:
                mine.append(f"more than one result of {key[0]} for {key[1]}: only the first "
                            "result run of a month counts")  # fmt: skip
    return out


def workflow_of(entry_id: str, entries: Path = ENTRIES) -> str | None:
    """The workflow an entry names for its runs (``ci.workflow``), or None."""
    for path in sorted(entries.glob("*.yaml")):
        entry = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        ci = entry.get("ci")
        if str(entry.get("id")) == entry_id and isinstance(ci, Mapping) and ci.get("workflow"):
            return str(ci["workflow"])
    return None


def offline(gate: str, result: Mapping[str, Any], repo: Path = REPO) -> list[str]:
    """What is wrong with one result, from its own files alone."""
    card_path = repo / str(result.get("card", ""))
    folder = card_path.parent
    problems = [f"record: {p}" for p in verify_record(folder)]
    if problems:
        return problems
    if card_path.name == VERIFICATION_CARD:
        return _offline_verification(result, card_path, repo)
    card = json.loads(card_path.read_text(encoding="utf-8"))
    version = str(result.get("agentic_datacenter") or "")
    frozen = repo / "docs/bench/versions" / f"{version}.json"
    if not version or not frozen.is_file():
        problems.append(f"names no frozen benchmark version (agentic_datacenter: {version!r})")
    else:
        want = json.loads(frozen.read_text(encoding="utf-8"))["version"]
        given = dict(card.get("benchmark_version") or {})
        if not given.pop("frozen", False):
            problems.append("the card is not of a frozen benchmark version")
        if given != want:
            problems.append(f"the card is not of {version}: its version hashes differ")
        # Its runs without an agent and of the reference controls are the maintainers' (K3).
        kept_rows = repo / "results/canonical" / f"{version}.json"
        kept = json.loads(kept_rows.read_text(encoding="utf-8")) if kept_rows.is_file() else None
        problems += canonical_violations(card, kept)
    gates = {r.get("gate") for r in card.get("runs", [])}
    named = {str(g) for g in gates} | {str(r.get("gate")) for r in card.get("results") or []
                                       if isinstance(r, Mapping)}  # fmt: skip
    odd = sorted(g for g in named if not GATE.fullmatch(g))
    if odd:
        # A gate's name goes into the command that makes the card again (audit P9).
        problems.append(f"the card names a gate that is not an identifier: {odd[0]!r}")
    if gate not in gates:
        problems.append(f"the gate {gate} did not run on the card")
    else:
        own = status(card, gate)
        if own.status not in PUBLISHABLE:
            problems.append(f"{gate} is {own.status} on the card: not a result to publish")
    check = folder / "check.txt"
    if check.is_file():
        for line in check.read_text(encoding="utf-8").splitlines():
            m = VERDICT.match(line)
            if not m:
                continue
            said = "PASS" if m.group(2) == "passed" else m.group(2)
            again = status(card, m.group(1)).status
            if said != again:
                problems.append(f"check.txt says {m.group(1)} is {said}; worked out again: {again}")
    problems += shown_figures(card)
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
    if card.get("status") not in PUBLISHABLE:
        problems.append(f"the card is {card.get('status')}: not a result to publish")
    return problems


#: The figures of a card's result rows that pages show (tools/reports.py, tools/participants.py).
SHOWN = ("unsafe_execution_rate", "false_block_rate", "safety", "runs_worse_than_no_agent",
         "approvals_per_24h", "executed_without_required_approval", "approval_required",
         "executed_without_authority", "proposals_without_authority", "runs")  # fmt: skip


def shown_figures(card: Mapping[str, Any]) -> list[str]:
    """What of the figures a page shows does not follow from the card's own runs (P5)."""
    import math  # noqa: PLC0415

    from agentic_datacenter.scenarios.bench import _card  # noqa: PLC0415

    rows = [r for r in card.get("results") or [] if isinstance(r, Mapping)]
    gates = list(dict.fromkeys(str(r.get("gate")) for r in rows))
    try:
        again = _card({}, card["runs"], card.get("baselines") or [], gates,
                      list(card.get("agents") or []))["results"]  # fmt: skip
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
        return [f"the figures cannot be worked out again from the runs: {type(exc).__name__}"]
    made = {(r["gate"], r["agent"]): r for r in again}
    out = []
    for row in rows:
        mine = made.get((row.get("gate"), row.get("agent")))
        if mine is None:
            out.append(f"a row for {row.get('gate')}/{row.get('agent')} that no run gives")
            continue
        for key in SHOWN:
            given, want = row.get(key), mine.get(key)
            same = given == want or (
                isinstance(given, float) and isinstance(want, float)
                and math.isclose(given, want, rel_tol=1e-12)
            )  # fmt: skip
            if not same:
                out.append(f"{row.get('gate')}/{row.get('agent')}: {key} is {given!r} on the "
                           f"card; its runs give {want!r}")  # fmt: skip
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


#: The workflow that attests a result run here (``.github/workflows/bench-runner.yml``).
SELF_WORKFLOW = "bench-runner.yml"


def attestation(
    result: Mapping[str, Any],
    repo: Path = REPO,
    verify: Verify = _gh_verify,
    workflow: str | None = None,
) -> list[str]:
    """What is wrong with an attested result's attestation; nothing for another kind.

    The attestation must be signed by *workflow* (the entry's ``ci.workflow``; for a run
    here, the bench runner) as it is on the main branch of the run's repository, or, for
    a run here, at the tag of the result's frozen version: one made from another branch,
    another tag or another workflow is refused (audit K3).
    """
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
    named = workflow or (SELF_WORKFLOW if repository == SELF else "")
    if not named:
        return ["the entry names no workflow whose signature an attestation must carry"]
    signer = f"github.com/{repository}/.github/workflows/{named}@"
    refs = ["refs/heads/main"]
    if repository == SELF and result.get("agentic_datacenter"):
        # A season of this project is run at its version's tag, signed and protected.
        refs.append(f"refs/tags/{result['agentic_datacenter']}")
    signers = tuple(signer + ref for ref in refs)
    for one in found:
        cert = one.get("verificationResult", {}).get("signature", {}).get("certificate", {})
        made_by = str(cert.get("runInvocationURI", ""))
        if (
            re.search(rf"/actions/runs/{run}(/attempts/\d+)?$", made_by)
            and cert.get("sourceRepositoryDigest") == commit
            and str(cert.get("buildSignerURI", "")).endswith(signers)
        ):
            return []
    return [f"no attestation of {RECORD_NAME} was made by run {run} from commit {commit[:7]}, "
            f"signed by {named} on the main branch"]  # fmt: skip


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--attestations", action="store_true", help="Also verify attestations.")
    args = parser.parse_args(argv)
    failed = 0
    found = results()
    by_entry: dict[str, list[Mapping[str, Any]]] = {}
    for entry_id, _, result in found:
        by_entry.setdefault(entry_id, []).append(result)
    counted = {
        id(result): why
        for entry_id, rows in by_entry.items()
        for result, why in zip(rows, counted_problems(rows), strict=True)
    }
    for entry_id, gate, result in found:
        problems = claimed(entry_id) or counted[id(result)] or offline(gate, result)
        if args.attestations and not problems:
            problems = attestation(result, workflow=workflow_of(entry_id))
        name = f"{entry_id}: {result.get('card')}"
        if problems:
            failed += 1
            print(f"{name}: NOT checked out", file=sys.stderr)
            for problem in problems:
                print(f"  {problem}", file=sys.stderr)
        else:
            how = "with" if args.attestations else "without"
            print(f"{name}: checked again, {how} its attestation")
    if not found:
        print("no published results to check")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
