import pytest
from asm_opt.test.test_duplex import A, B, C, UA, UB, UC, T
from asm_opt.actions.continuation import coordinates
from S5_isaOpt.test.test_drain_join import synthetic
from asm_opt.actions import demand_wait as dw


def test_proven_parent_and_cold_frame():
    s = synthetic([A, B, C, T, UB, UA, UC])
    s.cfg["demand_wait"] = True
    proposals = list(dw.proposals(s, [], dict(rejected=[])))
    assert proposals
    for name, order, parent in proposals:
        assert parent == s.base["id"]
        row = dict(family=name, order=order)
        q, z = s.prove(row)
        paths = s.controls[name][2]
        frame = coordinates(order, z)
        frame.verify(q, paths, s.loops, s.scopes)
        assert frame.source.count(None) == len(z["demand_wait"]["sites"])
        s.controls.clear()
        assert s.prove(row) == (q, z)
        with pytest.raises(ValueError):
            list(dw.variants(s, order, name))
    s.cfg["demand_wait"] = False
    s.controls.clear()
    with pytest.raises(ValueError):
        s.prove(row)
