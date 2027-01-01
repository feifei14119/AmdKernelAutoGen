"""Independent geometry, operand and CFG checks on non-matrix inputs."""

from copy import deepcopy
from itertools import combinations_with_replacement, product

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2, validate
from asm_opt.frontend import parse
from asm_opt.micro import anchors
from asm_opt.micro import coverage as c


def metric(pts, n):
    v = sorted(pts)
    return max(j - i for i, j in zip(v, v[1:] + [v[0] + n]))


def test_integer_cover_against_enumeration():
    for n in range(5):
        intervals = list(combinations_with_replacement(range(n + 1), 2))
        for m in range(1, 4):
            for row in combinations_with_replacement(intervals, m):
                b = dict(enumerate(row))
                cost = {0: 0.5, 1: 1}
                want = min(
                    metric(q, n) for q in product(*(range(a, b + 1) for a, b in row))
                )
                assert c.cover(b, n, cost)[0] == want
                for balance in (False, True):
                    actual = c.fill(b, n, cost, balance)
                    assert all(lo <= actual[i] <= hi for i, (lo, hi) in enumerate(row))
                    assert metric(actual.values(), n) == want


def test_uncross_and_last_remaining_reader():
    at = {1: 3, 2: 2, 3: 1, 4: 2}
    uses = {"a": {1, 2}, "b": {4}, "c": {4}}
    groups = c.place([1, 2, 3, 4], {1: set(), 2: {1}, 3: {2}, 4: set()}, at, uses)
    assert dict(groups) == {1: [1], 2: [4, 2], 3: [3]}


def core(*ops):
    p = parse("\n".join([MODE2, *ops, "s_endpgm"]))
    validate(p, mandatory=True)
    return p, [{"positions": list(range(1, len(p.code) - 1))}]


def test_shared_operands_async_crossings_and_exact_repairs():
    p, loops = core(
        "v_xor_b32 v6, v4, v5",
        "v_add_f32 v7, v4, v5",
        "v_mul_f32 v8, v3, v6",
        DRAIN,
        "ds_load_b32 v3, v0",
        "global_load_b32 v4, v[10:11], off",
        "s_waitcnt lgkmcnt(0)",
        "s_waitcnt vmcnt(0)",
    )
    assert {1, 2} in c.releases(p, loops[0]["positions"]).values()
    assert not list(c.variants(p, loops, repair=True, limit=0))
    _, q, z = next(c.variants(p, loops, repair=True))
    assert z["guards"] and z["depctr"]["repair"]
    order = z["depctr"]["merged_order"]
    assert (
        order.index(1)
        < order.index(3)
        < order.index(5)
        < order.index(2)
        < order.index(6)
    )
    assert anchors.replay(p, loops, z) == q
    bad = deepcopy(z)
    bad["guards"].pop()
    with pytest.raises(ValueError, match="wrong CFG release"):
        anchors.replay(p, loops, bad)
    with pytest.raises(ValueError, match="operator edge"):
        anchors.replay(
            p, loops, z, extra=[Edge(2, 3, "Semantic", "ordered reductions")]
        )
    with pytest.raises(ValueError):
        anchors.replay(p, loops, z, scopes=[[1, 2, 3, 4], [5, 6, 7, 8]])
    with pytest.raises(ValueError):
        anchors.replay(p, loops, z, allowed={1, 2, 3, 4})
    with pytest.raises(ValueError):
        anchors.replay(p, [{"positions": [1, 2, 3, 4]}, {"positions": [5, 6, 7, 8]}], z)


def test_fixed_size_and_semantic_precedence():
    p, l = core(
        "v_mov_b32 v20, v3",
        "v_add_f32 v21, v4, v5",
        "v_add_f32 v7, v9, v8",
        DRAIN,
        "ds_load_b32 v3, v0",
        "ds_load_b32 v4, v1",
        "s_waitcnt lgkmcnt(0)",
    )
    _, q, z = next(c.variants(p, l))
    assert not z.get("guards") and len(q.code) == len(p.code)
    assert anchors.replay(p, l, z) == q
    for _, _, edit in c.variants(
        p, l, extra=[Edge(3, 4, "Semantic", "ordered")], repair=True
    ):
        order = edit["depctr"]["merged_order"]
        assert order.index(3) < order.index(4)
