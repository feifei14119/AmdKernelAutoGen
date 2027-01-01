from copy import deepcopy
import pytest
from scheduler import service_stress as stress
from scheduler.locality import evidence_digest


def profile():
    return dict(
        cache_scenario="dram",
        chase_cycles={"DRAM": 80, "GL2": 20},
        lds_stream_GBs={"b128": 400},
        lds_read_GBs=300,
        dram_read_GBs=100,
        scalar_read_GBs=35,
        gl1_read_GBs=600,
        gl2_read_GBs=200,
        mall_read_GBs=150,
        dram_write_GBs=50,
        barrier_cycles={"4": 40},
        lds_completion_cycles={"read": 60},
        service_stress=0.1,
        clock_MHz=2500,
    )


def test_monotone_endpoint_is_separate_from_measured_profile():
    original = profile()
    h = stress.endpoint(original, 0.1)
    assert original == profile()
    assert h["chase_cycles"] == {"DRAM": 88, "GL2": 20}
    assert h["lds_stream_GBs"] == {"b128": 360}
    assert h["barrier_cycles"] == {"4": 44}
    assert h["lds_completion_cycles"] == {"read": 66}
    for key in ("dram", "gl1", "gl2", "mall", "lds", "scalar"):
        field = key + "_read_GBs"
        assert h[field] == original[field] * 0.9
    for key in ("clock_MHz", "dram_write_GBs"):
        assert h[key] == original[key]


@pytest.mark.parametrize("invalid", [True, 0, -0.1, 1, float("nan"), float("inf")])
def test_endpoint_bounds(invalid):
    with pytest.raises(ValueError):
        stress.endpoint(profile(), invalid)


def test_same_calendar_for_base_and_every_locality(monkeypatch):
    visits = []
    plan = dict(period=17, counter_calendar={})

    def observe(ir, problem, hw, source, counters, *, compare):
        assert not compare and source is plan and counters is plan["counter_calendar"]
        visits.append(
            (
                hw.get("share_panels_within_sa", True),
                hw.get("retain_neighbor_lines", True),
            )
        )

    monkeypatch.setattr(stress.counter_calendar, "check_timing", observe)
    stress.check_base({}, None, profile(), 17, plan)
    assert len(visits) == len(set(visits)) == 4
    with pytest.raises(ValueError):
        stress.check_base({}, None, profile(), 16, plan)


def test_cannot_exchange_a_failure_or_unchecked_plan(monkeypatch):
    miss = dict(policy=stress.POLICY, status="not_attempted", stage="longer_period")
    monkeypatch.setattr(stress, "audit", lambda *args: deepcopy(miss))
    stress.replay({}, None, profile(), 1, miss)
    with pytest.raises(ValueError):
        stress.replay({}, None, profile(), 1, dict(miss, stage="counter"))
    with pytest.raises(ValueError):
        stress.replay(
            {},
            None,
            profile(),
            1,
            dict(miss, status="constructed", plan={"status": "constructed"}),
        )
    assert evidence_digest("x", dict(service_stress=miss)) != evidence_digest("x", {})
