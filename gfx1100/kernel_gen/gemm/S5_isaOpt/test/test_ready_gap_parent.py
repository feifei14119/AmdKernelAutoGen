import pytest
from asm_opt.test.test_duplex import A, V, UA
from asm_opt.test.test_edge_lead import F
from asm_opt.actions import ready_gap as rt
from asm_opt.actions.continuation import coordinates
from S5_isaOpt.test.test_drain_join import synthetic


def fixture():
    s = synthetic([A, "s_barrier", V, UA, F, "v_xor_b32 v26, v21, v17"])
    s.cfg["ready_gap"] = True
    s.controls["fixture@parent"] = s.program, {"order": s.ids}, s.loops
    return s


def test_registered_parent_and_replay():
    sp = fixture()
    row = dict(
        family="fixture@parent", id="parent", order=sp.ids, confirmed=True, cycles=1
    )
    stats = {"rejected": []}
    tag, order, key = next(rt.proposals(sp, [row], stats))
    assert key == "parent" and not stats["rejected"]
    trial = dict(family=tag, order=order)
    q, z = sp.prove(trial)
    frame = coordinates(order, z)
    assert list(frame.source) == z["ready_gap"]["order"]
    frame.verify(q, sp.controls[tag][2], sp.loops, sp.scopes)
    assert fixture().prove(trial) == (q, z)
    with pytest.raises(ValueError):
        list(rt.variants(sp, order, tag))
    cold = fixture()
    cold.cfg["ready_gap"] = False
    with pytest.raises(ValueError):
        cold.prove(trial)
