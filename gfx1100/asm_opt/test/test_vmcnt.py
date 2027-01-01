import json
from copy import deepcopy

import pytest

from asm_opt.bursts import expanded_order
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import lgkm, vmcnt

FULL = vmcnt.FULL
ONE = "s_waitcnt vmcnt(1)"
A = "global_load_b32 v2, v70, s[8:9]"
B = "global_load_b128 v[12:15], v72, s[4:5] offset:-32"
C = "global_load_b64 v[26:27], v[74:75], off"
USE_A = "ds_store_b32 v31, v2"
USE_B = "v_mov_b32 v35, v14"


def fixture(lines):
    p = parse("\n".join(lines))
    return p, [{"positions": list(range(len(p.code))), "period": 1}]


def test_both_addresses_and_ordered_read():
    p, loops = fixture([FULL, A, B, C, FULL, USE_A, FULL])
    name, child, proof = next(vmcnt.variants(p, loops))
    assert name == "vmcnt_partial_1" and child.code[4].text == "s_waitcnt vmcnt(2)"
    assert proof["vmcnt"]["sites"]["4"] == {"anchor": 0, "pending": [2, 3], "until": 6}
    assert vmcnt.replay(p, loops, json.loads(json.dumps(proof))) == child
    with pytest.raises(ValueError):
        lgkm.replay(p, loops, proof)
    for bad in (
        lgkm.FULL,
        "s_waitcnt lgkmcnt(1)",
        "s_waitcnt vmcnt(63)",
        "s_waitcnt vmcnt(1) lgkmcnt(0)",
    ):
        with pytest.raises(ValueError):
            vmcnt.prove(p, loops, {4: bad})


@pytest.mark.parametrize(
    "load,op",
    [
        (B, USE_B),
        (B, "v_mov_b32 v15, 0"),
        (B, "ds_load_b32 v13, v31"),
        (B, "ds_store_b32 v12, v30"),
        (B, "s_mov_b32 s4, 0"),
        (B, "s_mov_b32 s5, 0"),
        (B, "v_mov_b32 v72, 0"),
        (C, "v_mov_b32 v74, 0"),
        (C, "v_mov_b32 v75, 0"),
        (C, "s_barrier"),
    ],
)
def test_sources_returns_and_barrier(load, op):
    p, loops = fixture([FULL, A, load, FULL, USE_A, op, FULL])
    with pytest.raises(ValueError):
        vmcnt.prove(p, loops, {3: ONE})
    proof = vmcnt.prove_split(p, loops, {3: ONE})
    assert proof["guards"] == [5]
    assert vmcnt.replay(p, loops, proof).code[5].text == FULL


@pytest.mark.parametrize(
    "op",
    [
        *(B + " " + x for x in ("glc", "dlc", "slc", "lds", "tfe")),
        "global_load_addtid_b32 v4, s[4:5]",
        "global_atomic_add v0, v1, s[0:1]",
        "global_store_b32 v0, v1, s[0:1]",
        "scratch_load_b32 v20, v21, off",
        "image_sample v2, v3, s[4:11], s[12:15]",
        "flat_load_b32 v40, v[2:3]",
        "buffer_load_b32 v0, v1, s[4:7], 0",
        "s_load_b32 s0, s[2:3], 0",
        "s_mov_b32 exec_lo, 0",
        "s_branch .out",
        "s_cbranch_scc1 .out",
        ".label:",
        "s_waitcnt 1",
        "s_waitcnt vmcnt(63)",
    ],
)
def test_reject_unknown_mixed_and_no_drain(op):
    p, loops = fixture([op, A, B, FULL, USE_A, USE_B, FULL, ".out:", "s_endpgm"])
    assert not list(vmcnt.split_variants(p, loops))
    if op == "s_waitcnt vmcnt(63)":
        return
    p, loops = fixture([FULL, A, op, B, FULL, USE_A, USE_B, FULL, ".out:", "s_endpgm"])
    assert not list(vmcnt.split_variants(p, loops))
    assert not list(vmcnt.variants(p, loops))


def test_joint_split_respects_dynamic_paths_and_does_real_work():
    p, loops = fixture(
        [
            MODE2,
            ".loop:",
            FULL,
            A,
            B,
            FULL,
            lgkm.FULL,
            USE_A,
            "ds_store_b32 v31, v14",
            FULL,
            A,
            B,
            FULL,
            USE_A,
            USE_B,
            DRAIN,
            "s_branch .loop",
        ]
    )
    loops[0]["positions"] = loops[0]["positions"][1:] * 3
    name, child, proof = next(vmcnt.split_variants(p, loops))
    assert name == "vmcnt_split_1" and proof["guards"] == [7, 13]
    assert proof["vmcnt"]["fixes"] == {"4": ONE, "11": ONE}
    assert vmcnt.replay(p, loops, proof) == child
    with pytest.raises(ValueError):
        vmcnt.replay(p, loops, dict(proof, guards=[7]))
    with pytest.raises(ValueError):
        vmcnt.replay(p, [*loops, {"positions": list(range(6, 16))}], proof)
    p, loops = fixture([FULL, A, B, FULL, lgkm.FULL, USE_A, USE_B])
    assert next(vmcnt.split_variants(p, loops))[2]["guards"] == [6]
    p, loops = fixture([FULL, A, B, FULL, lgkm.FULL, USE_B])
    assert not list(vmcnt.split_variants(p, loops))


def test_guard_bytes_order_relocation_and_metadata():
    def row(i, op, enc, pc):
        return {"id": i, "asm": op, "encoding": enc, "pc": pc * 4}

    old = [
        row(0, "other", "DEADBEEF", 0),
        row(1, FULL, "BF8903F7", 1),
        row(2, "other", "AABBCCDD", 2),
        row(3, "s_branch 65532", "BFA0FFFC", 3),
    ]
    original = {"metadata": "same", "pcs": old}
    order = [0, 2, 1, 3]
    proof = {"vmcnt": {"fixes": {"2": ONE}}, "guards": [3]}
    ids = expanded_order(order, [{"start": 3}])
    new = {
        "metadata": "same",
        "pcs": [
            row(0, "other", "DEADBEEF", 0),
            row(2, "other", "AABBCCDD", 1),
            row(1, ONE, "BF8907F7", 2),
            row(-1, FULL, "BF8903F7", 3),
            row(3, "s_branch 65531", "BFA0FFFB", 4),
        ],
    }
    assert [r["id"] for r in new["pcs"]] == ids
    vmcnt.check_binary(original, new, proof, order)
    for i in range(5):
        bad = deepcopy(new)
        bad["pcs"][i]["encoding"] = "BFA0FFFC"
        with pytest.raises(ValueError):
            vmcnt.check_binary(original, bad, proof, order)
    with pytest.raises(ValueError):
        vmcnt.check_binary(original, new, proof, [0, 1, 2, 3])
    with pytest.raises(ValueError):
        vmcnt.check_binary(original, dict(new, metadata="changed"), proof, order)
