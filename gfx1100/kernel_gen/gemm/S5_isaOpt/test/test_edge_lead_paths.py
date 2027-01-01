from types import SimpleNamespace
import pytest
from gpu_sim.profile import load
from asm_opt.analysis import dependencies
from asm_opt.core import Edge
from asm_opt.frontend import parse
from asm_opt.test.test_causal_war import source, DRAIN
from asm_opt.test.test_duplex import A, V, UA
from asm_opt.test.test_edge_lead import F, BACK
from asm_opt_plugin.mapping import SemanticMapping
from asm_opt_plugin.fragments import guarded_edges
from asm_opt.actions import edge_lead as edge
from asm_opt.actions.continuation import coordinates
from asm_opt_plugin.online_space import Space


def case():
    obj = Space.__new__(Space)
    p = obj.program = parse(source(".Lhead:", V, UA, DRAIN, F, A, BACK, V, UA, DRAIN))
    obj.ids = list(range(len(p.code)))
    obj.model = load()
    obj.base = dict(family="asm", order=obj.ids, id="asm")
    obj.symbol = "trial"
    obj.controls = {}
    obj.cfg = dict(wait_level=2, edge_lead=True)
    m = obj.mapped = SemanticMapping.__new__(SemanticMapping)
    m.p, m.graph = p, dependencies(p)
    m.steady = range(1, 7)
    m.doc = dict(steps=[(1, 7)])
    m.period, m.wmma_per_tile = 1, 0
    m.base = SimpleNamespace(pipe=dict(tiles=1))
    obj.allowed = set(m.steady) - {1}
    obj.scopes = [sorted(obj.allowed)]
    obj.graph = dependencies(
        p, list(guarded_edges(p, m.graph, list(m.steady), refill=True))
    )
    obj.loops = [dict(positions=list(m.steady), period=1)]
    return obj


def test_rebuild():
    s = case()
    ((name, order, parent),) = edge.proposals(s, [], dict(rejected=[]))
    assert parent == "asm"
    row = dict(family=name, order=order)
    q, z = s.prove(row)
    s.controls.clear()
    assert s.prove(row) == (q, z)
    frame = coordinates(order, z)
    frame.verify(q, s.loops, s.loops, s.scopes)
    assert list(frame.source)[4:6] == [5, 4]
    with pytest.raises(ValueError):
        list(edge.variants(s, order, name))
    s.controls.clear()
    s.cfg["edge_lead"] = False
    with pytest.raises(ValueError):
        s.prove(row)


def test_hard_edge():
    s = case()
    s.graph["edges"] = [
        *s.graph["edges"],
        Edge(4, 5, "Semantic", "hard", origin="gemm"),
    ]
    assert not list(edge.variants(s, s.ids, "asm"))
