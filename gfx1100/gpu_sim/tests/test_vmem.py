import pytest

from gpu_sim.engine import simulate
from gpu_sim.isa import parse
from gpu_sim.profile import CALIBRATION, hot_read_parameters, load, read
from gpu_sim.validation import vmem_loops

P = load()
CODE = parse("""global_load_b128 v[8:11], v0, s[2:3]
global_load_b128 v[12:15], v0, s[2:3] offset:512
s_waitcnt vmcnt(1)
v_add_f32_e32 v20, v8, v1
s_waitcnt vmcnt(0)""")


def test_return_queue():
    res = simulate(P, CODE, waves=1, cache="GL0", detail=True)
    a, b, first, consume, drain = res["events"][:5]
    assert b["start"] == a["start"] + 1
    assert b["done"] == a["done"] + 4
    assert first["start"] == a["done"] <= consume["start"] < b["done"]
    assert drain["start"] == b["done"]
    assert res["busy"]["VMEM return0"] == 12 * 8


def test_hot_scope():
    for args in [
        dict(cache="GL0", waves=8, addresses={str(i): [4] * 32 for i in (0, 1)}),
        dict(cache="GL0", groups=2, addresses={str(i): [4] * 32 for i in (0, 1)}),
        dict(cache="GL0", addresses={str(i): list(range(0, 1024, 32)) for i in (0, 1)}),
    ]:
        result = simulate(P, CODE, **args)
        assert "VMEM return0" not in result["busy"]
        assert any("chase proxy" in w for w in result["warnings"])


def test_training_and_frozen_panel():
    data = read(CALIBRATION / "vmem.json")
    params, fits = hot_read_parameters(data, P["evidence"]["hot_read"]["loop_cost"])
    assert params.items() <= P["assumptions"]["hot_read"].items()
    assert fits == P["evidence"]["hot_read"]["fits"]
    for key in ("vmem/4/3/4/drain", "vmem/8/1/4/chain", "vmem/16/8/2/drain"):
        with pytest.raises(ValueError, match="training"):
            hot_read_parameters(dict(data, train=[dict(waves=1, pattern=key)]), 22)
    r = vmem_loops(P)
    assert len(r["panels"]) == 6 and sum(v["count"] for v in r["modes"].values()) == 90
    assert r["forecast"] == "213b6ffad847cdb1b08821665ee6109e8ddbd464c3ef64ceff3906ae69a27463"


def test_deadlines_and_overlap():
    from gpu_sim.profile import overlap_parameters

    data = read(CALIBRATION / "overlap.json")
    cfg = P["assumptions"]["hot_read"]
    gaps, pairs = overlap_parameters(data, cfg)
    assert gaps.items() <= cfg.items()
    assert pairs == P["evidence"]["overlap"]["paired_gaps"]
    with pytest.raises(ValueError, match="training"):
        overlap_parameters(dict(data, train=[dict(waves=1, pattern="overlap/4/5/3/second")]), cfg)
    src = """v_add_f32_e32 v120, v120, v1
global_load_b128 v[8:11], v0, s[2:3]
v_add_f32_e32 v121, v121, v1
s_waitcnt vmcnt(0)
global_load_b128 v[12:15], v0, s[2:3] offset:512
s_waitcnt vmcnt(0)"""
    a, b, c, d, e, _ = simulate(P, parse(src), cache="GL0", waves=1, detail=True)["events"][:6]
    assert b["start"] - a["start"] == cfg["vector_to_read"]
    assert c["start"] - b["start"] == cfg["read_to_vector"]
    assert c["done"] < b["done"] == d["start"]
    assert e["start"] == e["issue"] == d["done"]
    result = vmem_loops(P, "overlap")
    assert result["forecast"] == "ad11dc2ef42368943944789d81056597addc2d519d8a703b74dc367ffbd9b19a"
    assert sum(v["count"] for v in result["modes"].values()) == 72
