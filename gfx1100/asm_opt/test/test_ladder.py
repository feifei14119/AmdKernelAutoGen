import json
from copy import deepcopy
from itertools import permutations

import pytest

from asm_opt.bursts import remap_loops
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import ladder, vmcnt

VM = "s_waitcnt vmcnt(0)"
LG = "s_waitcnt lgkmcnt(0)"
A = "global_load_b32 v1, v50, s[2:3]"
B = "global_load_b32 v2, v51, s[4:5]"
C = "global_load_b32 v3, v[52:53], off"
UA = "v_xor_b32 v70, v1, v32"
UB = "v_add_f32 v71, v2, v33"
UC = "v_mov_b32 v72, v3"


def case(*ops):
    p = parse("\n".join(ops))
    return p, [{"positions": list(range(len(p.code))), "period": 1}]


def test_ordered_first_use_across_address_updates():
    p, loops = case(
        MODE2,
        ".body:",
        VM,
        A,
        "s_mov_b32 s2, 1",
        B,
        C,
        VM,
        UA,
        UB,
        UC,
        DRAIN,
        "s_cbranch_scc0 .body",
    )
    loops[0]["positions"] = loops[0]["positions"][1:] * 3
    tag, child, proof = next(ladder.variants(p, loops))
    assert tag == "ladder_vm_1"
    assert proof["ladder"]["fixes"] == {"6": 2}
    assert proof["ladder"]["inserts"] == {"8": 1, "9": 0}
    assert child.code[6].text == "s_waitcnt vmcnt(2)"
    assert child.code[8].text == "s_waitcnt vmcnt(1)"
    assert child.code[10].text == VM
    assert proof == ladder.prove(p, loops, "vm", {6: 2}, {8: 1, 9: 0})
    assert child == ladder.replay(p, loops, json.loads(json.dumps(proof)))
    assert remap_loops(loops, proof)[0]["positions"] == list(range(1, 14)) * 3
    for j in range(2, 10):
        with pytest.raises(ValueError):
            ladder.replay(p, [*loops, {"positions": list(range(j, 12))}], proof)
    for field in ("original", "regions", "parent", "counter", "fixes", "inserts"):
        bad = deepcopy(proof)
        bad["ladder"][field] = {}
        with pytest.raises(ValueError):
            ladder.replay(p, loops, bad)
    with pytest.raises(ValueError):
        vmcnt.replay(p, loops, proof)
    with pytest.raises(ValueError):
        ladder.replay(p, loops, dict(proof, guards=[9]))


@pytest.mark.parametrize(
    "op",
    [
        "s_mov_b32 s5, 0",
        "v_mov_b32 v51, 1",
        "v_mov_b32 v2, 2",
        "ds_store_b32 v90, v2",
        "ds_load_b32 v2, v40",
        UB,
    ],
)
def test_cross_queue_conflict_or_pending_address(op):
    p, loops = case(VM, A, B, C, VM, UA, op, UC)
    ladder.prove(p, loops, "vm", {4: 2}, {6: 1, 7: 0})
    with pytest.raises(ValueError):
        ladder.prove(p, loops, "vm", {4: 2}, {7: 0})
    with pytest.raises(ValueError):
        ladder.prove(p, loops, "vm", {4: 2}, {6: 1})


@pytest.mark.parametrize(
    "event",
    [
        "s_barrier",
        "s_mov_b32 exec_lo, 0",
        "s_and_saveexec_b32 s10, s11",
        "v_cmpx_eq_f32 vcc_lo, v1, v2",
        "s_load_b32 s6, s[8:9], 0",
        "buffer_load_b32 v30, v32, s[0:3], 0",
        "flat_load_b32 v30, v[52:53]",
        A + " glc",
        A + " dlc",
        A + " lds",
        "global_atomic_add v0, v1, s[0:1]",
        "s_sendmsg sendmsg(1)",
        "s_waitcnt vmcnt(0) lgkmcnt(0)",
        "s_waitcnt 0",
        "s_clause 1\nglobal_load_b32 v32, v42, s[0:1]\nglobal_load_b32 v33, v43, s[0:1]",
        "s_branch .end",
        "s_cbranch_scc1 .end",
        ".join:",
    ],
)
def test_opaque_or_path_boundary_closes_region(event):
    p, loops = case(
        VM, A, B, VM, UA, event, "v_mov_b32 v33, 0", UB, ".end:", "s_endpgm"
    )
    with pytest.raises(ValueError):
        ladder.prove(p, loops, "vm", {3: 1}, {len(p.code) - 2: 0})
    p, loops = case(VM, A, event, B, VM, UA, UB, ".end:", "s_endpgm")
    if event in ("s_waitcnt 0", "s_waitcnt vmcnt(0) lgkmcnt(0)"):
        ladder.prove(p, loops, "vm", {len(p.code) - 4: 1}, {len(p.code) - 2: 0})
    else:
        with pytest.raises(ValueError):
            ladder.prove(p, loops, "vm", {len(p.code) - 4: 1}, {len(p.code) - 2: 0})


def test_two_waits_released_at_the_same_cut_and_exit_preserves_suffix():
    p, loops = case(
        VM,
        A,
        B,
        C,
        "s_waitcnt vmcnt(2)",
        "v_mov_b32 v91, 1",
        "s_waitcnt vmcnt(1)",
        UB,
        "s_barrier",
    )
    proof = ladder.prove(p, loops, "vm", {4: 3, 6: 3}, {7: 1})
    ladder.replay(p, loops, proof)
    with pytest.raises(ValueError):
        ladder.prove(p, loops, "vm", {4: 3, 6: 3}, {7: 2})
    with pytest.raises(ValueError):
        ladder.prove(p, loops, "vm", {4: 3, 6: 3}, {7: 0})
    with pytest.raises(ValueError):
        ladder.prove(p, loops, "vm", {4: 63}, {5: 2})
    assert next(ladder.variants(p, loops))[2]["ladder"]["fixes"] == {"4": 3}


@pytest.mark.parametrize("counter", ["vm", "lgkm"])
def test_all_consumer_permutations_nonmatrix(counter):
    loads = [
        f"global_load_b32 v{i}, v50, s[2:3]"
        if counter == "vm"
        else f"ds_load_b32 v{i}, v50"
        for i in range(1, 5)
    ]
    for perm in permutations(range(1, 5)):
        ops = [f"v_add_f32 v{70 + i}, v{i}, v40" for i in perm]
        full = VM if counter == "vm" else LG
        p, loops = case(full, *loads, full, *ops, "s_barrier")
        results = list(ladder.variants(p, loops, counter=counter))
        assert bool(results) == (perm[0] != 4)
        if not results:
            continue
        _, child, proof = results[0]
        assert child == ladder.replay(p, loops, proof)
        prefix = 0
        for i, operand in enumerate(perm):
            if operand > prefix:
                edits = proof["ladder"]
                assert (
                    edits["fixes"]["5"] if i == 0 else edits["inserts"][str(6 + i)]
                ) == 4 - operand
                prefix = operand


def test_machine_bytes_including_partial_input_and_relocated_branch():
    def row(i, pc, enc, op="other"):
        return {"id": i, "pc": 4 * pc, "encoding": enc, "asm": op}

    base = {
        "metadata": "m",
        "pcs": [
            row(0, 0, "DEADBEEF"),
            row(1, 1, "BF8907F7"),
            row(2, 2, "BFA0FFFD", "s_branch 65533"),
        ],
    }
    new = {
        "metadata": "m",
        "pcs": [
            row(1, 0, "BF890FF7"),
            row(-1, 1, "BF890BF7"),
            row(0, 2, "DEADBEEF"),
            row(-2, 3, "BF8907F7"),
            row(2, 4, "BFA0FFFB", "s_branch 65531"),
        ],
    }
    proof = {
        "ladder": {
            "counter": "vm",
            "original": {"0": 1},
            "fixes": {"0": 3},
            "inserts": {"1": 2, "2": 1},
        },
        "guards": [1, 2],
    }
    order = [1, 0, 2]
    ladder.check_binary(base, new, proof, order)
    for i in range(5):
        bad = deepcopy(new)
        bad["pcs"][i]["encoding"] = "BF89FC07"
        with pytest.raises(ValueError):
            ladder.check_binary(base, bad, proof, order)
    bad = deepcopy(base)
    bad["pcs"][1]["encoding"] = "BF8903F7"
    with pytest.raises(ValueError):
        ladder.check_binary(bad, new, proof, order)
    with pytest.raises(ValueError):
        ladder.check_binary(base, dict(new, metadata="bad"), proof, order)
