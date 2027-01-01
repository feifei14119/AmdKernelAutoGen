from copy import deepcopy
import pytest
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, validate
from asm_opt.frontend import parse
from asm_opt.micro import relay, anchors, witness
from asm_opt.test.test_causal_war import U, V, L, source


def example():
    p = parse(
        source(
            U,
            U.replace("v9", "v10").replace("v3", "v4"),
            V,
            V.replace("v9", "v10").replace("v8", "v11"),
            DRAIN,
            L,
            L.replace("v3", "v4"),
            "s_waitcnt lgkmcnt(0)",
        )
    )
    active = list(range(1, len(p.code) - 1))
    return (
        p,
        [dict(positions=active)],
        dict(allowed=set(active), scopes=[active], extra=()),
    )


def test_relay_independent_sources():
    p, loops, kw = example()
    rows = list(relay.variants(p, loops, **kw))
    assert rows
    assert any(r["guards"] for _, _, r in rows)
    for _, child, edit in rows:
        assert anchors.replay(p, loops, edit, **kw) == child
        validate(child, mandatory=True)
        assert list(witness.variants(child, range(1, len(child.code) - 1)))
        wrong = deepcopy(edit)
        wrong["guards"] = [1]
        with pytest.raises(ValueError, match="wrong CFG release"):
            anchors.replay(p, loops, wrong, **kw)


def test_semantic_edge_and_scope_retained():
    p, loops, kw = example()
    for _, child, edit in relay.variants(p, loops, **kw):
        order = edit["depctr"]["merged_order"]
        i, j = next(
            (i, j)
            for j in order
            for i in order
            if i < j and order.index(i) > order.index(j)
        )
        with pytest.raises(ValueError, match="operator edge"):
            anchors.replay(
                p, loops, edit, **dict(kw, extra=(Edge(i, j, "Semantic", "must"),))
            )
        with pytest.raises(ValueError):
            anchors.replay(p, loops, edit, **dict(kw, allowed=kw["allowed"] - {i}))
