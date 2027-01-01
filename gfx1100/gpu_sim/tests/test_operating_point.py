import pytest

from gpu_sim.api import analyze, batch
from gpu_sim.fast import Model
from gpu_sim.isa import decode
from gpu_sim.memory import Hierarchy
from gpu_sim.operating_point import at_point
from gpu_sim.profile import digest, load
from gpu_sim.state import create_state, steady_state
from gpu_sim.traffic_model import share_cost

LOAD = "global_load_b32 v1, v0, s[0:1]"
PATH = LOAD + "\ns_waitcnt vmcnt(0)\nv_add_f32 v2,v1,v2"


def test_dual_domain_propagates_into_queue_and_wait():
    p = load()
    original = digest(p)
    periods = []
    for f in (1000, 2000, 3000):
        spec = dict(gfx_mhz=f, reference_mhz=2000, read_ns={"GL2": 100})
        q = at_point(p, **spec)
        r = analyze(dict(assembly=PATH, operating_point=spec, waves=1), p, detail=True)
        periods.append(r["period"])
        assert r["estimated_period_ns"] == pytest.approx(r["period"] * 1000 / f)
        assert r["profile"] == digest(q)
        assert r["status"] == "diagnostic_only"
        state = create_state(q, waves=1)
        for line in PATH.splitlines():
            state.step(line)
        assert state.steady_state()["period"] == r["period"]
        delta = (f - 2000) / 10
        assert Model(q).compile(decode(LOAD)).latency == p["chase_cycles"]["GL2"] + delta
        assert Model(q).compile(decode("global_store_b32 v0,v1,s[0:1]")) == Model(p).compile(
            decode("global_store_b32 v0,v1,s[0:1]"))
        assert r["events"][1]["start"] == r["events"][0]["done"] > 0
        if f == 2000:
            assert r["period"] == steady_state(PATH, p, waves=1)["period"]
    assert periods[2] - periods[1] == periods[1] - periods[0] == 100
    assert digest(p) == original


def test_no_scaling_lds_or_alu_no_ranking_hypotheses():
    s = "ds_load_b32 v1,v0\ns_waitcnt lgkmcnt(0)\nv_add_f32 v0,v0,v1"
    spec = dict(gfx_mhz=3000, reference_mhz=1000, read_ns={"GL2": 50})
    b = batch({"base": dict(assembly=s), "shift": dict(assembly=s, operating_point=spec)})
    first, second = b["retained"]
    assert first["period"] == second["period"]
    assert b["order"] == ["base"]


def test_reprojection_of_auto_fill_and_throughput():
    p = load()
    q = at_point(p, gfx_mhz=3000, reference_mhz=2000, read_ns={"DRAM": 200},
                 chip_read_gbs={"DRAM": 500})
    assert share_cost(q, "DRAM", 10) == pytest.approx(128 * 10 * 3 / 500)
    addresses = list(range(0, 128, 4))
    for device, expected in ((p, "GL0"), (q, "DRAM")):
        h = Hierarchy(device, "auto")
        assert h.request(addresses, 4, 0, 0)[0] == "DRAM"
        assert h.request(addresses, 4, 0, p["chase_cycles"]["DRAM"] + 100)[0] == expected


@pytest.mark.parametrize("bad", [
    {"gfx_mhz": float("nan")}, {"reference_mhz": True}, {"read_ns": {"GL2": 1000}},
    {"read_ns": {"LDS": 1}}, {"read_ns": {"DRAM": -1}}, {"chip_read_gbs": {"GL0": 1}},
])
def test_invalid_point(bad):
    with pytest.raises(ValueError):
        at_point(load(), **dict({"gfx_mhz": 2200, "reference_mhz": 1900}, **bad))


def test_clock_scan_preserves_failures_and_replays_observations():
    from gpu_sim.profile import ROOT, read
    base = ROOT / "examples"
    spec = read(base / "clock_scan.json")
    report = analyze(spec, base=base)
    assert report["status"] == "diagnostic_only"
    assert 0 < report["eligible"] < len(report["points"])
    assert {r["family"] for r in report["points"]} == {"vmem", "lds", "valu"}
    for row in report["points"]:
        assert ("projections" in row) == row["eligible"] == (not row["rejected"])
        if row["family"] == "vmem":
            assert max(row["touched_bytes_per_dispatch"]) <= row["working_set_bytes"]
        if row["eligible"]:
            assert all(r["clock_stable"] for r in row["runs"])
            assert [s["operating_point"]["gfx_mhz"] for s in row["projections"]] == (
                row["ranges"]["gfx_mhz"])
    # Stable clock ratios alone cannot validate a cold/warm duration contrast.
    assert any(all(r["clock_stable"] for r in row["runs"]) and not row["eligible"]
               for row in report["points"])
    with pytest.raises(ValueError, match="duplicate capture"):
        analyze(dict(spec, captures=spec["captures"][:1]*2), base=base)


def test_clock_scan_rejects_corrupt_raw_and_summary(tmp_path):
    from shutil import copytree
    from gpu_sim.profile import ROOT, read
    base = ROOT / "examples"
    spec = read(base / "clock_scan.json")
    first = base / spec["captures"][0]
    dest = tmp_path / "copy"
    copytree(first.parent, dest)
    spec["captures"][0] = str(dest / first.name)
    (dest / "windows.txt").write_text("unexpected\n")
    with pytest.raises(ValueError):
        analyze(spec, base=base)
    with (dest / first.name).open("a") as f:
        f.write("\n")
    with pytest.raises(ValueError, match="digest mismatch"):
        analyze(spec, base=base)
