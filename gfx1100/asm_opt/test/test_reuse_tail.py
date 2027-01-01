"""Step-local old-reader scheduling, including a proven scalar-width D1."""

import json

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import war_proof
from asm_opt.micro import edge_lead
from asm_opt.micro import reuse_tail as rt
from asm_opt.test.test_causal_war import L, U, V, W
from asm_opt.test.test_edge_lead import BACK, F
from asm_opt.test.test_va_window import WAIT, case
from gpu_sim.fast import Model
from gpu_sim.profile import load


def test_partial_guard_witness_and_hostile_replay():
    p, l, k = case(F, U, V, W, L, WAIT)
    k["scopes"] = [[1, 2, 3, 4, 5], [6]]
    m = Model(load(), cache="DRAM")
    assert not list(edge_lead.variants(p, l, m, **k))
    _, q, z = next(rt.variants(p, l, m, **k))
    assert [x.text for x in q.code[1:7]] == [U, V, W, L, F, WAIT]
    assert [x[:-1] for x in z["gains"]] == [[5, 6, 1, 0, 1]]
    assert war_proof(q)[0]["witnesses"] == [
        {"consumer": 2, "wait": 3, "overwrite": 4, "sources": [3]}
    ]
    assert rt.replay(p, l, m, json.loads(json.dumps(z)), **k) == q
    for edit in [
        dict(z, gains=[]),
        dict(z, parent="stale"),
        dict(z, order=[0, 2, 4, 5, 3, 1, 6, 7]),
        dict(z, order=[0, 3, 2, 4, 5, 1, 6, 7]),
        dict(z, order=[0, 2, 3, 5, 4, 1, 6, 7]),
        dict(z, order=[0, 2, 3, 4, 5, 6, 1, 7]),
    ]:
        with pytest.raises(ValueError):
            rt.replay(p, l, m, edit, **k)
    for overrides in [
        {"extra": [Edge(1, 2, "Semantic", "required")]},
        {"allowed": {2, 3, 4, 5, 6}},
        {"scopes": [[1], [2, 3, 4, 5], [6]]},
    ]:
        assert not list(rt.variants(p, l, m, **(k | overrides)))
        with pytest.raises(ValueError):
            rt.replay(p, l, m, z, **(k | overrides))


def test_loop_and_exit_paths():
    p, l, k = case(".Lhead:", WAIT, F, U, V, W, L, BACK, WAIT)
    k["scopes"] = [list(range(1, 8))]
    l = [{"positions": k["scopes"][0], "period": 1}]
    m = Model(load(), cache="DRAM")
    _, q, z = next(rt.variants(p, l, m, **k))
    assert [x[:-1] for x in z["gains"]] == [[6, 1, 2, 0, 1]]
    assert q.code[7] == p.code[7] and q.code[8] == p.code[8]
    assert rt.replay(p, l, m, z, **k) == q


@pytest.mark.parametrize(
    "cut",
    [WAIT, "s_barrier", "s_waitcnt vmcnt(0)", "s_waitcnt_depctr depctr_va_vdst(2)"],
)
def test_no_crossing(cut):
    p, l, k = case(F, cut, U, V, W, L, WAIT)
    k["scopes"] = [list(range(1, 7)), [7]]
    assert not list(rt.variants(p, l, Model(load(), cache="DRAM"), **k))
