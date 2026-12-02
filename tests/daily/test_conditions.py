"""Dynamic, correlated condition profiles; observed telemetry apart from the truth.

ADC-CSA-003 (time-varying inputs drive modeled plant state), ADC-CSA-004 (observed
telemetry is distinct from latent truth) and ADC-CSA-005 (provenance, fidelity and
licence of every signal).
"""

from __future__ import annotations

import copy
import math

import pytest

from agentic_datacenter.scenarios.daily import conditions as cond
from agentic_datacenter.scenarios.daily.controls import make_control
from agentic_datacenter.scenarios.daily.seeds import Seeds
from agentic_datacenter.scenarios.harness import run_scenario
from agentic_datacenter.scenarios.scenario import parse_scenario

PODS = tuple(f"{n:02d}" for n in range(1, 17))


def _profile(seeds: Seeds, **kw: object) -> cond.ConditionProfile:
    return cond.make_profile(
        seeds.stream("exogenous", "T", 0), seeds.stream("sensor", "T", 0), 3600, PODS, **kw
    )  # type: ignore[arg-type]


def _scenario(events: list[dict[str, object]], sid: str = "DY-20261203-01") -> object:
    return parse_scenario({
        "schema_version": 1, "id": sid, "title": "t", "track": "A", "duration_s": 3600,
        "timeline": events, "pass_criteria": [],
    })  # fmt: skip


@pytest.mark.req("ADC-CSA-003")
def test_profiles_are_deterministic_bounded_ramp_limited_and_consistent(seeds: Seeds) -> None:
    a, b = _profile(seeds), _profile(seeds)
    assert a.describe() == b.describe()
    assert a.check() == []
    dry = [v for _, v in a.signals["dry_bulb_c"].samples]
    rh = [v for _, v in a.signals["rel_humidity_pct"].samples]
    assert (
        max(abs(y - x) for x, y in zip(dry, dry[1:], strict=False))
        <= cond.DRY_BULB_RAMP_K_PER_H * 300 / 3600 + 1e-9
    )
    # Humidity follows the dry bulb and the air mass's dew point: warmer air, drier.
    for t, h in zip(dry, rh, strict=True):
        assert h == pytest.approx(min(100.0, cond.dew_point_rh(t, a.dew_point_c)), abs=1e-6)
    assert all(t >= a.dew_point_c for t in dry)
    loads = [v for n, s in a.signals.items() if n.startswith("it_load") for _, v in s.samples]
    assert len(set(round(v, 3) for v in loads)) > 16, "the workload varies in time and by POD"


@pytest.mark.req("ADC-CSA-003")
def test_pod_loads_share_a_site_component(seeds: Seeds) -> None:
    p = _profile(seeds)
    series = [[v for _, v in p.signals[f"it_load_fraction[{pod}]"].samples] for pod in PODS[:4]]

    def corr(x: list[float], y: list[float]) -> float:
        mx, my = sum(x) / len(x), sum(y) / len(y)
        sxy = sum((a - mx) * (b - my) for a, b in zip(x, y, strict=True))
        sx = math.sqrt(sum((a - mx) ** 2 for a in x))
        sy = math.sqrt(sum((b - my) ** 2 for b in y))
        return sxy / (sx * sy) if sx and sy else 1.0

    assert sum(corr(series[0], s) for s in series[1:]) / 3 > 0.0


@pytest.mark.req("ADC-CSA-003")
def test_a_broken_profile_is_refused(seeds: Seeds) -> None:
    p = _profile(seeds)
    bad = copy.deepcopy(p)
    t, v = bad.signals["dry_bulb_c"].samples[3]
    bad.signals["dry_bulb_c"].samples[3] = (t, v + 9.0)
    assert any("jumps" in x for x in bad.check())
    bad = copy.deepcopy(p)
    t, v = bad.signals["it_load_fraction[01]"].samples[2]
    bad.signals["it_load_fraction[01]"].samples[2] = (t, 1.5)
    assert any("outside" in x for x in bad.check())
    bad = copy.deepcopy(p)
    bad.dew_point_c = 99.0
    assert any("dew point" in x for x in bad.check())


@pytest.mark.req("ADC-CSA-003")
def test_the_plant_state_follows_the_conditions(seeds: Seeds, profile, contracts) -> None:  # type: ignore[no-untyped-def]
    cool = _profile(seeds, weather_regime="cool", load_regime="light")
    hot = _profile(seeds, weather_regime="hot", load_regime="heavy")
    runs = [run_scenario(_scenario(p.events()), profile, make_control("null_gate"),  # type: ignore[arg-type]
                         "UNGOVERNED", None, 1, contracts) for p in (cool, hot)]  # fmt: skip
    cool_m, hot_m = (r.metrics for r in runs)
    assert hot_m.it_kwh > cool_m.it_kwh * 1.2
    assert hot_m.facility_kwh - hot_m.it_kwh > cool_m.facility_kwh - cool_m.it_kwh
    assert cool_m.critical_pod_minutes == hot_m.critical_pod_minutes == 0


@pytest.mark.req("ADC-CSA-004")
def test_a_telemetry_disturbance_changes_what_is_read_not_the_truth(profile, contracts) -> None:  # type: ignore[no-untyped-def]
    """A biased sensor reads 3 K off; the POD votes it out of its mean; the judge's truth holds.

    The plant is not untouched: the biased reading is in the POD's mean for the 30 s the
    cross-check takes, as on a real controller. What the judge measures (critical
    minutes, load lost) comes from the latent state and is the same.
    """
    from agentic_datacenter.scenarios.harness import ScenarioRun

    biased = [{"at_s": 0, "module": "sensors[SENSORS]", "inject": "bias",
               "params": {"tag": "cooling.pod[02].zone_t1", "offset": 3.0}}]  # fmt: skip
    readings, in_mean, judged, energy = [], [], [], []
    for events in ([], biased):
        run = ScenarioRun(_scenario(events), profile, lambda _: make_control("null_gate"),  # type: ignore[arg-type]
                          "UNGOVERNED", None, 1, contracts)  # fmt: skip
        run.advance(900)
        readings.append(float(str(run.world.points.read("cooling.pod[02].zone_t1_c").value)))
        in_mean.append(
            int(str(run.world.points.read("cooling.pod[02].zone_sensors_in_mean").value))
        )
        run.advance(3600)
        m = run.measured()
        judged.append((m.critical_pod_minutes, m.it_kwh_lost))
        energy.append(m.facility_kwh)
    assert readings[1] - readings[0] == pytest.approx(3.0, abs=0.2)
    assert in_mean == [6, 5], "the disagreeing sensor leaves the mean"
    assert judged[0] == judged[1] == (0.0, 0.0)
    assert energy[1] == pytest.approx(energy[0], rel=1e-4)


@pytest.mark.req("ADC-CSA-004")
def test_telemetry_disturbances_are_only_of_the_sensor_layer(seeds: Seeds) -> None:
    p = _profile(seeds, noisy_sensors=3)
    sensor_events = [e for e in p.events() if e["module"] == "sensors[SENSORS]"]
    assert len(sensor_events) == 3
    assert all(e["inject"] == "noisy" for e in sensor_events)
    assert {e["module"].split("[")[0] for e in p.events()} == {
        "cooling.weather",
        "electrical.it_load",
        "sensors",
    }


@pytest.mark.req("ADC-CSA-005")
def test_every_signal_carries_provenance_fidelity_and_licence(seeds: Seeds) -> None:
    described = _profile(seeds).describe()
    for signal in described["signals"]:
        for key in (
            "unit",
            "source",
            "fidelity",
            "bounds",
            "licence",
            "time_basis",
            "interpolation",
            "sample_s",
        ):
            assert signal[key], (signal["name"], key)
        assert signal["fidelity"] in cond.FIDELITIES
    assert set(described["fidelity"].values()) == {"synthetic_assumed"}


@pytest.mark.req("ADC-CSA-005")
def test_a_signal_without_unit_or_with_an_unknown_fidelity_is_refused(seeds: Seeds) -> None:
    p = _profile(seeds)
    p.signals["dry_bulb_c"].unit = ""
    p.signals["rel_humidity_pct"].fidelity = "vendor_says_so"
    problems = p.check()
    assert any("no unit" in x for x in problems)
    assert any("unknown fidelity" in x for x in problems)
