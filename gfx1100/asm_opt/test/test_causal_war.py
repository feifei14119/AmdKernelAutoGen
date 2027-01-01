"""No prior workload, device or timings. Test a complete kernel and linked code."""
from dataclasses import replace

import pytest

from asm_opt.depctr import MODE2, DRAIN, binary, validate, war_proof, wait_trials, _analyse
from asm_opt.frontend import parse
from asm_opt.test.kernels.generate import HEADER, FOOTER


W = DRAIN.replace("(0)", "(1)")
U = "v_add_nc_u32 v9, v3, v7"
V = "v_xor_b32 v8, v9, v5"
L = "ds_load_b32 v3, v2"
OP = "v_wmma_f32_16x16x16_f16"
M = OP + " v[32:39], v[8:15], v[16:23], v[32:39]"
N = OP + " v[32:39], v[0:7], v[24:31], v[32:39]"
R = "global_load_b128 v[8:11], v1, s[4:5]"


def source(*rows):
    meta = FOOTER[FOOTER.index(".Lend:"):].format(name="trial")
    return "\n".join([".text", "trial:", MODE2, *rows, "s_endpgm", meta])


def check(*rows):
    p = parse(source(*rows))
    validate(p, range(len(p.code)), mandatory=True)
    return war_proof(p)


def reject(*rows):
    with pytest.raises(ValueError, match="va_vdst"):
        check(*rows)


def test_word_and_matrix_full_paths():
    assert check(U, V, W, L) == [
        dict(reader=1, sources=[3], witnesses=[
            dict(consumer=2, wait=3, overwrite=4, sources=[3])
        ])
    ]
    assert check(M, N, W, R)[0]["sources"] == [8, 9, 10, 11]
    assert check(M, N, W, R, "ds_load_b128 v[12:15], v1")[0]["sources"] == list(range(8, 16))
    assert check(M, N, DRAIN, R) == []
    assert check("v_add_nc_u32 v9, v3, v9", "v_add_nc_u32 v9, v5, v9", W, L)
    # Two independent old readers each need their own causal proof.
    other = U.replace("v9", "v10")
    assert [r["reader"] for r in check(U, other, V, V.replace("v9", "v10"), W, L)] == [1, 2]
    reject(U, other, V, W, L)


@pytest.mark.parametrize("rows", [
    (U, W, V, L), (U, V, L, W), (U, V, W.replace("(1)", "(2)"), L),
    (U, "v_mov_b32 v9, 1", V, W, L), (U, V.replace("v5", "v3"), W, L),
    (U, V.replace("v9", "v6"), W, L), (U, V, W, L, "ds_load_b32 v7, v1", "ds_load_b32 v9, v1"),
    (U, V, W, "ds_load_b32 v3, v9"), (U, V, W, L, "ds_store_b32 v2, v9"),
    ("ds_load_b32 v9, v2", U, V, W, L),
    (U, V, W, "flat_load_b32 v3, v[20:21]"), (U, V, W, "global_load_b32 v3, v2, s[4:5] tfe"),
    (U, V, W, "ds_load_b64 v3, v2"), (U, V, W, "ds_load_b32 v3, v2 gds"),
    (U, V, W, "ds_load_b32 v8, v2", L), (U, "s_singleuse_vdst 1", V, W, L),
    ("s_singleuse_vdst 2", U, V, W, L), ("s_mov_b32 exec_lo, 0", U, V, W, L),
    ("s_mov_b32 s126, 0", U, V, W, L), ("s_and_saveexec_b32 s2, s3", U, V, W, L),
    (U, V + " row_shl:1", W, L), (U, V.replace("v9", "v9.l"), W, L),
    (M, N.replace("_f16", "_bf16"), W, R), (M, N.replace("[32:39]", "[31:38]"), W, R),
    (M, N.replace("v[32:39]", "v[32:38]"), W, R), (M, N + " neg_lo:[0,0,1]", W, R),
    (M, N.replace("v[0:7]", "v[8:15]"), W, R),
    (M, "v_add_nc_u32 v4, v32, v7", W, R), (M, "v_mov_b32 v39, 0", N, W, R),
    (M, N, W, R, "global_store_b32 v1, v32, s[4:5]"),
])
def test_refuse(rows):
    reject(*rows)


def test_cfg_universal_not_existential():
    split = "s_cbranch_scc1 .other"
    assert check(U, split, V, W, "s_branch .join", ".other:", DRAIN, ".join:", L)
    rows = check(U, split, V, W, "s_branch .join", ".other:", V, W, ".join:", L)
    assert [(x["consumer"], x["wait"]) for x in rows[0]["witnesses"]] == [(3, 4), (6, 7)]
    reject(U, split, V, "s_branch .join", ".other:", W, ".join:", L)
    reject(U, split, V, W, ".other:", L)
    assert check(".again:", L, "s_waitcnt lgkmcnt(0)", U, V, W, "s_cbranch_scc0 .again")
    reject(".again:", L, "s_waitcnt lgkmcnt(0)", U, "s_cbranch_scc0 .again", V, W)
    reject(".again:", U, V, W, L, U, "s_cbranch_scc0 .again", L)


def test_counter_capacity_and_full_reset():
    filler = ["v_mov_b32 v20, 1"] * 30
    assert check(*filler[:-1], U, V, W, L)
    reject(*filler, U, V, W, L)
    reject(*filler, U, V, W, W, L)
    assert check(*filler, *filler, DRAIN, U, V, W, L)
    reject(".again:", U, "s_cbranch_scc0 .again", V, W, L)


def test_no_virtual_credits():
    p = parse(source(U, V, W, L))
    with pytest.raises(ValueError):
        _analyse(p, None)
    assert _analyse(p, None, repair=True) == {4}
    assert not wait_trials(p)(list(range(len(p.code))), {})
    with pytest.raises(ValueError):
        validate(p, [0, 2, 1, 3, 4, 5])
    with pytest.raises(ValueError):
        war_proof(replace(p, source=source(U, U, W, L)))
    with pytest.raises(ValueError):
        parse("\n".join([MODE2, U, V, W, L, "s_endpgm"]))


@pytest.mark.parametrize("key,wrong", [
    (".amdhsa_wavefront_size32 1", ".amdhsa_wavefront_size32 0"),
    (".wavefront_size: 32", ".wavefront_size: 64"),
    (".reqd_workgroup_size: [128, 1, 1]", ".reqd_workgroup_size: [33, 1, 1]"),
    (".reqd_workgroup_size: [128, 1, 1]", ""),
    ("--gfx1100", "--gfx1200"),
])
def test_launch_contract(key, wrong):
    with pytest.raises(ValueError):
        parse(source(U, V, W, L).replace(key, wrong))


def test_llvm_roundtrip_numeric_cfg(tmp_path):
    from asm_opt import harness

    if not (harness.ROCM / "llvm/bin/clang").exists():
        pytest.skip("requires ROCm LLVM, no device")
    body = ["s_branch .Lbody", ".Lagain:", "s_nop 0", ".Lbody:", U,
            "s_cbranch_scc1 .Lv", ".Lv:", V, W,
            L, "s_waitcnt lgkmcnt(0)", "s_cbranch_scc0 .Lagain"]
    text = (HEADER + "\n".join(body) + "\n" + FOOTER).format(name="trial")
    p = parse(text)
    out = tmp_path / "build"
    built = harness.build(out, text, "trial", list(range(len(p.code))))
    dump = (out / "kernel.isa").read_text()
    meta = (out / "metadata.txt").read_text()
    assert built["pcs"] and "BF881F9F" in dump
    binary(dump, "trial", metadata=meta)
    with pytest.raises(ValueError):
        binary(dump, "trial")
    with pytest.raises(ValueError):
        binary(dump, "trial", metadata=meta.replace("trial.kd", "other.kd"))
    with pytest.raises(ValueError, match="machine code"):
        binary(dump.replace("BF881F9F", "BF882F9F"), "trial", metadata=meta)
    with pytest.raises(ValueError, match="machine code"):
        binary(dump.replace("BF881F9F", "BF881F9E"), "trial", metadata=meta)
    # Force a real forward skip of the consumer on one path, leaving the
    # textual offset unchanged to ensure that the encoded offset wins.
    unsafe = dump.replace("BFA20000", "BFA20001")
    assert dump != unsafe
    with pytest.raises(ValueError, match="va_vdst"):
        binary(unsafe, "trial", metadata=meta)



def test_only_first_example_after_wait_and_redefinition_guard():
    assert check(U, V, W, L, "s_waitcnt lgkmcnt(0)", L)[0]["witnesses"] == [
        dict(consumer=2, wait=3, overwrite=4, sources=[3])
    ]
    reject(U, "v_mov_b32 v9_lo, 0", V, W, L)
    reject(M, N.replace("v[32:39]", "v[40:47]", 1), W, R)
    assert check("s_mov_b32 s10, exec_lo", U, V, W, L)


def test_clock_reply_does_not_authorize_arbitrary_messages():
    msg = "s_sendmsg_rtn_b64 s[2:3], 0x83"
    assert check(msg, "s_waitcnt lgkmcnt(0)", U, V, W, L)
    reject(msg.replace("0x83", "0x80"), "s_waitcnt lgkmcnt(0)", U, V, W, L)
    reject(U, V, W, msg, L)


@pytest.mark.parametrize("distance", ["1", "2", "3", "0x3"])
def test_instruction_prefetch_is_fixed_and_has_no_address_or_war_effect(distance):
    from asm_opt.lds_address import _known

    hint = "s_set_inst_prefetch_distance " + distance
    p = parse(source(hint, U, V, W, L))
    assert _known(p.code[1]) and p.code[1].fixed
    assert check(hint, U, V, W, L)[0]["reader"] == 2
    reject(hint, U, W, L)
    ids = list(range(len(p.code)))
    ids[1], ids[2] = ids[2], ids[1]
    with pytest.raises(ValueError, match="moved control"):
        validate(p, ids, mandatory=True)


@pytest.mark.parametrize("arg", ["0", "4", "s1", "1, s2"])
def test_invalid_prefetch_cannot_supply_proof(arg):
    from asm_opt.lds_address import _known

    hint = "s_set_inst_prefetch_distance " + arg
    assert not _known(parse(source(hint)).code[1])
    reject(hint, U, V, W, L)


def test_reused_operand_facts_still_check_source_metadata_and_paths():
    from asm_opt.causal_war import _operand_facts
    _operand_facts.cache_clear()
    want = check(U, V, W, L)
    before = _operand_facts.cache_info().hits
    assert check(U, V, W, L) == want
    assert _operand_facts.cache_info().hits > before
    reject(U, V, W, L, "ds_load_b32 v9, v2")
    with pytest.raises(ValueError):
        parse(source(U, V, W, L).replace("--gfx1100", "--gfx1200"))
