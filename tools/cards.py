"""Read a published card and its files, kept as they are or compressed (ADR 0069).

A season's Track D card holds thirty seeds of every scenario and its held-out
variants. It is some hundreds of megabytes as JSON, more than a file of this
repository may be, and about a thirtieth of that compressed. So the large files of
a result are kept as ``<name>.gz``, made the same way every time, and read back
here. The record (``provenance.json``) lists each file as the run made it: the
hashes are those of the files uncompressed.

    read_card(path)      the card, from result_card.json or result_card.json.gz
    plain(folder)        the folder with every file as the run made it
    pack(folder)         compress each file larger than LARGE in place
"""

from __future__ import annotations

import gzip
import json
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

#: A file larger than this is kept compressed.
LARGE = 1024 * 1024
#: Never compressed: what a reader opens first, and what says what the rest is.
KEPT = ("provenance.json", "track_d.json")
#: The most a compressed file is read back to, against a file made to fill the disk.
MAX_PLAIN = 2 * 1024 * 1024 * 1024


def read_bytes(path: Path) -> bytes:
    """A file's bytes as the run made it, from *path* or from *path*.gz."""
    if path.name.endswith(".gz"):
        return _gunzip(path)
    if not path.is_file() and path.with_name(path.name + ".gz").is_file():
        return _gunzip(path.with_name(path.name + ".gz"))
    return path.read_bytes()


def _gunzip(path: Path) -> bytes:
    with gzip.open(path, "rb") as packed:
        data = packed.read(MAX_PLAIN + 1)
    if len(data) > MAX_PLAIN:
        raise ValueError(f"{path.name} is larger than {MAX_PLAIN} bytes uncompressed")
    return data


def read_card(path: Path) -> dict[str, Any]:
    """The card at *path*, compressed or not."""
    return json.loads(read_bytes(path).decode("utf-8"))  # type: ignore[no-any-return]


def plain_name(path: Path) -> str:
    """The name the run gave the file: without ``.gz``."""
    return path.name.removesuffix(".gz")


@contextmanager
def plain(folder: Path) -> Iterator[Path]:
    """*folder*, or a copy of it with each ``.gz`` file as the run made it."""
    if not any(p.name.endswith(".gz") for p in folder.iterdir() if p.is_file()):
        yield folder
        return
    with tempfile.TemporaryDirectory(prefix="adc-card-") as made:
        into = Path(made)
        for path in sorted(folder.iterdir()):
            if path.is_file():
                (into / plain_name(path)).write_bytes(read_bytes(path))
        yield into


def pack(folder: Path, large: int = LARGE) -> list[str]:
    """Compress each file of *folder* larger than *large*, the same bytes every time.

    Return the names compressed. The time in a gzip header is set to zero, so the
    same file always gives the same compressed file.
    """
    done = []
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.name in KEPT or path.name.endswith(".gz"):
            continue
        if path.stat().st_size > large:
            target = path.with_name(path.name + ".gz")
            with path.open("rb") as source, target.open("wb") as raw:
                with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as out:
                    shutil.copyfileobj(source, out)
            path.unlink()
            done.append(path.name)
    return done
