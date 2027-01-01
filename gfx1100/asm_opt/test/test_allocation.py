from asm_opt.micro.allocation import candidates, rewrite
from asm_opt.frontend import parse
from gpu_sim.depctr import MODE2, DRAIN
import pytest


def make(body, count=32):
    p = parse(
        "\n".join(
            [
                MODE2,
                ".L:",
                *body,
                "s_endpgm",
                f".amdhsa_next_free_vgpr {count}",
                ".amdgpu_metadata",
                f"  .vgpr_count: {count}",
                ".end_amdgpu_metadata",
            ]
        )
    )
    return p, [dict(positions=list(range(1, len(body) + 1)))]


def test_alpha():
    body = [
        "ds_load_b32 v4, v0",
        "s_waitcnt lgkmcnt(0)",
        "v_add_f32 v6, v4, v7",
        "v_mov_b32 v5, v4",
        DRAIN,
    ]
    p, loops = make(body)
    child, m = next(candidates(p, loops))
    assert m["sites"] == [1, 3, 4] and "v3" in child.code[3].reads
    assert not list(candidates(p, [dict(positions=[1, 2, 3])]))
    assert not list(
        candidates(*make(body[:2] + ["s_cbranch_scc0 .out", ".out:"] + body[2:]))
    )
    with pytest.raises(ValueError):
        rewrite("v_mov_b32 v5, v[3:4]", 4, 1, 8)


def test_group():
    body = [
        "ds_load_b128 v[4:7], v0",
        "ds_load_b128 v[8:11], v1",
        "s_waitcnt lgkmcnt(0)",
        "v_wmma_f32_16x16x16_f16 v[20:27], v[4:11], v[12:19], v[20:27]",
        DRAIN,
    ]
    child, m = next(candidates(*make(body)))
    assert m["width"] == 8 and m["after"] == 36
    assert "v[28:35]" in child.code[4].text


def test_release_and_hoist():
    from asm_opt.micro.allocation import variants
    from asm_opt.micro.release import orders
    from asm_opt.analysis import dependencies

    p, loops = make(
        [
            "v_mov_b32 v7, v4",
            DRAIN,
            "ds_load_b32 v4, v0",
            "s_waitcnt lgkmcnt(0)",
            "v_add_f32 v6, v4, v7",
            DRAIN,
        ]
    )
    _, child, proof = next(variants(p, loops))
    assert child.code[2].op == "ds_load_b32" and proof["depctr"]["moves"] == {"2": 3}
    p, _ = make(
        [
            "v_mov_b32 v9, v8",
            "v_mov_b32 v5, v3",
            "ds_load_b32 v4, v0",
            "v_mov_b32 v7, v6",
        ]
    )
    graph = dependencies(p)
    results = list(orders(p, graph, set(range(1, 5))))
    assert results and all(sorted(o) == list(range(len(p.code))) for _, o in results)


def test_phased_streams():
    from asm_opt.micro.phase import shifts
    from asm_opt.micro.domain import Domain
    from asm_opt.analysis import dependencies

    block = [
        "v_mov_b32 v4, v1",
        "v_mov_b32 v6, v2",
        "s_mov_b32 s10, s1",
        "s_mov_b32 s12, s2",
    ]
    p, _ = make([*block, DRAIN, *block])
    scopes = [[1, 2, 3, 4], [6, 7, 8, 9]]
    d = Domain(p, dependencies(p), set(range(1, 10)), scopes)
    rows = list(shifts(d, d.ids))
    assert rows
    for _, seq in rows:
        assert seq[5] == 5 and d.accepts(seq)
        assert seq[1:5] == [i - 5 for i in seq[6:10]]
        assert seq.index(1) < seq.index(2) and seq.index(3) < seq.index(4)


def test_repeated_alpha():
    from asm_opt.micro.allocation import repeated
    from asm_opt.micro.depctr import binary_order

    one = [DRAIN, "ds_load_b32 v4, v0", "s_waitcnt lgkmcnt(0)", "v_add_f32 v6, v4, v7"]
    p, loops = make(one + [DRAIN] + one)
    _, child, proof = next(repeated(p, loops))
    assert len(proof["depctr"]["moves"]) == 2
    ids = list(range(len(p.code)))
    mapped, _ = binary_order(ids, proof)
    assert [x.op for x in child.code] == [p.code[j].op for j in mapped]
    p, loops = make(one + one)
    assert not list(repeated(p, loops))
    p, loops = make(one * 4)
    rows = list(repeated(p, loops))
    assert len(rows) == 2 and all(
        len(proof["depctr"]["moves"]) == 2 for _, _, proof in rows
    )
