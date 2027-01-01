import json
from copy import deepcopy
from itertools import product

import pytest

from asm_opt.bursts import expanded_order, remap_loops
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import lgkm

FULL = lgkm.FULL
ONE = "s_waitcnt lgkmcnt(1)"
TWO = "s_waitcnt lgkmcnt(2)"
A = "ds_load_b32 v2, v70"
B = "ds_load_b128 v[12:15], v72 offset:32"
C = "ds_load_b64 v[26:27], v73"
USE_A = "v_add_f32 v80, v2, v31"
USE_B = "v_mul_f32 v81, v14, v30"
USE_C = "v_mov_b32 v83, v26"


def fixture(lines):
    p = parse("\n".join(lines))
    return p, [{"positions": list(range(len(p.code))), "period": 1}]


def test_maximal_suffix_and_cold_replay():
    p, paths = fixture([FULL, A, B, C, FULL, USE_A, FULL, USE_B, USE_C])
    name, child, proof = next(lgkm.variants(p, paths))
    assert name.startswith("lgkm_partial_")
    assert proof["lgkm"]["fixes"] == {"4": TWO}
    assert proof["lgkm"]["sites"]["4"] == {"anchor": 0, "pending": [2, 3], "until": 6}
    assert child.code[4].text == TWO
    assert lgkm.replay(p, paths, json.loads(json.dumps(proof))) == child
    assert not list(lgkm.variants(p, paths, limit=0))
    assert len(list(lgkm.variants(p, paths, limit=1))) == 1
    for key, value in [("parent", "bad"), ("sites", {}), ("fixes", {"4": ONE})]:
        bad = deepcopy(proof)
        bad["lgkm"][key] = value
        with pytest.raises(ValueError):
            lgkm.replay(p, paths, bad)


@pytest.mark.parametrize(
    "op",
    [
        USE_B,
        "v_mov_b32 v15, 0",
        "global_load_b32 v13, v30, s[0:1]",
        "ds_load_b32 v31, v12",
        "ds_load_b32 v14, v30",
        "v_mov_b32 v72, 1",
    ],
)
def test_first_consumer_or_overwrite_blocks_only_the_needed_suffix(op):
    p, paths = fixture([FULL, A, B, C, FULL, USE_A, op, FULL])
    lgkm.prove(p, paths, {4: ONE})
    with pytest.raises(ValueError):
        lgkm.prove(p, paths, {4: TWO})
    proof = lgkm.prove_split(p, paths, {4: TWO})
    assert proof["guards"] == [6]
    assert lgkm.replay(p, paths, proof).code[6].text == FULL


@pytest.mark.parametrize(
    "op",
    [
        "s_load_b32 s0, s[2:3], 0",
        "s_sendmsg sendmsg(1)",
        "s_memtime s[4:5]",
        "flat_load_b32 v40, v[2:3]",
        "ds_load_b32 v40, v41 gds",
        "ds_bpermute_b32 v42, v43, v44",
        "ds_store_b32 v44, v45",
        "ds_add_u32 v50, v51",
        "global_atomic_add v0, v1, s[0:1]",
        "global_load_b32 v32, v31, s[0:1] lds",
        "v_cmpx_eq_f32 vcc_lo, v0, v1",
        "s_mov_b32 exec_lo, 0",
        "s_and_saveexec_b32 s31, s20",
        "v_unknown v45, v46",
        "s_clause 1\nglobal_load_b32 v60, v70, s[0:1]\nglobal_load_b32 v61, v70, s[0:1]",
        "s_cbranch_scc0 .out",
        "s_branch .out",
    ],
)
def test_mixed_or_opaque_never_justifies_a_suffix(op):
    for lines in (
        [FULL, A, op, B, FULL, USE_A, FULL],
        [FULL, A, B, FULL, USE_A, op, FULL],
    ):
        p, paths = fixture([*lines, ".out:", "s_endpgm"])
        assert not list(lgkm.variants(p, paths))
        assert not list(lgkm.split_variants(p, paths))


def test_visibility_and_dynamic_cuts():
    p, paths = fixture([FULL, A, B, FULL, USE_A, "s_barrier", FULL])
    assert not list(lgkm.variants(p, paths))
    _, child, proof = next(lgkm.split_variants(p, paths))
    assert proof["guards"] == [5] and child.code[6].op == "s_barrier"
    for cut in (1, 2, 3, 4, 5):
        with pytest.raises(ValueError):
            lgkm.replay(p, [*paths, {"positions": list(range(cut, 7))}], proof)
    for lines in (
        [A, B, FULL, USE_A, FULL],
        [FULL, A, B, FULL, USE_A],
        [FULL, A, ".L:", B, FULL, USE_A, FULL],
        [FULL, A, B, FULL, "s_barrier", FULL],
    ):
        p, paths = fixture(lines)
        assert not list(lgkm.variants(p, paths))
        assert not list(lgkm.split_variants(p, paths))


def test_joint_replay_with_a_backedge_and_nonmatrix_and_matrix_users():
    w = "v_wmma_f32_16x16x16_f16 v[88:95], v[8:15], v[32:39], v[88:95]"
    p, paths = fixture(
        [
            MODE2,
            ".loop:",
            FULL,
            A,
            B,
            FULL,
            USE_A,
            C,
            FULL,
            w,
            FULL,
            USE_C,
            DRAIN,
            "s_branch .loop",
        ]
    )
    paths[0]["positions"] = paths[0]["positions"][1:] * 3
    proof = lgkm.prove(p, paths, {4: ONE, 7: ONE})
    assert proof["lgkm"]["sites"]["4"]["pending"] == [3]
    assert proof["lgkm"]["sites"]["7"]["pending"] == [6]
    assert lgkm.replay(p, paths, proof).code[7].text == ONE
    with pytest.raises(ValueError):
        lgkm.prove(p, paths, {4: ONE, 7: TWO})
    with pytest.raises(ValueError):
        lgkm.prove(p, paths, {4: ONE, 7: ONE, 9: ONE})
    first = next(lgkm.variants(p, paths))[2]
    assert first == proof


def test_partial_completion_oracle():
    # Try every suffix size after a full parent wait, up to three younger
    # loads, and every first user. A partial wait can certify an old
    # request only when enough younger requests exist in the same stream.
    for n, extra, limit, user in product(range(1, 4), range(4), range(1, 5), range(3)):
        later = [f"ds_load_b32 v{100 + j}, v99" for j in range(extra)]
        p, paths = fixture(
            [
                FULL,
                A,
                B,
                C,
                FULL,
                *later,
                f"s_waitcnt lgkmcnt({limit})",
                [USE_A, USE_B, USE_C][user],
                FULL,
            ]
        )
        legal = user < 3 - n or 2 - user + extra >= limit
        try:
            lgkm.prove(p, paths, {4: f"s_waitcnt lgkmcnt({n})"})
        except ValueError:
            assert not legal
        else:
            assert legal


def test_path_repetition_and_parent_binding():
    p, paths = fixture([".loop:", FULL, A, B, FULL, USE_A, USE_B, "s_branch .loop"])
    paths[0]["positions"] *= 2
    name, child, proof = next(lgkm.split_variants(p, paths))
    assert name.startswith("lgkm_split_") and proof["guards"] == [5]
    assert proof == lgkm.prove_split(p, paths, {3: ONE})
    assert lgkm.replay(p, paths, proof) == child
    assert remap_loops(paths, proof)[0]["positions"] == list(range(8)) * 2
    for field in ([], [4], [True], [3, 5]):
        with pytest.raises(ValueError):
            lgkm.replay(p, paths, dict(proof, guards=field))
    for bad in (
        "s_waitcnt lgkmcnt(63)",
        FULL,
        "s_waitcnt vmcnt(1)",
        "s_waitcnt lgkmcnt(1) vmcnt(2)",
    ):
        with pytest.raises(ValueError):
            lgkm.prove(p, paths, {3: bad})


def test_guard_bytes_order_relocation_and_metadata():
    def row(i, op, enc, pc):
        return {"id": i, "asm": op, "encoding": enc, "pc": pc * 4}

    old = [
        row(0, "other", "DEADBEEF", 0),
        row(1, FULL, "BF89FC07", 1),
        row(2, "other", "AABBCCDD", 2),
        row(3, "s_branch 65532", "BFA0FFFC", 3),
    ]
    original = {"metadata": "same", "pcs": old}
    order = [0, 2, 1, 3]
    proof = {"lgkm": {"fixes": {"2": ONE}}, "guards": [3]}
    ids = expanded_order(order, [{"start": 3}])
    new = {
        "metadata": "same",
        "pcs": [
            row(0, "other", "DEADBEEF", 0),
            row(2, "other", "AABBCCDD", 1),
            row(1, ONE, "BF89FC17", 2),
            row(-1, FULL, "BF89FC07", 3),
            row(3, "s_branch 65531", "BFA0FFFB", 4),
        ],
    }
    assert [r["id"] for r in new["pcs"]] == ids
    lgkm.check_binary(original, new, proof, order)
    for i in range(5):
        bad = deepcopy(new)
        bad["pcs"][i]["encoding"] = "BFA0FFFC"
        with pytest.raises(ValueError):
            lgkm.check_binary(original, bad, proof, order)
    with pytest.raises(ValueError):
        lgkm.check_binary(original, new, proof, [0, 1, 2, 3])
    with pytest.raises(ValueError):
        lgkm.check_binary(original, dict(new, metadata="changed"), proof, order)
