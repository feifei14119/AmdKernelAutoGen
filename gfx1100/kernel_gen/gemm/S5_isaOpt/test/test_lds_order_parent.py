"""Operator proof, PC permutation, completion projection and replay."""

import pytest
from asm_opt.analysis import dependencies
from asm_opt_plugin import transforms
from asm_opt_plugin.fragments import guarded_edges
from asm_opt_plugin.test.test_lds_alias import example
from gpu_sim.profile import load
from asm_opt.actions import lds_order
from asm_opt.actions.continuation import coordinates


def fixture(offset=1024):
    s, _ = example(offset=offset, first="s_waitcnt vmcnt(0) lgkmcnt(0)")
    s.transforms = transforms
    s.cfg = dict(lds_order=True, wait_level=2)
    s.ids = list(range(len(s.program.code)))
    s.base = dict(id="root", family="asm", order=s.ids)
    s.allowed = set(s.scopes[0])
    s.controls = {}
    s.model = load()
    s.graph = dict(edges=list(guarded_edges(s.program, dependencies(s.program), s.scopes[0])))
    s.prove = lambda row: (s.program, {}) if row == s.base or row["family"] == "asm" else s.controls[row["family"]][:2]
    return s


def test_inversions_require_recreated_whole_group_certificate():
    sp = fixture()
    rows = list(lds_order.proposals(sp, [], {"rejected": []}))
    assert {tag.startswith("lds_order+overlap_") for tag, _, _ in rows} == {False, True}
    for tag, order, key in rows:
        assert key == "root"
        q, proof, paths = sp.controls[tag]
        frame = coordinates(order, proof)
        frame.verify(q, paths, sp.loops, sp.scopes)
        expected = ["ds:R", "ds:W"]
        if tag.startswith("lds_order+overlap_"):
            assert proof["lds_order"]["motion"] is None
            assert proof["lds_order"]["queue"] is not None
            expected.reverse()
        assert [x.memory for x in q.code if x.memory] == expected
        with pytest.raises(ValueError):
            list(lds_order.variants(sp, order, tag))
        cold = fixture()
        assert tag in list(lds_order.variants(cold, cold.ids, "asm"))
        assert cold.controls[tag] == sp.controls[tag]
    other = fixture(512)
    assert not list(lds_order.proposals(other, [], {"rejected": []}))
