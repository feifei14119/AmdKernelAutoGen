"""No matrix instructions. Check real WAR chains, cuts and loop scopes."""

from itertools import permutations, product

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, war_proof
from asm_opt.frontend import parse
from asm_opt.micro import anchors, carry, witness
from asm_opt.test.test_causal_war import L, U, W, check, reject, source

P = "v_add_nc_u32 v10, v4, v14"
Q = "ds_load_b32 v4, v2"
X = "v_add_nc_u32 v11, v8, v16"
WAIT = "s_waitcnt lgkmcnt(0)"


def test_rectangular_assignment_against_all_three_by_four_graphs():
    for masks in product(range(16), repeat=3):
        rows = [
            {j: (5 * i + 3 * j + mask) % 9 for j in range(4) if mask >> j & 1}
            for i, mask in enumerate(masks)
        ]
        want = min(
            (
                sum(rows[i][j] for i, j in enumerate(perm))
                for perm in permutations(range(4), 3)
                if all(j in rows[i] for i, j in enumerate(perm))
            ),
            default=None,
        )
        selected = carry.assignment(rows)
        if want is None:
            assert selected is None
        else:
            pairs = [(i, j) for j, i in enumerate(selected) if i >= 0]
            assert sorted(i for i, j in pairs) == [0, 1, 2]
            assert sum(rows[i][j] for i, j in pairs) == want


def test_successor_still_needs_its_own_full_path():
    proof = check(U, P, W, L, X, W, Q)
    assert [r["sources"] for r in proof] == [[3], [4]]
    reject(U, P, W, L, W, Q)
    reject(U, P, W, L, X, Q)
    reject(U, P, W, L, "s_cbranch_scc0 .skip", X, ".skip:", W, Q)
    reject(U, P, W, L, X, W, "ds_load_b32 v10, v2")
    # A second reader of the same word remains live.
    reject(U, P, W, L, X.replace("v8", "v4"), W, Q)


def test_carry_across_empty_entry_guard_and_backedge():
    p = parse(
        source(".L:", DRAIN, L, WAIT, P, U, DRAIN, Q, WAIT, "s_cbranch_scc0 .L", DRAIN)
    )
    ids = list(range(1, len(p.code) - 2))
    loops = [{"positions": ids}]
    kwargs = {"allowed": set(ids), "scopes": [ids]}
    assert not list(carry.variants(p, loops, **kwargs, limit=0))
    _, q, z = next(carry.variants(p, loops, **kwargs))
    assert anchors.replay(p, loops, z, **kwargs) == q
    assert not war_proof(q) and len(q.code) == len(p.code)
    assert [x.text for x in q.code[1:9]] == [P, DRAIN, L, WAIT, U, DRAIN, Q, WAIT]
    _, child, record = next(witness.variants(q, set(ids)))
    assert record["changed"] == [2, 6] and not record["inserted"]
    assert war_proof(child) == record["readers"]
    assert [
        (r["reader"], r["witnesses"][0]["successor"]) for r in record["readers"]
    ] == [(1, 5), (5, 1)]
    assert not list(carry.variants(child, loops, **kwargs))
    with pytest.raises(ValueError):
        anchors.replay(
            p, loops, z, **kwargs, extra=[Edge(3, 4, "Semantic", "closed stage")]
        )
    with pytest.raises(ValueError):
        anchors.replay(p, loops, z, allowed=set(ids), scopes=[ids[:3], ids[3:]])
    for _, v, _ in carry.variants(
        p, loops, allowed=set(ids), scopes=[ids[:3], ids[3:]]
    ):
        assert v.code[:4] == p.code[:4]


def test_sparse_chain_cannot_skip_a_trapped_operation():
    assert carry.path([2, 4, 6], {1: 3}, {1: 4}, lambda *_: True) == (0, 1)
    assert carry.path([2, 4, 6], {1: 0}, {1: 4}, lambda *_: True) == (0,)
    # If the first residual cannot cross an empty epoch, pay for a
    # successor there even if no job is otherwise trapped in it.
    assert carry.path([2, 4, 6], {1: 0}, {1: 6}, lambda a, b: a != 0 or b == 1) == (
        0,
        1,
    )


def test_restoring_queue_opportunity_does_not_move_a_release():
    p = parse(source(U, DRAIN, L, P, WAIT, X, DRAIN, Q, WAIT))
    ids = list(range(1, len(p.code) - 1))
    variants = {
        t: q
        for t, q, _ in carry.variants(
            p, [{"positions": ids}], allowed=set(ids), scopes=[ids]
        )
    }
    assert [x.text for x in variants["carry_all"].code[1:-1]] == [
        U,
        P,
        DRAIN,
        L,
        WAIT,
        X,
        DRAIN,
        Q,
        WAIT,
    ]
    assert [x.text for x in variants["carry_all_lead"].code[1:-1]] == [
        U,
        P,
        DRAIN,
        L,
        X,
        WAIT,
        DRAIN,
        Q,
        WAIT,
    ]


def test_preserve_lead():
    def variants(*ops):
        p = parse(source(*ops))
        ids = list(range(1, len(p.code) - 1))
        return list(
            carry.variants(
                p,
                [{"positions": ids}],
                allowed=set(ids),
                scopes=[ids],
                preserve_lead=True,
            )
        )

    tag, q, _ = variants(P, U, DRAIN, L, X, WAIT, DRAIN, Q, WAIT)[0]
    assert tag == "carry_hold"
    assert [x.text for x in q.code[1:-1]] == [U, P, DRAIN, L, X, WAIT, DRAIN, Q, WAIT]
    assert not variants(U, DRAIN, L, P, WAIT, X, DRAIN, Q, WAIT)
