"""Stable minimax and independent non-matrix CFG replay."""

from copy import deepcopy
import itertools
import json
import pytest
from asm_opt.core import Edge
from asm_opt.micro import gap_cover as gap
from asm_opt.test.test_duplex import A, B, V, L, UA, UB, case
from asm_opt.test.test_edge_lead import F, loop


def test_shared_prefix_bounds_match_exhaustive():
    # Same static variables appear at two loop turns, and on a short exit.
    # Exhaustively test all increasing prefix assignments for small boxes.
    for k in range(1, 5):
        for n in range(1, 4):
            orders = list(itertools.combinations_with_replacement(range(n + 1), k))
            for base in orders:
                slots = {i: (-b, n - b, b) for i, b in enumerate(base)}
                arcs = [(i, i + 1, base[i] - base[i + 1]) for i in range(k - 1)]

                def rows(order):
                    a = list(enumerate(order))
                    return [(a + [(i, b + n) for i, b in a], 2 * n), (a[:2], 0)]

                original = rows(base)
                for h in range(k + 1):
                    allowed = [o for o in orders if gap._peak(rows(o)) <= h]
                    constraints = arcs + list(gap._windows(original, h))
                    solution = gap._lower(
                        slots, constraints, gap.lead_cut._Budget(None)
                    )
                    assert bool(allowed) == (solution is not None)
                    if allowed:
                        assert tuple(solution[i] + base[i] for i in range(k)) in allowed


def test_fills_head_and_two_adjacent_wait_intervals():
    p, l = case(
        A,
        B,
        V,
        L,
        "s_barrier",
        F,
        "v_add_f32 v15, v16, v17",
        "v_xor_b32 v26, v22, v13",
        UA,
        UB,
    )
    kw = dict(allowed=set(l[0]["positions"]), scopes=[l[0]["positions"]])
    model = loop()[2]
    ((mode, q, z),) = gap.variants(p, l, model, **kw)
    assert mode == "strict" and z["loss"] == 0
    assert z["before"] == [5, 3] and z["after"] == [2, 1]
    assert z["motion"]["depctr"]["merged_order"][1:11] == [
        1,
        2,
        6,
        3,
        7,
        4,
        8,
        5,
        9,
        10,
    ]
    assert q == gap.replay(p, l, model, json.loads(json.dumps(z)), **kw)
    for cfg in [
        dict(scopes=[[1, 2, 3, 4, 5], [6, 7, 8, 9, 10]]),
        dict(extra=[Edge(3, 6, "Semantic", "mandatory")]),
    ]:
        with pytest.raises(ValueError):
            gap.replay(p, l, model, z, **(kw | cfg))
    for k in ["slack", "motion", "after", "loss", "parent"]:
        bad = deepcopy(z)
        bad[k] = None
        with pytest.raises(ValueError):
            gap.replay(p, l, model, bad, **kw)


def test_backedge_wrap_and_disabled_paths():
    p, l, m, kw = loop()
    ((_, _, z),) = gap.variants(p, l, m, **kw)
    assert z["before"] == [3, 1] and z["after"] == [2, 1]
    assert not list(gap.variants(p, l, None, **kw))
    assert not list(gap.variants(p, l, m, **kw, limit=0))
    assert not list(
        gap.variants(p, l, m, extra=[Edge(4, 5, "Semantic", "mandatory")], **kw)
    )
    bad = deepcopy(z)
    seq = bad["motion"]["depctr"]["merged_order"]
    seq[2], seq[5] = seq[5], seq[2]
    with pytest.raises(ValueError):
        gap.replay(p, l, m, bad, **kw)


def test_only_active_wait_can_lose_one_opportunity():
    for n in range(5):
        assert gap._target(3, n, "use", {3: 2}, 1) == min(n, 2)
        assert gap._target(3, n, "wait", {3: 2}, 1) == min(n, 1)
        assert gap._target(3, n, "wait", {}, 1) == n
        assert gap._target(3, n, "wait", {3: 2}, 0) == min(n, 2)
