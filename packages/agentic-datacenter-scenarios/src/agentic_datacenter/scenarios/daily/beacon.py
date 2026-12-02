"""A day's beacon round, verified to its BLS signature (SDD-ADC-CSA-001, 5.1).

A daily pack is drawn from the drand quicknet round emitted at the first instant of
its UTC day. Two relays agreeing is not enough, and neither is hashing a signature
nobody checked: a round counts only when its BLS signature verifies against the
chain's public key, pinned below, for that round number, and its randomness is the
SHA-256 of that signature.

quicknet is "bls-unchained-g1-rfc9380": the signature is a point on G1 over the
SHA-256 of the round number as 8 big-endian bytes, the public key a point on G2,
and the hash to the curve the RFC 9380 suite named by :data:`DST`. Verification
uses ``py_ecc`` (MIT; ADR 0065). Without it installed nothing is verified and every
result that needs a verified round is INCOMPLETE, never PASS.

The weekly draws (ADR 0047) are not changed by this module: a week drawn once is
drawn the same forever.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from .. import weekly

CHAIN = weekly.CHAIN
GENESIS = weekly.GENESIS
PERIOD = weekly.PERIOD
#: The quicknet group public key (G2, compressed), as the chain's /info publishes it.
PUBLIC_KEY = (
    "83cf0f2896adee7eb8b5f01fcad3912212c437e0073e911fb90022d3e760183c8c4b450b6a0a6c3ac6a5776a2"
    "d1064510d1fec758c921cc22b0e17e63aaf4bcb5ed66304de9cf809bd274ca73bab4af5a6e9c76a4bc09e76ea"
    "e8991ef5ece45a"
)
SCHEME = "bls-unchained-g1-rfc9380"
DST = b"BLS_SIG_BLS12381G1_XMD:SHA-256_SSWU_RO_NUL_"
#: A pinned round of quicknet with its signature: a known-answer test of the verifier.
KNOWN_ROUND = 34397812
KNOWN_SIGNATURE = (
    "aff3505d6c538124cd20335584706fe7d247adaf13a6e12f2d1d79b213613cc3efce8979caa19ee416c68ba7"
    "0093870f"
)

Fetch = Callable[[str], dict[str, Any]]


class BeaconError(RuntimeError):
    """A round could not be read, or does not verify."""


@dataclass(frozen=True)
class VerifiedRound:
    """A round whose signature verified against the pinned key."""

    chain: str
    round: int
    signature: str
    randomness: str
    scheme: str = SCHEME

    def as_dict(self) -> dict[str, Any]:
        """Return the round as the manifest records it."""
        return {
            "chain": self.chain, "round": self.round, "signature": self.signature,
            "randomness": self.randomness, "scheme": self.scheme, "public_key": PUBLIC_KEY,
            "verification": "bls12-381 pairing check (py_ecc)",
        }  # fmt: skip


def first_instant(day: date) -> int:
    """Return the Unix time of 00:00 UTC of *day*."""
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())


def round_for_day(day: date) -> int:
    """Return the first round emitted at or after 00:00 UTC of *day*."""
    return -(-(first_instant(day) - GENESIS) // PERIOD) + 1


def round_time(round_number: int) -> int:
    """Return the Unix time at which *round_number* is emitted."""
    return GENESIS + (round_number - 1) * PERIOD


def verifier_available() -> bool:
    """Whether the BLS verifier can run here."""
    try:
        import py_ecc  # noqa: F401, PLC0415
    except ImportError:
        return False
    return True


def bls_verifies(round_number: int, signature_hex: str, public_key_hex: str = PUBLIC_KEY) -> bool:
    """Whether *signature_hex* is quicknet's signature of *round_number*.

    Raises:
        BeaconError: If the verifier is not installed.
    """
    try:
        from py_ecc.bls.hash_to_curve import hash_to_G1  # noqa: PLC0415
        from py_ecc.bls.point_compression import (  # noqa: PLC0415
            decompress_G1,
            decompress_G2,
        )
        from py_ecc.bls.typing import G1Compressed, G2Compressed  # noqa: PLC0415
        from py_ecc.optimized_bls12_381 import (  # noqa: PLC0415
            FQ12,
            G2,
            curve_order,
            final_exponentiate,
            is_inf,
            multiply,
            neg,
        )
        from py_ecc.optimized_bls12_381.optimized_pairing import miller_loop  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise BeaconError(
            "the BLS verifier (py_ecc) is not installed: install the `beacon` extra"
        ) from exc
    try:
        key = bytes.fromhex(public_key_hex)
        signature = bytes.fromhex(signature_hex)
        if len(key) != 96 or len(signature) != 48:
            return False
        pk = decompress_G2(
            G2Compressed((int.from_bytes(key[:48], "big"), int.from_bytes(key[48:], "big")))
        )
        sig = decompress_G1(G1Compressed(int.from_bytes(signature, "big")))
    except (ValueError, AssertionError):
        return False
    if not is_inf(multiply(sig, curve_order)):  # not in the prime-order subgroup
        return False
    message = hashlib.sha256(round_number.to_bytes(8, "big")).digest()
    point = hash_to_G1(message, DST, hashlib.sha256)
    # One final exponentiation of the product, as the pairing check is defined.
    product = miller_loop(G2, neg(sig), final_exponentiate=False) * miller_loop(
        pk, point, final_exponentiate=False
    )
    return bool(final_exponentiate(product) == FQ12.one())


def verify(fields: Mapping[str, Any], expected_round: int) -> VerifiedRound:
    """Verify a round as relays or a record give it; return it, verified.

    Raises:
        BeaconError: If it is for another chain or round, its randomness is not the
            hash of its signature, or the signature does not verify.
    """
    try:
        chain = str(fields.get("chain", CHAIN))
        round_number = fields["round"]
        signature = str(fields["signature"]).lower()
        randomness = str(fields["randomness"]).lower()
    except (KeyError, TypeError) as exc:
        raise BeaconError(f"not a beacon round: {exc}") from exc
    if chain != CHAIN:
        raise BeaconError(f"round of chain {chain[:12]}..., not quicknet")
    if type(round_number) is not int or round_number != expected_round:
        raise BeaconError(f"round {round_number!r} given where round {expected_round} is due")
    try:
        derived = hashlib.sha256(bytes.fromhex(signature)).hexdigest()
    except ValueError as exc:
        raise BeaconError("the signature is not hexadecimal") from exc
    if derived != randomness:
        raise BeaconError("the randomness is not the SHA-256 of the signature")
    if not bls_verifies(round_number, signature):
        raise BeaconError(f"the signature of round {round_number} does not verify")
    return VerifiedRound(CHAIN, round_number, signature, randomness)


def fetch_verified(day: date, fetch: Fetch | None = None) -> VerifiedRound:
    """Read the round of *day* from the relays and verify it.

    Raises:
        BeaconError: If no relay gives the round, or what is given does not verify.
    """
    number = round_for_day(day)
    try:
        fields = weekly.fetch_round(number, fetch or weekly._fetch)  # noqa: SLF001
    except weekly.WeeklyError as exc:
        raise BeaconError(str(exc)) from exc
    return verify(fields, number)
