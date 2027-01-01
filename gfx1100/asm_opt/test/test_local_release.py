"""Recompose on the actual partial parent, with no positional workload hints."""

from copy import deepcopy

import pytest
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, war_proof
from asm_opt.frontend import parse
from asm_opt.micro import local_release as local
from asm_opt.test.test_causal_war import U, L, M, R, W, source

A = "v_add_nc_u32 v13, v6, v4"
B = M.replace("32:39", "40:47").replace("8:15", "0:7")


def sample(*rows):
    p = parse(source(*rows))
    ids = list(range(1, len(rows) + 1))
    return p, [dict(positions=ids)], dict(allowed=set(ids), scopes=[ids], extra=())


@pytest.mark.parametrize("reader,load,helper", [(U, L, A), (M, R, B)])
@pytest.mark.parametrize("earlier", [True, False])
def test_local_real_reader_and_existing_thresholds(reader, load, helper, earlier):
    part = [helper, reader, DRAIN, load] if earlier else [reader, DRAIN, load, helper]
    p, loops, kw = sample(W, W.replace("(1)", "(3)"), *part, "s_waitcnt lgkmcnt(0)")
    assert not war_proof(p)
    ((_, q, edit),) = local.variants(p, loops, **kw)
    assert [x.text for x in q.code[1:7]] == [
        W,
        W.replace("(1)", "(3)"),
        reader,
        helper,
        W,
        load,
    ]
    assert edit["witness"]["changed"] == [5] and not edit["witness"]["inserted"]
    assert edit["witness"]["readers"] == war_proof(q)
    assert local.replay(p, loops, **kw, moves=edit["moves"]) == (q, edit)
    assert edit["loss"] == (0 if earlier or load == R else 1)
    assert not list(local.variants(p, loops, limit=0, **kw))


def test_no_cross_or_forged_witness():
    p, loops, kw = sample(U, DRAIN, L, A)
    for move in ([[2, 1]], [[2, 4], [2, 4]], [[True, 2]], [[1, 4]], [[2, 9]]):
        with pytest.raises(ValueError):
            local.replay(p, loops, **kw, moves=move)
    for change in (
        dict(scopes=[[1, 2], [3, 4]]),
        dict(allowed={1, 2, 3}),
        dict(extra=(Edge(2, 4, "Semantic", "hard"),)),
    ):
        assert not list(local.variants(p, loops, **(kw | change)))
        with pytest.raises(ValueError):
            local.replay(p, loops, **(kw | change), moves=[[2, 4]])
    for rows in (
        (U, DRAIN, L, W, A),
        (U, DRAIN, L, DRAIN, A),
        (U, DRAIN, L, "s_waitcnt lgkmcnt(0)", A.replace("v6", "v3")),
    ):
        p, loops, kw = sample(*rows)
        assert not list(local.variants(p, loops, **kw))


def test_no_drop_of_two_opportunities():
    p, loops, kw = sample(
        "ds_load_b32 v6, v2",
        "s_waitcnt lgkmcnt(0)",
        U,
        DRAIN,
        L,
        "v_xor_b32 v11, v1, v4",
        "v_xor_b32 v15, v1, v4",
        A,
    )
    with pytest.raises(ValueError, match="lost request"):
        local.replay(p, loops, **kw, moves=[[4, 8]])


def test_machine_check_requires_exact_reordered_parent():
    p, loops, kw = sample(U, DRAIN, L, A)
    _, _, edit = next(local.variants(p, loops, **kw))
    seq = edit["motion"]["depctr"]["merged_order"]
    before = dict(
        metadata="m",
        pcs=[
            dict(id=100 + i, encoding="BF880F9F" if i == 2 else str(i))
            for i in range(len(seq))
        ],
    )
    after = dict(
        metadata="m",
        pcs=[dict(id=i, encoding="BF881F9F" if i == 2 else str(i)) for i in seq],
    )
    local.check_binary(before, after, edit)
    for i in seq:
        bad = deepcopy(after)
        bad["pcs"][i]["encoding"] = "BF880F9F"
        with pytest.raises(ValueError):
            local.check_binary(before, bad, edit)
    with pytest.raises(ValueError):
        local.check_binary(before, dict(after, metadata="y"), edit)
