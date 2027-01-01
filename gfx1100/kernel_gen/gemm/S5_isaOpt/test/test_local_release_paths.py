from copy import deepcopy
from types import SimpleNamespace
import pytest

from asm_opt.analysis import dependencies
from asm_opt.core import Edge
from asm_opt.frontend import parse
from asm_opt.test.test_causal_war import source, U, L, DRAIN, W
from asm_opt_plugin.mapping import SemanticMapping
from asm_opt_plugin.fragments import guarded_edges
from asm_opt.actions import local_release as local
from asm_opt.actions.continuation import coordinates
from asm_opt_plugin.online_space import Space


def case():
    obj = Space.__new__(Space)
    p = obj.program = parse(
        source(
            "s_waitcnt vmcnt(0)",
            W,
            U,
            DRAIN,
            L,
            "v_add_nc_u32 v13, v6, v4",
            "s_waitcnt lgkmcnt(0)",
        )
    )
    obj.ids = list(range(len(p.code)))
    obj.base = dict(family="asm", order=obj.ids, id="asm")
    obj.symbol = "trial"
    obj.controls = {}
    obj.cfg = dict(wait_level=2, local_release=True)
    m = obj.mapped = SemanticMapping.__new__(SemanticMapping)
    m.p, m.graph = p, dependencies(p)
    m.steady = range(1, len(obj.ids) - 1)
    m.doc = dict(steps=[(m.steady.start, m.steady.stop)])
    m.period, m.wmma_per_tile = 1, 0
    m.base = SimpleNamespace(pipe=dict(tiles=1))
    obj.allowed = set(m.steady) - {1}
    obj.scopes = [sorted(obj.allowed)]
    obj.graph = dependencies(
        p, list(guarded_edges(p, m.graph, list(m.steady), refill=True))
    )
    obj.loops = [dict(positions=list(m.steady), period=1)]
    return obj


def test_cold_rebuild_and_no_recurse():
    s = case()
    ((name, order, parent),) = local.proposals(s, [], dict(rejected=[]))
    assert parent == "asm"
    row = dict(family=name, order=order)
    q, z = s.prove(row)
    s.controls.clear()
    assert s.prove(row) == (q, z)
    assert q.code[2].text == q.code[5].text == W
    frame = coordinates(order, z)
    frame.verify(q, s.loops, s.loops, s.scopes)
    assert list(frame.source)[4:7] == [6, 4, 5]
    with pytest.raises(ValueError):
        list(local.variants(s, order, name))
    p, base, loops, kw = local._context(s, order, "asm")
    bad = deepcopy(z["local_release"])
    bad["loss"] += 1
    with pytest.raises(ValueError, match="drift"):
        local._check(s, p, q, loops, kw, bad)
    s.controls.clear()
    s.cfg["local_release"] = False
    with pytest.raises(ValueError):
        s.prove(row)


def test_ordinary_hard_edge_survives_projection():
    s = case()
    s.graph["edges"] = [
        *s.graph["edges"],
        Edge(4, 6, "Semantic", "hard", origin="gemm"),
    ]
    assert not list(local.variants(s, s.ids, "asm"))
