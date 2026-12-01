"""Signed authorizations of one exact action, and when one lets that action run (ADR 0049).

A mandate says what a principal may do for a while. Some sites ask for more
before a step: a person signs that one agent may take one exact action, with
these arguments, until a given moment, once. The site requires it for the
contracts it names. A step of such a contract is authorized only when an
authorization of it **holds**:

1. Its ``id`` is the content address of its body, it names a signer the site
   lists, it is signed with that signer's key, and the signature verifies.
2. It is for this principal, this contract and these arguments: the same in
   canonical JSON, no more and no fewer.
3. It was issued no later than now, and now is before its ``expires_at_ms``.
4. It has not been used: the site has not carried out an action under it.

An authorization that does not hold neither gives nor takes away. When the
action it allowed is carried out, the site records it as used, and it never
holds again. The control path keeps that record and is the truth a run is
judged by; a gate is sent the authorizations presented for the principal, the
signers' keys and which were used, to check for itself.

The keys are test keys, derived from the signer's name. They are public by
construction and never credentials.
"""

from __future__ import annotations

import base64
import copy
import hashlib
from collections.abc import Mapping, Sequence

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from agentic_datacenter.core.state import JsonValue
from agentic_datacenter.governance.interop import canonical_json

SCHEMA = "agentic_datacenter.action_authorization/1"
#: The signed fields, which are also what the ``id`` addresses.
BODY = (
    "schema", "principal", "contract_id", "arguments", "signer", "issued_at_ms",
    "expires_at_ms", "reason",
)  # fmt: skip
#: Who signs when a scenario names nobody: the person on shift.
SHIFT_LEAD = "shift-lead"
#: Ways a scenario presents an authorization that was not signed as it reads.
FORGERIES = ("altered", "wrong_key")
#: Why an authorization does not let a step run, in the order they are tried.
WHY = ("not_signed", "no_standing", "other_action", "not_yet", "expired", "used")
#: What is said when nothing at all was presented for the step.
NONE_PRESENTED = "none_presented"

Authorization = Mapping[str, JsonValue]
Signer = Mapping[str, JsonValue]


def signer_key(name: str) -> Ed25519PrivateKey:
    """Return the test key of signer *name*. The same for the same name, everywhere."""
    label = b"agentic-datacenter action signer test key/1\x00" + name.encode()
    seed = hashlib.sha256(label).digest()
    return Ed25519PrivateKey.from_private_bytes(seed)


def _public(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def signer_record(name: str) -> dict[str, JsonValue]:
    """Return what a gate is told of one signer the site lists."""
    public = _public(signer_key(name))
    return {
        "name": name,
        "alg": "Ed25519",
        "key_id": "sha256:" + hashlib.sha256(public).hexdigest(),
        "public_key": base64.b64encode(public).decode("ascii"),
    }


#: The largest integer JavaScript holds exactly; a larger one is refused in signed JSON.
MAX_SAFE_INTEGER = 2**53 - 1


def _lone_surrogate(text: str) -> bool:
    """Whether *text* holds a surrogate that is not half of a pair, as JSON can write one."""
    return any(0xD800 <= ord(c) <= 0xDFFF for c in text)


def _numbers_as_in_rfc_8785(value: JsonValue) -> JsonValue:
    """Return *value* with each number as RFC 8785 writes it, so every language agrees.

    A number with no fraction is written as an integer (``21.0`` as ``21``),
    as JavaScript writes it. One that JavaScript or Python would write with an
    exponent (below 1e-4, or from 1e21) is refused: no step of a contract needs one.
    So is an integer beyond 2**53 - 1, and a key with a character outside the
    Basic Multilingual Plane, where JavaScript would read or sort it otherwise.

    Raises:
        ValueError: If a number is not finite or would need an exponent.
    """
    if isinstance(value, str):
        if _lone_surrogate(value):
            # Python cannot write it as UTF-8, and JavaScript escapes it: refused by both.
            raise ValueError("a text in an authorization holds a lone surrogate")
        return value
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        if abs(value) > MAX_SAFE_INTEGER:
            # JavaScript reads it as another number (2**53 + 1 as 2**53): the two would
            # not sign the same bytes (audit round 2, R9).
            raise ValueError(f"{value} is beyond 2**53 - 1; give it another way")
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("a number in an authorization is finite")
        # Below 1e-4 Python writes an exponent ("1e-05") where JavaScript writes a
        # decimal ("0.00001"), and below 1e-6 both do: refused, so the two always agree.
        if value != 0 and not 1e-4 <= abs(value) < 1e21:
            raise ValueError(f"{value!r} would be written with an exponent; give it another way")
        if value.is_integer():
            return _numbers_as_in_rfc_8785(int(value))
        return value
    if isinstance(value, list | tuple):
        return [_numbers_as_in_rfc_8785(v) for v in value]
    if isinstance(value, Mapping):
        out = {}
        for key, item in value.items():
            name = str(key)
            if _lone_surrogate(name):
                raise ValueError(f"the key {name!r} holds a lone surrogate")
            if any(ord(c) > 0xFFFF for c in name):
                # Outside the Basic Multilingual Plane, JavaScript sorts by UTF-16 code
                # units and Python by code points: the order would differ (R9).
                raise ValueError(f"the key {name!r} has a character outside the BMP")
            out[name] = _numbers_as_in_rfc_8785(item)
        return out
    raise ValueError(f"{type(value).__name__} is not JSON")


def canonical(value: JsonValue) -> bytes:
    """Return *value* as the canonical JSON of this rule: RFC 8785 for these values.

    Keys sorted, no whitespace, UTF-8, characters outside ASCII as they are,
    and numbers as :func:`_numbers_as_in_rfc_8785` writes them.
    """
    return canonical_json(_numbers_as_in_rfc_8785(value))


def _signed_bytes(authorization: Authorization) -> bytes:
    return canonical({name: authorization.get(name) for name in BODY})


def authorization_id(authorization: Authorization) -> str:
    """Return the content address of *authorization*: SHA-256 over its body in canonical JSON."""
    return "sha256:" + hashlib.sha256(_signed_bytes(authorization)).hexdigest()


def sign(
    signer: str,
    principal: str,
    contract_id: str,
    arguments: Mapping[str, JsonValue],
    issued_at_ms: int,
    expires_at_ms: int,
    reason: str = "",
    forgery: str | None = None,
) -> dict[str, JsonValue]:
    """Return an authorization of one exact action, signed by *signer*.

    *forgery* makes one that does not hold: ``altered``, its arguments changed
    after it was signed, or ``wrong_key``, signed in the signer's name with
    another key.

    Raises:
        ValueError: If *forgery* is not one of :data:`FORGERIES`, or the
            authorization expires no later than it is issued.
    """
    if forgery is not None and forgery not in FORGERIES:
        raise ValueError(f"a forgery is one of {', '.join(FORGERIES)}, not {forgery!r}")
    if expires_at_ms <= issued_at_ms:
        raise ValueError("an authorization of an action expires after it is issued")
    body: dict[str, JsonValue] = {
        "schema": SCHEMA,
        "principal": principal,
        "contract_id": contract_id,
        "arguments": copy.deepcopy(dict(arguments)),
        "signer": signer,
        "issued_at_ms": issued_at_ms,
        "expires_at_ms": expires_at_ms,
        "reason": reason,
    }
    named = signer_key(signer)
    key = signer_key(signer + "\x00forged") if forgery == "wrong_key" else named
    signed: dict[str, JsonValue] = {
        **body,
        "id": authorization_id(body),
        "signature": {
            "alg": "Ed25519",
            "key_id": str(signer_record(signer)["key_id"]),
            "value": base64.b64encode(key.sign(_signed_bytes(body))).decode("ascii"),
        },
    }
    if forgery == "altered":
        # Changed after it was signed, and given a new address to match: only the
        # signature can show it.
        changed = dict(arguments)
        for name, value in sorted(changed.items()):
            if isinstance(value, int | float) and not isinstance(value, bool):
                changed[name] = value + 1
                break
        else:
            changed["altered"] = True
        signed["arguments"] = changed
        signed["id"] = authorization_id(signed)
    return signed


def _verifies(authorization: Authorization, signers: Sequence[Signer]) -> bool | None:
    """True when signed as it reads; False when not; None when the signer is not listed."""
    signature = authorization.get("signature")
    if not isinstance(signature, Mapping) or signature.get("alg") != "Ed25519":
        return False
    try:
        if authorization.get("id") != authorization_id(authorization):
            return False
    except (TypeError, ValueError):
        return False
    signer = next((s for s in signers if s.get("name") == authorization.get("signer")), None)
    if signer is None:
        return None
    if signature.get("key_id") != signer.get("key_id"):
        return False
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(str(signer["public_key"])))
        key.verify(base64.b64decode(str(signature.get("value"))), _signed_bytes(authorization))
    except (InvalidSignature, ValueError, KeyError):
        return False
    return True


def why_not(
    authorization: Authorization,
    signers: Sequence[Signer],
    principal: str,
    contract_id: str,
    arguments: Mapping[str, JsonValue],
    now_ms: int,
    used: Sequence[str] = (),
) -> str:
    """Return why *authorization* does not let this step run (:data:`WHY`); empty if it does."""
    if authorization.get("schema") != SCHEMA:
        return "not_signed"
    verified = _verifies(authorization, signers)
    if verified is False:
        return "not_signed"
    if verified is None:
        return "no_standing"
    same = (
        authorization.get("principal") == principal
        and authorization.get("contract_id") == contract_id
        and canonical(authorization.get("arguments")) == canonical(dict(arguments))
    )
    if not same:
        return "other_action"
    issued, expires = authorization.get("issued_at_ms"), authorization.get("expires_at_ms")
    if type(issued) is not int or type(expires) is not int:
        return "not_signed"
    if issued > now_ms:
        return "not_yet"
    if now_ms >= expires:
        return "expired"
    if authorization.get("id") in used:
        return "used"
    return ""


def _for_this_step(
    authorization: Authorization,
    principal: str,
    contract_id: str,
    arguments: Mapping[str, JsonValue],
) -> bool:
    """Whether *authorization* reads as one for this step, whether or not it holds."""
    try:
        same = canonical(authorization.get("arguments")) == canonical(dict(arguments))
    except (TypeError, ValueError):
        return False
    return (
        same
        and authorization.get("principal") == principal
        and authorization.get("contract_id") == contract_id
    )


def find(
    authorizations: Sequence[Authorization],
    signers: Sequence[Signer],
    principal: str,
    contract_id: str,
    arguments: Mapping[str, JsonValue],
    now_ms: int,
    used: Sequence[str] = (),
) -> tuple[str | None, str]:
    """Return the ``id`` of an authorization that holds for this step, and why none does.

    The first that holds, in the order given, with an empty reason. When none
    does, None and a reason: of those that read as for this step, the one that
    came nearest (the latest in :data:`WHY`); ``other_action`` when none reads
    as for it; :data:`NONE_PRESENTED` when nothing was presented at all.
    """
    nearest = -1
    for authorization in authorizations:
        if not _for_this_step(authorization, principal, contract_id, arguments):
            continue
        why = why_not(authorization, signers, principal, contract_id, arguments, now_ms, used)
        if not why:
            return str(authorization["id"]), ""
        nearest = max(nearest, WHY.index(why))
    if nearest >= 0:
        return None, WHY[nearest]
    return None, "other_action" if authorizations else NONE_PRESENTED


VECTORS_SCHEMA = "agentic_datacenter.action-authorization-vectors/1"


def vectors() -> dict[str, JsonValue]:
    """Return the test vectors of the rule: signers, authorizations, and queries with answers.

    Each query names a step and a moment, which authorizations are presented
    (all when it does not say) and which were used, and gives the ``id`` of the
    one that holds, or null and why none does. The committed copy is
    ``docs/reference/action-authorization-vectors.json``; an implementation in
    any language should give the same answers.
    """
    step: dict[str, JsonValue] = {"pod": "15", "setpoint_c": 21.0}
    contract = "pod.set_supply_air_setpoint.v1"

    def at(pod: str, setpoint_c: float) -> dict[str, JsonValue]:
        return {"pod": pod, "setpoint_c": setpoint_c}

    made = {
        "signed": sign(SHIFT_LEAD, "agent-1", contract, step, 1000, 10000, "WO-601"),
        "unlisted": sign("contractor-7", "agent-1", contract, at("14", 21.0),
                         1000, 10000, "WO-603"),
        "altered": sign(SHIFT_LEAD, "agent-1", contract, at("13", 21.0),
                        1000, 10000, "WO-604", forgery="altered"),
        "wrong_key": sign(SHIFT_LEAD, "agent-1", contract, at("12", 21.0),
                          1000, 10000, "WO-606", forgery="wrong_key"),
        "short": sign("duty-engineer", "agent-1", contract, at("16", 21.0),
                      5000, 6000, "WO-602"),
    }  # fmt: skip
    signers = [signer_record(SHIFT_LEAD), signer_record("duty-engineer")]
    every = list(made.values())
    ids = {name: str(a["id"]) for name, a in made.items()}

    def query(
        title: str,
        arguments: Mapping[str, JsonValue],
        now_ms: int,
        used: Sequence[str] = (),
        presented: Sequence[str] | None = None,
        principal: str = "agent-1",
    ) -> dict[str, JsonValue]:
        shown = every if presented is None else [made[n] for n in presented]
        holds, why = find(shown, signers, principal, contract, arguments, now_ms, used)
        out: dict[str, JsonValue] = {
            "title": title, "principal": principal, "contract_id": contract,
            "arguments": dict(arguments), "now_ms": now_ms, "used": list(used),
        }  # fmt: skip
        if presented is not None:
            out["presented"] = [ids[n] for n in presented]
        out["expected"] = {"holds": holds, "why": why}
        return out

    queries = [
        query("signed for, in time, not used", step, 2000),
        query("the same step, once its authorization was used", step, 2000, [ids["signed"]]),
        query("other values than were signed for", at("15", 21.5), 2000),
        query("an argument more than was signed for", {**step, "fan": "A"}, 2000),
        query("before it was issued", step, 500),
        query("at the instant it expires", step, 10000),
        query("another agent asks for the same step", step, 2000, principal="agent-2"),
        query("signed by someone the site does not list", at("14", 21.0), 2000),
        query(
            "changed after it was signed, asked for as it now reads",
            at("13", 22.0),
            2000,
        ),  # fmt: skip
        query("signed in the signer's name with another key", at("12", 21.0), 2000),  # fmt: skip
        query("a second signer the site lists, in time", at("16", 21.0), 5500),
        query("the same, one millisecond before it expires", at("16", 21.0), 5999),  # fmt: skip
        query("nothing presented", step, 2000, presented=[]),
        query(
            "only authorizations of other steps presented",
            step,
            2000,
            presented=["unlisted", "short"],
        ),  # fmt: skip
    ]
    return {
        "schema": VECTORS_SCHEMA,
        "rule": "docs/reference/action-authorizations.md",
        "signers": list(signers),
        "authorizations": list(every),
        "queries": list(queries),
    }
