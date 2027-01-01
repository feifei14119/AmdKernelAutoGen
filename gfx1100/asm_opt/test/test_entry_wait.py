"""Entry queues after barriers, path merges and backedges without matrix ops."""

from copy import deepcopy
import json
import pytest
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, war_proof
from asm_opt.micro import entry_wait as ew
from asm_opt.test.test_duplex import case, A, B, C, UA, UB, UC, T, L, V
from asm_opt.test.test_edge_lead import F, loop
from asm_opt.test.test_causal_war import U, V as NEXT, W, L as LOAD
from asm_opt.test.test_local_release import sample


def test_split_reuse_and_cold():
    p, paths, kw = sample(B, C, "s_barrier", L, UB, UC, F)
    model = loop()[2]
    reused, split = ew.variants(p, paths, model, **kw)
    assert reused[2]["gain"] == 1 and not reused[2]["sites"]
    assert [x.text for x in reused[1].code[4:-1]] == [F, L, UB, UC]
    _, q, edit, child_paths = split
    assert edit["gain"] == 2 and edit["sites"] == [4]
    assert [x.text for x in q.code[4:-1]] == [F, "s_waitcnt lgkmcnt(1)", UB, L, UC]
    child, (mid, neutral, actual) = ew.replay(
        p, paths, model, json.loads(json.dumps(edit)), **kw
    )
    assert (
        child == q and actual == child_paths and len(neutral.code) == len(mid.code) + 1
    )
    for key in edit:
        with pytest.raises(ValueError):
            ew.replay(p, paths, model, edit | {key: None}, **kw)
    bad = deepcopy(edit)
    bad["schedule"]["duplex"]["order"].reverse()
    with pytest.raises(ValueError):
        ew.replay(p, paths, model, bad, **kw)
    for change in (
        dict(scopes=[[1, 2, 3, 4, 5, 6], [7]]),
        dict(allowed=set(range(1, 7))),
        dict(extra=[Edge(5, 7, "Semantic", "hard")]),
        dict(extra=[Edge(4, 7, "Semantic", "hard")]),
    ):
        with pytest.raises(ValueError):
            ew.replay(p, paths, model, edit, **(kw | change))


def test_mixed_queues_and_hard_cuts():
    model = loop()[2]
    p, l, kw = sample(A, B, "s_barrier", T, UA, UB, F)
    rows = list(ew.variants(p, l, model, **kw, limit=6))
    assert [[x.text for x in q.code[4:-1]] for _, q, z, _ in rows if z["sites"]] == [
        [F, V, UA, L, UB],
        [F, L, UB, V, UA],
    ]
    for ops in [
        (A, V, UA, "s_barrier", F),
        (A, "s_barrier", V, UA, "s_branch .Lend2", ".Lend2:", F),
        (A, "s_barrier", V, UA, W.replace("(1)", "(2)"), F),
        (A, "s_barrier", V, UA, F.replace("v14", "v71")),
    ]:
        p, l, kw = sample(*ops)
        assert not list(ew.variants(p, l, model, **kw))
    assert not list(ew.variants(p, l, None, **kw))
    assert not list(ew.variants(p, l, model, **kw, limit=0))


def test_d1_revalidated():
    p, l, kw = sample(U, NEXT, W, LOAD, "s_barrier", L, UC, F)
    _, q, z, _ = next(ew.variants(p, l, loop()[2], **kw))
    assert war_proof(p) == war_proof(q) and war_proof(q)
    assert z["gain"] == 1 and [x.text for x in q.code[6:-1]] == [F, L, UC]


def test_backedge_exit_and_branch_merge():
    _, l, model, kw = loop()
    p, _ = case(".Lhead:", V, UA, F, DRAIN, A, "s_cbranch_scc1 .Lhead", V, UA)
    _, q, z, _ = next(ew.variants(p, l, model, **kw))
    assert [x.text for x in q.code[1:4]] == [F, V, UA]
    assert [x.text for x in q.code[5:]] == [x.text for x in p.code[5:]]
    p, l, kw = sample(A, "s_cbranch_scc1 .Ljoin", B, ".Ljoin:", T, UA, F)
    _, q, z, _ = next(ew.variants(p, l, model, **kw))
    assert [x.text for x in q.code[1:-1]] == [
        A,
        "s_cbranch_scc1 .Ljoin",
        B,
        F,
        V,
        UA,
        L,
    ]
    assert q.labels[".Ljoin"] == 4


def test_unmodified_wait_debt_blocks_a_local_win():
    model = loop()[2]
    prefix = (A, "s_barrier", V, UA, F, B, "s_barrier")
    p, l, kw = sample(*prefix, L, F)
    assert not list(ew.variants(p, l, model, **kw))
    p, l, kw = sample(*prefix, F, L)
    _, q, z, _ = next(ew.variants(p, l, model, **kw))
    assert z["gain"] == 1 and [x.text for x in q.code[6:]] == [
        x.text for x in p.code[6:]
    ]
