"""Barrier positions must follow the actual parent's permutation and guards."""

import pytest
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN
from asm_opt.actions import barrier_slot
from asm_opt.actions.continuation import coordinates
from S5_isaOpt.test.test_drain_join import synthetic


def fixture():
    space = synthetic(["v_xor_b32 v4, v5, v6", "s_barrier", "s_add_u32 s2, s3, 1", DRAIN])
    space.cfg["barrier_slot"] = True
    space.controls["fixture@parent"] = space.program, {"order": space.ids}, space.loops
    return space


def test_barrier_replay_and_hard_edges():
    space = fixture()
    src = "fixture@parent"
    parent = dict(family=src, order=space.ids, id="parent", confirmed=True, cycles=1)
    proposals = list(barrier_slot.proposals(space, [parent], {"rejected": []}))
    assert proposals
    for tag, order, key in proposals:
        assert key == "parent"
        row = dict(family=tag, order=order)
        q, proof = space.prove(row)
        assert fixture().prove(row) == (q, proof)
        frame = coordinates(order, proof)
        assert frame.source == tuple(proof["barrier_slot"]["order"])
        frame.verify(q, space.controls[tag][2], space.loops, space.scopes)
        with pytest.raises(ValueError):
            list(barrier_slot.variants(space, order, tag))
    locked = fixture()
    for i in (4, 5):
        locked.graph["edges"].append(Edge(i, i + 1, "Semantic", "fixed", origin="gemm"))
    assert not list(barrier_slot.variants(locked, locked.ids, src))
    locked.cfg["barrier_slot"] = False
    with pytest.raises(ValueError):
        list(barrier_slot.variants(locked, locked.ids, src))
