import pytest
from gpu_sim.fast import Model, State, steady
from gpu_sim.isa import decode
from gpu_sim.profile import load


def test_counter_and_fork():
    m = Model(load())
    s = State()
    a = m.compile(decode("ds_load_b128 v[4:7], v0"))
    b = m.compile(decode("ds_load_b128 v[8:11], v0"))
    s.step(a)
    c = s.fork()
    c.step(b)
    assert c.step(m.compile(decode("s_waitcnt lgkmcnt(1)"))) == a.latency
    assert c.step(m.compile(decode("s_waitcnt 0"))) == a.latency + a.service
    assert s.clock == 1 and len(s.pending[1]) == 1
    assert s.step(m.compile(decode("v_mov_b32 v13, v5"))) == a.latency
    with pytest.raises(ValueError):
        s.step(a, addresses={})


def test_steady():
    m = Model(load())
    x = m.compile(decode("v_add_f32 v0, v0, v1"))
    r = steady([x])
    assert r["period"] == x.latency and r["converged"]
    assert r["spans"][0] == 1
    with pytest.raises(ValueError):
        Model(load(), waves=8)


def test_shared_dispatch_is_not_data_service():
    p = load()
    m = Model(p)
    s = State()
    ds = m.compile(decode("ds_load_b128 v[4:7], v0"))
    next_ds = m.compile(decode("ds_load_b128 v[8:11], v0"))
    vec = m.compile(decode("v_mov_b32 v12, v13"))
    s.step(vec)
    first = s.step(ds)
    assert s.step(next_ds) == first + 1 + p["transitions"]["memory"]
    s = State()
    s.step(ds)
    assert s.step(next_ds) == 1
    assert s.pending[1][-1] == ds.service + ds.latency
    assert s.fork().ports == s.ports


def test_cyclic_floor():
    from gpu_sim.fast import resource_floor
    p = load()
    m = Model(p)
    ds = m.compile(decode("ds_load_b128 v[4:7], v0"))
    vec = m.compile(decode("v_mov_b32 v12, v13"))
    seq = [ds, vec] * 2
    result = resource_floor(seq, 2)
    assert result == resource_floor([vec, vec, ds, ds], 2)
    assert result["minimum_transition"] == p["transitions"]["memory"] / 2
    assert result["period"] <= steady(seq, 2)["period"]
    assert resource_floor([ds])["minimum_transition"] == 0
    assert resource_floor([vec])["dispatch"] == 0


def test_explain_replays_the_same_clock():
    from gpu_sim.fast.diagnostics import explain

    model = Model(load())
    for instructions in [
        ["ds_load_b128 v[4:7], v0", "ds_load_b128 v[8:11], v0", "s_waitcnt lgkmcnt(1)", "s_waitcnt 0"],
        ["v_add_f32 v0, v0, v1"],
        ["s_mov_b32 s5, s1", "s_add_u32 s7, s5, s1"],
    ]:
        code=[model.compile(decode(i)) for i in instructions]
        result=explain(code)
        assert result["spans"] == steady(code)["spans"]
        assert all(e["causes"] for e in result["events"])
        if len(code)==1:
            assert dict(kind="register",producer=0,lag=1) in result["events"][0]["causes"]
        if len(code)==4:
            assert dict(kind="lgkmcnt",producer=0,lag=0) in next(e for e in result["events"] if e["index"]==2)["causes"]


@pytest.mark.parametrize("waves", [1, 3, 5, 8, 13, 16, 32])
def test_project_launch_for_proposals(waves):
    p = load()
    m = Model(p, waves=waves, allow_shared_simd_proxy=True)
    assert m.compile(decode("s_barrier")).issue == p["barrier"][str(waves)]
    base, shared = p["lds_service"]["read16"]
    assert m.compile(decode("ds_load_b128 v[4:7], v0")).service == max(base, waves * shared)
    with pytest.raises(ValueError):
        Model(p, waves=33, allow_shared_simd_proxy=True)
