"""Joint stream scheduling on scalar/vector arithmetic, without operator semantics."""

import pytest

from asm_opt.core import Edge
from asm_opt.frontend import parse
from asm_opt.micro import allocation, continuation, depctr, generations
from gpu_sim.depctr import DRAIN, MODE2


def make(body):
    p = parse(
        "\n".join(
            [
                MODE2,
                ".L:",
                *body,
                "s_endpgm",
                ".amdhsa_next_free_vgpr 32",
                ".amdgpu_metadata",
                "  .vgpr_count: 32",
                ".end_amdgpu_metadata",
            ]
        )
    )
    return p, [{"positions": list(range(1, len(p.code) - 1))}]


def sample():
    return [
        "v_mov_b32 v10, v9",
        "v_mov_b32 v7, v4",
        DRAIN,
        "ds_load_b32 v4, v0",
        "v_mov_b32 v8, v5",
        DRAIN,
        "global_load_b32 v5, v1, s[0:1]",
        "s_waitcnt vmcnt(0) lgkmcnt(0)",
        "v_add_f32 v6, v4, v5",
        DRAIN,
    ]


def test_two_sources_and_reuse():
    p, loops = make(sample() * 2)
    tag, child, proof = next(generations.variants(p, loops))
    batch = proof["allocation"]["batch"]
    assert [r["sites"] for r in batch] == [[4, 9, 12], [7, 9, 15], [14, 19], [17, 19]]
    a, b, c, d = [r["target"] for r in batch]
    assert a == c and b == d and a != b
    assert child.code[9].text == f"v_add_f32 v6, v{a}, v{b}"
    ids = list(range(len(p.code)))
    mapped, edits = depctr.binary_order(ids, proof)
    assert not edits
    fixes = allocation.binary_fixes(
        {"pcs": [{"asm": x.text} for x in p.code]}, ids, proof["allocation"]
    )
    assert [x.text for x in child.code] == [
        fixes.get(j, p.code[j].text) for j in mapped
    ]
    assert [j for j in mapped if p.code[j].memory or p.code[j].text == DRAIN] == [
        i for i in ids if p.code[i].memory or p.code[i].text == DRAIN
    ]
    assert mapped.index(4) < mapped.index(2) and mapped.index(7) < mapped.index(5)
    assert (
        continuation.matching({"order": ids, "proof": proof}, ids, [(tag, proof)])
        == tag
    )


def test_limits():
    p, loops = make(sample())
    assert not list(generations.variants(p, loops, allowed={1, 2, 5, 8, 9}))
    assert not list(
        generations.variants(p, loops, scopes=[[1, 2], [3, 4], [5], [6, 7]])
    )
    assert not list(
        generations.variants(
            p,
            [
                {"positions": [1, 2]},
                {"positions": [3, 4]},
                {"positions": [5]},
                {"positions": [6, 7]},
            ],
        )
    )
    edge = Edge(5, 6, "semantic", "keep release")
    for _, _, proof in generations.variants(p, loops, extra=iter([edge])):
        order = proof["depctr"]["merged_order"]
        assert order.index(5) < order.index(6)
    with pytest.raises(ValueError, match="invalid plugin edge"):
        list(generations.variants(p, loops, extra=[Edge(-1, 2, "semantic", "bad")]))


@pytest.mark.parametrize(
    "fence", ["s_waitcnt lgkmcnt(1)", "s_barrier", "s_waitcnt vmcnt(0)"]
)
def test_no_control_crossing(fence):
    body = sample()
    p, loops = make(body[:2] + [fence] + body[2:])
    for _, _, proof in generations.variants(p, loops):
        order = proof["depctr"]["merged_order"]
        assert order[3] == 3 and sorted(order[:3]) == [0, 1, 2]


@pytest.mark.parametrize(
    "suffix",
    [
        [
            "s_cbranch_scc0 .out",
            ".out:",
            "v_mov_b32 v11, v4",
            "v_mov_b32 v12, v5",
            DRAIN,
        ],
        ["s_mov_b32 exec_lo, s10"],
    ],
)
def test_live_out_or_exec(suffix):
    p, loops = make(sample() + suffix)
    rows = list(generations.variants(p, loops))
    assert rows and all("allocation" not in proof for _, _, proof in rows)


def test_forbid_rename_across_scope_or_hole():
    p, loops = make(sample())
    for kwargs in (
        {"allowed": set(range(1, 11)) - {8}},
        {"scopes": [list(range(1, 9)), [9, 10]]},
    ):
        results = list(generations.variants(p, loops, **kwargs))
        assert results and all("allocation" not in proof for _, _, proof in results)


def test_sgpr_vector_is_anchor():
    p, loops = make(["v_mov_b32 v10, s4"] + sample())
    rows = list(generations.variants(p, loops))
    assert rows and all(proof["depctr"]["merged_order"][1] == 1 for _, _, proof in rows)


def test_implicit_exec_change_blocks_generation_split():
    p, loops = make(["s_and_saveexec_b32 s10, s11", *sample()])
    rows = list(generations.variants(p, loops))
    assert rows and all("allocation" not in proof for _, _, proof in rows)
    assert not list(allocation.candidates(p, loops))
