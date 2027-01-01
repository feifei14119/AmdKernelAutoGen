import pytest

from gpu_sim.fast import Model, State, steady
from gpu_sim.fast.diagnostics import explain
from gpu_sim.fast.reservation import replay
from gpu_sim.isa import decode
from gpu_sim.profile import load


@pytest.mark.parametrize("waves", [1, 3, 5, 16])
def test_preview(waves):
    model = Model(load(), waves, allow_shared_simd_proxy=True)
    parent = State()
    for text in ("ds_load_b128 v[4:7], v0", "ds_load_b128 v[8:11], v0",
                 "v_add_f32 v12, v4, v1", "s_waitcnt 0"):
        op = model.compile(decode(text, dep_mode=2))
        original = parent.fork()
        r = parent.preview(op)
        assert all(getattr(parent, k) == getattr(original, k) for k in State.__slots__)
        issue = original.step(op)
        assert issue == r.issue and r.ports == tuple(original.ports)
        assert r.service >= issue and r.completion == r.service + op.latency
        assert r.stall == original.stall - parent.stall
        assert all(getattr(r.state, k) == getattr(original, k) for k in State.__slots__)
        parent = r.state
    assert r.occupancy[1] == 0 and parent.pending[1]


def test_backlog_and_proxy():
    m = Model(load(), 8, allow_shared_simd_proxy=True)
    op = m.compile(decode("ds_store_b128 v0, v[4:7]", dep_mode=2))
    r = replay([op], model=m)
    assert r["spans"] == steady([op])["spans"]
    assert r["boundaries"][-1]["port_debt"][1] > r["boundaries"][0]["port_debt"][1]
    assert not r["converged"]
    assert not steady([op])["converged"] and not explain([op])["converged"]
    assert "shared_simd_proxy" in r["limitations"]
    assert r["peak_occupancy"][-1]["lgkmcnt"] == 5


def test_backedge():
    m = Model(load())
    op = m.compile(decode("v_add_f32 v0, v0, v1"))
    r = replay([op], model=m)
    assert r["converged"] and r["period"] == op.latency
