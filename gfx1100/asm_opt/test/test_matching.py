"""Independent ordered reads, logical scopes and joint D0 assignment."""

from itertools import product

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, war_proof
from asm_opt.frontend import parse
from asm_opt.micro import anchors, witness
from asm_opt.micro import matching as m
from asm_opt.test.test_causal_war import L, U, source

P = "v_add_nc_u32 v10, v4, v14"
Q = "ds_load_b32 v4, v2"
X = "v_add_nc_u32 v11, v8, v16"
Y = "v_add_nc_u32 v12, v4, v13"


def test_distinct_successors_against_all_small_graphs():
    for masks in product(range(8), repeat=3):
        choices = {
            i: [j for j in range(3) if bits >> j & 1] for i, bits in enumerate(masks)
        }
        result = m.match(choices)
        assert all(j in choices[i] for i, j in result.items())
        assert len(result) == len(set(result.values()))
        assert len(result) == max(
            len(set(row) - {None})
            for row in product(*([None, *q] for q in choices.values()))
        )


def setup_pair():
    p = parse(source(U, DRAIN, L, P, X, Y, DRAIN, Q, "s_waitcnt lgkmcnt(0)", DRAIN))
    ids = list(range(1, len(p.code) - 1))
    return (
        p,
        [{"positions": ids}],
        {
            "allowed": set(ids),
            "scopes": [ids],
            "extra": [Edge(3, 4, "Semantic", "release")],
        },
    )


def test_two_guards_need_two_different_jobs():
    p, loops, args = setup_pair()
    # P cannot precede the first load. X is clean at both guards,
    # Y only at the first. Reserving the closest X first would waste it.
    _, q, z = next(m.variants(p, loops, **args))
    assert [x.text for x in q.code[1:9]] == [U, Y, DRAIN, L, P, X, DRAIN, Q]
    assert anchors.replay(p, loops, z, **args) == q
    assert not war_proof(q)
    assert len(q.code) == len(p.code)
    _, child, proof = next(witness.variants(q, args["allowed"]))
    assert {3, 7} <= set(proof["changed"]) and not proof["inserted"]
    assert war_proof(child) == proof["readers"]
    assert witness.replay(q, args["allowed"], proof["changed"], []) == (child, proof)
    with pytest.raises(ValueError):
        anchors.replay(
            p, loops, z, **{**args, "extra": [Edge(3, 6, "Semantic", "pin Y")]}
        )
    with pytest.raises(ValueError):
        anchors.replay(p, loops, z, **{**args, "allowed": args["allowed"] - {6}})


def test_no_crossing_or_synthetic_work():
    p, loops, args = setup_pair()
    ids = loops[0]["positions"]
    assert not list(m.variants(p, loops, **args, limit=0))
    for paths, scopes in [
        (loops, [ids[:3], ids[3:]]),
        ([{"positions": ids[:3]}, {"positions": ids[3:]}], [ids]),
    ]:
        for _, q, _ in m.variants(p, paths, **{**args, "scopes": scopes}):
            assert q.code[:4] == p.code[:4]
    no = parse(source(U, DRAIN, L, "s_waitcnt lgkmcnt(0)", DRAIN))
    assert not list(m.variants(no, [{"positions": list(range(1, len(no.code) - 1))}]))
