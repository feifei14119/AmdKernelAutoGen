"""A queue-adjusted parent in real mapped PCs. No measured inputs."""

import pytest
from asm_opt_plugin.braid import constraints
from asm_opt_plugin.fragments import CounterGuard
from asm_opt.actions import braid
from asm_opt.actions.continuation import coordinates
from S5_isaOpt.test.test_drain_join import synthetic

from asm_opt.core import Edge
from asm_opt.micro import bundle
from asm_opt.test.test_duplex import A, B, C, L, S, V


def fixture():
    sp = synthetic([A, V, S, B, C, L])
    sp.cfg["braid"] = True
    sp.controls["fixture@parent"] = sp.program, {"order": sp.ids}, sp.loops
    return sp


def test_braid_projection_cold_replay_and_gate():
    space = fixture()
    source = "fixture@parent"
    parent = {
        "family": source,
        "id": "parent",
        "order": space.ids,
        "confirmed": True,
        "cycles": 1,
    }
    tag, order, key = next(braid.proposals(space, [parent], {"rejected": []}))
    assert key == "parent"
    row = {"family": tag, "order": order}
    q, proof = space.prove(row)
    cold = fixture()
    assert cold.prove(row) == (q, proof)
    f = coordinates(order, proof)
    f.verify(q, space.controls[tag][2], space.loops, space.scopes)
    assert list(f.source) == proof["braid"]["order"]
    for policy in ("merge", "rank"):
        with pytest.raises(ValueError):
            bundle.replay(
                space.program,
                space.loops,
                dict(proof["braid"], policy=policy),
                allowed=space.allowed,
                scopes=space.scopes,
            )
    with pytest.raises(ValueError):
        list(braid.variants(space, order, tag))
    cold.cfg["braid"] = False
    with pytest.raises(ValueError):
        list(braid.variants(cold, order, source))


def test_weakening_is_typed():
    space = fixture()
    edges = [t(5, 6, "Semantic", "same", origin="gemm") for t in [Edge, CounterGuard]]
    assert list(constraints(space.program, edges)) == edges[:1]
