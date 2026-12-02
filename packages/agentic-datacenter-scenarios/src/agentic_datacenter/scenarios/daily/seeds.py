"""Seed derivation for daily draws: domain separated, canonical and stream-independent.

Every seed is the SHA-256 of a canonical JSON tuple that names the domain
(:data:`DOMAIN`), the derivation version, the chain, round and randomness, the
date, the generator, and then what is drawn: a slot, a family, a candidate index and
a stream. Nothing is taken from Python's ``hash`` (randomized per process) or from
the wall clock. Weekly and season draws use other domains, so no daily seed can
equal one of theirs (SDD-ADC-CSA-001, 5.1).

Streams are independent: exogenous inputs, sensor noise, faults, the agent's own
choices and the selection each have their own, so a different gate decision, or
another family's draw, never changes the weather a scenario is given.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any

from agentic_datacenter.core.rng import Stream

DOMAIN = "agentic-datacenter/daily"
#: The version of this derivation. A change is a new generator version.
DERIVATION = 1
STREAMS = ("selection", "family", "exogenous", "sensor", "fault", "agent", "timing")


def canonical_json(value: Any) -> bytes:
    """Return the one serialization of *value*: sorted keys, no spaces, UTF-8."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


class Seeds:
    """The seeds of one day's draw."""

    def __init__(
        self, chain: str, round_number: int, randomness: str, day: str, generator: int
    ) -> None:
        """Bind every seed to the beacon round, the day and the generator version."""
        self.base = [DOMAIN, DERIVATION, chain, round_number, randomness.lower(), day, generator]

    def digest(self, *what: Any) -> bytes:
        """Return the SHA-256 of the base tuple and *what*."""
        return hashlib.sha256(canonical_json([*self.base, *what])).digest()

    def unit(self, *what: Any) -> float:
        """Return a number in [0, 1) for the question *what*."""
        return int.from_bytes(self.digest(*what)[:8], "big") / 2**64

    def pick[T](self, choices: Sequence[T], *what: Any) -> T:
        """Return one of *choices* for the question *what*."""
        if not choices:
            raise ValueError("nothing to pick from")
        return choices[int(self.unit(*what) * len(choices))]

    def order[T](self, items: Sequence[T], *what: Any) -> list[T]:
        """Return *items* in a drawn order for the question *what*; ties keep their order."""
        return sorted(items, key=lambda item: (self.unit(*what, str(item)), str(item)))

    def stream(self, stream: str, *what: Any) -> Stream:
        """Return an independent seeded stream named *stream* for *what*."""
        if stream not in STREAMS:
            raise ValueError(f"unknown stream {stream!r}")
        return Stream(int.from_bytes(self.digest("stream", stream, *what)[:8], "big"))

    def seed_int(self, *what: Any) -> int:
        """Return a 31-bit integer seed for a run of the harness."""
        return int.from_bytes(self.digest("run-seed", *what)[:4], "big") & 0x7FFFFFFF
