import json
import pytest
from gpu_sim import create_state, steady_state
from gpu_sim.isa import parse
from gpu_sim.profile import load

P = load()
SOURCE = """ds_store_b128 v0, v[4:7]
ds_load_b32 v12, v0
global_load_b32 v13, v0, s[4:5]
s_waitcnt lgkmcnt(1)
v_add_f32 v15, v6, v7
s_barrier
s_waitcnt 0
v_mul_f32 v16, v12, v13"""


@pytest.mark.parametrize("waves,groups", [(1, 1), (2, 1), (4, 1), (4, 2), (8, 1)])
def test_prefix(waves, groups):
    code = parse(SOURCE)
    opts = dict(waves=waves, groups=groups, detail=True, overlap=True, cache="auto")
    addr = list(range(0, 128, 4))
    s = create_state(P, **opts)
    for j, inst in enumerate(code):
        kw = {"addresses": addr} if j == 2 else {}
        before = json.dumps(s.snapshot())
        event = s.query(inst, **kw)
        assert json.dumps(s.snapshot()) == before
        assert event == s.step(inst, **kw)
        branch = s.fork()
        branch.step("s_nop 0")
        assert branch.pc > s.pc
    expected = steady_state(code, P, addresses={"2": addr}, **opts)
    assert s.steady_state() == expected
    out = s.finish()
    assert out["elapsed_sclk"] == max(e["done"] for e in out["events"])
    out["events"][0].clear()
    assert s.steady_state() == expected


def test_bound_and_query():
    code = parse(SOURCE)
    state = create_state(P, mixed_compute=True)
    bounds = []
    for i, inst in enumerate(code):
        bounds.append(state.lower_bound(code[i:]))
        state.step(inst)
    assert max(bounds) <= state.finish()["elapsed_sclk"]
    with pytest.raises(ValueError):
        state.query("invalid opcode")
    assert state.steady_state() == steady_state(code, P, detail=True)
