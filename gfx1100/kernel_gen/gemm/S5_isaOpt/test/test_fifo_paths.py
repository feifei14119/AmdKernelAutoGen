"""Typed guards cannot remove an operator constraint on the same ID pair."""
from copy import deepcopy

import pytest

from asm_opt.analysis import dependencies
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt_plugin.fragments import guarded_edges
from asm_opt_plugin.generations import WaitGuard, constraints, fifo_constraints, replay
from asm_opt_plugin.online_space import Space


def test_bridge_specific_guard_identity_and_replay():
    p = parse("\n".join([
        MODE2, "ds_load_b32 v1, v20", "ds_load_b32 v2, v21",
        "s_waitcnt lgkmcnt(1)", "s_waitcnt lgkmcnt(0)", "v_add_f32 v30, v1, v25",
        DRAIN, "s_endpgm",
    ]))
    s = Space.__new__(Space)
    s.program, s.ids, s.controls = p, list(range(len(p.code))), {}
    s.allowed = set(range(1, 7))
    s.scopes = [sorted(s.allowed)]
    s.loops = [{"positions": s.scopes[0]}]
    edges = list(guarded_edges(p, dependencies(p), s.scopes[0], refill=True))
    s.graph = dependencies(p, edges)
    s.prove = lambda row: (p, {"certified": row["family"]})
    tag = next(x for x in s.frontiers(s.ids) if x.startswith("frontier_bridge_fifo_"))
    child, proof, _ = s.controls[tag]
    assert proof["depctr"]["merged_order"][4:6] == [5, 4]
    extra = tuple(constraints(p, s.ids, edges))
    guard, = (e for e in extra if (e.src, e.dst) == (4, 5))
    assert type(guard) is WaitGuard
    hard = Edge(4, 5, guard.kind, guard.reason, origin=guard.origin)
    assert hard != guard
    both = dependencies(p, [*edges, hard])
    pairs = [e for e in both["edges"] if e.origin == "gemm" and (e.src, e.dst) == (4, 5)]
    assert len(pairs) == 2 and list(fifo_constraints(p, pairs)) == [hard]
    replay(p, child, proof, extra, s.allowed, s.scopes, loops=s.loops)
    with pytest.raises(ValueError, match="operator edge"):
        replay(p, child, proof, (*extra,hard), s.allowed, s.scopes, loops=s.loops)
    with pytest.raises(ValueError):
        replay(p, child, proof, extra, s.allowed, s.scopes,
               loops=[{"positions":[1,2,3,4]}, {"positions":[5,6]}])
    for key in ("fifo", "bridge", "arithmetic"):
        bad = deepcopy(proof)
        bad["depctr"].pop(key)
        with pytest.raises(ValueError):
            replay(p, child, bad, extra, s.allowed, s.scopes, loops=s.loops)
    s.graph = both
    assert not any(x.startswith("frontier_bridge_fifo_") for x in s.frontiers(s.ids))
