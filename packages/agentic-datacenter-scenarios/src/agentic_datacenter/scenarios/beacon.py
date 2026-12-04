"""The signature of a round of the drand "quicknet" beacon, checked (ADR 0063).

Two relays that agree show that two relays said the same, and a randomness that
is the SHA-256 of its signature shows that the answer is derived as the beacon
derives it. Neither shows that the beacon said it. The signature does: quicknet
signs each round with a BLS key held in parts by the organizations that run it,
and anyone can check a signature against the chain's public key.

Quicknet's scheme is ``bls-unchained-g1-rfc9380``: the signature is a point of
G1 (48 bytes), the public key a point of G2 (96 bytes), and the message the
SHA-256 of the round as eight bytes, big-endian. A signature holds when
``e(signature, g2) == e(H(message), public key)``.

Nothing here reads a network or a clock.
"""

from __future__ import annotations

import hashlib
from functools import lru_cache
from typing import Any

#: The chain this project draws from, and its group public key, as the chain's own
#: ``/info`` gives them. The key is a constant of the chain: it does not change.
CHAIN = "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971"
PUBLIC_KEY = (
    "83cf0f2896adee7eb8b5f01fcad3912212c437e0073e911fb90022d3e760183c"
    "8c4b450b6a0a6c3ac6a5776a2d1064510d1fec758c921cc22b0e17e63aaf4bcb"
    "5ed66304de9cf809bd274ca73bab4af5a6e9c76a4bc09e76eae8991ef5ece45a"
)
SCHEME = "bls-unchained-g1-rfc9380"
DST = b"BLS_SIG_BLS12381G1_XMD:SHA-256_SSWU_RO_NUL_"
SIGNATURE_BYTES = 48
#: What a round is said to be once its signature was checked against :data:`PUBLIC_KEY`.
VERIFIED = "VERIFIED_BLS"
#: Randomness someone handed over with no signature: it draws, and shows nothing of the beacon.
SUPPLIED = "SUPPLIED_UNVERIFIED"


class BeaconError(ValueError):
    """A round's signature is not the beacon's, or is not a signature at all."""


@lru_cache(maxsize=1)
def _public_key() -> Any:
    from py_ecc.bls.point_compression import decompress_G2  # noqa: PLC0415
    from py_ecc.bls.typing import G2Compressed  # noqa: PLC0415

    raw = bytes.fromhex(PUBLIC_KEY)
    halves = (int.from_bytes(raw[:48], "big"), int.from_bytes(raw[48:], "big"))
    return decompress_G2(G2Compressed(halves))


@lru_cache(maxsize=4096)
def _holds(round_number: int, signature: bytes) -> bool:
    from py_ecc.bls.hash_to_curve import hash_to_G1  # noqa: PLC0415
    from py_ecc.bls.point_compression import decompress_G1  # noqa: PLC0415
    from py_ecc.bls.typing import G1Compressed  # noqa: PLC0415
    from py_ecc.fields import optimized_bls12_381_FQ12 as FQ12  # noqa: PLC0415
    from py_ecc.optimized_bls12_381.optimized_curve import (  # noqa: PLC0415
        G2,
        curve_order,
        is_inf,
        multiply,
        neg,
    )
    from py_ecc.optimized_bls12_381.optimized_pairing import (  # noqa: PLC0415
        final_exponentiate,
        pairing,
    )

    try:
        point = decompress_G1(G1Compressed(int.from_bytes(signature, "big")))
    except (ValueError, AssertionError, ArithmeticError):
        return False  # not a point of the curve
    # The point at infinity pairs to one with anything, and a point outside the
    # subgroup is not a signature: neither is taken.
    if is_inf(point) or not is_inf(multiply(point, curve_order)):
        return False
    message = hashlib.sha256(round_number.to_bytes(8, "big")).digest()
    # The library's annotation asks for a hash object; it calls this as a constructor.
    hashed = hash_to_G1(message, DST, hashlib.sha256)  # type: ignore[arg-type]
    # e(signature, g2) * e(-H(m), pk) == 1: one final exponentiation for both.
    paired = pairing(G2, point, final_exponentiate=False) * pairing(
        _public_key(), neg(hashed), final_exponentiate=False
    )
    return bool(final_exponentiate(paired) == FQ12.one())


def verify(round_number: int, signature: str) -> str:
    """Return the randomness of *round_number*, once *signature* is shown to be the beacon's.

    The randomness is the SHA-256 of the signature. It is returned only for a
    signature that the chain's public key verifies for exactly this round.

    Raises:
        BeaconError: If the round is not a round's number, or the signature is not
            48 bytes of hexadecimal, not a point of the curve, or not the beacon's
            signature of this round (one of another round among them).
    """
    if isinstance(round_number, bool) or not isinstance(round_number, int):
        raise BeaconError(f"a round is a whole number, not {round_number!r}")
    if not 0 < round_number < 2**64:
        raise BeaconError(f"there is no round {round_number}")
    try:
        raw = bytes.fromhex(signature)
    except (ValueError, TypeError) as exc:
        raise BeaconError("a signature is written in hexadecimal") from exc
    if len(raw) != SIGNATURE_BYTES:
        raise BeaconError(f"a quicknet signature is {SIGNATURE_BYTES} bytes, not {len(raw)}")
    if not _holds(round_number, raw):
        raise BeaconError(
            f"the signature is not the beacon's for round {round_number}:"
            " it does not verify against the public key of drand quicknet"
        )
    return hashlib.sha256(raw).hexdigest()
