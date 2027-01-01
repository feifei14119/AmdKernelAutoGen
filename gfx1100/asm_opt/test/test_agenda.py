from random import Random
from gpu_sim.fast import Model
from gpu_sim.profile import load
from asm_opt.frontend import parse
from asm_opt.analysis import dependencies
from asm_opt.micro import agenda
from asm_opt.micro.domain import Domain
from asm_opt.micro.tiered import compile_paths, score


def fixture(lines, groups=(), tail=()):
    p = parse("\n".join(lines))
    ids = list(range(len(lines)))
    d = Domain(p, dependencies(p), set(ids), [ids], groups, wait_level=2)
    return d, compile_paths(
        p, [dict(positions=x, period=1) for x in [ids, *tail]], Model(load())
    )


def test_agenda():
    lines = [
        "s_mov_b32 s1, s0",
        "s_mov_b32 s2, s1",
        "ds_load_b32 v5, v6",
        "s_waitcnt lgkmcnt(0)",
        "s_mov_b32 s7, s2",
    ]
    d, paths = fixture(lines)
    rows = list(agenda.proposals(d, paths, d.ids))
    assert rows and rows == list(agenda.proposals(d, paths, d.ids))
    for _, o in rows:
        assert d.accepts(o) and o.index(0) < o.index(1) < o.index(4)
        assert o.index(2) < o.index(3)
        assert score(paths, o, True)[0] > 0
    assert list(agenda.proposals(d, paths, d.ids, 1)) == rows[:1]
    assert not list(agenda.proposals(d, paths, d.ids, 0))
    d, paths = fixture(lines, tail=[[1]])
    assert not list(agenda.proposals(d, paths, d.ids))
    assert not list(agenda.proposals(d, paths, rows[0][1][::-1]))


def test_dependencies_and_atomic():
    rng = Random(942)
    for op, r in [("s_mov_b32", "s"), ("v_mov_b32", "v")]:
        for _ in range(16):
            lines = [f"{op} {r}{i}, {r}{rng.randrange(i)}" for i in range(1, 12)]
            d, paths = fixture(lines)
            for _, row in agenda.proposals(d, paths, d.ids):
                assert d.accepts(row)
            d, paths = fixture(
                lines, [dict(id="fixed", instructions=[0, 1], ordering="atomic")]
            )
            assert not list(agenda.proposals(d, paths, d.ids))
