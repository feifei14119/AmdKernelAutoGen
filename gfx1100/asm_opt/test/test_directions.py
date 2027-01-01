from asm_opt.micro.directions import directions, external
from asm_opt.micro.domain import Domain
from asm_opt.micro.proof import certify
from asm_opt.analysis import dependencies
from asm_opt.frontend import parse
import pytest


def fixture():
    code = []
    for i in (0, 4, 8):
        code.extend(
            [
                f"v_mul_f32 v{i}, v20, v21",
                f"s_add_u32 s{i}, s20, s21",
                f"s_addc_u32 s{i + 1}, s22, s23",
            ]
        )
    p = parse("\n".join(code))
    return Domain(
        p, dependencies(p), range(9), [list(range(i, i + 3)) for i in (0, 3, 6)]
    )


def test_repeated_and_advisor():
    d = fixture()
    rows = list(directions(d, d.ids, 2, 100))
    assert any(
        tag == "repeat_scalar_chain" and a["instances"] == 3 for tag, _, a in rows
    )
    for tag, order, action in rows:
        certify(d.p, d.graph, order, {}, d.allowed, 1, d.scopes)

    class Bad:
        def propose(self, ctx):
            return [dict(order=ctx["order"][::-1])]

    with pytest.raises(ValueError):
        list(external(d, d.ids, Bad(), 1))


def test_non_matrix_load():
    p = parse(
        "v_add_f32 v15, v16, v17\nv_mov_b32 v0, v1\nds_load_b32 v2, v0\ns_waitcnt lgkmcnt(0)\nv_mov_b32 v5, v2"
    )
    d = Domain(p, dependencies(p), range(5), [list(range(5))])
    rows = list(directions(d, d.ids, 1, 50, [dict(consumer=3, producer=2, stall=5)]))
    assert any(tag == "address_request" for tag, _, _ in rows)
    assert any(a["pressure"] for _, _, a in rows)
    assert all(order.index(2) < order.index(3) < order.index(4) for _, order, _ in rows)


def test_feedback_prior_and_independent_pilot():
    from asm_opt.micro.feedback import elites, finalists, directions_prior, panel_size

    a = dict(
        id="a",
        family="chain",
        confirmed=True,
        gain=0.01,
        ratios=[1.01] * 3,
        action=dict(mechanism="chain", anchor="vector", distance=-1),
    )
    b = dict(a, id="b", confirmed=False, gain=0.5, ratios=[2, 1])
    assert elites([b, a], 1) == [a] and finalists([a, b], 2) == [a]
    assert directions_prior([a, b]) == [["chain", "vector", -1]]
    assert panel_size([1] * 8, 16, 48, 0.005) == 16
    assert panel_size([0.98, 1.02] * 4, 16, 48, 0.005) == 48


def test_single_counter_tightening():
    from asm_opt.bursts import wait_neighbors

    p = parse("s_waitcnt lgkmcnt(2)\ns_waitcnt vmcnt(3)\ns_waitcnt vmcnt(0)")
    r = list(wait_neighbors(p, [dict(positions=[0, 1, 2])]))
    assert len(r) == 4
    assert all(len(s["stronger_waits"]) == 1 for _, _, s in r)
    assert all(child.code[2].text == p.code[2].text for _, child, _ in r)


def test_repair_preserves_scc_and_regions():
    from asm_opt.micro.directions import repair

    d = fixture()
    desired = [2, 1, 0, 3, 4, 5, 6, 7, 8]
    assert not d.accepts(desired)
    assert repair(d, desired) == [1, 2, 0, 3, 4, 5, 6, 7, 8]
    with pytest.raises(ValueError):
        repair(d, desired[::-1])
