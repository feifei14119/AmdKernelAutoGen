import json

import pytest

from gpu_sim.api import analyze
from gpu_sim.clock_bridge import evaluate, vertices, predict, verify
from gpu_sim.profile import ROOT, read
from hw_prob.gpu_sim_prob.clock_pair import replay

BASE = ROOT / "examples"
SPEC = read(BASE / "clock_bridge.json")


def box(f, c):
    return dict(gfx_mhz=[f]*3, sclk_per_op=[c]*3, ns_per_op=[1000*c/f]*3)


def test_two_domain():
    hull = vertices([box(1000, 70), box(3000, 110)])
    assert hull == [(50, 20)]
    assert predict(hull, 2000)["sclk_per_op"] == [90]*2
    assert not vertices([box(1000, 80), box(3000, 70)])
    assert not vertices([box(1000, 20), box(3000, 100)])
    run = dict(box(1000, 70), clock_stable=True)
    assert verify(run, hull, [run])["covered"]
    for k in ("sclk_per_op", "ns_per_op"):
        assert not verify(dict(run, **{k: [75]*3}), hull, [run])["covered"]


def test_bridge():
    report = analyze(SPEC, base=BASE)
    assert report["status"] == "diagnostic_only"
    assert 0 < report["eligible"] < len(report["points"]) == 20
    for r in report["points"]:
        assert bool(r["rejected"]) != ("hypothesis" in r)
        if not r["rejected"]:
            assert all(x["covered"] and x["stable"] for x in r["repeat"])
    assert analyze(dict(SPEC, target_mhz=4000), base=BASE)["eligible"] == 0
    with pytest.raises(ValueError):
        analyze(dict(SPEC, target_mhz=float("nan")), base=BASE)


def test_cross_split():
    p = BASE / SPEC["panel"]
    records = replay(p.parent, json.loads(p.read_text()))
    with pytest.raises(ValueError, match="duplicate"):
        evaluate(records[:5] + records[1:2], 1904, 2300)
    records[-1]["binary_sha256"] = "0"*64
    with pytest.raises(ValueError, match="binary"):
        evaluate(records, 1904, 2300)


def test_repeated_panel_and_tick_resolution():
    repeat = analyze(dict(SPEC, panel=SPEC["panel"].replace("/clock_pair/", "/clock_repeat/")), base=BASE)
    assert repeat["eligible"] > 0
    data = box(1000, 100)
    data["ns_per_op"] = [99.99]*3
    assert not vertices([data])
    assert vertices([data], tick_error_ns=.02)


def test_explicit_sensitivity_and_refusal():
    scenario = dict(working_set_bytes=1 << 28, grid_waves=1, phase="loaded", level="DRAM",
                    reference_mhz=2000, loop=dict(assembly="global_load_b32 v1,v0,s[0:1]\n"
                                                   "s_waitcnt vmcnt(0)\nv_add_f32 v2,v1,v2",
                                                   waves=1, cache="DRAM"))
    r = analyze(dict(SPEC, scenario=scenario), base=BASE)["sensitivity"]
    assert r["status"] == "diagnostic_only" and len(r["cases"]) == 3
    assert r["cases"][0]["period"] < r["cases"][-1]["period"]
    for changes in (dict(level="GL0"), dict(phase="initial"), dict(reference_mhz=900)):
        with pytest.raises(ValueError):
            analyze(dict(SPEC, scenario=dict(scenario, **changes)), base=BASE)


def test_post_freeze_replay():
    final = SPEC["panel"].replace("/clock_pair/", "/clock_final/")
    report = analyze(dict(SPEC, panel=final), base=BASE)
    assert report["eligible"] == 6
    assert all("hypothesis" not in r for r in report["points"] if r["phase"] == "initial")
