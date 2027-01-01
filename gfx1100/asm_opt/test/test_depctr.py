import pytest
from asm_opt.depctr import protect, validate, binary
from asm_opt.frontend import parse
from gpu_sim.depctr import MODE2, DRAIN

M = "v_wmma_f32_16x16x16_f16 v[40:47], v[8:15], v[16:23], v[40:47]"
L = "ds_load_b128 v[12:15], v3"


@pytest.mark.parametrize(
    "producer,consumer",
    [
        (M, L),
        (M, "global_load_b32 v22, v1, s[2:3]"),
        ("v_add_f32 v4, v2, v3", "global_load_b32 v4, v1, s[2:3]"),
        ("v_mov_b32 v3, 0", L),
        ("v_exp_f32 v6, v3", "ds_store_b32 v1, v6"),
        (M, "global_store_b32 v2, v45, s[0:1]"),
    ],
)
def test_protect(producer, consumer):
    s = "\n".join(
        [MODE2, producer, "s_waitcnt lgkmcnt(0)", "s_barrier", consumer, "s_endpgm"]
    )
    with pytest.raises(ValueError, match="VA|va_vdst"):
        parse(s)
    fixed = protect(s)
    assert fixed.count(DRAIN) == 1 and protect(fixed) == fixed
    for wait in ["s_waitcnt_depctr 0xffe3", DRAIN.replace("(0)", "(1)")]:
        with pytest.raises(ValueError):
            parse(fixed.replace(DRAIN, wait))


def test_loop_and_join():
    for body in [
        [".L:", L, M, "s_cbranch_scc1 .L"],
        [M, "s_cbranch_scc1 .L", DRAIN, ".L:", L],
    ]:
        src = "\n".join([MODE2, *body, "s_endpgm"])
        with pytest.raises(ValueError, match="va_vdst"):
            parse(src)
        validate(parse(protect(src)), mandatory=True)
    assert DRAIN not in protect(
        "\n".join([MODE2, M, "ds_load_b128 v[28:31], v3", "s_endpgm"])
    )


def test_reorder():
    p = parse("\n".join([MODE2, L, M, "s_endpgm"]))
    with pytest.raises(ValueError, match="va_vdst"):
        validate(p, [0, 2, 1, 3])
    for s in [L, MODE2 + "\n" + MODE2, L + "\n" + MODE2, MODE2[:-1] + "1"]:
        with pytest.raises(ValueError):
            validate(parse(s), mandatory=True)


def test_binary_entry():
    s = "0000000000001000 <foo>:\n s_setreg_imm32_b32 hwreg(26, 0, 2), 2 // 1000: B980081A 00000002\n s_endpgm // 1008: BFB00000"
    binary(s, "foo")
    with pytest.raises(ValueError):
        binary(s.replace("00000002", "00000001"), "foo")


def test_retime():
    from asm_opt.micro.depctr import variants, binary_order

    seq = [MODE2, ".L:", M, "s_waitcnt lgkmcnt(0)", DRAIN, "ds_load_b32 v60, v1", L, "s_branch .L"]
    p = parse("\n".join(seq))
    ids = list(range(len(p.code)))
    rows = list(variants(p, [dict(positions=ids[1:])]))
    assert rows
    for _, child, proof in rows:
        order, changes = binary_order(ids, proof)
        assert not changes and order.index(1) < order.index(3) < order.index(5)
        assert [x.text for x in child.code] == [p.code[i].text for i in order]
    p = parse("\n".join([MODE2, M, DRAIN, "ds_load_b32 v60, v1", "s_endpgm"]))
    rows = list(variants(p, [dict(positions=[1, 2, 3])]))
    assert any(proof["depctr"]["limits"] for _, _, proof in rows)


def test_joint_redundancy():
    from asm_opt.micro.depctr import variants

    p = parse("\n".join([MODE2, M, DRAIN, DRAIN, L, "s_endpgm"]))
    rows = list(variants(p, [dict(positions=[1, 2, 3, 4])]))
    assert rows
    for _, child, _ in rows:
        assert DRAIN in child.source
        validate(child, mandatory=True)


def test_partial_fifo_proof():
    first = "v_exp_f32 v1, v6"
    second = "v_rcp_f32 v2, v7"
    wait = DRAIN.replace("(0)", "(1)")
    def check(body):
        parse("\n".join([MODE2, first, *body, wait, "ds_load_b32 v6, v0", "s_endpgm"]))
    check([second])
    check([".L:", second, "s_cbranch_scc0 .L"])
    for body in [["s_mov_b32 exec_lo, 0", second], [M], ["v_add_f32 v2, v7, v8"], ["s_cbranch_scc1 .L", second, ".L:"],
                 [second, first], [second, DRAIN.replace("(0)", "(2)"), first]]:
        with pytest.raises(ValueError, match="va_vdst"):
            check(body)
    parse("\n".join([MODE2, first, *([second]*18), DRAIN.replace("(0)", "(14)"), "ds_load_b32 v1, v0", "s_endpgm"]))


@pytest.mark.parametrize("before", [
    "v_add_nc_u32 v3, v1, v2",   # address RAW
    "v_sub_nc_u32 v6, v10, v7",  # late read of a returning lane (WAR)
    "v_mov_b32 v9, -1",          # overlapping destination WAW
])
@pytest.mark.parametrize("edge", ["next", "backedge"])
def test_bounded_packet_lifetimes(before, edge):
    load = "buffer_load_b128 v[8:11], v3, s[8:11], 0 offen"
    # Neither a VM drain nor a group rendezvous retires pending VA work.
    tail = [before, "s_waitcnt vmcnt(0)", "s_barrier"]
    body = [*tail, load] if edge=="next" else [
        ".Lagain:", load, "s_waitcnt vmcnt(0)", *tail, "s_cbranch_scc1 .Lagain",
    ]
    source = "\n".join([MODE2, *body, "s_endpgm"])
    with pytest.raises(ValueError, match="va_vdst"):
        parse(source)
    repaired = protect(source)
    validate(parse(repaired), mandatory=True)
    assert repaired.count(DRAIN)==1
    with pytest.raises(ValueError, match="va_vdst"):
        parse(repaired.replace(DRAIN, DRAIN.replace("(0)", "(1)")))
