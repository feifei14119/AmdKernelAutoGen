from asm_opt.micro.cyclic import schedule, lifetimes
from asm_opt.frontend import parse
from asm_opt.analysis import dependencies
from asm_opt.micro.domain import Domain


def test_version_across_backedge():
    p = parse(""".L:
    s_waitcnt lgkmcnt(0)
    v_add_f32 v5, v4, v3
    v_mov_b32 v6, v7
    ds_load_b32 v4, v1
    s_branch .L""")
    loops = [dict(positions=list(range(5)))]
    d = Domain(p, dependencies(p), set(range(4)), [list(range(4))])
    (life,) = lifetimes(p, loops, d.ids)
    assert life["wraps"] and life["lead"] == 3 and life["slack"] == 2
    rows = list(schedule(d, loops, d.ids))
    assert any(m["min_load_lead"] > 3 for _, _, m in rows)
    assert all(
        o[4] == 4 and o.index(1) < o.index(3) and d.accepts(o) for _, o, _ in rows
    )


def test_no_invented_read_on_other_path():
    p = parse(
        "global_load_b32 v1, v2, s[0:1]\nv_mov_b32 v4, v1\nv_mov_b32 v1, v6\ns_endpgm"
    )
    rows = list(
        lifetimes(
            p, [dict(positions=[0, 1, 2]), dict(positions=[0, 2])], list(range(4))
        )
    )
    assert len(rows) == 1 and rows[0]["path"] == 0 and not rows[0]["wraps"]
