from asm_opt.actions import release_slot
from asm_opt.actions.continuation import coordinates
from S5_isaOpt.test.test_barrier_slot_parent import fixture


def test_frozen_barrier_and_scope():
    sp = fixture()
    sp.cfg.update(release_slot=True)
    source = "fixture@parent"
    rows = list(release_slot.variants(sp, sp.ids, source))
    assert rows
    guards = {x.id for x in sp.program.code if x.op == "s_waitcnt_depctr"}
    assert any(sp.controls[t][1]["release_slot"]["order"].index(7) < 5 for t in rows)
    for tag in rows:
        trial = dict(family=tag, order=sp.ids)
        q, proof = sp.prove(trial)
        cold = fixture()
        cold.cfg.update(release_slot=True)
        assert cold.prove(trial) == (q, proof)
        frame = coordinates(sp.ids, proof)
        frame.verify(q, sp.controls[tag][2], sp.loops, sp.scopes)
        assert [x for x in frame.source if x not in guards] == [i for i in sp.ids if i not in guards]
