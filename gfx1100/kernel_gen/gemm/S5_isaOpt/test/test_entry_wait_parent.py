import pytest
from asm_opt.test.test_duplex import A, B, C, T, UA, UB, UC
from asm_opt.test.test_edge_lead import F
from asm_opt.actions import entry_wait as rt
from asm_opt.actions.continuation import coordinates
from S5_isaOpt.test.test_drain_join import synthetic


def fixture():
    sp = synthetic([A, B, C, "s_barrier", T, UA, UB, UC, F])
    sp.cfg["entry_wait"] = True
    sp.controls["fixture@parent"] = sp.program, {"order": sp.ids}, sp.loops
    return sp


def test_parent_replacement_and_cold_replay():
    sp = fixture()
    row = dict(
        family="fixture@parent", id="parent", order=sp.ids, confirmed=True, cycles=1
    )
    stats = {"rejected": []}
    assert not list(rt.proposals(sp, [row | dict(confirmed=False)], stats))
    reuse, split = rt.proposals(sp, [row], stats)
    assert reuse[0].startswith("entry_wait+even_reuse+")
    tag, order, key = split
    assert key == "parent" and not stats["rejected"]
    trial = dict(family=tag, order=order)
    q, z = sp.prove(trial)
    frame = coordinates(order, z)
    assert frame.source.count(None) == len(z["entry_wait"]["sites"]) > 0
    frame.verify(q, sp.controls[tag][2], sp.loops, sp.scopes)
    assert fixture().prove(trial) == (q, z)
    with pytest.raises(ValueError):
        list(rt.variants(sp, order, tag))
    cold = fixture()
    cold.cfg["entry_wait"] = False
    with pytest.raises(ValueError):
        cold.prove(trial)
