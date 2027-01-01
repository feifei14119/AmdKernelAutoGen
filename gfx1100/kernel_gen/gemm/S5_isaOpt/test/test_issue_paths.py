from asm_opt.core import Edge
from asm_opt.depctr import DRAIN
from asm_opt_plugin.generations import RELEASE_GUARD, constraints
from S5_isaOpt.test.test_drain_join import synthetic
from asm_opt.actions.continuation import coordinates
from asm_opt.actions.scalars import variants


def check(ops, stream):
    s = synthetic(ops)
    name = next(stream(s))
    row = dict(order=s.ids, family=name)
    q, proof = s.prove(row)
    assert q != s.program
    cold = synthetic(ops)
    assert cold.prove(row) == (q, proof)
    frame = coordinates(s.ids, proof)
    frame.verify(q, cold.controls[name][2], cold.loops, cold.scopes)
    return s


def test_scalar_and_cover_controls():
    check(
        [
            "v_add_f32 v3, v1, v2",
            "v_add_f32 v4, v1, v2",
            "s_add_u32 s10, s2, s3",
            "s_addc_u32 s11, s4, 0",
            "global_load_b32 v7, v6, s[10:11]",
        ],
        lambda s: variants(s, s.ids, "asm"),
    )
    s = check(
        [
            "v_mov_b32 v20, v3",
            "v_add_f32 v21, v4, v5",
            "v_add_f32 v7, v9, v8",
            DRAIN,
            "ds_load_b32 v3, v0",
            "ds_load_b32 v4, v1",
        ],
        lambda s: s.anchors(s.ids, cycle=True),
    )
    hard = Edge(2, 3, "Semantic", RELEASE_GUARD, origin="gemm")
    assert list(constraints(s.program, s.ids, [hard])) == [hard]


def test_dual_queue_control():
    check(
        [
            "global_load_b32 v1, v50, s[2:3]",
            "s_waitcnt vmcnt(0)",
            "ds_load_b32 v2, v51",
            "ds_load_b32 v3, v52",
            "global_load_b32 v4, v53, s[4:5]",
            "v_add_f32 v71, v1, v32",
            "s_waitcnt lgkmcnt(0)",
            "v_xor_b32 v72, v2, v33",
            "v_mov_b32 v73, v3",
            DRAIN,
        ],
        lambda s: s.duplex(s.ids),
    )
