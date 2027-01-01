"""Scalar address renaming on non-matrix producer/consumer graphs."""

from copy import deepcopy

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import address

A = "global_load_b32 v2, v0, s[8:9]"
B = "global_load_b32 v3, v0, s[8:9] offset:4"
C = "global_load_b32 v5, v1, s[8:9]"
VM = "s_waitcnt vmcnt(0)"
PART = "s_waitcnt vmcnt(1)"
USE = "v_add_f32 v6, v2, v5"
LATE = "v_mov_b32 v7, v3"
S1 = ["s_add_u32 s8, s0, 1", "s_addc_u32 s9, s1, 0"]
S2 = [
    "s_cmp_ge_u32 s2, s3",
    "s_cselect_b32 s4, 4, 8",
    "s_add_u32 s8, s4, s6",
    "s_addc_u32 s9, s7, 0",
]
META = [
    ".amdhsa_user_sgpr_kernarg_segment_ptr 1",
    ".amdhsa_next_free_sgpr 32",
    ".amdgpu_metadata",
    ".sgpr_count: 32",
    ".end_amdgpu_metadata",
]


def setup(body=None, tail=None, prefix=(), meta=META):
    p = parse(
        "\n".join(
            [
                MODE2,
                *prefix,
                *(body or [*S1, A, B, *S2, C]),
                *(tail or [VM, USE, LATE, DRAIN]),
                "s_endpgm",
                *meta,
            ]
        )
    )
    loop = [{"positions": list(range(1, len(p.code) - 1))}]
    return p, loop


def test_reach_and_scc():
    p, loop = setup()
    tag, child, proof = next(address.variants(p, loop))
    assert tag == "address_ready"
    ids = proof["address"]["order"]
    assert ids[1:10] == [1, 2, 3, 5, 6, 7, 8, 9, 4]
    assert child.code[8].text == C
    assert child.code[9].text.startswith("global_load_b32 v3")
    assert address.prove(p, loop, proof).source == child.source
    assert not list(
        address.variants(p, loop, extra=[Edge(4, 5, "Semantic", "required")])
    )
    assert not list(address.variants(p, loop, allowed=set(range(1, 9))))
    assert not list(
        address.variants(p, loop, scopes=[list(range(1, 5)), list(range(5, 10))])
    )
    with pytest.raises(ValueError):
        address.prove(
            p, [{"positions": [1, 2, 3, 4]}, {"positions": [5, 6, 7, 8, 9]}], proof
        )
    # Do not detach the carry input or an unrelated comparison from its user.
    for i, j in [(1, 2), (5, 6), (4, 10), (3, 9)]:
        bad = deepcopy(proof)
        order = bad["address"]["order"]
        a, b = order.index(i), order.index(j)
        order[a], order[b] = j, i
        with pytest.raises(ValueError):
            address.prove(p, loop, bad)
    for k, v in (
        ("target", 0),
        ("target", 6),
        ("target", 11),
        ("target", 32),
        ("sites", [1, 2, 3]),
        ("lo", 6),
    ):
        bad = deepcopy(proof)
        bad["address"]["runs"][0][k] = v
        with pytest.raises(ValueError):
            address.prove(p, loop, bad)


def test_slot_selection_and_contiguous_64_bit_def():
    prefix = [f"s_mov_b64 s[{a}:{a + 1}], s[6:7]" for a in range(10, 32, 2) if a != 18]
    p, loop = setup(
        ["s_mov_b64 s[8:9], s[0:1]", A, B, "s_mov_b64 s[8:9], s[4:5]", C], prefix=prefix
    )
    _, child, proof = next(address.variants(p, loop))
    assert proof["address"]["runs"][0]["target"] == 18
    assert "s_mov_b64 s[18:19], s[0:1]" in child.source
    p, loop = setup(prefix=prefix + ["s_mov_b32 s18, s2"])
    assert not list(address.variants(p, loop))


@pytest.mark.parametrize(
    "meta",
    [
        [],
        META[:3] + [".sgpr_count: 30", META[-1]],
        [".amdhsa_user_sgpr_unknown 1", *META],
        [".amdhsa_kernarg_preload_length 8", *META],
        [
            ".amdhsa_next_free_sgpr 108",
            ".amdgpu_metadata",
            ".sgpr_count: 108",
            META[-1],
        ],
    ],
)
def test_unknown_or_unsafe_abi(meta):
    p, l = setup(meta=meta)
    assert not list(address.variants(p, l))


@pytest.mark.parametrize(
    "unsafe",
    [
        "s_mov_b32 s10, s8",
        "s_mov_b32 exec_lo, 0",
        "s_cbranch_scc0 .next\n.next:",
        "s_waitcnt vmcnt(2)",
        "s_waitcnt lgkmcnt(0)",
        "s_barrier",
        "s_movrels_b32 s6, s4",
        "s_delay_alu 0",
        "s_mov_b32 s10, s9",
    ],
)
def test_anchored_or_nonlocal_addresses(unsafe):
    p, l = setup([*S1, A, B, unsafe, *S2, C])
    assert not list(address.variants(p, l))


def test_all_successors_partial_vm():
    # v3 was the second request and becomes the third. One path is safe
    # with the old order only. Register RAW alone cannot distinguish them.
    tail = [
        "s_cbranch_scc1 .exit",
        VM,
        USE,
        LATE,
        DRAIN,
        "s_branch .end",
        ".exit:",
        PART,
        LATE,
        DRAIN,
        ".end:",
    ]
    p, l = setup(tail=tail)
    assert not list(address.variants(p, l))
    p, l = setup(tail=[*tail[:8], "v_mov_b32 v7, v2", VM, LATE, DRAIN, ".end:"])
    _, _, proof = next(address.variants(p, l))
    q, l = setup(tail=[*tail[:8], LATE, VM, LATE, DRAIN, ".end:"])
    with pytest.raises(ValueError, match="outstanding VM"):
        address.prove(q, l, proof)


def test_pending_through_backedge_and_first_use_in_later_step():
    pro = ["s_branch .entry", ".again:", PART, LATE, DRAIN, ".entry:"]
    p, l = setup(prefix=pro, tail=["s_cbranch_scc0 .again", VM, USE, LATE, DRAIN])
    assert not list(address.variants(p, l))
    p, l = setup(tail=[PART, LATE, VM, USE, DRAIN])
    assert not list(address.variants(p, l, allowed=set(range(1, 10))))
    p, l = setup(tail=[PART, "v_mov_b32 v7, v2", VM, USE, LATE, DRAIN])
    assert list(address.variants(p, l, allowed=set(range(1, 10))))


def test_no_partial_wait_by_reserved_encoding_or_opaque_path():
    for wait in (
        "s_waitcnt vmcnt(63)",
        "s_waitcnt vmcnt(1) vmcnt(0)",
        "s_waitcnt lgkmcnt(0)",
        "s_waitcnt vmcnt(64)",
        "s_waitcnt 8",
        "s_nop 0",
    ):
        p, l = setup(tail=[wait, LATE, VM, USE, DRAIN])
        assert not list(address.variants(p, l))


def test_client_scratch_filters_pairs_before_allocation_and_replay():
    p, loops = setup(meta=[line.replace("32", "64") for line in META])
    # The caller can leave only a high pair available, or block either half.
    reserved = set(range(64)) - {38, 39, 54, 55}
    _, q, proof = next(address.variants(p, loops, reserved_sgprs=iter(reserved)))
    assert proof["address"]["runs"][0]["target"] == 38
    assert address.prove(p, loops, proof, reserved_sgprs=reserved) == q
    for index in (38, 39):
        blocked = reserved | {index}
        with pytest.raises(ValueError):
            address.prove(p, loops, proof, reserved_sgprs=blocked)
        _, _, alternate = next(address.variants(p, loops, reserved_sgprs=blocked))
        assert alternate["address"]["runs"][0]["target"] == 54
        assert not list(address.variants(p, loops, reserved_sgprs=blocked | {55}))
