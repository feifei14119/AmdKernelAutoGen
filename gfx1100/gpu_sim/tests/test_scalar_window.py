"""Scheduling hypotheses, never semantic dependency proofs."""

from random import Random

import pytest

from gpu_sim.audit.scalar_gap import compare, forecast
from gpu_sim.dispatch import scalar_write_window
from gpu_sim.fast import Model, State as Fast, steady
from gpu_sim.fast.diagnostics import explain
from gpu_sim.isa import decode
from gpu_sim.profile import load, PROVIDER
from gpu_sim.state import State

P = load()
G = "global_load_b32 v100, v60, s[40:41]"
D = "ds_load_b32 v101, v60"
A = "s_mov_b32 s75, 7"
V = "v_add_f32 v7, v1, v2"
T = "v_exp_f32 v8, v3"


def matrix(dst):
    r = f"v[{dst}:{dst+7}]"
    return f"v_wmma_f32_16x16x16_f16 {r}, v[16:23], v[25:32], {r}"


def op(text):
    return decode(text, dep_mode=2)


@pytest.mark.parametrize("writer,window", [
    (A, 7), ("s_mov_b64 s[64:65], s[18:19]", 9),
    ("s_add_u32 s38, s7, s22", 10), ("s_add_u32 s38, s7, s24", 9),
    ("s_cmp_eq_u32 s3, 1", 0), ("s_mov_b32 exec_lo, 0", 0),
])
def test_writer_window(writer, window):
    assert scalar_write_window(op(writer)) == window


def test_issue_gate_and_forks():
    full, fast, model = State(P), Fast(), Model(P)
    for line in (A, "s_nop 2"):
        full.step(op(line))
        fast.step(model.compile(op(line)))
    assert fast.fork().step(model.compile(op(D))) == full.query(op(D))["issue"] == 4
    assert fast.fork().step(model.compile(op(G))) == full.query(op(G))["issue"] == 7
    assert full.query(op(G))["issue_reason"] == "SA_SDST"
    assert fast.clock == 4 and full.finish()["elapsed_sclk"] == 4


def test_issue_can_precede_service_but_not_return():
    model, s = Model(P), Fast()
    m, n, a, g = [model.compile(op(v)) for v in (matrix(66), matrix(74), A, G)]
    assert s.step(m) == 0
    assert s.step(n) == 1
    assert s.ready[74] == m.service + n.latency
    assert s.fork().step(a) == 2
    assert s.step(g) == 2
    assert s.ready[100] == m.service + 1 + g.latency
    assert s.step(model.compile(op("s_waitcnt 0"))) == s.ready[100]


def test_queue_and_cause_replay():
    model = Model(P)
    rng = Random(8)
    options = [matrix(66), matrix(74), A, G, D, V, T, "s_waitcnt 0",
               "s_waitcnt_depctr depctr_va_vdst(0)", "s_nop 0", "s_mov_b32 s65, s2"]
    for _ in range(80):
        code = [model.compile(op(line)) for line in rng.choices(options, k=24)]
        result = explain(code)
        assert result["spans"] == steady(code)["spans"]


def test_handoff_regression():
    archive = PROVIDER / "regression/handoff"
    result = compare(forecast(), [archive / f"run{i}" for i in (1, 2, 3)])
    assert len(result["rows"]) == 108
    for engine in ("full", "fast"):
        assert result["summary"][engine+"/matrix"]["maximum"] == 0
        assert result["summary"][engine+"/vector"]["mae"] < 1
        assert result["summary"][engine+"/trans"]["mae"] < 1
