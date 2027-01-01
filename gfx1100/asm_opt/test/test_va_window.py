"""Existing count-one and zero guards move without reordering any payload."""

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, war_proof
from asm_opt.frontend import parse
from asm_opt.micro import va_window as va
from asm_opt.test.test_causal_war import L, U, V, W, source

S = "s_add_u32 s7, s8, s9"
Q = "ds_load_b32 v12, v2"
WAIT = "s_waitcnt lgkmcnt(0)"


def case(*ops):
    p = parse(source(*ops))
    ids = list(range(1, len(p.code) - 1))
    return p, [{"positions": ids}], {"allowed": set(ids), "scopes": [ids]}


@pytest.mark.parametrize("guard", [W, DRAIN])
def test_shift_to_first_covered_word(guard):
    p, loops, kw = case(U, V, guard, S, Q, WAIT, L)
    tag, q, edit = next(va.variants(p, loops, **kw))
    assert tag == "late" and q.code[6].text == guard
    assert [x.text for x in q.code[1:8]] == [U, V, S, Q, WAIT, guard, L]
    assert va.replay(p, loops, edit, **kw) == q
    if guard == W:
        assert war_proof(q)[0]["witnesses"][0]["wait"] == 6
    with pytest.raises(ValueError, match="semantic"):
        va.replay(p, loops, edit, **kw, extra=[Edge(3, 4, "Semantic", "immutable")])
    with pytest.raises(ValueError, match="scope"):
        va.replay(
            p, loops, edit, allowed=kw["allowed"], scopes=[range(1, 5), range(5, 8)]
        )
    with pytest.raises(ValueError):
        va.replay(p, loops, dict(edit, parent="stale"), **kw)
    for pair in [(4, 5), (6, 7)]:
        ids = edit["order"].copy()
        i, j = pair
        ids[i], ids[j] = ids[j], ids[i]
        with pytest.raises(ValueError):
            va.replay(p, loops, dict(edit, order=ids), **kw)


def test_adjacent_guards_keep_thresholds_and_count():
    p, loops, kw = case(U, W, V, W, L)
    tag, q, z = next(va.variants(p, loops, **kw))
    assert tag == "fold"
    assert [x.text for x in q.code[1:6]] == [U, V, W, W, L]
    assert len(p.code) == len(q.code)
    assert va.replay(p, loops, z, **kw) == q


def test_refuse_opaque_and_cross_path_edits():
    for fence in ["s_barrier", W.replace("(1)", "(4)"), ".cut:"]:
        p, loops, kw = case(U, V, W, fence, S, L)
        assert not list(va.variants(p, loops, **kw))
    p, loops, kw = case(U, V, W, S, L)
    assert not list(va.variants(p, loops, **kw, limit=0))
    assert not list(va.variants(p, loops, allowed={1, 2, 3, 5}, scopes=kw["scopes"]))
    assert not list(va.variants(p, loops + [{"positions": [1, 2, 3, 5]}], **kw))
    assert not list(
        va.variants(p, loops, **kw, extra=[Edge(3, 4, "Semantic", "fixed")])
    )
