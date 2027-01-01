"""Recoloring on concrete, partially released parents without matrix ISA."""

from copy import deepcopy

import pytest

from asm_opt.depctr import DRAIN, war_proof
from asm_opt.frontend import _expand_program, parse
from asm_opt.micro import repaint
from asm_opt.test.test_causal_war import L, U, V, W, source

WAIT = "s_waitcnt lgkmcnt(0)"


def case(threshold=W):
    p = parse(
        source(U, V, W, L, WAIT, U, DRAIN, L, WAIT, threshold, U, V, W, L, WAIT, U)
    )
    ids = list(range(1, len(p.code) - 1))
    return p, [{"positions": ids}], {"allowed": set(ids), "scopes": [ids]}


@pytest.mark.parametrize("threshold", [W, DRAIN.replace("(0)", "(4)")])
def test_recompute_old_witness_on_reused_color(threshold):
    p, loops, kw = case(threshold)
    _, q, z = next(repaint.variants(p, loops, **kw))
    assert [x.op for x in q.code] == [x.op for x in p.code]
    assert q.labels == p.labels and q.boundaries == p.boundaries
    assert all(
        x.text == y.text
        for x, y in zip(p.code, q.code)
        if x.op.startswith("s_") and x.text != DRAIN
    )
    assert z["depctr"] == {"moves": {}, "limits": {"7": W}}
    assert q.code[7].text == W
    assert z["readers"] == war_proof(q)
    assert [r["reader"] for r in z["readers"]] == [1, 11]
    assert z["readers"] != war_proof(p)
    runs = z["allocation"]["batch"]
    assert runs[0]["sites"] == [8, 11] and runs[1]["sites"] == [14, 16]
    assert repaint.replay(p, loops, runs, [7], **kw) == (q, z)
    for i in [3, 10, 13]:
        with pytest.raises(ValueError, match="unauthorized"):
            repaint.replay(p, loops, runs, [i], **kw)
    with pytest.raises(ValueError, match="unproved"):
        repaint.replay(
            p,
            loops,
            runs,
            [7],
            allowed=kw["allowed"],
            scopes=[range(1, 10), range(10, 17)],
        )
    bad = deepcopy(runs)
    bad[0]["target"] = 9
    with pytest.raises(ValueError):
        repaint.replay(p, loops, bad, [7], **kw)


def test_repaint_never_repairs_an_invalid_parent():
    p, loops, kw = case()
    assert not list(repaint.variants(p, loops, limit=0, **kw))
    assert not list(repaint.variants(p, loops, max_visits=0, **kw))
    assert not list(
        repaint.variants(p, loops, allowed=kw["allowed"] - {7}, scopes=kw["scopes"])
    )
    _, _, z = next(repaint.variants(p, loops, **kw))
    broken = _expand_program(p.source.replace(V, "v_xor_b32 v8, v2, v5", 1))
    with pytest.raises(ValueError, match="va_vdst"):
        repaint.replay(broken, loops, z["allocation"]["batch"], [7], **kw)
