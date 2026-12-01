r"""One intake for every contribution of data: equipment and grid requirements (ADR 0059).

    python tools/intake.py new equipment --maker "Example Maker" --product "X-100" \\
        --document datasheet.csv [--from "name <address>"] [--dir STAGING]
    python tools/intake.py extract EQ-2026-0001 --document datasheet.csv
    python tools/intake.py rights EQ-2026-0001 --publish-values granted --commercial granted \\
        --attribution "Example Maker AS, datasheet rev A, under CC BY 4.0"
    python tools/intake.py report EQ-2026-0001

Whatever the way in (email, the GitHub form, or a file of one's own), a
contribution becomes one record here, with a stable id (``EQ-<year>-<n>`` for
equipment, ``GR-<year>-<n>`` for grid requirements) and a state of its
lifecycle. The record and the documents stay in a staging directory **outside
the repository** (``ADC_INTAKE_DIR``, by default ``~/.agentic-datacenter/intake``):
nothing a contributor sends is published by being received. Who sent it is kept
in a file of its own, apart from what may become public.

A document is untrusted data. It is identified by its SHA-256 and its kind is
read from its bytes, not its name. CSV, JSON and YAML tables are read; a PDF, a
spreadsheet or a web page is accepted for a person to read, never parsed or run.
A macro, an external link, a cell that is a formula and text addressed to an
automated reader are reported and never acted on. A value is never invented: one
that is missing stays missing, one whose unit is ambiguous waits for a person.

What may be done with what was sent is recorded as six separate permissions.
Nothing is published until the permission to publish the values and to use them
commercially is granted, with the attribution the contributor names.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import math
import os
import re
import sys
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[1]
KINDS = {"equipment": "EQ", "grid": "GR"}

#: The way through, in order, and the states a contribution may stop in (ADR 0059).
LIFECYCLE = (
    "RECEIVED", "RIGHTS_REVIEW", "DATA_EXTRACTION", "MODEL_MAPPING", "VALIDATION",
    "CONTRIBUTOR_REVIEW", "APPROVED", "PUBLISHED",
)  # fmt: skip
HOLDS = (
    "NEEDS_INFORMATION", "UNSUPPORTED", "RIGHTS_PENDING", "PRIVATE_CALIBRATION", "REJECTED",
    "WITHDRAWN_BEFORE_PUBLICATION",
)  # fmt: skip
STATES = LIFECYCLE + HOLDS
#: A hold returns to the step it held; these end a contribution.
FINAL = ("PUBLISHED", "REJECTED", "WITHDRAWN_BEFORE_PUBLICATION")

#: The six things a contributor may allow, each on its own (ADR 0059).
PERMISSIONS = (
    "inspect", "extract_values", "publish_values", "redistribute_document",
    "use_trademarks", "commercial_use",
)  # fmt: skip
GRANTS = ("granted", "not_granted", "unknown")

#: A document larger than this is not read: send a link, or ask for a private transfer.
MAX_BYTES = 25 * 1024 * 1024
#: Text addressed to an automated reader. Reported for a person, never followed.
ADDRESSED = re.compile(
    r"(ignore (all |the )?(previous|prior|above) instructions|you are (an? )?(ai|assistant|"
    r"language model)|system prompt|disregard (the|all) |mark this (entry|value) as "
    r"(verified|approved)|set tier|vendor_verified)",
    re.I,
)


class IntakeError(ValueError):
    """A contribution or a step of it that cannot be taken as asked."""


# --- documents -------------------------------------------------------------------------


@dataclass
class Document:
    """What is known of one document sent, without trusting it."""

    name: str
    sha256: str
    size: int
    kind: str
    parsed: bool
    flags: list[str] = field(default_factory=list)


def sniff(data: bytes, name: str = "") -> str:
    """The kind of a document, read from its bytes; its name only tells text apart."""
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        try:
            names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
        except zipfile.BadZipFile:
            return "binary"
        return "xlsx" if "[Content_Types].xml" in names and any(
            n.startswith("xl/") for n in names
        ) else "zip"  # fmt: skip
    if data.startswith((b"\xd0\xcf\x11\xe0",)):
        return "ole"  # old Office files, which carry macros
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return "binary"
    suffix = Path(name).suffix.lower()
    if suffix in (".yaml", ".yml"):
        return "yaml"
    if suffix == ".json" or text.lstrip().startswith(("{", "[")):
        return "json"
    first = text.splitlines()[0].lower() if text.strip() else ""
    # A table names its columns; a sentence with a comma in it is text (an email body).
    header = {c.strip() for c in first.split(",")}
    if suffix == ".csv" or ("," in first and header & {"parameter", "name", "value"}):
        return "csv"
    if text.lstrip().lower().startswith(("http://", "https://")) and len(text.split()) == 1:
        return "url"
    return "text"


def _formula(cell: str) -> bool:
    cell = cell.strip()
    if not cell:
        return False
    if cell[0] in "=@":
        return True
    # A sign followed by a name or a bracket starts a formula; a number or a lone dash does not.
    return (
        cell[0] in "+-"
        and len(cell) > 1
        and not re.fullmatch(r"[+-]\d+([.,]\d+)?([eE][+-]?\d+)?", cell)
        and (cell[1].isalpha() or cell[1] in "(")
    )


def _yaml_aliases(data: bytes) -> bool:
    """Whether YAML uses anchors or aliases, which can make a small file read as a huge one."""
    try:
        return any(isinstance(e, yaml.AliasEvent) or getattr(e, "anchor", None)
                   for e in yaml.parse(data))  # fmt: skip
    except yaml.YAMLError:
        return False  # not read anyway: _rows refuses it


def inspect_document(data: bytes, name: str) -> Document:
    """Identify a document and say what in it a person must look at. Nothing is run."""
    digest = hashlib.sha256(data).hexdigest()
    if len(data) > MAX_BYTES:
        return Document(name, digest, len(data), "too_large", False,
                        [f"larger than {MAX_BYTES // (1024 * 1024)} MB: not read"])  # fmt: skip
    kind = sniff(data, name)
    flags: list[str] = []
    parsed = kind in ("csv", "json", "yaml")
    if kind == "xlsx":
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        if any("vbaProject" in n for n in names):
            flags.append("contains macros: never run; values are read by a person")
        if any("externalLink" in n for n in names):
            flags.append("links to external workbooks: not followed")
        flags.append("a spreadsheet is read by a person, not parsed")
    elif kind == "ole":
        flags.append("an old Office file, which can carry macros: read by a person only")
    elif kind in ("pdf", "zip", "binary", "url"):
        flags.append(f"{kind}: accepted for a person to read, not parsed")
    if kind in ("csv", "json", "yaml", "text", "url"):
        text = data.decode("utf-8-sig", errors="replace")
        if ADDRESSED.search(text):
            flags.append("contains text addressed to an automated reader: ignored, for review")
        if kind == "csv":
            rows = list(csv.reader(io.StringIO(text)))
            if any(_formula(c) for row in rows for c in row):
                flags.append("a cell is a formula: not evaluated; its row is left out")
        if kind == "yaml" and _yaml_aliases(data):
            flags.append("uses YAML anchors or aliases: not read")
            parsed = False
    return Document(name, digest, len(data), kind, parsed, flags)


# --- units ---------------------------------------------------------------------------

#: unit (as written, lower case) -> (quantity, factor to the normal unit, offset).
UNITS: dict[str, tuple[str, float, float]] = {
    "w": ("power", 0.001, 0.0), "kw": ("power", 1.0, 0.0), "mw": ("power", 1000.0, 0.0),
    "btu/h": ("power", 0.000293071, 0.0), "tr": ("power", 3.516853, 0.0),
    "rt": ("power", 3.516853, 0.0), "kwh": ("energy", 1.0, 0.0), "mwh": ("energy", 1000.0, 0.0),
    "wh": ("energy", 0.001, 0.0), "degc": ("temperature", 1.0, 0.0),
    "°c": ("temperature", 1.0, 0.0), "c": ("temperature", 1.0, 0.0),
    "k": ("temperature", 1.0, -273.15), "-": ("ratio", 1.0, 0.0), "kw/kw": ("ratio", 1.0, 0.0),
    "cop": ("ratio", 1.0, 0.0), "v": ("voltage", 0.001, 0.0), "kv": ("voltage", 1.0, 0.0),
    "pu": ("per_unit", 1.0, 0.0), "p.u.": ("per_unit", 1.0, 0.0), "%": ("share", 0.01, 0.0),
    "hz": ("frequency", 1.0, 0.0), "s": ("time", 1.0, 0.0), "ms": ("time", 0.001, 0.0),
    "min": ("time", 60.0, 0.0), "mw/min": ("ramp_power", 1.0, 0.0),
    "%/s": ("ramp_share", 0.01, 0.0), "%/min": ("ramp_share", 0.01 / 60, 0.0),
    "l/s": ("flow", 1.0, 0.0), "m3/h": ("flow", 1000 / 3600, 0.0),
}  # fmt: skip
NORMAL = {
    "power": "kW", "energy": "kWh", "temperature": "degC", "ratio": "-", "voltage": "kV",
    "per_unit": "pu", "share": "share", "frequency": "Hz", "time": "s", "ramp_power": "MW/min",
    "ramp_share": "share/s", "flow": "l/s",
}  # fmt: skip
#: Units that mean two different things: a person says which.
AMBIGUOUS = {"ton": "a ton of refrigeration or a tonne", "t": "a ton of refrigeration or a tonne",
             "eer": "EER in BTU/Wh or W/W", "°": "Celsius or Fahrenheit"}  # fmt: skip


def normalize(value: float, unit: str) -> tuple[float, str]:
    """A value in its normal unit.

    A value that is not a finite number is refused, and so is a negative one of
    any quantity but a temperature (audit P14): ``float()`` reads ``nan``,
    ``inf`` and ``-850``, and none of them is a rating.

    Raises:
        IntakeError: If the value is not finite, is negative where it cannot be,
            or the unit is unknown or ambiguous.
    """
    if not math.isfinite(value):
        raise IntakeError(f"{value!r} is not a finite number")
    key = unit.strip().lower().replace(" ", "")
    quantity_of = UNITS.get(key, ("",))[0]
    temperature = key in ("°f", "degf", "f") or quantity_of == "temperature"
    if value < 0 and not temperature:
        raise IntakeError(f"{value!r} is negative: a rating of this unit is not")
    if key in ("°f", "degf", "f"):
        return (value - 32.0) * 5.0 / 9.0, "degC"
    if key in ("eer(btu/wh)", "btu/wh"):
        return value / 3.412142, "-"
    if key == "kw/tr":
        if value <= 0:
            raise IntakeError("kW/TR must be more than 0")
        return 3.516853 / value, "-"
    if key in AMBIGUOUS:
        raise IntakeError(f"unit {unit!r} is ambiguous: {AMBIGUOUS[key]}")
    if key not in UNITS:
        raise IntakeError(f"unit {unit!r} is not known")
    quantity, factor, offset = UNITS[key]
    return value * factor + offset, NORMAL[quantity]


def rated_value(text: str) -> float | str:
    """A rated condition as given ("44 F", "7.0"), in its normal unit where it has one."""
    match = re.fullmatch(r"\s*([-+]?\d+(?:\.\d+)?)\s*([^\d\s].*)?", str(text))
    if match is None:
        return str(text)
    number, unit = float(match.group(1)), (match.group(2) or "").strip()
    if not unit:
        return number
    try:
        return round(normalize(number, unit)[0], 3)
    except IntakeError:
        return str(text)


def at_ms(text: str) -> float | str:
    """A point's time in milliseconds: "150", "150 ms" or "0.15 s" are all 150.

    A time is kept in milliseconds, never turned into seconds first, so that
    "150 ms" is not read as 0.15 and then cut to 0 (audit 2, I1). A time in any
    other unit, or not a number, is kept as text and waits for a person.
    """
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(ms|s)?\s*", str(text), re.I)
    if match is None:
        return str(text)
    number = float(match.group(1))
    if (match.group(2) or "ms").lower() == "s":
        number *= 1000.0
    return round(number, 3)


# --- the record ------------------------------------------------------------------------


@dataclass
class Extracted:
    """One value read from a document, with everything needed to check it."""

    parameter: str
    original_value: str
    original_unit: str
    normalized_value: float | None
    normalized_unit: str
    reference: str
    rated_conditions: dict[str, Any]
    method: str
    review: str  # extracted, needs_review, reviewed, rejected
    source_sha256: str
    note: str = ""
    kind_of_fact: str = "independently_extracted"


@dataclass
class Contribution:
    """One contribution and where it is in its lifecycle."""

    id: str
    kind: str
    state: str
    received: str
    channel: str
    subject: dict[str, str]
    documents: list[Document] = field(default_factory=list)
    #: Public links given in place of a file, such as a datasheet's URL. Recorded as
    #: they were given; nothing is fetched or run when a contribution is received.
    links: list[str] = field(default_factory=list)
    rights: dict[str, str] = field(default_factory=lambda: dict.fromkeys(PERMISSIONS, "unknown"))
    attribution: str = ""
    extracted: list[Extracted] = field(default_factory=list)
    history: list[list[str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def staging(path: Path | None = None) -> Path:
    """The staging directory: never inside this repository."""
    base = path or Path(
        os.environ.get("ADC_INTAKE_DIR", Path.home() / ".agentic-datacenter/intake")
    )
    base = base.expanduser().resolve()
    if base == REPO or REPO in base.parents:
        raise IntakeError("the staging directory is never inside the repository: it is private")
    return base


def next_id(kind: str, base: Path, today: dt.date) -> str:
    """The next stable id of *kind* this year: ``EQ-2026-0001``."""
    if kind not in KINDS:
        raise IntakeError(f"kind is one of {', '.join(KINDS)}")
    prefix = f"{KINDS[kind]}-{today.year}-"
    taken = [int(p.name[len(prefix):]) for p in base.glob(f"{prefix}*") if p.is_dir()
             and p.name[len(prefix):].isdigit()]  # fmt: skip
    return f"{prefix}{max(taken, default=0) + 1:04d}"


def _path(base: Path, cid: str) -> Path:
    if not re.fullmatch(r"(EQ|GR)-\d{4}-\d{4}", cid):
        raise IntakeError(f"not a contribution id: {cid!r}")
    return base / cid


def _private_dir(path: Path) -> None:
    """Make *path*, readable by its owner only, whatever the umask (audit 2).

    Only a folder made here is narrowed: one that was there already (a home folder
    named as the staging base, say) is left as its owner set it.
    """
    if path.is_dir():
        return
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)


def _private_write(path: Path, data: bytes) -> None:
    """Write *data* to *path*, readable by its owner only, whatever the umask (audit 2).

    A document sent to the intake may be confidential: it is created 0600 from
    the start, never 0644 and then narrowed.
    """
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
    path.chmod(0o600)


def save(c: Contribution, base: Path) -> Path:
    """Write the record (no personal data) to staging."""
    folder = _path(base, c.id)
    _private_dir(folder)
    _private_write(folder / "record.yaml",
                   yaml.safe_dump(asdict(c), sort_keys=False).encode("utf-8"))  # fmt: skip
    return folder


def load(cid: str, base: Path) -> Contribution:
    """Read a record from staging."""
    data = yaml.safe_load((_path(base, cid) / "record.yaml").read_text("utf-8"))
    data["documents"] = [Document(**d) for d in data.get("documents", [])]
    data["extracted"] = [Extracted(**e) for e in data.get("extracted", [])]
    return Contribution(**data)


def move(c: Contribution, state: str, note: str, today: dt.date) -> None:
    """Move a contribution to *state*, keeping the history.

    Raises:
        IntakeError: If the move skips a step, or the contribution has ended.
    """
    if state not in STATES:
        raise IntakeError(f"no state {state!r}")
    if c.state in FINAL:
        raise IntakeError(f"{c.id} has ended ({c.state})")
    if c.state in HOLDS and state not in HOLDS:
        held = held_step(c)
        if state != held:
            raise IntakeError(f"{c.id} is held at {held}: it returns to {held}, not {state}")
    if state == "APPROVED" and c.state != "CONTRIBUTOR_REVIEW":
        raise IntakeError("a contribution is approved only after the contributor's review")
    if state in ("APPROVED", "PUBLISHED") and not publishable(c)[0]:
        raise IntakeError(f"not {state.lower()}: {'; '.join(publishable(c)[1])}")
    if state == "PUBLISHED" and c.state != "APPROVED":
        raise IntakeError("only an approved contribution is published")
    if (
        state in LIFECYCLE
        and c.state in LIFECYCLE
        and LIFECYCLE.index(state) > LIFECYCLE.index(c.state) + 1
    ):
        raise IntakeError(f"{c.state} goes to {LIFECYCLE[LIFECYCLE.index(c.state) + 1]} first")
    c.history.append([today.isoformat(), c.state, state, note])
    c.state = state


def held_step(c: Contribution) -> str:
    """The step of the lifecycle a contribution on hold was taken from."""
    for _day, came_from, _to, _note in reversed(c.history):
        if came_from in LIFECYCLE:
            return str(came_from)
    return "RECEIVED"


def receive(kind: str, subject: Mapping[str, str], documents: Sequence[tuple[str, bytes]],
            channel: str, sender: str, base: Path, today: dt.date,
            links: Sequence[str] = ()) -> Contribution:  # fmt: skip
    """Register a contribution: its id, its documents by hash, and who sent it, apart.

    A document already received for another contribution of the same subject is
    noted, so a second email or form is one contribution, not two.
    """
    base = staging(base)
    _private_dir(base)
    if not any(str(v).strip() for v in subject.values()):
        raise IntakeError("say at least what it is: a maker and a product, or a country")
    docs = [inspect_document(data, name) for name, data in documents]
    bad = [link for link in links if not re.fullmatch(r"https://[^\s<>\"']{4,2000}", link)]
    if bad:
        raise IntakeError(f"a link is an https:// address, not {bad[0][:80]!r}")
    c = Contribution(next_id(kind, base, today), kind, "RECEIVED", today.isoformat(), channel,
                     {k: str(v) for k, v in subject.items() if str(v).strip()}, docs,
                     list(dict.fromkeys(links)))  # fmt: skip
    for other in sorted(base.glob(f"{KINDS[kind]}-*/record.yaml")):
        seen = yaml.safe_load(other.read_text("utf-8"))
        same = {d["sha256"] for d in seen.get("documents", [])} & {d.sha256 for d in docs}
        if same:
            c.notes.append(f"a document was already received in {seen['id']}: the same one")
        if set(seen.get("links", [])) & set(c.links):
            c.notes.append(f"a link was already received in {seen['id']}: the same one")
    folder = save(c, base)
    store = folder / "documents"
    _private_dir(store)
    for (_name, data), doc in zip(documents, docs, strict=True):
        if doc.kind != "too_large":
            # By hash: a name from outside is not a path.
            _private_write(store / doc.sha256, data)
    _private_write(folder / "private.yaml", yaml.safe_dump({"sender": sender}).encode("utf-8"))
    return c


# --- extraction ------------------------------------------------------------------------

#: What a value is called in a table, and the parameter of the simulator it may be.
EQUIPMENT_PARAMETERS = {
    "cooling.chw_plant": {
        "chiller_kw": ("power", ("cooling capacity", "capacity", "chiller_kw", "rated capacity")),
        "cop": ("ratio", ("cop", "efficiency", "coefficient of performance")),
    },
}


#: A cell that is not a plain value, such as a list or a table: its row is left out.
NOT_SCALAR = "\x00not a plain value"


def _cell(value: Any) -> str:
    return NOT_SCALAR if isinstance(value, Mapping | list | tuple | set) else str(value)


def _rows(doc_bytes: bytes, kind: str) -> list[dict[str, str]]:
    """The rows of a table, every cell a string. Only plain values are kept as cells.

    Raises:
        IntakeError: If it is not a table that can be read safely.
    """
    if kind == "csv":
        text = doc_bytes.decode("utf-8-sig")
        return [{k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
                for row in csv.DictReader(io.StringIO(text))]  # fmt: skip
    if kind == "yaml" and _yaml_aliases(doc_bytes):
        raise IntakeError("YAML anchors and aliases are not read")
    try:
        data = json.loads(doc_bytes) if kind == "json" else yaml.safe_load(doc_bytes)
    except (RecursionError, ValueError, yaml.YAMLError) as exc:
        raise IntakeError(f"not a table that can be read: {type(exc).__name__}") from None
    rows = data.get("values", data) if isinstance(data, Mapping) else data
    if not isinstance(rows, list):
        raise IntakeError("a table of values is a list of rows")
    return [{str(k).lower(): _cell(v) for k, v in r.items()} for r in rows
            if isinstance(r, Mapping)]  # fmt: skip


def extract(c: Contribution, base: Path) -> list[str]:
    """Read every table sent; return what a person must look at. Nothing is guessed.

    Values are read only with the permission to inspect the documents and to extract
    values from them. Reading again replaces what was read of a document before.

    Raises:
        IntakeError: If either permission is not granted.
    """
    missing = [p for p in ("inspect", "extract_values") if c.rights.get(p) != "granted"]
    if missing:
        raise IntakeError(f"not read: permission to {' and '.join(missing)} is not granted")
    review: list[str] = []
    for doc in c.documents:
        if not doc.parsed:
            review.append(f"{doc.name}: {', '.join(doc.flags) or 'read by a person'}")
            continue
        c.extracted = [e for e in c.extracted if e.source_sha256 != doc.sha256]
        data = (_path(base, c.id) / "documents" / doc.sha256).read_bytes()
        try:
            rows = _rows(data, doc.kind)
        except IntakeError as exc:
            review.append(f"{doc.name}: {exc}")
            continue
        for row in rows:
            name = row.get("parameter") or row.get("name") or ""
            raw = row.get("value", "")
            unit = row.get("unit", "")
            ref = row.get("reference") or row.get("page") or row.get("section") or ""
            conditions = {k[len("rated_"):]: rated_value(v) for k, v in row.items()
                          if k.startswith("rated_") and v}  # fmt: skip
            if row.get("at_ms"):
                conditions["at_ms"] = at_ms(row["at_ms"])
            item = Extracted(name, raw, unit, None, "", ref, conditions, f"table {doc.kind}",
                             "extracted", doc.sha256)  # fmt: skip
            if row.get("provided_by") == "maker":
                item.kind_of_fact = "manufacturer_provided"
            cells = list(row.values())
            if any(_formula(v) for v in cells):
                item.review, item.note = "rejected", "a cell is a formula: the row is left out"
                item.rated_conditions, item.reference = {}, ""
            elif NOT_SCALAR in cells:
                item.review, item.note = "rejected", "a cell is not a plain value"
                item.rated_conditions = {}
            elif not name:
                item.review, item.note = "rejected", "a row without a name"
            elif not ref:
                item.review, item.note = "needs_review", "no page, table or section given"
            try:
                item.normalized_value, item.normalized_unit = normalize(float(raw), unit)
            except ValueError as exc:
                item.review = "needs_review" if item.review != "rejected" else item.review
                item.note = f"{item.note}; {exc}".strip("; ") if isinstance(exc, IntakeError) \
                    else f"{item.note}; not a number: {raw!r}".strip("; ")  # fmt: skip
            if ADDRESSED.search(" ".join(row.values())) and item.review != "rejected":
                item.review, item.note = "needs_review", "text addressed to an automated reader"
            c.extracted.append(item)
            if item.review != "extracted":
                review.append(f"{name or '(no name)'}: {item.note}")
    return review


def publishable(c: Contribution) -> tuple[bool, list[str]]:
    """Whether the values may be published, and why not (ADR 0059)."""
    why = []
    if c.rights.get("publish_values") != "granted":
        why.append("permission to publish the values is not granted")
    if c.rights.get("commercial_use") != "granted":
        why.append("permission to use the values commercially is not granted")
    if not c.attribution.strip():
        why.append("no attribution is named")
    return not why, why


# --- equipment -------------------------------------------------------------------------


@dataclass
class Mapped:
    """An equipment entry made from a contribution, or why there is none."""

    module: str
    params: dict[str, dict[str, Any]]
    missing: list[str]
    unsupported: list[str]
    waiting: list[str]
    warnings: list[str]
    entry: dict[str, Any] | None


#: Bounds outside which a value is not believed without a person looking (warnings, not facts).
PLAUSIBLE = {"chiller_kw": (10.0, 20000.0), "cop": (1.5, 12.0)}


def map_equipment(c: Contribution, module: str) -> Mapped:
    """Map extracted values to a module's parameters. Only reviewed or clean values are used."""
    wanted = EQUIPMENT_PARAMETERS.get(module)
    if wanted is None:
        return Mapped(module, {}, [], [e.parameter for e in c.extracted], [], [], None)
    params: dict[str, dict[str, Any]] = {}
    unsupported, waiting, warnings = [], [], []
    used: dict[str, Extracted] = {}
    for e in c.extracted:
        if e.review == "rejected":
            continue  # never mapped, and nothing of it reaches an entry
        target = next((p for p, (_, names) in wanted.items()
                       if e.parameter.strip().lower() in names), None)  # fmt: skip
        if target is None:
            unsupported.append(e.parameter)
            continue
        if e.review not in ("extracted", "reviewed") or e.normalized_value is None:
            waiting.append(f"{e.parameter}: {e.note or e.review}")
            continue
        low, high = PLAUSIBLE[target]
        if not low <= e.normalized_value <= high:
            warnings.append(f"{target} = {e.normalized_value:g} is outside {low:g} to {high:g}")
        params[target] = {"value": round(e.normalized_value, 4), "unit": NORMAL_UNIT[target],
                          "source": f"{_source_id(c)} {e.reference}".strip()}  # fmt: skip
        used[target] = e
    # Two documents, or two revisions, that disagree: neither is chosen by itself.
    for target in list(params):
        given = {round(e.normalized_value, 6) for e in c.extracted
                 if e.normalized_value is not None and e.review in ("extracted", "reviewed")
                 and e.parameter.strip().lower() in wanted[target][1]}  # fmt: skip
        if len(given) > 1:
            del params[target]
            waiting.append(
                f"{target}: the documents disagree ({', '.join(map(str, sorted(given)))})"
            )
    missing = sorted(set(wanted) - set(params) - {w.split(":")[0] for w in waiting})
    entry = None
    if not missing and not waiting:
        entry = _entry(c, module, params, [used[t] for t in params])
    return Mapped(module, params, missing, unsupported, waiting, warnings, entry)


NORMAL_UNIT = {"chiller_kw": "kW", "cop": "-"}


def _source_id(c: Contribution) -> str:
    return f"contribution-{c.id.lower()}"


def _slug(text: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", text.lower())).strip("_")


def _entry(c: Contribution, module: str, params: Mapping[str, Any],
           used: Sequence[Extracted]) -> dict[str, Any]:  # fmt: skip
    maker, product = c.subject.get("maker", ""), c.subject.get("product", "")
    rated: dict[str, Any] = {}
    for e in used:  # the rated conditions of the rows used, and of no other
        rated.update(e.rated_conditions)
    return {
        "id": f"{_slug(maker).replace('_', '')}.{_slug(product)}",
        "module": module, "maker": maker, "model": product,
        "variant": c.subject.get("variant", ""), "tier": "factual",
        "params": dict(params), "rated_conditions": rated,
        "fit": "Values as the contribution states them, at the rated conditions given. "
               "The module uses the rated point only; a performance curve is not used.",
        "provenance": {"source": _source_id(c), "record": c.subject.get("document", c.id),
                       "data_type": "vendor_statement", "redistributes_source_document": False},
        "simulation": {"model_origin": "vendor_supplied", "manufacturer_validated": False,
                       "calibration": "uncalibrated"},
        "rights": {"commercial_use": "allowed", "redistribution": "allowed",
                   "basis": "CC-BY-4.0, by the contributor's permission " + c.id,
                   "reviewed": c.history[-1][0] if c.history else c.received},
    }  # fmt: skip


def _number(value: str) -> float | str:
    try:
        return float(value)
    except ValueError:
        return value


def source_record(c: Contribution) -> dict[str, Any]:
    """The entry of ``sources.yaml`` for a maker's contribution."""
    return {_source_id(c): {
        "kind": "vendor",
        "name": f"{c.subject.get('maker', '')}, {c.subject.get('document', c.id)}",
        "submitted_by": c.subject.get("maker", ""), "date": c.received,
        "licence": "CC-BY-4.0", "licence_file": "equipment/licences/CC-BY-4.0.txt",
        "attribution": c.attribution,
    }}  # fmt: skip


def validate_equipment(entry: Mapping[str, Any], source: Mapping[str, Any],
                       repo: Path = REPO) -> list[str]:  # fmt: skip
    """The registry's own checks of an entry, and a try in the generic facility."""
    from pydantic import ValidationError

    from agentic_datacenter.core.equipment import Entry, load_sources, problems
    from agentic_datacenter.core.profile import build_plant, parse_profile
    from agentic_datacenter.core.registry import ModuleRegistry, WiringError
    from agentic_datacenter.core.scheduler import Kernel

    try:
        model = Entry.model_validate(dict(entry))
    except ValidationError as exc:
        return [f"not a valid entry: {e['msg']} at {'.'.join(map(str, e['loc']))}"
                for e in exc.errors()]  # fmt: skip
    sources = load_sources(repo / "equipment")
    sources.update(source)
    found = problems(model, sources, repo)
    generic = yaml.safe_load((repo / "profiles/generic_dc.yaml").read_text("utf-8"))
    uses = [u for u in generic["modules"] if u["id"] == model.module]
    for use in uses:
        use["params"] = {k: p.model_dump(exclude_none=True) for k, p in model.params.items()}
    try:
        build_plant(parse_profile(generic), Kernel(seed=1), ModuleRegistry.from_entry_points())
    except (WiringError, ValueError) as exc:
        found.append(f"{model.module} does not take these values: {exc}")
    return found


# --- grid requirements -------------------------------------------------------------

#: A requirement as a table names it -> where it goes in a requirements file.
GRID_REQUIREMENTS = {
    "recovery within": "recovery.within_s", "recovery share": "recovery.min_share",
    "recovery max share": "recovery.max_share", "voltage back": "recovery.voltage_back_pu",
    "ramp limit": "ramp", "low frequency threshold": "low_frequency.threshold_hz",
    "continuous low": "continuous.low_pu", "continuous high": "continuous.high_pu",
    "ride-through point": "ride_through.curve_ms_pu",
}  # fmt: skip
#: The kinds of document an authority publishes its requirements in (audit 2, I3).
AUTHORITY_KINDS = ("pdf", "xlsx", "ole")
#: A share or a per-unit value may be given as a plain ratio or a percentage of nominal.
_FRACTION = ("share", "pu", "-")
#: The unit, once normalized, a value of each requirement must be in (audit 2, I6):
#: "recovery within 60 kW" is not a time, and is never read as 60 s.
GRID_UNIT: dict[str, tuple[str, ...]] = {
    "recovery.within_s": ("s",), "recovery.min_share": _FRACTION,
    "recovery.max_share": _FRACTION, "recovery.voltage_back_pu": _FRACTION,
    "low_frequency.threshold_hz": ("Hz",), "continuous.low_pu": _FRACTION,
    "continuous.high_pu": _FRACTION, "ride_through.curve_ms_pu": _FRACTION,
}  # fmt: skip
#: Requirements the model cannot try, and why: kept in the file, never measured.
GRID_NOT_MODELLED = {
    "reactive power": "the model has no reactive power", "power factor": "the model has no "
    "reactive power", "oscillation damping": "the grid does not respond to the facility",
    "rocof": "nothing in the model reacts to a rate of change of frequency",
    "grid forming": "the facility's converters are not modelled",
}  # fmt: skip
#: The status a document states -> the status of a requirements file; None: never public.
GRID_STATUS = {
    "in force": "in_force", "in_force": "in_force", "binding": "in_force",
    "proposed": "proposed", "consultation": "proposed", "draft": "proposed",
    "recommended": "recommended", "recommendation": "recommended", "position": "recommended",
    "site-specific": None, "site_specific": None,
}  # fmt: skip
GRID_DOCUMENT = ("authority", "title", "publisher", "published", "url", "sections", "applies_to")
#: What the command line takes of a grid document.
GRID_FIELDS = (*GRID_DOCUMENT, "status", "revision", "effective")


def grid_id(subject: Mapping[str, str], version: int) -> str:
    """The id of a requirements file: where, whose, which version."""
    where = _slug(subject.get("where", "grid")).replace("_", "-")
    whose = _slug(subject.get("authority", "")).replace("_", "-")
    return f"{where}-{whose}-v{version}" if whose else f"{where}-v{version}"


@dataclass
class GridMapped:
    """A requirements file made from a contribution, or why there is none."""

    profile: dict[str, Any] | None
    missing: list[str]
    unsupported: list[str]
    waiting: list[str]


def map_grid(c: Contribution, version: int = 1, supersedes: str = "") -> GridMapped:
    """Make a requirements file from the values read, and from nothing else."""
    s = c.subject
    missing = [k for k in GRID_DOCUMENT if not s.get(k, "").strip()]
    waiting: list[str] = []
    status_given = s.get("status", "").strip().lower()
    if status_given not in GRID_STATUS:
        missing.append("status (in force, proposed, consultation or recommended)")
    elif GRID_STATUS[status_given] is None:
        waiting.append("a site-specific requirement is never made public")
    if s.get("url") and not s["url"].startswith("https://"):
        waiting.append("the document's address is not https")
    values: dict[str, float] = {}
    curves: dict[str, list[list[float]]] = {}
    not_checked, unsupported = [], []
    for e in c.extracted:
        if e.review == "rejected":
            continue  # a row left out (a formula, no name): nothing of it reaches the file
        name = e.parameter.strip().lower()
        if name in GRID_NOT_MODELLED:
            not_checked.append({"what": e.parameter, "why": GRID_NOT_MODELLED[name]})
            unsupported.append(e.parameter)
            continue
        target = GRID_REQUIREMENTS.get(name)
        if target is None:
            not_checked.append({"what": e.parameter, "why": "not a requirement this model tries"})
            unsupported.append(e.parameter)
            continue
        if e.review not in ("extracted", "reviewed") or e.normalized_value is None:
            waiting.append(f"{e.parameter}: {e.note or e.review}")
            continue
        wanted = GRID_UNIT.get(target)
        if wanted is not None and e.normalized_unit not in wanted:
            waiting.append(f"{e.parameter}: given in {e.original_unit or 'no unit'}, "
                           f"which is not a value in {' or '.join(wanted)}")  # fmt: skip
            continue
        if target == "ride_through.curve_ms_pu":
            at = e.rated_conditions.get("at_ms")
            if not isinstance(at, int | float):
                waiting.append(f"{e.parameter}: no time (at_ms) for the point")
                continue
            if at != round(at):
                waiting.append(f"{e.parameter}: a time of {at:g} ms is not a whole millisecond")
                continue
            curves.setdefault(e.source_sha256, []).append([int(at), round(e.normalized_value, 4)])
            continue
        if target == "ramp":
            key = {"MW/min": "limit_mw_per_min", "share/s": "limit_share_per_s"}.get(
                e.normalized_unit
            )
            if key is None:
                waiting.append(f"{e.parameter}: a ramp is in MW/min or %/s, not {e.original_unit}")
                continue
            target = f"ramp.{key}"
        if target in values and values[target] != e.normalized_value:
            waiting.append(f"{e.parameter}: the documents disagree")
            continue
        values[target] = e.normalized_value
    # A curve is one document's: two documents that give different curves wait for a
    # person. (One document may give two values at one time: that is a step.)
    curve: list[list[float]] = []
    given = {sha: sorted(points) for sha, points in curves.items()}
    if len({tuple(map(tuple, p)) for p in given.values()}) > 1:
        waiting.append("ride-through points: the documents give different curves")
    elif given:
        curve = next(iter(given.values()))
    if not values and not curve:
        missing.append("at least one requirement this model can try")
    if missing or waiting:
        return GridMapped(None, missing, unsupported, waiting)
    profile: dict[str, Any] = {
        "schema": "agentic_datacenter.grid-requirements/1",
        "id": grid_id(s, version),
        "version": version,
        "jurisdiction": s.get("where", ""),
        "authority": s["authority"],
        "status": GRID_STATUS[status_given],
        "status_note": f"As the document states: {s['status']}. Read from contribution {c.id}; "
                       "what is finally required may differ.",
        "source": {k: s[k] for k in ("title", "publisher", "published", "url", "sections")},
        "read_on": c.received,
        "applies_to": s["applies_to"],
        "contribution": c.id,
        "ride_through": {"curve_ms_pu": sorted(curve)} if curve else {},
    }  # fmt: skip
    for key in ("revision", "effective"):
        if s.get(key):
            profile["source"][key] = s[key]
    # The authority's own document as received (a PDF, say), not a table read from it.
    # Without that document the file names no digest rather than an empty one.
    # Only a document an authority publishes counts (a PDF or a workbook), never the
    # text of the email it came with, an image or a link (audit 2, I3). A workbook whose
    # tables were read is the source only when no other such document came with it: a
    # PDF and the workbook made from it are one requirement, not two. With two such
    # documents still, which one is the authority's is for a person to say.
    candidates = [d for d in c.documents if d.kind in AUTHORITY_KINDS]
    unread = [d for d in candidates if not d.parsed]
    own = sorted({d.sha256 for d in (unread or candidates)})
    if len(own) > 1:
        return GridMapped(None, missing, unsupported,
                          [*waiting, "two documents could be the authority's: which one is "
                           "the source is for a person to say"])  # fmt: skip
    if own:
        profile["source"]["digest"] = f"sha256:{own[0]}"
    if supersedes:
        profile["supersedes"] = supersedes
    if any(k.startswith("recovery.") for k in values):
        level = {"name": "as stated", "min_share": values.get("recovery.min_share"),
                 "max_share": values.get("recovery.max_share"),
                 "within_s": values.get("recovery.within_s")}  # fmt: skip
        if level["min_share"] is None:
            return GridMapped(None, ["recovery share, for the recovery time given"], unsupported,
                              waiting)  # fmt: skip
        profile["recovery"] = {"voltage_back_pu": values.get("recovery.voltage_back_pu", 0.9),
                               "levels": [level]}  # fmt: skip
        if "recovery.voltage_back_pu" not in values:
            return GridMapped(None, ["the voltage at which recovery is counted (voltage back)"],
                              unsupported, waiting)  # fmt: skip
    ramp = {k.split(".", 1)[1]: v for k, v in values.items() if k.startswith("ramp.")}
    if ramp:
        profile["ramp"] = {"limit_share_per_s": None, **ramp}
    if "low_frequency.threshold_hz" in values:
        profile["low_frequency"] = {"threshold_hz": values["low_frequency.threshold_hz"],
                                    "note": "As the document states it."}  # fmt: skip
    if "continuous.low_pu" in values or "continuous.high_pu" in values:
        if not {"continuous.low_pu", "continuous.high_pu"} <= set(values):
            return GridMapped(None, ["both ends of the continuous range"], unsupported, waiting)
        profile["continuous"] = {"low_pu": values["continuous.low_pu"],
                                 "high_pu": values["continuous.high_pu"]}  # fmt: skip
    profile["not_checked"] = not_checked
    return GridMapped(profile, [], unsupported, waiting)


# --- reports ---------------------------------------------------------------------------


def _one_line(text: str) -> str:
    """*text* with every line break and other control character made a space."""
    return re.sub(r"[\x00-\x1f\x7f\u2028\u2029\u0085]", " ", text)


def report(c: Contribution, mapped: Mapped | GridMapped | None = None,
           problems: Sequence[str] | None = None,
           extra: Sequence[str] = ()) -> str:  # fmt: skip
    """The contribution report, to send back by email: plain words, no code needed."""
    title = " — ".join(v for k, v in c.subject.items() if k in ("maker", "product", "where"))
    ok, why = publishable(c)
    lines = [
        f"# Contribution report {c.id}", "",
        f"**{title or c.id}** · received {c.received} by {c.channel} · state **{c.state}**", "",
        "Thank you. This report says what we read, what the simulator can use, what is "
        "missing, and what happens next. Reply by email with any correction; no GitHub "
        "account is needed.", "",
        "## Documents", "",
    ]  # fmt: skip
    for d in c.documents:
        lines.append(f"- {d.name} ({d.kind}, SHA-256 `{d.sha256[:16]}…`)"
                     + (f": {'; '.join(d.flags)}" if d.flags else ""))  # fmt: skip
    lines += ["", "## Values read", "",
              "| Parameter | As given | Normalized | Reference | Status |",
              "| --- | --- | --- | --- | --- |"]  # fmt: skip
    for e in c.extracted:
        norm = (f"{e.normalized_value:g} {e.normalized_unit}"
                if e.normalized_value is not None else "—")  # fmt: skip
        status = e.review + (f": {e.note}" if e.note else "")
        cells = [e.parameter or "—", f"{e.original_value} {e.original_unit}", norm,
                 e.reference or "—", status]  # fmt: skip
        # A bar in a value would start a cell of its own.
        lines.append("| " + " | ".join(str(x).replace("|", "\\|") for x in cells) + " |")
    if isinstance(mapped, GridMapped):
        lines += ["", "## What the model tries", ""]
        if mapped.profile is not None:
            tried = [k for k in ("ride_through", "recovery", "ramp", "low_frequency", "continuous")
                     if mapped.profile.get(k)]  # fmt: skip
            lines.append(f"- made: requirements file `{mapped.profile['id']}`, "
                         f"status `{mapped.profile['status']}`, "
                         f"trying {', '.join(tried)}")  # fmt: skip
        lines += [f"- missing: {m}" for m in mapped.missing]
        lines += [f"- not tried by the model: {u}" for u in mapped.unsupported]
        lines += [f"- waiting for a person: {w}" for w in mapped.waiting]
        grid_made = mapped.profile is not None
        mapped = None
    else:
        grid_made = False
    if mapped is not None:
        lines += ["", f"## What the simulator uses ({mapped.module})", ""]
        lines += [f"- accepted: `{k}` = {v['value']} {v['unit']}" for k, v in mapped.params.items()]
        lines += [f"- missing: `{m}`" for m in mapped.missing]
        lines += [f"- not used by the simulator: {u}" for u in mapped.unsupported]
        lines += [f"- waiting for a person: {w}" for w in mapped.waiting]
        lines += [f"- warning: {w}" for w in mapped.warnings]
    lines += ["", "## Checks", ""]
    if problems is None:
        lines.append("- NOT_TESTED: no entry could be made yet, so there was nothing to check")
    else:
        checked = "the requirements file's checks" if c.kind == "grid" else "the registry's checks"
        lines += [f"- FAIL: {p}" for p in problems] or [f"- PASS: {checked}"]
    # What this program rendered itself (the entry as YAML, the check's own text) keeps
    # its lines; every other line is one line (audit 2, I5).
    ours = range(len(lines), len(lines) + len(extra))
    lines += [*extra]
    lines += ["", "## Rights", ""]
    lines += [f"- {k.replace('_', ' ')}: {v}" for k, v in c.rights.items()]
    lines.append(f"- attribution: {c.attribution or 'not named yet'}")
    lines += ["", "## What happens next", ""]
    made = grid_made or (mapped is not None and mapped.entry is not None)
    if ok and made and problems == []:
        lines.append("- It is ready for your review. Reply to confirm or correct it; "
                     "it is published only after that.")  # fmt: skip
    else:
        lines += [f"- {w}" for w in why]
        if not made:
            lines.append("- Please send what is missing, with the page, table or section it is on.")
        lines.append("- Nothing is published until every item above is resolved.")
    lines += [
        "",
        "## What this does not establish",
        "",
        "- A check of the format is not a check of physical accuracy.",
        *(
            [
                "- A requirements file holds what a document states. A result against it is not "
                "a statement of compliance, and your review is not regulatory approval."
            ]
            if c.kind == "grid"
            else [
                "- An entry is `factual` until measurements calibrate it, and `vendor_verified` "
                "only with a signed statement naming the values and revision checked."
            ]
        ),
        "- A simulation result says how this model behaves, not how a site does.",
    ]
    # Each line is one line: a value sent with a line break in it cannot add a line of
    # its own, such as "- PASS: …" or "made: …", to the report (audit 2, I5).
    return "\n".join(line if i in ours else _one_line(line) for i, line in enumerate(lines)) + "\n"


# --- command line ----------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--dir", type=Path, help="Staging directory (default ADC_INTAKE_DIR).")
    actions = parser.add_subparsers(dest="action", required=True)
    new = actions.add_parser("new")
    new.add_argument("kind", choices=sorted(KINDS))
    new.add_argument("--maker", default="")
    new.add_argument("--product", default="")
    new.add_argument("--where", default="", help="Country, region or operator, for grid.")
    for key in GRID_FIELDS:
        new.add_argument(f"--{key.replace('_', '-')}", dest=f"grid_{key}", default="",
                         help="For grid: as the document states it.")  # fmt: skip
    new.add_argument("--document", action="append", default=[],
                     help="A file, or the https:// link of a public document.")  # fmt: skip
    new.add_argument("--channel", default="email", choices=["email", "github", "file"])
    new.add_argument("--from", dest="sender", default="")
    step = actions.add_parser("extract")
    step.add_argument("id")
    rights = actions.add_parser("rights")
    rights.add_argument("id")
    for name in PERMISSIONS:
        rights.add_argument(f"--{name.replace('_', '-')}", choices=GRANTS)
    rights.add_argument("--attribution", default=None)
    show = actions.add_parser("report")
    show.add_argument("id")
    show.add_argument("--module", default="cooling.chw_plant")
    show.add_argument("--version", type=int, default=1, help="For grid: the file's version.")
    show.add_argument("--supersedes", default="", help="For grid: the file it supersedes.")
    step_to = actions.add_parser("move", help="Move a contribution to a state of its lifecycle.")
    step_to.add_argument("id")
    step_to.add_argument("state", choices=STATES)
    step_to.add_argument("--note", default="")
    for name in ("approve", "publish"):
        one = actions.add_parser(name, help=f"Move a contribution to {name.upper()}D.")
        one.add_argument("id")
        one.add_argument("--note", default="")
    args = parser.parse_args(argv)
    base = staging(args.dir)
    today = dt.date.today()  # noqa: TID251 - a maintainer's tool dating a record
    try:
        if args.action == "new":
            links = [d for d in args.document if d.startswith(("http://", "https://"))]
            files = [Path(d) for d in args.document if d not in links]
            missing = [str(p) for p in files if not p.is_file()]
            if missing:
                raise IntakeError(f"{missing[0][:80]!r} is neither a file nor an https:// link")
            docs = [(p.name, p.read_bytes()) for p in files]
            subject = {"maker": args.maker, "product": args.product, "where": args.where}
            subject.update({k: getattr(args, f"grid_{k}") for k in GRID_FIELDS})
            c = receive(args.kind, subject, docs, args.channel, args.sender, base, today, links)
            print(f"{c.id}: received; {len(c.documents)} document(s), {len(c.links)} link(s)")
            return 0
        c = load(args.id, base)
        if args.action == "extract":
            if c.state == "RECEIVED":
                move(c, "RIGHTS_REVIEW", "extraction asked for", today)
            notes = extract(c, base)  # refused without the permissions
            if c.state == "RIGHTS_REVIEW":
                move(c, "DATA_EXTRACTION", "permitted; values read", today)
            for note in notes:
                print(f"  review: {note}")
            save(c, base)
        elif args.action in ("move", "approve", "publish"):
            target = {"approve": "APPROVED", "publish": "PUBLISHED"}.get(args.action)
            move(c, target or args.state, args.note, today)
            save(c, base)
            print(f"{c.id}: {c.state}")
        elif args.action == "rights":
            for name in PERMISSIONS:
                given = getattr(args, name)
                if given:
                    c.rights[name] = given
            if args.attribution is not None:
                c.attribution = args.attribution
            save(c, base)
            print(f"{c.id}: {'may be published' if publishable(c)[0] else 'may not be published'}")
        elif args.action == "report" and c.kind == "grid":
            from agentic_datacenter.scenarios import grid_check

            made = map_grid(c, args.version, args.supersedes)
            checked = grid_check.problems(made.profile) if made.profile is not None else None
            print(report(c, made, checked))
        elif args.action == "report":
            mapped = map_equipment(c, args.module)
            found = None
            if mapped.entry is not None:
                found = validate_equipment(mapped.entry, source_record(c))
            print(report(c, mapped, found))
    except IntakeError as exc:
        print(f"intake: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
