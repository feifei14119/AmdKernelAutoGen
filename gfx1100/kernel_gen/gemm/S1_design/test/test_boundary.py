import pytest
from gemm_pipeline import analyze_resources, lower_pipeline
from gemm_types import Problem, Tile
from hardware import PROFILE_PATH, load_profile
from scheduler.graph import Graph, Structure
from scheduler.program import validate_rotation
from scheduler.synthesis import load_space, proposals
from scheduler.verifier import verify


@pytest.mark.parametrize("path", ["A", "B", "AB"])
@pytest.mark.parametrize("batch", [1, 2, 3])
@pytest.mark.parametrize("slots,prefetch", [(1, 0), (1, 2), (2, 3)])
@pytest.mark.parametrize("bk", [16, 32])
def test_boundary(path, batch, slots, prefetch, bk):
    p = Problem(576, 768, 640, "fp16", "rcr", (0, 0, 0))
    t = Tile(2, 2, 2, 3, bk, True, 0, False, prefetch, 0, slots, batch, 1)
    space = dict(
        load_space(),
        leads=["boundary"],
        widths=[1],
        phases=["rotate"] if batch > 1 else ["repeat"],
    )
    seed = ("test", p, t, Structure(path, max(1, prefetch - 1), 1), False)
    spec = next(s for _, _, _, s, _ in proposals(seed, space) if 0 in sum(s.leads, ()))
    g = Graph(p, t, spec)
    ir = lower_pipeline(p, t, 1, graph=g, order=g.reference())
    verify(ir)
    validate_rotation(ir)
    analyze_resources(ir, load_profile(PROFILE_PATH))
    local = next(
        x
        for x in ir["phases"]["coreloop"]
        if "fragment" in x and not spec.leads["AB".index(x["operand"])][x["fragment"]]
    )
    assert local["after_issue"] and local["op"] == "ds_read"
    local["after"].pop()
    with pytest.raises(ValueError):
        verify(ir)


def test_local_reads_do_not_jump_across_earlier_publication():
    p = Problem(576, 768, 640, "fp16", "rcr", (0, 0, 0))
    t = Tile(2, 2, 2, 3, 32, True, 0, False, 2, 0, 2, 1, 2)
    seed = ("test", p, t, Structure("AB", 1, 1, 2), False)
    space = dict(load_space(), leads=["boundary"], depths=["seed"])
    assert not list(proposals(seed, space))
