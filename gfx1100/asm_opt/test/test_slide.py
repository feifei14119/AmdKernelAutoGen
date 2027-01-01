import pytest
from asm_opt.core import Edge
from asm_opt.depctr import MODE2, DRAIN
from asm_opt.frontend import parse
from asm_opt.micro import slide


@pytest.mark.parametrize(
    "load_op,wait",
    [
        ("ds_load_b32 v4, v1", "s_waitcnt lgkmcnt(0)"),
        ("global_load_b32 v4, v1, s[0:1]", "s_waitcnt vmcnt(0)"),
    ],
)
def test_insert_fixed_event_or_arithmetic(load_op, wait):
    p = parse(
        "\n".join(
            [
                MODE2,
                "v_mul_f32 v20, v13, v14",
                load_op,
                "v_add_f32 v21, v12, v13",
                wait,
                "v_add_f32 v22, v4, v21",
                DRAIN,
                "s_endpgm",
            ]
        )
    )
    active = list(range(1, 7))
    args = (p, [dict(positions=active)], active, [active], [], list(range(8)))
    rows = list(slide.candidates(*args, 1, limit=60))
    assert rows
    assert rows == list(slide.candidates(*args, 1, limit=60))
    for step, q, proof in rows:
        assert slide.replay(*args, [step]) == (q, proof)
        seq = proof["depctr"]["merged_order"]
        assert seq.index(2) < seq.index(4) < seq.index(5)
        assert seq.index(3) < seq.index(5)
    slide.replay(*args, [(2, 3), (1, 2)])
    for bad in [[(5, 4)], [(1, 7)], [(6, 1)], [(3, 5)]]:
        with pytest.raises(ValueError):
            slide.replay(*args, bad)
    with pytest.raises(ValueError):
        slide.replay(*args[:4], [Edge(1, 2, "Semantic", "binding")], args[-1], [(1, 2)])


def test_repeated_insertion_requires_each_site():
    body = [
        "v_add_f32 v8, v1, v2",
        "ds_load_b32 v9, v3",
        "s_waitcnt lgkmcnt(0)",
        DRAIN,
        "v_mul_f32 v18, v11, v12",
        "ds_load_b32 v19, v13",
        "s_waitcnt lgkmcnt(0)",
        DRAIN,
    ]
    p = parse("\n".join([MODE2, *body, "s_endpgm"]))
    active = list(range(1, 9))
    args = (
        p,
        [dict(positions=active)],
        active,
        [active[:4], active[4:]],
        [],
        list(range(10)),
    )
    steps = [(1, 2, True)]
    q, proof = slide.replay(*args, steps)
    assert proof["depctr"]["merged_order"] == [0, 2, 1, 3, 4, 6, 5, 7, 8, 9]
    assert any(child == q for _, child, _ in slide.candidates(*args, 1, repeated=True))
    with pytest.raises(ValueError):
        slide.replay(*args[:4], [Edge(5, 6, "Semantic", "keep")], args[-1], steps)
    with pytest.raises(ValueError):
        slide.replay(*args, [(1, 2, False)])
    slide.replay(*args, steps + [(2, 1, True)])
    # Only the second instance consumes an asynchronous result.
    mixed = [body[i] for i in (1, 2, 0, 3, 5, 6, 4, 7)]
    mixed[6] = mixed[6].replace("v11", "v19")
    bad = parse("\n".join([MODE2, *mixed, "s_endpgm"]))
    slide.replay(bad, *args[1:], [(3, 2)])
    with pytest.raises(ValueError):
        slide.replay(bad, *args[1:], [(3, 2, True)])


def test_hot_predecessor_bias_preserves_replay_and_coverage():
    p = parse("\n".join([MODE2, *[f"v_add_f32 v{i}, v1, v2" for i in range(4, 11)], DRAIN, "s_endpgm"]))
    active = list(range(1, 8))
    args = (p, [dict(positions=active)], active, [active], [], list(range(10)))
    plain = list(slide.candidates(*args, 2, limit=100))
    biased = list(slide.candidates(*args, 2, limit=100, weights={6: 50}))
    assert {r[0] for r in plain} == {r[0] for r in biased}
    step, child, proof = biased[0]
    order = proof["depctr"]["merged_order"]
    assert order[order.index(6) - 1] != 5
    assert slide.replay(*args, [step]) == (child, proof)
