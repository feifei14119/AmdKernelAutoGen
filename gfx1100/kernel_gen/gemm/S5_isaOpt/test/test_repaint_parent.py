"""Round trip a partial parent independently of any measured workload."""

from copy import deepcopy

import pytest
from asm_opt.actions import repaint
from asm_opt.actions.continuation import coordinates
from S5_isaOpt.test.test_drain_join import synthetic

from asm_opt.analysis import dependencies
from asm_opt.depctr import DRAIN
from asm_opt.frontend import parse
from asm_opt.micro import witness
from asm_opt.test.test_causal_war import L, U, V, source
from asm_opt.test.test_repaint import WAIT


def partial_parent():
    space = synthetic()
    p = parse(source(U, V, DRAIN, L, WAIT, U, DRAIN, L, WAIT, U, V, DRAIN, L, WAIT, U))
    ids = space.ids = list(range(len(p.code)))
    active = ids[1:-1]
    space.program = p
    space.allowed = set(active)
    space.scopes = [active]
    space.loops = [{"positions": active}]
    space.graph = space.mapped.graph = dependencies(p)
    space.mapped.p = p
    space.mapped.steady = range(1, len(ids) - 1)
    space.mapped.doc = {"steps": [(1, len(ids) - 1)]}
    q, record = witness.replay(p, set(active), [3, 12], [])
    key = "partial@fixture"
    space.controls[key] = (
        q,
        {"order": ids, "prefix_proof": {}, "witness": record},
        space.loops,
    )
    return space, key


def test_round_trip_repaint_on_verified_partial_parent():
    space, key = partial_parent()
    parent = {
        "family": key,
        "order": space.ids,
        "confirmed": True,
        "advance": True,
        "id": "p",
        "cycles": 1,
    }
    tag, order, ref = next(repaint.proposals(space, [parent], {"rejected": []}))
    assert ref == "p"
    row = {"family": tag, "order": order}
    q, z = space.prove(row)
    cold, _ = partial_parent()
    assert cold.prove(row) == (q, z)
    f = coordinates(order, z)
    f.verify(q, cold.controls[tag][2], cold.loops, cold.scopes)
    assert f == coordinates(order, z["prefix_proof"])
    with pytest.raises(ValueError, match="invalid repaint ancestor"):
        list(repaint.variants(space, order, tag))
    bad = deepcopy(z)
    bad["repaint"]["readers"] = []
    with pytest.raises(ValueError, match="repaint replay drift"):
        repaint.assemble(space, None, row, q, bad, {})
