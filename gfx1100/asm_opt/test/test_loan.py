"""Memory-transfer register borrowing on generic vector programs."""

import pytest

from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import allocation, depctr, generations, loan

VM = "global_load_b32 v10, v1, s[0:1]"
WRITE = "ds_store_b32 v0, v10"
LOAD = "ds_load_b32 v5, v0"
LG = "s_waitcnt lgkmcnt(0)"
WAIT = "s_waitcnt vmcnt(0)"


def make(body):
    p = parse("\n".join([MODE2, ".L:", *body, "s_endpgm", ".amdhsa_next_free_vgpr 12"]))
    return p, [{"positions": list(range(1, len(p.code) - 1))}]


def example():
    return [
        VM,
        WAIT,
        WRITE,
        "v_mov_b32 v7, v4",
        "v_mov_b32 v8, v5",
        DRAIN,
        LOAD,
        LG,
        "v_mul_f32 v6, v5, v9",
        DRAIN,
        VM,
        WAIT,
        WRITE,
        LG,
    ]


def test_borrow_return_replay():
    p, loops = make(example())
    _, child, proof = next(generations.variants(p, loops, borrow=True))
    a = proof["allocation"]
    assert a["before"] == a["after"] == 12
    assert a["batch"] == [{"lo": 5, "width": 1, "target": 10, "sites": [7, 9]}]
    ids = list(range(len(p.code)))
    mapped, fixes = depctr.binary_order(ids, proof)
    assert not fixes and mapped.index(7) < mapped.index(5)
    edits = allocation.binary_fixes({"pcs": [{"asm": x.text} for x in p.code]}, ids, a)
    assert [edits.get(i, p.code[i].text) for i in mapped] == [
        x.text for x in child.code
    ]
    assert not list(
        generations.variants(p, loops, borrow=True, allowed={3, 4, 5, 6, 7, 8})
    )


def test_cfg_live_in_blocks_alias():
    body = example()
    p, loops = make(body[:10] + ["s_cbranch_scc0 .out", VM, WAIT, ".out:", WRITE, LG])
    assert loan.donors(p) == {10}
    assert not list(generations.variants(p, loops, borrow=True))


def test_backedge_requires_va_drain():
    with pytest.raises(ValueError, match="needs depctr"):
        make([VM, WAIT, "v_mov_b32 v6, v10", "s_cbranch_scc0 .L"])


def test_same_fifo_and_mixed():
    p, _ = make(
        [VM, "global_load_b32 v11, v1, s[0:1]", "s_waitcnt vmcnt(1)", WRITE, LG]
    )
    loan.verify_async(p, {10})
    p, _ = make([VM, LOAD, "s_waitcnt vmcnt(1)", WRITE, LG])
    with pytest.raises(ValueError, match="pending transfer"):
        loan.verify_async(p, {10})
    p, _ = make([VM, "s_cbranch_scc0 .out", WAIT, ".out:", WRITE])
    with pytest.raises(ValueError, match="pending transfer"):
        loan.verify_async(p, {10})


@pytest.mark.parametrize("separator", [LG, "v_mov_b32 v7, v4", VM])
def test_source_release(separator):
    p, _ = make([WRITE, separator])
    loan.verify_async(p, {10})
    p, _ = make([WRITE, separator, "ds_load_b32 v10, v0"])
    if separator == VM:
        with pytest.raises(ValueError, match="pending transfer"):
            loan.verify_async(p, {10})
    else:
        loan.verify_async(p, {10})
    p, _ = make([WRITE, DRAIN, "ds_load_b32 v10, v0"])
    with pytest.raises(ValueError, match="unreleased LDS"):
        loan.verify_async(p, {10})


def test_no_wait_sentinel_cannot_release():
    p, _ = make([VM] + [
        f"global_load_b32 v{20+i}, v1, s[0:1]" for i in range(63)
    ] + ["s_waitcnt vmcnt(63)", "v_mov_b32 v6, v10"])
    with pytest.raises(ValueError, match="pending transfer"):
        loan.verify_async(p, {10})


def test_indexed_store_counts_after_load_on_all_paths_only():
    partial = "s_waitcnt lgkmcnt(1)"
    use = "v_mov_b32 v6, v5"
    for younger in (WRITE, "ds_store_b64 v0, v[8:9]"):
        p, _ = make([LOAD, younger, partial, use])
        loan.verify_async(p, {5})
    for middle in (
        [VM],
        ["ds_store_b32 v0, v5"],
        ["s_cbranch_scc0 .skip", WRITE, ".skip:"],
        [WRITE, "s_waitcnt lgkmcnt(2)", use],
    ):
        p, _ = make([LOAD, *middle, partial, use])
        with pytest.raises(ValueError, match="pending transfer"):
            loan.verify_async(p, {5})


def test_store_must_be_younger_and_indexed():
    for before, after in (
        ([WRITE], []),
        ([], ["s_load_b32 s8, s[0:1], 0"]),
        ([], [WRITE + " gds"]),
    ):
        p, _ = make([*before, LOAD, *after, "s_waitcnt lgkmcnt(1)", "v_mov_b32 v6, v5"])
        with pytest.raises(ValueError, match="pending transfer"):
            loan.verify_async(p, {5})
