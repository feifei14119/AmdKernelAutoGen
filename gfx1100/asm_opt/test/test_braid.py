"""Two projected asynchronous queues, no matrix or operator assumptions."""

from itertools import combinations

import pytest

from asm_opt.core import Edge, digest
from asm_opt.depctr import DRAIN
from asm_opt.micro import braid as m
from asm_opt.test.test_duplex import UA, UB, A, B, C, L, S, T, V, case


def setup(*ops):
    p, l = case(*ops)
    ids = l[0]["positions"]
    return p, l, {"allowed": set(ids), "scopes": [ids]}


def edit(p, *order):
    return {
        "parent": digest(p.source),
        "order": [0, *order, *range(len(order) + 1, len(p.code))],
    }


def test_merge_across_opposite_wait_and_ds_store():
    p, l, kw = setup(A, V, S, B, C, L)
    label, q, z = next(m.variants(p, l, **kw))
    assert label == "spread" and q == m.replay(p, l, z, **kw)
    old = m.projections(p.code, range(len(p.code)))
    new = m.projections(p.code, z["order"])
    assert old[:2] == new[:2] and old[2] != new[2]
    assert q.code[1].text == S and q.code[2].text == A
    with pytest.raises(ValueError, match="operator edge"):
        m.replay(p, l, z, extra=[Edge(1, 3, "Semantic", "forced")], **kw)
    with pytest.raises(ValueError, match="scope"):
        m.replay(p, l, z, allowed=kw["allowed"], scopes=[[1, 2], [3, 4, 5, 6]])
    with pytest.raises(ValueError):
        m.replay(p, l, z, allowed=kw["allowed"] - {1}, scopes=kw["scopes"])
    with pytest.raises(ValueError):
        m.replay(p, l, dict(z, parent="stale"), **kw)
    assert not list(m.variants(p, l, limit=0, **kw))


def test_prohibit_own_wait_crossing_and_same_counter_inversions():
    p, l, kw = setup(A, V, B, C, L)
    for order in [(3, 2, 1, 4, 5), (4, 1, 2, 3, 5), (1, 3, 2, 4, 5), (3, 1, 5, 4, 2)]:
        with pytest.raises(ValueError, match="merge"):
            m.replay(p, l, edit(p, *order), **kw)
    p, l, kw = setup(A, B, C, V, L)
    with pytest.raises(ValueError):
        m.replay(p, l + [{"positions": [1, 3]}], edit(p, 2, 1, 3), **kw)


@pytest.mark.parametrize(
    "op",
    [
        "ds_store_b32 v51, v1",
        "ds_load_b32 v1, v51",
        "ds_load_b32 v50, v51",
        "ds_load_b32 v2, v1",
    ],
)
def test_address_and_transfer_dependence(op):
    p, l, kw = setup(A, V, op, L)
    with pytest.raises(ValueError, match="register drift"):
        m.replay(p, l, edit(p, 3, 1, 2), **kw)


def test_pending_dest_and_previous_store_protected():
    p, l, kw = setup(A, B, UA, V, L)
    with pytest.raises(ValueError, match="pending transfer return"):
        m.replay(p, l, edit(p, 2, 1), **kw)
    # The original VM request releases the preceding DS store source.
    # After inversion both DS requests are adjacent and the second
    # overwrites a source still held by the first.
    p, l, kw = setup(S, A, "ds_load_b32 v41, v52", L, V)
    with pytest.raises(ValueError, match="pending request source|unreleased LDS"):
        m.replay(p, l, edit(p, 2, 1), **kw)


def test_partial_wait_and_backedge():
    v2 = A.replace("v1,", "v15,")
    p, l, kw = setup(
        ".again:",
        A,
        v2,
        V.replace("(0)", "(1)"),
        B,
        UA,
        L,
        V,
        DRAIN,
        "s_cbranch_scc0 .again",
    )
    assert m.replay(p, l, edit(p, 1, 4, 2, 3), **kw)
    p, l, kw = setup(
        ".again:",
        v2,
        A,
        V.replace("(0)", "(1)"),
        B,
        UA,
        L,
        V,
        DRAIN,
        "s_cbranch_scc0 .again",
    )
    with pytest.raises(ValueError, match="pending transfer return"):
        m.replay(p, l, edit(p, 1, 4, 2, 3), **kw)


@pytest.mark.parametrize(
    "boundary", [T, "s_barrier", ".cut:", "s_load_b32 s12, s[6:7], 0"]
)
def test_sync_opaque_and_mixed_wait_are_cuts(boundary):
    p, l, kw = setup(A, boundary, B, V, L)
    j = next(x.id for x in p.code if x.text == B)
    with pytest.raises(ValueError):
        m.replay(p, l, edit(p, j, *range(2, j), 1), **kw)


def test_local_lead_matches_exhaustive_stable_merges():
    p, _, _ = setup(B, C, A, V, L, UB, UA)
    s = range(1, 6)
    domain = m._domain(p.code, s, {}, m._hazards(p))
    slots, lanes, *_, weights = domain
    scores = []
    for left in combinations(slots, len(lanes[0])):
        it = iter(lanes[0]), iter(lanes[1])
        row = [next(it[i not in left]) for i in slots]
        if row.index(4) > row.index(5):
            continue
        scores.append(sum(weights[i] * (j - i) for j, i in zip(slots, row)))
    best = m._plan(p.code, domain, False)
    assert sum(weights[i] * (j - i) for j, i in best.items()) == max(scores)
