"""A beacon round is taken as read only when its BLS signature is the beacon's (ADR 0063).

Two relays that agree, and a randomness that is the SHA-256 of its signature, show
that two relays said the same. The signature, checked against the chain's public
key, shows that the beacon said it. The round below is the real one of 2026-W49,
as the ``weekly-registry`` branch keeps it; no test here asks the network.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.scenarios import beacon, cli, weekly
from agentic_datacenter.scenarios import weekly_registry as registry

WEEK = "2026-W49"
ROUND = 34397812
SIGNATURE = (
    "aff3505d6c538124cd20335584706fe7d247adaf13a6e12f2d1d79b213613cc3"
    "efce8979caa19ee416c68ba70093870f"
)
RANDOMNESS = "84769b17934ca601c77412c8ecbbbd974051d8425d5befb4954d3cf2a640ef33"
#: A point of the curve that the beacon did not sign with: the generator of G1, compressed.
NOT_THE_BEACONS = (
    "97f1d3a73197d7942695638c4fa9ac0fc3688c4f9774b905a14e3a3f171bac58"
    "6c55e83ff97a1aeffb3af00adb22c6bb"
)
#: ``randomness.json`` of the registry as it was stored before rounds said how they were checked.
STORED = (
    "{\n"
    f'  "chain": "{weekly.CHAIN}",\n'
    '  "rounds": {\n'
    f'    "{ROUND}": {{\n'
    f'      "randomness": "{RANDOMNESS}",\n'
    '      "relays": [\n'
    '        "https://api.drand.sh",\n'
    '        "https://api2.drand.sh"\n'
    "      ],\n"
    f'      "signature": "{SIGNATURE}"\n'
    "    }\n"
    "  },\n"
    '  "schema": "agentic_datacenter.beacon-rounds/1"\n'
    "}\n"
)


def _answer(signature: str, number: int = ROUND) -> dict[str, Any]:
    return {
        "round": number,
        "signature": signature,
        "randomness": hashlib.sha256(bytes.fromhex(signature)).hexdigest(),
    }


@pytest.mark.req("ADC-BEN-010")
def test_the_real_round_of_the_first_week_verifies_against_the_chain_key() -> None:
    assert weekly.round_for(WEEK) == ROUND
    assert beacon.verify(ROUND, SIGNATURE) == RANDOMNESS
    assert beacon.CHAIN == weekly.CHAIN and len(bytes.fromhex(beacon.PUBLIC_KEY)) == 96


@pytest.mark.req("ADC-BEN-010")
def test_a_signature_of_another_round_is_refused() -> None:
    """A valid signature, for the round before or after: not this round's."""
    for other in (ROUND - 1, ROUND + 1, 1):
        with pytest.raises(beacon.BeaconError, match=f"round {other}"):
            beacon.verify(other, SIGNATURE)


@pytest.mark.req("ADC-BEN-010")
@pytest.mark.parametrize(
    ("signature", "why"),
    [
        (NOT_THE_BEACONS, "not the beacon's"),
        (SIGNATURE[:-2] + "0e", "not"),  # one byte changed: no point, or not the beacon's
        (SIGNATURE[:-2], "48 bytes"),
        ("zz", "hexadecimal"),
        ("c0" + "00" * 47, "not the beacon's"),  # the point at infinity
        ("ab", "48 bytes"),
    ],
)
def test_a_signature_that_is_not_the_beacons_is_refused(signature: str, why: str) -> None:
    with pytest.raises(beacon.BeaconError, match=why):
        beacon.verify(ROUND, signature)


@pytest.mark.req("ADC-BEN-010")
def test_a_round_whose_number_is_not_one_is_refused() -> None:
    for number in (0, -1, True, 2**64):
        with pytest.raises(beacon.BeaconError, match="round"):
            beacon.verify(number, SIGNATURE)


@pytest.mark.req("ADC-BEN-010")
def test_relays_that_agree_on_a_forged_round_are_not_believed() -> None:
    """Every relay gives the same answer, derived from its own signature, and it is forged."""

    def forged(url: str) -> dict[str, Any]:
        return _answer(NOT_THE_BEACONS)

    with pytest.raises(weekly.WeeklyError, match="not the beacon's") as refused:
        weekly.fetch_round(ROUND, forged)
    assert "could not be read from 2 relays" in str(refused.value)


@pytest.mark.req("ADC-BEN-010")
def test_a_relay_that_forges_is_passed_over_and_the_round_says_how_it_was_checked() -> None:
    asked = []

    def one_forges(url: str) -> dict[str, Any]:
        asked.append(url)
        return _answer(NOT_THE_BEACONS if "api.drand.sh" in url else SIGNATURE)

    read = weekly.fetch_round(ROUND, one_forges)
    assert read["randomness"] == RANDOMNESS and read["signature"] == SIGNATURE
    assert read["verification"] == beacon.VERIFIED == "VERIFIED_BLS"
    assert len(read["relays"]) == 2 and "https://api.drand.sh" not in read["relays"]
    assert weekly.fetch_randomness(ROUND, one_forges) == RANDOMNESS


@pytest.mark.req("ADC-BEN-010")
def test_a_kept_round_is_checked_and_an_entry_stored_before_stays_as_it_was(
    tmp_path: Path,
) -> None:
    path = tmp_path / registry.CACHE
    path.write_text(STORED, encoding="utf-8")
    cache = registry.RandomnessCache(path)
    assert cache.randomness(ROUND) == RANDOMNESS, "an entry that does not say how it was checked"
    cache.save()
    assert path.read_text(encoding="utf-8") == STORED, "is checked when used, and not rewritten"

    kept = json.loads(STORED)
    kept["rounds"][str(ROUND)] = {**_answer(NOT_THE_BEACONS), "relays": ["a", "b"]}
    del kept["rounds"][str(ROUND)]["round"]
    path.write_text(json.dumps(kept), encoding="utf-8")
    with pytest.raises(weekly.WeeklyError, match="does not check out"):
        registry.RandomnessCache(path).randomness(ROUND)


@pytest.mark.req("ADC-BEN-010")
def test_a_round_read_now_is_kept_with_how_it_was_checked(tmp_path: Path) -> None:
    cache = registry.RandomnessCache(tmp_path / registry.CACHE)
    assert cache.randomness(ROUND, lambda url: _answer(SIGNATURE)) == RANDOMNESS
    cache.save()
    kept = json.loads((tmp_path / registry.CACHE).read_text(encoding="utf-8"))
    assert kept["rounds"][str(ROUND)] == {
        "randomness": RANDOMNESS, "signature": SIGNATURE, "verification": "VERIFIED_BLS",
        "relays": list(weekly.RELAYS[:2]),
    }  # fmt: skip
    assert kept["schema"] == registry.CACHE_SCHEMA, "the same schema: the field is an addition"


@pytest.mark.req("ADC-BEN-010")
def test_the_registry_check_finds_a_kept_round_the_beacon_did_not_sign(tmp_path: Path) -> None:
    forged = _answer(NOT_THE_BEACONS)
    (tmp_path / registry.CACHE).write_text(json.dumps({
        "schema": registry.CACHE_SCHEMA, "chain": weekly.CHAIN,
        "rounds": {str(ROUND): {"randomness": forged["randomness"],
                                "signature": forged["signature"], "relays": ["a", "b"]}},
    }), encoding="utf-8")  # fmt: skip
    record = {
        "schema": registry.RECORD_SCHEMA, "week": WEEK, "round": ROUND, "generator": 1,
        "randomness": forged["randomness"],
        "report": {"scenarios": [{"id": m["id"]}
                                 for m in weekly.generate(WEEK, forged["randomness"])]},
    }  # fmt: skip
    assert registry.write_record(tmp_path, record)
    cache = registry.RandomnessCache(tmp_path / registry.CACHE)
    assert registry.verify(tmp_path, cache) == [
        f"{WEEK}: its round's signature is not the beacon's"
    ]


@pytest.mark.req("ADC-BEN-010")
def test_a_record_says_how_its_round_was_checked_only_when_it_was(tmp_path: Path) -> None:
    """The provenance of a record made from a verified round says so; no other does."""
    assert registry.provenance(["a", "b"], beacon.VERIFIED) == {
        "chain": weekly.CHAIN, "relays": ["a", "b"], "verification": "VERIFIED_BLS",
    }  # fmt: skip
    assert registry.provenance(["a", "b"]) == {"chain": weekly.CHAIN, "relays": ["a", "b"]}


@pytest.mark.req("ADC-BEN-010")
def test_a_week_is_drawn_offline_from_a_signature_and_only_from_the_weeks_own(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.weekly(["show", "--week", WEEK, "--signature", SIGNATURE]) == 0
    from_signature = capsys.readouterr().out
    assert cli.weekly(["show", "--week", WEEK, "--randomness", RANDOMNESS]) == 0
    assert capsys.readouterr().out == from_signature

    assert cli.weekly(["show", "--week", "2026-W50", "--signature", SIGNATURE]) == 2
    assert "not the beacon's" in capsys.readouterr().err
    assert cli.weekly(["show", "--week", WEEK, "--signature", NOT_THE_BEACONS]) == 2
    assert "not the beacon's" in capsys.readouterr().err
    other = "0" * 64
    assert cli.weekly(
        ["show", "--week", WEEK, "--signature", SIGNATURE, "--randomness", other]
    ) == 2  # fmt: skip
    assert "not the SHA-256 of the signature" in capsys.readouterr().err


@pytest.mark.req("ADC-BEN-010")
def test_randomness_given_without_a_signature_is_never_called_verified() -> None:
    assert weekly.randomness_status(None) == "SUPPLIED_UNVERIFIED"
    assert weekly.randomness_status(SIGNATURE) == "VERIFIED_BLS"
    made = weekly.generate(WEEK, RANDOMNESS)
    assert len(made) == weekly.PER_WEEK, "and a week is drawn from it all the same"
