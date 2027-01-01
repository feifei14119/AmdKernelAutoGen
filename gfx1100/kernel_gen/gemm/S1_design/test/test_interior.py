from itertools import islice

import pytest

from gemm_pipeline import lower_pipeline
from gemm_types import Problem, Tile
from scheduler.graph import Graph, Structure
from scheduler.program import validate_rotation
from scheduler.synthesis import load_space, proposals
from scheduler.verifier import verify


@pytest.mark.parametrize("path", ["A", "B"])
@pytest.mark.parametrize("m,n", [(3, 2), (2, 4), (1, 3)])
@pytest.mark.parametrize("depth", [2, 3, 4])
@pytest.mark.parametrize("bk,batch", [(16, 1), (32, 2), (48, 3)])
def test_independent_generation(path, m, n, depth, bk, batch):
    p = Problem(16 * m * 12, 16 * n * 16, 20 * bk * batch, "fp16", "rcr", (0, 0, 0))
    tile = Tile(2, 2, m, n, bk, True, 0, False, 3, 0, 2, batch, depth)
    seed = ("query", p, tile, Structure(path, 2, 1, min(bk // 16, depth - 1)), False)
    space = dict(load_space(), leads=["interior"])
    trial = list(islice(proposals(seed, space), 2))
    assert trial
    for _, _, _, spec, _ in trial:
        for x, levels, leads in zip("AB", spec.fragment_depths, spec.leads):
            assert set(levels) == {1 if x in path else depth}
            assert set(leads) == {1 if x in path else depth - 1}
        g = Graph(p, tile, spec)
        ir = lower_pipeline(p, tile, depth, graph=g, order=g.reference())
        verify(ir)
        validate_rotation(ir)
    assert not list(proposals(seed, dict(space, depths=["seed"])))


@pytest.mark.parametrize("depth", [5, 6, 7, 8])
@pytest.mark.parametrize("side", ["A", "B"])
def test_product_depth_follows_allocation_not_catalog_default(depth, side):
    from gemm_pipeline import analyze_resources
    from hardware import load_profile

    m, n = (3, 1) if side == "A" else (1, 3)
    p = Problem(m * 192, n * 256, 640, "fp16", "rcr", (0, 0, 0))
    t = Tile(2, 2, m, n, 32, True, 0, False, 3, 0, 2, 1, depth)
    seed = ("test", p, t, Structure(side, 3, 1, 2), False)
    s = next(proposals(seed, dict(load_space(), leads=["interior"])))[3]
    g = Graph(p, t, s)
    ir = lower_pipeline(p, t, depth, graph=g, order=g.reference())
    assert max(map(max, ir["fragment_depths"].values())) == depth
    verify(ir)
    validate_rotation(ir)
    analyze_resources(ir, load_profile(None))
