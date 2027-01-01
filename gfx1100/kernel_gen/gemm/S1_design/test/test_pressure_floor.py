"""The relaxation must contain every admitted dedicated-bank product."""

from dataclasses import replace
import pytest

from gemm_pipeline import lower_pipeline, analyze_resources
from gemm_model import evaluate_pipeline
from gemm_types import Problem, Tile
from hardware import load_profile
from scheduler.graph import Graph, Structure
from scheduler.synthesis import uniform_product, partition
from scheduler.verifier import verify
from scheduler.pressure_floor import diagnose, envelopes


@pytest.mark.parametrize("path", ["", "A", "B", "AB"])
@pytest.mark.parametrize("grid", [(2, 2), (1, 4), (4, 1)])
@pytest.mark.parametrize("m,n,k,depth", [(2, 3, 16, 1), (2, 2, 32, 2), (2, 1, 48, 3)])
def test_floor_for_product(path, grid, m, n, k, depth):
    hw = dict(
        load_profile(None),
        war_release="last_issue",
        transfer_objective=True,
        bound_revision=3,
    )
    wm, wn = grid
    p = Problem(6 * m * wm * 16, 8 * n * wn * 16, k * 20, "fp16", "rcr", (0, 0, 0))
    slots = 2 if path else 0
    t = Tile(wm, wn, m, n, k, bool(path), 0, False, slots, 0, slots, 1, depth)
    depths = tuple(
        tuple(depth if i % 2 == 0 else 1 for i in range(size)) for size in (m, n)
    )
    st = uniform_product(
        t, Structure(path, int(bool(path)), int(bool(path)), 1, depths)
    )
    g = Graph(p, t, replace(st, cells=partition(m, n, 1, 1)))
    ir = lower_pipeline(p, t, depth, graph=g, order=g.reference())
    analyze_resources(ir, hw)
    verify(ir)
    bounds = diagnose(ir, p, hw)
    actual = evaluate_pipeline(ir, hw)["coreloop"]["bound"]["transfer_pressure"]
    assert bounds["minimum"] <= bounds["paths"][path]["pressure"] <= actual + 1e-7
    assert diagnose(ir, replace(p, layout="rrr"), hw) is None
    assert diagnose(ir, p, dict(hw, lds_completion_cycles={})) is None
    assert diagnose(ir, p, dict(hw, operand_layout=None)) is None
    for axis in "mnk":
        assert diagnose(ir, replace(p, **{axis: getattr(p, axis) - 1}), hw) is None
    load = next(
        step for step in ir["phases"]["coreloop"] if step["op"] == "global_load"
    )
    load["access"]["width_B"] = 8
    assert diagnose(ir, p, hw) is None


def test_larger_register_file_cannot_raise_relaxed_bound():
    def run(n):
        return envelopes(2, n, 16, 400, 401, 30, 10, 0.004)

    small, large = run(128), run(192)
    for path in ("", "A", "B", "AB"):
        assert small[path]["pressure"] >= large[path]["pressure"]
        assert small[path]["relaxed_cases"] < large[path]["relaxed_cases"]


@pytest.mark.parametrize("axis", [0, 1])
@pytest.mark.parametrize("path", ["AB", "single"])
@pytest.mark.parametrize("k", [16, 32, 64])
def test_shared_relaxation_covers_all_pool_sizes(axis, path, k):
    from scheduler.pools import options
    from scheduler.synthesis import grouping

    hw = dict(
        load_profile(None),
        war_release="last_issue",
        transfer_objective=True,
        bound_revision=3,
    )
    m, n = (4, 2) if not axis else (2, 4)
    p = Problem(192 * m, 256 * n, k * 20, "fp16", "rcr", (0, 0, 0))
    t = Tile(2, 2, m, n, k, True, 0, False, 2, 0, 2, 1, 1)
    path = "AB"[axis] if path == "single" else path
    base = uniform_product(t, Structure(path, 1, 1, 1))
    base = replace(base, cells=grouping(m, n, 1, axis, "stripe"))
    trial = list(options(base, n))
    assert len(trial) == 3
    for spec in [base, *trial]:
        g = Graph(p, t, spec)
        ir = lower_pipeline(p, t, 1, graph=g, order=g.reference())
        analyze_resources(ir, hw)
        verify(ir)
        floor = diagnose(ir, p, hw, shared=True)
        actual = evaluate_pipeline(ir, hw)["coreloop"]["bound"]["transfer_pressure"]
        assert floor["minimum"] <= floor["paths"][path]["pressure"] <= actual + 1e-7
        if spec is base:
            original = diagnose(ir, p, hw)
            for side, item in original["paths"].items():
                assert item["pressure"] >= floor["paths"][side]["pressure"]
        else:
            assert diagnose(ir, p, hw) is None


def test_continuous_math_bound_uses_measured_latency():
    def run(span, continuous):
        return envelopes(
            4, 256, 32, 700, 701, 40, 30, 0.002, pooled_read=span, continuous=continuous
        )

    assert run(32, False) == run(32, True)
    slow = run(33, True)
    relaxed = run(33, False)
    assert slow[""] == relaxed[""]
    for k in ("A", "B", "AB"):
        assert slow[k]["relaxed_cases"] < relaxed[k]["relaxed_cases"]
        assert slow[k]["pressure"] >= relaxed[k]["pressure"]
