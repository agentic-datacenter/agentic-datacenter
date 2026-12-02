"""Daily draws come from a verified round, deterministically (ADC-CSA-007)."""

from __future__ import annotations

import hashlib
from datetime import date

import pytest

from agentic_datacenter.scenarios import weekly
from agentic_datacenter.scenarios.daily import beacon
from agentic_datacenter.scenarios.daily.seeds import Seeds

pytestmark = [pytest.mark.req("ADC-CSA-007")]
SIG = beacon.KNOWN_SIGNATURE
ROUND = beacon.KNOWN_ROUND


def _fields(**changes: object) -> dict[str, object]:
    out: dict[str, object] = {
        "chain": beacon.CHAIN,
        "round": ROUND,
        "signature": SIG,
        "randomness": hashlib.sha256(bytes.fromhex(SIG)).hexdigest(),
    }
    out.update(changes)
    return out


def test_a_recorded_quicknet_round_verifies_to_its_bls_signature() -> None:
    pytest.importorskip("py_ecc")
    verified = beacon.verify(_fields(), ROUND)
    assert verified.round == ROUND
    assert verified.randomness == "84769b17934ca601c77412c8ecbbbd974051d8425d5befb4954d3cf2a640ef33"


def test_the_round_of_a_day_is_its_first_instant() -> None:
    assert beacon.round_for_day(date(2026, 11, 30)) == ROUND == weekly.round_for("2026-W49")
    assert beacon.round_time(ROUND) >= beacon.first_instant(date(2026, 11, 30))
    assert beacon.round_time(ROUND - 1) < beacon.first_instant(date(2026, 11, 30))


@pytest.mark.parametrize(
    ("fields", "due", "why"),
    [
        (_fields(round=ROUND + 1), ROUND + 1, "does not verify"),
        (_fields(), ROUND + 1, "is due"),
        (_fields(chain="00" * 32), ROUND, "not quicknet"),
        (_fields(randomness="00" * 32), ROUND, "not the SHA-256"),
        (
            _fields(
                signature=SIG[:-2] + ("00" if SIG[-2:] != "00" else "01"),
                randomness=hashlib.sha256(
                    bytes.fromhex(SIG[:-2] + ("00" if SIG[-2:] != "00" else "01"))
                ).hexdigest(),
            ),
            ROUND,
            "does not verify",
        ),
        (_fields(round=str(ROUND)), ROUND, "is due"),
        ({"chain": beacon.CHAIN}, ROUND, "not a beacon round"),
    ],
)
def test_a_round_that_does_not_verify_is_refused(fields, due, why) -> None:  # type: ignore[no-untyped-def]
    pytest.importorskip("py_ecc")
    with pytest.raises(beacon.BeaconError, match=why):
        beacon.verify(fields, due)


def test_two_relays_agreeing_is_not_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("py_ecc")
    forged = "a" * 96
    answer = {
        "round": ROUND,
        "signature": forged,
        "randomness": hashlib.sha256(bytes.fromhex(forged)).hexdigest(),
    }
    with pytest.raises(beacon.BeaconError, match="does not verify"):
        beacon.fetch_verified(date(2026, 11, 30), lambda url: dict(answer))


def test_seeds_are_deterministic_domain_separated_and_stream_independent() -> None:
    a = Seeds(beacon.CHAIN, ROUND, "ab" * 32, "2026-12-02", 1)
    b = Seeds(beacon.CHAIN, ROUND, "ab" * 32, "2026-12-02", 1)
    assert a.unit("x", 1) == b.unit("x", 1)
    assert a.stream("exogenous", "F", 0).random() == b.stream("exogenous", "F", 0).random()
    assert a.stream("exogenous", "F", 0).random() != a.stream("agent", "F", 0).random()
    assert a.unit("x") != Seeds(beacon.CHAIN, ROUND, "ab" * 32, "2026-12-03", 1).unit("x")
    assert a.unit("x") != Seeds(beacon.CHAIN, ROUND, "ab" * 32, "2026-12-02", 2).unit("x")
    weekly_seed = weekly.Draw("2027-W10", "ab" * 32).unit("x")
    assert a.unit("x") != weekly_seed
    # Draws from one stream do not move another.
    s1 = a.stream("exogenous", "F", 0)
    first = s1.random()
    a.stream("agent", "F", 0).random()
    assert (
        Seeds(beacon.CHAIN, ROUND, "ab" * 32, "2026-12-02", 1).stream("exogenous", "F", 0).random()
        == first
    )
    with pytest.raises(ValueError):
        a.stream("wallclock")
