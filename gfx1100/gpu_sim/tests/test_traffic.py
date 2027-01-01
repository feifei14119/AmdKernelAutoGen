import pytest

from gpu_sim.audit.traffic import replay
from gpu_sim.engine import simulate
from gpu_sim.isa import parse
from gpu_sim.profile import CALIBRATION, load, read
from gpu_sim.traffic_model import identify_depth
from hw_prob.gpu_sim_prob.traffic import cases, source

P = load()


def test_depth():
    rows = read(CALIBRATION / "depth.json")
    model = identify_depth(rows, P)
    assert model == P["traffic"]["read"]
    assert [model[k]["base"] for k in ("GL0", "GL1", "GL2", "MALL", "DRAM")] == sorted(
        v["base"] for v in model.values()
    )
    rows[0]["spec"]["split"] = "holdout"
    with pytest.raises(ValueError):
        identify_depth(rows, P)


def test_bandwidth():
    c = next(x for x in cases("depth") if x["n"] == 32 and x["width"] == 16)
    code = parse(source(c), branches={".Ltraffic": True})
    one, full = [simulate(P, code, cache="DRAM", active_wgps=w, waves=1) for w in (1, 48)]
    assert full["period"] > one["period"] and full["busy"]["chip DRAM"] > one["busy"]["chip DRAM"]
    with pytest.raises(ValueError):
        simulate(P, code, active_wgps=49)


def test_frozen():
    for panel, count in [("levels", 20), ("depth", 35)]:
        result = replay(panel, P)
        assert result["holdout"]["count"] == count


def test_saturation():
    from gpu_sim.traffic_model import identify_roof, identify_share

    rates = identify_share(read(CALIBRATION / "share.json"), P)
    rates["GL2"] = identify_roof(read(CALIBRATION / "roof.json"), P)
    assert rates == P["traffic"]["share"]
    assert replay("share", P)["holdout"]["count"] == 70
    assert replay("roof", P)["holdout"]["count"] == 19


def test_writes():
    from gpu_sim.traffic_model import identify_stores

    assert P["traffic"]["write"] == identify_stores(
        read(CALIBRATION / "stores.json"), read(CALIBRATION / "duplex.json"), P
    )
    for panel, count in [("stores", 20), ("duplex", 76)]:
        assert replay(panel, P)["holdout"]["count"] == count
    spec = next(c for c in cases("duplex") if c["kind"] == "copy" and c["level"] == "DRAM")
    code = parse(source(spec), branches={".Ltraffic": True})
    r = simulate(P, code, cache="DRAM", active_wgps=48, detail=True, waves=1)
    ev = r["events"][: len(code)]
    loads = [x for x in ev if x["text"].startswith("global_load")]
    stores = [x for x in ev if x["text"].startswith("global_store")]
    assert max(e["done"] for e in loads) <= stores[0]["issue"]
    assert next(e for e in ev if "vscnt" in e["text"])["start"] == stores[-1]["done"]
    assert "shared fabric DRAM" not in r["busy"]
    for kind in ("read", "store", "duplex"):
        code = parse(source(dict(spec, kind=kind)), branches={".Ltraffic": True})
        r = simulate(P, code, cache="DRAM", active_wgps=48, waves=1)
        assert ("shared fabric DRAM" in r["busy"]) == (kind == "duplex")


def test_joint_panels_and_overlap():
    from collections import Counter
    from gpu_sim.engine import joint_windows

    assert joint_windows({0: [("vmem", 0, 12), ("vmem", 2, 10), ("lds", 5, 9), ("matrix", 6, 11)]})[
        "exclusive"
    ] == {"vmem": 6, "lds+vmem": 1, "lds+matrix+vmem": 3, "matrix+vmem": 2}
    for panel, total in [("joint", 64), ("transfer_mix", 48)]:
        result = replay(panel, P)
        assert result["holdout"]["count"] == total
        assert result["ranking"]["significant"] > 0
        if panel == "joint":
            assert result["att"]["paths"] == 8
        by_shape = {}
        for c in cases(panel):
            code = parse(source(c), branches={".Ltraffic": True})
            key = c["level"], c["n"], c["waves"]
            work = Counter(x.text for x in code)
            assert by_shape.setdefault(key, work) == work
            ds = {v for x in code if x.unit == "lds_read" for v in x.write}
            vm = {v for x in code if x.unit == "global_read" for v in x.write}
            assert ds and vm and not ds & vm
            dep = [x for x in code if x.unit == "matrix"][-1]
            assert ds.intersection(dep.read) and vm.intersection(dep.read)


def test_profile_contract(tmp_path):
    from gpu_sim.profile import DEFAULT, save, digest

    p = read(DEFAULT)
    p["device"]["traffic"]["write"]["spacing"] = 0
    p["sha256"] = digest(p["device"])
    save(tmp_path / "bad", p)
    with pytest.raises(ValueError, match="traffic"):
        load(tmp_path / "bad")


def test_independent_confirm():
    r = replay("confirm", P)
    assert "train" not in r and r["holdout"]["count"] == 64
    assert all(row["prior"] == row["predicted"] for row in r["holdout"]["rows"])
