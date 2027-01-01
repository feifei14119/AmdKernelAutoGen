"""Operator replay checks the arithmetic relaxation independently."""

from copy import deepcopy

import pytest
from asm_opt_plugin.fragments import guarded_edges
from asm_opt_plugin.generations import replay
from asm_opt_plugin.online_space import Space

from asm_opt.analysis import dependencies
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse


def test_frontier_replay():
    p = parse(
        f"{MODE2}\nv_mov_b32 v9, v8\nv_add_f32 v6, v7, v3\nv_mul_f32 v10, v6, v4\n{DRAIN}\nds_load_b32 v4, v0\ns_waitcnt lgkmcnt(0)\ns_endpgm"
    )
    s = Space.__new__(Space)
    s.program = p
    s.ids = list(range(len(p.code)))
    s.controls = {}
    s.allowed = set(range(1, 7))
    s.scopes = [sorted(s.allowed)]
    s.loops = [{"positions": s.scopes[0]}]
    edges = list(guarded_edges(p, dependencies(p), s.scopes[0]))
    s.graph = dependencies(p, edges)
    s.prove = lambda row: (p, {"certified": row["family"]})
    tag = next(s.frontiers(s.ids))
    assert tag.startswith("frontier_")
    child, proof, _ = s.controls[tag]
    assert proof["depctr"]["arithmetic"]
    s.controls.clear()
    assert next(s.frontiers(s.ids)) == tag and s.controls[tag][1] == proof
    tampered = deepcopy(proof)
    seq = tampered["depctr"]["merged_order"]
    seq[1], seq[2] = seq[2], seq[1]
    forged = parse(p.render(seq, flat=True))
    with pytest.raises(ValueError, match="arithmetic dependence"):
        replay(p, forged, tampered, [], s.allowed, s.scopes)
    hard = Edge(1, 2, "Semantic", "hard edge", origin="gemm")
    s.graph = dependencies(p, [*edges, hard])
    assert not list(s.frontiers(s.ids))
    with pytest.raises(ValueError, match="operator edge"):
        replay(p, child, proof, [hard], s.allowed, s.scopes)
