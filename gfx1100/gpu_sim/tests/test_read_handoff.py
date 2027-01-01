"""Mode 2 launch is not data arrival, and handoff is not additive work."""

import pytest

from gpu_sim.depctr import MODE2
from gpu_sim.engine import simulate
from gpu_sim.fast import Model, State as Fast, resource_floor, steady
from gpu_sim.fast.diagnostics import explain
from gpu_sim.isa import decode
from gpu_sim.profile import load
from gpu_sim.state import State

P = load()
A = "v_add_f32 v7, v1, v2"
T = "v_exp_f32 v8, v3"
M = "v_wmma_f32_16x16x16_f16 v[66:73], v[16:23], v[25:32], v[66:73]"
N = M.replace("66:73", "74:81")
D = "ds_load_b32 v100, v4"
G = "global_load_b128 v[104:107], v5, s[8:9]"


@pytest.mark.parametrize("first,service", [(A, 1), (T, 4), (M, 32)])
@pytest.mark.parametrize("reads", [[D], [G], [D, G]])
def test_nonadditive_launch(first, service, reads):
    code = [decode(line, dep_mode=2) for line in (first, *reads, N)]
    model = Model(P)
    expected = max(service, len(reads) + P["assumptions"]["hot_read"]["read_to_vector"])
    fast = Fast()
    full = State(P, cache="GL0")
    for inst in code[:-1]:
        fast.step(model.compile(inst))
        full.step(inst)
    assert fast.fork().step(model.compile(code[-1])) == full.query(code[-1])["start"] == expected
    assert fast.step(model.compile(code[-1])) == full.step(code[-1])["start"] == expected
    assert full.steady_state() == simulate(P, full.code, detail=True, cache="GL0")


def test_profile_controls_deadline_not_latency_or_queue():
    p = load()
    p["assumptions"]["hot_read"]["read_to_vector"] = 11
    fast, model, full = Fast(), Model(p), State(p)
    for text in (MODE2, D, "s_nop 3"):
        fast.step(model.compile(decode(text)))
        full.step(text)
    assert fast.fork().step(model.compile(decode(A))) == full.query(A)["start"] == 12
    assert fast.fork().step(model.compile(decode("s_waitcnt 0"))) == 1 + p["completion"]["read4"]
    assert full.query("s_waitcnt 0")["start"] > full.query(A)["start"]
    assert full.query("v_add_f32 v9, v100, v1")["start"] > full.query(A)["start"]
    assert fast.fork().step(model.compile(decode(G))) == 6


def test_no_false_floor_or_causal_owner():
    model = Model(P)
    code = [model.compile(decode(x, dep_mode=2)) for x in (M, D, D.replace("100", "105"), N)]
    info = explain(code)
    assert info["period"] == steady(code)["period"] == resource_floor(code)["period"] == 64
    assert info["floor"]["dispatch"] == 0 and info["floor"]["ports"]["issue"] == 4
    event = next(e for e in info["events"] if e["index"] == 3)
    assert event["causes"] == [dict(producer=0, kind="port", lag=0)]
    implicit = [model.compile(decode(x)) for x in (MODE2, M, D, N)]
    assert resource_floor(implicit)["dispatch"] == 0
    assert resource_floor(implicit[1:])["dispatch"] == 1


def test_single_pass_bound_with_placement():
    full = State(P)
    full.step(MODE2)
    ops = [M, N, M.replace("66:73", "82:89"), M.replace("66:73", "90:97")]
    bounds = []
    for i, op in enumerate(ops):
        bounds.append(full.lower_bound(ops[i:]))
        full.step(op)
    assert max(bounds) <= full.finish()["elapsed_sclk"]


def test_outside_scope_no_new_charge():
    from gpu_sim.dispatch import read_handoff

    for unit in ("lds_write", "global_write", "smem_read"):
        assert read_handoff(P, unit, 1) == 0
    assert read_handoff(P, "lds_read", 8) == 0
    p = load()
    p["assumptions"].pop("hot_read")
    assert read_handoff(p, "global_read", 1) == 0


def test_archived_launch_contrasts():
    from gpu_sim.audit.read_handoff import comparison

    result = comparison(P)
    assert len(result["rows"]) == 288 + 1134
    for pipe in ("matrix", "vector", "trans"):
        assert result["summary"]["marginal/full/" + pipe]["max"] < 0.1
        assert result["summary"]["marginal/fast/" + pipe]["mae"] < 0.1
        assert result["summary"]["exposure/full/" + pipe]["mae"] < 3
    assert result["summary"]["marginal/fast/matrix"]["max"] < 0.1
