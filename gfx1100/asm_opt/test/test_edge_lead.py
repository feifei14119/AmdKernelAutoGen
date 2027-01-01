"""Shortest FIFO waits and live-word consumers on non-matrix CFGs."""

from copy import deepcopy
import json
import pytest
from gpu_sim.fast import Model
from gpu_sim.profile import load
from asm_opt.core import Edge
from asm_opt.micro import edge_lead as edge
from asm_opt.test.test_duplex import case, A, B, C, V, L, UA, UB, UC, DRAIN

F = "v_xor_b32 v13, v14, v15"
BACK = "s_cbranch_scc1 .Lhead"


def loop():
    p, _ = case(".Lhead:", V, UA, DRAIN, F, A, BACK, V, UA)
    l = [dict(positions=list(range(1, 7)), period=1)]
    kw = dict(allowed=set(range(1, 7)), scopes=[list(range(1, 7))])
    return p, l, Model(load(), cache="DRAM"), kw


def test_backedge_exit_and_replay():
    p, l, model, kw = loop()
    assert edge.audit(p, l, kw["scopes"]) == {
        (5, 7, 3, "wait"): 0,
        (5, 8, 3, "use"): 0,
        (5, 1, 2, "wait"): 0,
        (5, 2, 2, "use"): 0,
    }
    ((_, q, z),) = edge.variants(p, l, model, **kw)
    assert q.code[4].text == A and q.code[5].text == F
    assert set(edge.audit(q, l, kw["scopes"]).values()) == {1}
    assert edge.replay(p, l, model, json.loads(json.dumps(z)), **kw) == q
    for key in ("motion", "improved", "parent"):
        bad = deepcopy(z)
        bad[key] = None
        with pytest.raises(ValueError):
            edge.replay(p, l, model, bad, **kw)
    for opt in [
        dict(extra=[Edge(4, 5, "Semantic", "hard")]),
        dict(scopes=[[1, 2, 3, 4], [5, 6]]),
        dict(allowed={4}),
    ]:
        assert not list(edge.variants(p, l, model, **(kw | opt)))
        with pytest.raises(ValueError):
            edge.replay(p, l, model, z, **(kw | opt))


def test_threshold_different_counters_and_overwritten_word():
    p, l = case(
        B,
        A,
        "s_waitcnt lgkmcnt(1)",
        C,
        "s_waitcnt lgkmcnt(1)",
        UB,
        V,
        UA,
        L,
        "v_mov_b32 v3, 0",
        UC,
        "v_mov_b32 v70, v4",
    )
    a = edge.audit(p, l, [])
    assert a[(1, 5, 0, "wait")] == a[(1, 6, 0, "use")] == 0
    assert a[(2, 7, 0, "wait")] == a[(2, 8, 0, "use")] == 1
    assert a[(4, 9, 0, "wait")] == 2 and a[(4, 12, 0, "use")] == 4
    assert (4, 11, 0, "use") not in a


def test_join_and_split_wait():
    p, l = case(
        A,
        "s_cbranch_scc1 .Llater",
        V,
        F,
        "s_branch .Ljoin",
        ".Llater:",
        V,
        ".Ljoin:",
        UA,
    )
    assert edge.audit(p, l, []) == {
        (1, 3, 0, "wait"): 0,
        (1, 6, 0, "wait"): 0,
        (1, 7, 0, "use"): 0,
    }


def test_step_local_scalar_address_chain():
    p, l = case(F, "s_add_u32 s2, s2, 16", A, V, UA)
    kw = dict(allowed=set(range(1, 6)), scopes=[[1, 2, 3], [4, 5]])
    model = Model(load(), cache="DRAM")
    _, q, z = next(edge.variants(p, l, model, **kw))
    assert z["motion"]["depctr"]["merged_order"] == [0, 2, 3, 1, 4, 5, 6, 7]
    assert q.code[2].text == A
    assert not list(edge.variants(p, l, None, **kw))
    with pytest.raises(ValueError):
        edge.audit(p, l, [[1, 2], [2, 3]])
