"""Find where the gate under Track D comes from, and refuse one not from the registered checkout.

A season's Track D runs the version a registration named at the deadline (ADR 0069).
The participant workflow checks that version out in ``gate/``. This says whether the
gate the run reaches is the one in that checkout, before any of it runs:

- a command (``ADC_GATE``): the first word of it that names a file, read from the
  checkout, must be a file inside it, such as ``python adapter.py`` or
  ``gate/target/release/my-gate``. The workflow runs it with the checkout as its
  working directory (``env -C``).
- a service (``ADC_GATE`` a URL): it must be on this machine (127.0.0.1, ::1 or
  localhost), and the process that listens on its port must have been started in the
  checkout, as ``ADC_GATE_BUILD`` runs: its working directory, and the first word of its
  command that names a file, inside the checkout. A service elsewhere cannot be checked
  and is refused for Track D.
- a Python package (``ADC_PACKAGE_GATE``): its entry point's module must be a file
  inside the checkout, as an editable install of it gives (``uv pip install -e``). A
  gate built into Agentic-Datacenter is not the participant's checkout and is refused.

What it found is written as JSON and goes into ``track_d.json``. It uses the standard
library only: it runs on the participant's runner beside the season's tag.

    python3 track_d_gate.py --checkout gate --gate "$ADC_GATE" \
        --package "$ADC_PACKAGE_GATE" --python adc/.venv/bin/python --out gate_start.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import urllib.parse
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

LOOPBACK = ("127.0.0.1", "::1", "localhost")
GROUP = "agentic_datacenter.gates"
_ORIGIN = (
    "import importlib.util, sys\n"
    "from importlib.metadata import entry_points\n"
    "found = [e for e in entry_points(group=sys.argv[1]) if e.name == sys.argv[2]]\n"
    "spec = importlib.util.find_spec(found[0].module) if found else None\n"
    "print(spec.origin if spec and spec.origin else '')\n"
)

Listeners = Callable[[int], list[int]]


class NotFromCheckout(ValueError):
    """The gate the run reaches is not the registered checkout's."""


def inside(path: Path | str, checkout: Path | str) -> bool:
    """Whether *path*, with every link followed, lies inside *checkout*."""
    real, root = os.path.realpath(path), os.path.realpath(checkout)
    return real == root or real.startswith(root.rstrip(os.sep) + os.sep)


def _file(word: str, where: Path) -> Path | None:
    path = Path(word) if os.path.isabs(word) else where / word
    return path if path.is_file() else None


def first_file(words: Sequence[str], where: Path, checkout: Path | None = None) -> Path | None:
    """What the command runs: the program, or the first file it is given after it.

    The program itself (the first word) counts when it is a file in *checkout*; otherwise
    it is taken as an interpreter, such as ``python`` or ``/usr/bin/node``, and the first
    later word that names a file is what it runs. Relative words are read from *where*.
    """
    if words and checkout is not None:
        program = _file(words[0], where)
        if program is not None and inside(program, checkout):
            return program
    for word in words[1:] if words else []:
        if word.startswith("-") or "=" in word.split("/")[0]:
            continue
        path = _file(word, where)
        if path is not None:
            return path
    return None


def command(text: str, checkout: Path) -> dict[str, Any]:
    """A gate run as a command: its program or script must be a file in the checkout."""
    words = shlex.split(text)
    found = first_file(words, checkout, checkout)
    if found is None or not inside(found, checkout):
        raise NotFromCheckout(
            f"the command {text!r} names no file inside the registered checkout {checkout}: "
            "for Track D the gate must be run from it, such as `python adapter.py` or "
            "`./target/release/my-gate`, read from the checkout"
        )
    return {"kind": "command", "checkout": os.path.realpath(checkout),
            "path": os.path.realpath(found), "cwd": os.path.realpath(checkout),
            "command": text}  # fmt: skip


def _listeners(port: int) -> list[int]:
    """The processes listening on TCP *port* of this machine (Linux, ``ss``)."""
    out = subprocess.run(  # noqa: S603 - a fixed program; the port is a number
        ["ss", "-Hltnp", f"sport = :{port}"],  # noqa: S607
        capture_output=True, text=True, check=False, timeout=30,
    ).stdout  # fmt: skip
    return sorted({int(p) for p in re.findall(r"pid=(\d+)", out)})


def _process(pid: int) -> tuple[str, list[str]]:
    cwd = os.readlink(f"/proc/{pid}/cwd")
    words = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    return cwd, [w.decode("utf-8", "replace") for w in words if w]


Process = Callable[[int], tuple[str, list[str]]]


def served(url: str, checkout: Path, listeners: Listeners = _listeners,
           process: Process = _process) -> dict[str, Any]:  # fmt: skip
    """A gate served at *url*: on this machine, by a process started in the checkout."""
    where = urllib.parse.urlsplit(url)
    host = (where.hostname or "").lower()
    if host not in LOOPBACK:
        raise NotFromCheckout(
            f"{url} is not on this machine: for Track D a served gate is started by the "
            "workflow from the registered checkout (in ADC_GATE_BUILD) and reached at "
            "127.0.0.1; a service elsewhere cannot be checked to run that version"
        )
    port = where.port or (443 if where.scheme == "https" else 80)
    pids = listeners(port)
    if not pids:
        raise NotFromCheckout(f"no process of this run listens on port {port}")
    for pid in pids:
        cwd, words = process(pid)
        found = first_file(words, Path(cwd), checkout)
        if not inside(cwd, checkout) or found is None or not inside(found, checkout):
            raise NotFromCheckout(
                f"the process {pid} that serves {url} was not started from the registered "
                f"checkout {checkout}: it runs {shlex.join(words)!r} in {cwd}"
            )
    assert found is not None  # every listener was checked above
    return {"kind": "served", "checkout": os.path.realpath(checkout),
            "path": os.path.realpath(found), "cwd": os.path.realpath(cwd),
            "command": shlex.join(words), "url": url}  # fmt: skip


def package(name: str, checkout: Path, python: str) -> dict[str, Any]:
    """A package gate: its entry point's module must be a file in the checkout."""
    origin = subprocess.run(  # noqa: S603 - the interpreter of the run, fixed code
        [python, "-c", _ORIGIN, GROUP, name], capture_output=True, text=True, check=False,
        timeout=120,
    ).stdout.strip()  # fmt: skip
    if not origin or not inside(origin, checkout):
        raise NotFromCheckout(
            f"the package gate {name} is loaded from {origin or 'nowhere'}, not from the "
            f"registered checkout {checkout}: install it from there, editable "
            "(uv pip install -e), in ADC_GATE_BUILD. A gate built into Agentic-Datacenter "
            "runs the version its frozen tag pins, not a registered one"
        )
    return {"kind": "package", "checkout": os.path.realpath(checkout),
            "path": os.path.realpath(origin), "cwd": os.path.realpath(checkout),
            "command": name}  # fmt: skip


def resolve(gate: str, package_name: str, checkout: Path, python: str,
            listeners: Listeners = _listeners) -> dict[str, Any]:  # fmt: skip
    """Where the gate of this run comes from; raises NotFromCheckout if not the checkout."""
    if package_name:
        return package(package_name, checkout, python)
    if gate.startswith(("http://", "https://")):
        return served(gate, checkout, listeners)
    return command(gate, checkout)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--gate", default="")
    parser.add_argument("--package", default="")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        found = resolve(args.gate, args.package, args.checkout, args.python)
    except NotFromCheckout as exc:
        print(f"::error title=Not the registered version::{exc}")
        return 1
    args.out.write_text(json.dumps(found, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"the gate runs from the registered checkout: {found['kind']}, {found['path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
