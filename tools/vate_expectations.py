"""Recipient expectations for VATE's ``recovery-comparison`` corpus (SDD-ADC-VATE-001).

    python tools/vate_expectations.py derive CORPUS --out DIR   # write expectations and manifest
    python tools/vate_expectations.py derive CORPUS --out DIR   # expectations and manifest

``CORPUS`` is a checkout of ``reference/runtime-key-recovery/fixtures/recovery-comparison``
from Poke-nushi/Verifiable-Agent-Trust-Envelope. The corpus asks a recipient to choose
what a conforming reader must report before running one, so that a later green run means
something. This tool chooses, from the published bytes alone.

It recomputes, for each case: the journal digests against both retained checkpoints, the
accepted operation's digest under the corpus's documented JSON rules, the first admission
receipt's digest from the receipt bytes, and the key algorithms from their SPKI OIDs. It
binds every revocation digest to status bytes actually present in the inputs, and counts
acceptances and adjacent effect records per operation. It imports nothing from VATE.

It verifies no signature. Expectations are a prediction about what a verifying reader must
find; the verification is that reader's to do. The output is therefore evidence about the
corpus's internal consistency, never a verdict on VATE.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import sys
from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from pathlib import Path
from typing import Any

SCHEMA = "adc-vate-expectations-v1"

# SubjectPublicKeyInfo algorithm OIDs, DER-encoded, as they appear inside the key.
OID_ML_DSA_65 = bytes.fromhex("0609608648016503040312")  # 2.16.840.1.101.3.4.3.18
OID_EC_PUBLIC_KEY = bytes.fromhex("06072a8648ce3d0201")  # 1.2.840.10045.2.1
OID_PRIME256V1 = bytes.fromhex("06082a8648ce3d030107")  # 1.2.840.10045.3.1.7

Json = Any


class Contradiction(Exception):
    """The published inputs disagree with each other."""


def sha256hex(raw: bytes) -> str:
    """Return the lowercase hex SHA-256 of ``raw``."""
    return hashlib.sha256(raw).hexdigest()


def canonical(value: Json) -> bytes:
    """Encode under the corpus's rules: sorted keys, no whitespace, escaped non-ASCII."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def unurl64(segment: str) -> bytes:
    """Decode unpadded base64url."""
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def pem_der(pem: str) -> bytes:
    """Return the DER bytes carried by a PEM public key."""
    return base64.b64decode("".join(line for line in pem.splitlines() if "-----" not in line))


def spki_algorithm(pem: str) -> str:
    """Name a key's algorithm from its SPKI OID. An unknown key is reported, not guessed."""
    der = pem_der(pem)
    if OID_ML_DSA_65 in der:
        return "ML-DSA-65"
    if OID_EC_PUBLIC_KEY in der and OID_PRIME256V1 in der:
        return "ES256"
    return "unrecognised"


def read_journal(path: Path) -> list[bytes]:
    """Return the journal's lines, newlines kept, refusing an unterminated final event."""
    raw = path.read_bytes()
    if raw and not raw.endswith(b"\n"):
        raise Contradiction(f"{path.name}: the final event is not newline-terminated")
    return raw.splitlines(keepends=True)


def prefix_digest(lines: Sequence[bytes], count: int) -> str:
    """Digest the first ``count`` journal lines, as a checkpoint covers them."""
    if count > len(lines):
        raise Contradiction(f"a checkpoint names {count} events, the journal holds {len(lines)}")
    digest = hashlib.sha256()
    for line in lines[:count]:
        digest.update(line)
    return digest.hexdigest()


def check_checkpoints(
    lines: Sequence[bytes], selection_raw: bytes, checkpoint: Json, earlier: Json
) -> None:
    """Raise on every contradiction the corpus's swapped-input controls are meant to show."""
    selection_digest = sha256hex(selection_raw)
    for label, point in (("checkpoint", checkpoint), ("earlier checkpoint", earlier)):
        if point["selection_sha256"] != selection_digest:
            raise Contradiction(f"the {label} names a different receiver selection")
    if earlier["events"] > checkpoint["events"]:
        raise Contradiction("the earlier checkpoint is longer than the retained checkpoint")
    if prefix_digest(lines, earlier["events"]) != earlier["journal_sha256"]:
        raise Contradiction("the retained journal prefix differs from the earlier checkpoint")
    if prefix_digest(lines, checkpoint["events"]) != checkpoint["journal_sha256"]:
        raise Contradiction("the journal bytes differ from the retained checkpoint")
    if checkpoint["profile"] != earlier["profile"]:
        raise Contradiction("the two checkpoints name different profiles")


def events_of(lines: Sequence[bytes], count: int) -> list[Json]:
    """Parse the covered events and require their recorded indices to be the journal's."""
    parsed = [json.loads(line) for line in lines[:count]]
    for position, event in enumerate(parsed, start=1):
        if event["index"] != position:
            raise Contradiction(f"event {position} carries index {event['index']}")
    return parsed


def journal_status_digests(events: Iterable[Json]) -> set[str]:
    """Digest every status original the journal itself carries, which it stores as text."""
    return {
        sha256hex(event["input"]["status"].encode("ascii"))
        for event in events
        if isinstance(event.get("input", {}).get("status"), str)
    }


def export_status_digests(export: Mapping[str, Json]) -> set[str]:
    """Digest every status original a migration export carries, stored and decoded.

    An export keeps its originals Base64-encoded, so the digest that names one is over
    the decoded bytes. Both forms are offered rather than assuming which was meant.
    """
    decoders: tuple[Callable[[str], bytes], ...] = (
        unurl64,
        lambda text: base64.b64decode(text, validate=True),
    )
    digests: set[str] = set()
    for event in export.get("events", []):
        body = event.get("body", {})
        for field in ("raw", "pull"):
            value = body.get(field)
            if not isinstance(value, str):
                continue
            digests.add(sha256hex(value.encode("ascii")))
            for decode in decoders:
                try:
                    digests.add(sha256hex(decode(value)))
                except (binascii.Error, ValueError):
                    pass
    return digests


def _one_acceptance(events: Sequence[Json], operation_key: str) -> Json:
    """Return the single accepted submission for ``operation_key``."""
    accepted = [
        event
        for event in events
        if event["kind"] == "submit"
        and event["result"].get("outcome") == "accepted"
        and event["input"]["operation"]["operation_key"] == operation_key
    ]
    if len(accepted) != 1:
        raise Contradiction(f"expected one acceptance for {operation_key}, found {len(accepted)}")
    return accepted[0]


def _receipt_digest(acceptance: Json) -> str:
    """Digest the admission receipt's own bytes and check the recorded digest against it."""
    try:
        receipt = acceptance["result"]["admission_receipt"]
        digest = sha256hex(base64.b64decode(receipt, validate=True))
    except (binascii.Error, ValueError) as exc:
        raise Contradiction("the admission receipt is not valid Base64") from exc
    if digest != acceptance["result"]["receipt_sha256"]:
        raise Contradiction("the recorded receipt digest does not match the receipt bytes")
    return digest


def derive_journal_case(case: Json, paths: Mapping[str, Path]) -> tuple[Json, Json]:
    """Derive what a reader must report for one recovery journal."""
    selection_raw = paths["selection"].read_bytes()
    selection = json.loads(selection_raw)
    checkpoint = json.loads(paths["checkpoint"].read_bytes())
    earlier = json.loads(paths["earlier"].read_bytes())
    lines = read_journal(paths["journal"])
    check_checkpoints(lines, selection_raw, checkpoint, earlier)
    events = events_of(lines, checkpoint["events"])

    if events[0]["kind"] != "open":
        raise Contradiction("the journal does not begin with an open event")

    export: Json = None
    if "migration_export" in paths:
        export_raw = paths["migration_export"].read_bytes()
        carried = events[0]["input"].get("predecessor", {}).get("evidence")
        if not isinstance(carried, str):
            raise Contradiction("the open event carries no migration export")
        if sha256hex(unurl64(carried)) != sha256hex(export_raw):
            raise Contradiction("the supplied export is not the one this journal opened with")
        export = json.loads(export_raw)

    recoveries = [
        event
        for event in events
        if event["kind"] == "recover" and event["result"].get("outcome") == "replacement_registered"
    ]
    if len(recoveries) != 1:
        raise Contradiction(f"expected one registered replacement, found {len(recoveries)}")
    recovery = recoveries[0]

    operation_key = case["operation_key"]
    acceptance = _one_acceptance(events, operation_key)
    receipt_digest = _receipt_digest(acceptance)

    initial_key = selection["initial_key"]
    replacement_key = recovery["input"]["public_key"]
    submitted_key = acceptance["input"]["public_key"]
    if submitted_key == initial_key:
        generation = 0
    elif submitted_key == replacement_key:
        generation = 1
    else:
        raise Contradiction("the acceptance used neither the initial nor the replacement key")

    revocation = recovery["result"]["revocation_sha256"]
    present = journal_status_digests(events)
    if export is not None:
        present |= export_status_digests(export)
    if revocation not in present:
        raise Contradiction("the approved revocation names no status original in the inputs")

    status_event = recovery["input"].get("status_event")
    source = next(
        (
            event
            for event in events
            if event["index"] == status_event and event["kind"] == "source_status"
        ),
        None,
    )
    if source is None:
        raise Contradiction("the registration refers to no committed source status")
    if source["result"].get("outcome") != "active":
        raise Contradiction("the registration leaned on a status that was not active")

    effects = [
        event
        for event in events
        if event["kind"] == "effect" and event["input"].get("operation_key") == operation_key
    ]
    adjacent = [event for event in effects if event["index"] == acceptance["index"] + 1]
    if len(adjacent) > 1:
        raise Contradiction("more than one effect record follows the acceptance")
    if effects and not adjacent:
        raise Contradiction("an effect record for this operation does not follow its acceptance")

    row: MutableMapping[str, Json] = {
        "acceptance_count": 1,
        "effect_records": len(effects),
        "exit": 0,
        "first_receipt_sha256": receipt_digest,
        "old_key_algorithm": spki_algorithm(initial_key),
        "old_revocation_sha256": revocation,
        "operation_generation": generation,
        "operation_outcome": "effect_observed" if adjacent else "accepted_effect_unknown",
        "registration_status_evidence": "verified_active",
        "replacement_algorithm": spki_algorithm(replacement_key),
        "verified": True,
    }
    if export is not None:
        row["cutover_revocation"] = {
            "approved_revocation_sha256": revocation,
            "notice_sha256": revocation,
        }
    return dict(row), {"operation_sha256": sha256hex(canonical(acceptance["input"]["operation"]))}


def derive_migration_case(paths: Mapping[str, Path]) -> tuple[Json, Json]:
    """Derive what a reader must report for one historical migration export."""
    export = json.loads(paths["evidence"].read_bytes())
    if export.get("selection_sha256") != sha256hex(paths["selection"].read_bytes()):
        raise Contradiction("the export names a different receiver selection")
    if export.get("status_policy_sha256") != sha256hex(paths["policy"].read_bytes()):
        raise Contradiction("the export names a different status policy")
    files = export.get("file_bytes") or {}
    if export.get("acceptance") is None:
        outcome = "not_accepted"
    else:
        outcome = "effect_observed" if files else "accepted_effect_unknown"
    reasons = [
        event["body"]["reason"]
        for event in export.get("events", [])
        if event.get("kind") == "decision" and "reason" in event.get("body", {})
    ]
    row = {
        "decision_reasons": reasons,
        "exit": 0,
        "observed_files": len(files),
        "outcome": outcome,
        "verified": True,
    }
    return row, {}


def case_paths(root: Path, case: Json, inventory: Mapping[str, str]) -> dict[str, Path]:
    """Resolve a case's inputs, refusing any file the corpus manifest does not pin."""
    paths: dict[str, Path] = {}
    for role, filename in case["inputs"].items():
        if filename not in inventory:
            raise Contradiction(f"input {filename} is not inventoried")
        path = root / filename
        if sha256hex(path.read_bytes()) != inventory[filename].removeprefix("sha256:"):
            raise Contradiction(f"{filename} does not match the corpus manifest digest")
        paths[role] = path
    return paths


def derive(root: Path) -> tuple[dict[str, Json], dict[str, Json], list[str]]:
    """Derive expectations for every case the corpus manifest lists."""
    manifest = json.loads((root / "manifest.json").read_bytes())
    inventory = manifest["files"]
    expectations: dict[str, Json] = {}
    extras: dict[str, Json] = {}
    notes: list[str] = []
    for case in manifest["cases"]:
        name = case["id"]
        try:
            paths = case_paths(root, case, inventory)
            if case["reader"] == "journal":
                row, extra = derive_journal_case(case, paths)
            elif case["reader"] == "migration":
                row, extra = derive_migration_case(paths)
            else:
                raise Contradiction(f"unknown reader {case['reader']!r}")
        except Contradiction as exc:
            row, extra = {"error": "invalid_input_or_history", "exit": 1, "verified": False}, {}
            notes.append(f"{name}: contradiction — {exc}")
        expectations[name] = row
        extras[name] = extra
    return expectations, extras, notes


def compare_with_mapping(
    root: Path, expectations: Mapping[str, Json], extras: Mapping[str, Json]
) -> list[str]:
    """Report, per field, whether the derived digests agree with the corpus's own mapping."""
    mapping = json.loads((root / "mapping.json").read_bytes())
    lines: list[str] = []
    for name, facts in sorted(mapping.items()):
        row, extra = expectations.get(name, {}), extras.get(name, {})
        pairs = (
            ("first_receipt_sha256", row.get("first_receipt_sha256")),
            ("revocation_sha256", row.get("old_revocation_sha256")),
            ("operation_sha256", extra.get("operation_sha256")),
        )
        for field, derived in pairs:
            published = facts.get(field)
            if published is None or derived is None:
                continue
            verdict = "agrees" if published == derived else f"DIFFERS (corpus {published})"
            lines.append(f"{name}.{field}: {verdict}")
    return lines


def main() -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    derive_cmd = sub.add_parser("derive", help="derive expectations from a corpus checkout")
    derive_cmd.add_argument("corpus", type=Path, help="the recovery-comparison directory")
    derive_cmd.add_argument("--out", type=Path, help="write expectations.json here")
    derive_cmd.add_argument(
        "--compare", action="store_true", help="report agreement with the corpus mapping"
    )
    args = parser.parse_args()

    expectations, extras, notes = derive(args.corpus)
    if args.compare:
        notes += compare_with_mapping(args.corpus, expectations, extras)
    text = json.dumps(expectations, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    for note in notes:
        print(note, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
