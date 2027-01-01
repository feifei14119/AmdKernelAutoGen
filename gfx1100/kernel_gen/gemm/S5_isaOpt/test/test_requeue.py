from copy import deepcopy

import pytest
from asm_opt.test.test_bundle import G, H, A, B, W, L, P, Q
from asm_opt.actions import requeue
from asm_opt.actions.bundles import variants
from asm_opt.actions.continuation import coordinates
from S5_isaOpt.test.test_drain_join import synthetic


def test_recompute_from_interleaved_parent_without_timing():
    ops = [G, H, A, B, W, L, P, Q]
    space = synthetic(ops)
    source, = variants(space, space.ids, "asm")
    names = list(requeue.variants(space, space.ids, source))
    assert any("+duplex_" in n for n in names)
    assert any("+ladder_" in n for n in names)
    for name in names:
        row = dict(family=name, order=space.ids)
        child, record = space.prove(row)
        cold = synthetic(ops)
        assert cold.prove(row) == (child, record)
        f = coordinates(space.ids, record)
        f.verify(child, cold.controls[name][2], cold.loops, cold.scopes)
        with pytest.raises(ValueError):
            list(requeue.variants(space, space.ids, name))
        p, _, loops, kw = requeue._context(cold, cold.ids, source)
        edit = deepcopy(record["requeue"])
        token = next(iter(edit.values()))
        token["parent"] = "forged"
        with pytest.raises(ValueError):
            requeue._check(cold, p, child, loops, kw, edit)
