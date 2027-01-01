from copy import deepcopy

import pytest
from asm_opt.analysis import dependencies
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse

from asm_opt_plugin.fragments import guarded_edges
from asm_opt_plugin.generations import RELEASE_GUARD, constraints, replay
from asm_opt_plugin.online_space import Space


def test_operator_edges():
    p = parse(
        f"{MODE2}\nv_mov_b32 v4, v5\nv_mov_b32 v6, v7\n{DRAIN}\ns_barrier\ns_endpgm"
    )
    edges = list(guarded_edges(p, dependencies(p), [1, 2, 3, 4]))
    hard = Edge(1, 3, "Semantic", "operator order", origin="gemm")
    assert any(e.reason == RELEASE_GUARD for e in edges)
    projected = list(constraints(p, [0, 2, 1, 3, 4, 5], [*edges, hard]))
    assert all(e.reason != RELEASE_GUARD for e in projected)
    assert any(e.src == 2 and e.dst == 3 and e.reason == hard.reason for e in projected)
    assert any(e.dst == 4 for e in projected)


def test_rebuilt_parent_and_scope_checks():
    p = parse(
        f"{MODE2}\nv_mov_b32 v8, v6\nv_mov_b32 v7, v4\n{DRAIN}\nds_load_b32 v5, v0\ns_waitcnt lgkmcnt(0)\ns_endpgm"
    )
    space = Space.__new__(Space)
    space.program = p
    space.ids = list(range(len(p.code)))
    space.controls = {}
    space.allowed = set(range(1, 6))
    space.scopes = [sorted(space.allowed)]
    space.loops = [{"positions": space.scopes[0]}]
    edges = list(guarded_edges(p, dependencies(p), space.scopes[0]))
    space.graph = dependencies(p, edges)
    space.prove = lambda row: (p, {"certified": row["family"]})
    tag = next(space.generations(space.ids))
    child, proof, _ = space.controls[tag]
    assert proof["permutation"]["certified"] == "asm"
    assert child.code[2].text == DRAIN
    space.controls.clear()
    assert next(space.generations(space.ids)) == tag and space.controls[tag][1] == proof
    with pytest.raises(ValueError, match="escaped step"):
        replay(p, child, proof, [], space.allowed, [[1, 2], [3, 4, 5]])
    tampered = deepcopy(proof)
    tampered["depctr"]["merged_order"] = space.ids
    with pytest.raises(ValueError, match="ISA drift"):
        replay(p, child, tampered, [], space.allowed, space.scopes)
    space.graph = dependencies(
        p, [*edges, Edge(2, 3, "Semantic", "strict", origin="gemm")]
    )
    assert not list(space.generations(space.ids))
