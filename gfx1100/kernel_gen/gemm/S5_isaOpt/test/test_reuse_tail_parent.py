"""Cold replay in current physical coordinates."""

import pytest
from asm_opt.actions import reuse_tail as rt
from asm_opt.actions.continuation import coordinates
from S5_isaOpt.test.test_drain_join import synthetic

from asm_opt.depctr import DRAIN
from asm_opt.test.test_duplex import UA, A, V
from asm_opt.test.test_edge_lead import F


def fixture():
    sp = synthetic([F, UA, DRAIN, A, V])
    sp.scopes = [list(range(2, 8)), [8, 9]]
    sp.cfg["reuse_tail"] = True
    sp.controls["fixture@parent"] = sp.program, {"order": sp.ids}, sp.loops
    return sp


def test_reuse_parent():
    sp = fixture()
    source = "fixture@parent"
    row = {
        "family": source,
        "id": "parent",
        "order": sp.ids,
        "confirmed": True,
        "cycles": 1,
    }
    stats = {"rejected": []}
    tag, order, key = next(rt.proposals(sp, [row], stats))
    assert key == "parent" and not stats["rejected"]
    trial = {"family": tag, "order": order}
    q, z = sp.prove(trial)
    f = coordinates(order, z)
    assert list(f.source) == z["reuse_tail"]["order"]
    f.verify(q, sp.controls[tag][2], sp.loops, sp.scopes)
    cold = fixture()
    assert cold.prove(trial) == (q, z)
    with pytest.raises(ValueError):
        list(rt.variants(sp, order, tag))
    cold.cfg["reuse_tail"] = False
    with pytest.raises(ValueError):
        list(rt.variants(cold, order, source))
