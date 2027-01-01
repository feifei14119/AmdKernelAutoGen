"""Wave32 full/empty predication is a timing sensitivity, not path inference."""

import pytest

from gpu_sim.engine import simulate
from gpu_sim.fast import Model, State
from gpu_sim.isa import decode, parse
from gpu_sim.profile import load


@pytest.mark.parametrize("operation", [
    "v_add_f32 v3, v0, v1",
    "global_load_b32 v4, v8, s[2:3]",
    "ds_load_b32 v6, v1",
    "ds_store_b32 v2, v1",
])
def test_predicated_issue(operation):
    profile = load()
    model = Model(profile)
    state = State()
    pred = decode("s_cselect_b32 exec_lo, -1, 0")
    assert pred.read == ("scc",) and pred.write == ("exec_lo",)
    mask = model.compile(pred)
    state.step(mask)
    assert state.fork().step(model.compile(decode(operation))) >= mask.latency
    assert decode("s_mov_b32 exec_lo, -1").write == pred.write


def test_mask_warning():
    code = parse("s_cselect_b32 exec_lo, 0, -1\nv_add_f32 v2, v0, v1\ns_mov_b32 exec_lo, -1")
    result = simulate(load(), code, iterations=8, detail=True)
    assert any("EXEC mask" in msg for msg in result["warnings"])


@pytest.mark.parametrize("bad", [
    "s_mov_b32 exec_lo, 1",
    "s_cselect_b32 exec_lo, -1",
    "s_mov_b32 exec_hi, 0",
    "s_mov_b32 s0, exec_lo",
    "s_mov_b32 exec_lo, s4",
])
def test_unsupported_mask(bad):
    with pytest.raises(ValueError):
        decode(bad)
