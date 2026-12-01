"""Run a command another party configured, and read no more of its output than a cap.

``subprocess.run(capture_output=True)`` reads all a command writes before it
returns; a command that writes without end holds the run until its timeout and
everything it wrote in memory (an audit run reached 3.6 GB). Here each stream is
read in chunks, and the command is stopped as soon as one passes its cap.
"""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass
from typing import IO

from agentic_datacenter.core.clock import wall_seconds

#: Bytes read from a stream at a time.
_CHUNK = 1 << 16


class OutputTooLong(Exception):
    """A stream passed its cap; the command was stopped."""

    def __init__(self, stream: str, cap: int) -> None:
        """Name the stream and the cap it passed."""
        super().__init__(f"the {stream} is longer than {cap} bytes")
        self.stream, self.cap = stream, cap


@dataclass(frozen=True)
class Finished:
    """What a command that finished within its time and caps returned."""

    returncode: int
    stdout: bytes
    stderr: bytes


def _drain(pipe: IO[bytes], cap: int, into: bytearray, over: threading.Event) -> None:
    """Read *pipe* into *into* until it ends or passes *cap*; then set *over*."""
    try:
        while chunk := pipe.read1(_CHUNK) if hasattr(pipe, "read1") else pipe.read(_CHUNK):
            into.extend(chunk)
            if len(into) > cap:
                del into[cap + 1 :]
                over.set()
                return
    except (OSError, ValueError):  # the pipe was closed when the command was stopped
        return


def _feed(pipe: IO[bytes], data: bytes) -> None:
    try:
        pipe.write(data)
    except (BrokenPipeError, OSError, ValueError):  # the command did not read it all
        pass
    finally:
        try:
            pipe.close()
        except (BrokenPipeError, OSError, ValueError):
            pass


def run_bounded(
    argv: list[str], data: bytes, timeout_s: float, max_stdout: int, max_stderr: int
) -> Finished:
    """Run *argv* with *data* on standard input; return its status and output.

    Raises :class:`subprocess.TimeoutExpired` when it does not finish in
    *timeout_s*, :class:`OutputTooLong` when a stream passes its cap, and what
    :class:`subprocess.Popen` raises when it cannot be started. The command is
    killed in the first two cases.
    """
    process = subprocess.Popen(  # noqa: S603 - argv is what the caller configured
        argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    assert process.stdin is not None and process.stdout is not None
    assert process.stderr is not None
    out, err = bytearray(), bytearray()
    out_over, err_over = threading.Event(), threading.Event()
    threads = [
        threading.Thread(target=_feed, args=(process.stdin, data), daemon=True),
        threading.Thread(target=_drain, args=(process.stdout, max_stdout, out, out_over),
                         daemon=True),
        threading.Thread(target=_drain, args=(process.stderr, max_stderr, err, err_over),
                         daemon=True),
    ]  # fmt: skip
    for thread in threads:
        thread.start()
    deadline = wall_seconds() + timeout_s
    try:
        while True:
            if out_over.is_set():
                raise OutputTooLong("output", max_stdout)
            if err_over.is_set():
                raise OutputTooLong("error output", max_stderr)
            if process.poll() is not None and not any(t.is_alive() for t in threads[1:]):
                break
            left = deadline - wall_seconds()
            if left <= 0:
                raise subprocess.TimeoutExpired(argv, timeout_s)
            # Wake when a reader ends or passes its cap, or every 50 ms.
            out_over.wait(min(left, 0.05))
    except BaseException:
        process.kill()
        process.wait()
        for pipe in (process.stdout, process.stderr):
            pipe.close()
        raise
    for thread in threads:
        thread.join()
    process.stdout.close()
    process.stderr.close()
    return Finished(process.returncode, bytes(out), bytes(err))
