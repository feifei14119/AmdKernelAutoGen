"""Only certified payload can fill the exposed wait gap."""

from asm_opt.core import Edge
from asm_opt.frontend import parse
from asm_opt.depctr import MODE2, DRAIN, validate
from asm_opt.micro import bridge
from gpu_sim.fast import Model
from gpu_sim.profile import load
import pytest


@pytest.mark.parametrize(
    "read,wait",
    [
        ("ds_load_b32 v3, v0", "s_waitcnt lgkmcnt(0)"),
        ("global_load_b32 v3, v0, s[0:1]", "s_waitcnt vmcnt(0)"),
    ],
)
def test_timed_crossing(read, wait):
    p = parse(
        "\n".join(
            (
                MODE2,
                read,
                wait,
                "v_mul_f32 v4, v3, v5",
                "v_add_f32 v9, v8, v6",
                DRAIN,
                "s_endpgm",
            )
        )
    )
    model = Model(load())
    loops = [dict(positions=list(range(1, 6)), period=1)]

    def outcomes(**kwargs):
        out = {}
        for name, q, proof in bridge.variants(p, loops, model=model, **kwargs):
            if "_timed_" not in name:
                continue
            validate(q, mandatory=True)
            seq = proof["depctr"]["merged_order"]
            assert seq.index(1) < seq.index(2) < seq.index(3)
            assert seq[0] == 0 and seq[-1] == 6
            out[name] = seq
        return out

    rows = outcomes()
    assert any(s.index(1) < s.index(4) < s.index(2) for s in rows.values())
    assert rows == outcomes()
    for s in outcomes(extra=[Edge(2, 4, "Semantic", "keep")]).values():
        assert s.index(2) < s.index(4)
    for s in outcomes(scopes=[[1, 2], [3, 4, 5]]).values():
        assert s[1:3] == [1, 2]


def test_distribute_ordinary_arithmetic_across_fixed_stream():
    # Work released by one wait can share slots with later independent reads.
    p = parse(
        "\n".join(
            [
                MODE2,
                "ds_load_b32 v1, v2",
                "s_waitcnt lgkmcnt(0)",
                "ds_load_b32 v3, v2",
                "ds_load_b32 v4, v2",
                "v_mul_f32 v5, v1, v2",
                "v_mul_f32 v6, v1, v2",
                "v_add_f32 v7, v6, v2",
                "s_waitcnt lgkmcnt(0)",
                "v_add_f32 v8, v3, v4",
                DRAIN,
                "s_endpgm",
            ]
        )
    )
    loops = [dict(positions=list(range(1, 11)), period=1)]
    results = list(bridge.variants(p, loops, model=Model(load())))
    spaced = [
        proof["depctr"]["merged_order"]
        for name, q, proof in results
        if "_spread_" in name
    ]
    assert spaced
    for order in spaced:
        assert [i for i in order if i not in {5, 6, 7, 9}] == [0, 1, 2, 3, 4, 8, 10, 11]
        assert (
            order.index(2)
            < order.index(5)
            < order.index(3)
            < order.index(6)
            < order.index(7)
        )
        assert order.index(8) < order.index(9)
