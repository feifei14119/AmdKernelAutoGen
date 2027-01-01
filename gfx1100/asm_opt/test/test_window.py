import pytest
from gpu_sim.fast import Model, State
from gpu_sim.profile import load
from gpu_sim.isa import decode
from asm_opt.micro.enumerate_window import enumerate_window


def test_limited_exact_and_prefix():
    m = Model(load())
    ops = [
        m.compile(decode(text))
        for text in ["s_add_u32 s2, s3, s4", "ds_load_b128 v[4:7], v0", "v_mov_b32 v3, v5"]
    ]
    s = State()
    s.step(ops[0])
    r = enumerate_window([0, 0, 2], ops, 3, initial=s)
    assert r["complete"] and r["leaves"] == 3 and s.clock == 1
    for cost, order in r["representatives"]:
        t = s.fork()
        for i in order:
            t.step(ops[i])
        assert cost == max(t.clock, t.tail)
    assert enumerate_window([0, 0, 2], ops, 2)["stop"] == "limit"
    assert enumerate_window([0, 0, 2], ops, 2, deadline=0)["stop"] == "cpu"
    with pytest.raises(ValueError):
        enumerate_window([1, 0, 2], ops, 5)
