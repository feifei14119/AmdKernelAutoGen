from random import Random
import pytest
from asm_opt.micro.neighborhood import Limits, mutate, legal, combine
from asm_opt.micro.scheduling import predecessors
from asm_opt.frontend import parse
from asm_opt.analysis import dependencies


def test_operators():
    rng = Random(42)
    kinds = set()
    for n in range(2, 23):
        seq = tuple(range(n))
        for i in range(40):
            k, x = mutate(seq, rng)
            kinds.add(k)
            assert sorted(x) == list(seq)
            assert legal([0] * n, x)
    assert len(kinds) == 5
    assert not legal([0, 1], (1, 0))
    assert combine([{"region": [1, 2]}], [{"region": [2, 3]}, {"region": [4]}]) == [
        {"region": [1, 2]},
        {"region": [4]},
    ]


def test_relax_only_read_chain():
    p = parse("ds_load_b128 v[40:43], v80\nds_load_b128 v[44:47], v80\nds_store_b128 v80, v[40:43]")
    g = dependencies(p)
    assert predecessors(p, g, [[0, 1, 2]])[1] == 1
    assert predecessors(p, g, [[0, 1, 2]], free_reads=True) == [0, 0, 3]
    assert Limits.preset("deep", fast=3000).fast == 3000
    with pytest.raises(ValueError):
        Limits.preset("standard", steady=20000)


def test_streaming_search():
    from gpu_sim.fast import Model
    from gpu_sim.profile import load
    from asm_opt.micro.explore import explore
    from asm_opt.reorder import edit

    p = parse(
        "ds_load_b128 v[40:43], v80\ns_add_u32 s1, s2, s3\nds_load_b128 v[44:47], v80\ns_waitcnt 0"
    )
    args = (
        p,
        dependencies(p),
        set(range(4)),
        [dict(positions=list(range(4)), period=1)],
        Model(load()),
        9,
        Limits(20, 10, 4, 10, restarts=2, local=10),
    )
    rows, stats = explore(*args)
    assert (rows, stats) == explore(*args)
    assert stats["windows"][0]["leaves"] == 3 and stats["windows"][0]["complete"]
    assert rows[0]["family"] == "parent" and stats["fast"] == 6
    for row in rows:
        order, _ = edit(4, row["actions"], "L2", [])
        assert order[-1] == 3


def test_refine_keeps_controls_and_parent():
    from asm_opt.micro.explore import refine

    rows = [dict(id=i, family="parent" if i == 0 else "test") for i in range(7)]

    def evaluate(r):
        if r["id"] == 3:
            raise ValueError("unsupported")
        return 10 - r["id"], r["id"] != 5

    result, stats = refine(rows, evaluate, 6)
    assert [r["id"] for r in result] == [0, 4, 1, 2, 3, 5, 6]
    assert stats["attempts"] == 6 and stats["converged"] == 4
    assert stats["rejected"][0]["id"] == 3
    with pytest.raises(ValueError):
        refine(rows + rows, evaluate, 6)


def test_polish_requires_replayable_detail():
    assert Limits.preset("standard", polish=32).polish == 32
    for cfg in (dict(detail=0), dict(cpu_seconds=1), dict(detail=True)):
        with pytest.raises(ValueError):
            Limits.preset("standard", polish=12, **cfg)
