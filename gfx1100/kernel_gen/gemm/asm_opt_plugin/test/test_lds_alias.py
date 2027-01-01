"""TG-wide address semantics, independent of an existing GEMM source."""

from types import SimpleNamespace as Obj

import pytest
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro.coordinates import Frame
from asm_opt.semantic import contract

from asm_opt_plugin.lds_alias import disjoint


def example(
    *,
    threads=64,
    offset=1024,
    extra="",
    cut="s_waitcnt lgkmcnt(0)",
    read=None,
    base=9,
    split=False,
    first="s_nop 0",
):
    src = f"""entry:
{MODE2}
v_lshlrev_b32 v{base}, 4, v0
v_mov_b32 v12, v{base}
{extra}
{DRAIN}
body:
{first}
ds_store_b128 v{base}, v[24:27] offset:0
{cut}
{read or f"ds_load_b128 v[32:35], v12 offset:{offset}"}
s_waitcnt lgkmcnt(0)
s_cbranch_scc1 body
s_endpgm
.amdhsa_kernel entry
.amdhsa_group_segment_fixed_size 4096
.amdhsa_wavefront_size32 1
.amdhsa_system_vgpr_workitem_id 0
.end_amdhsa_kernel
.amdgpu_metadata
.reqd_workgroup_size: [{threads}, 1, 1]
.end_amdgpu_metadata
"""
    p = parse(src)
    n = len(p.code)
    a = p.labels["body"]
    b = n - 1
    wr = next(i for i, x in enumerate(p.code) if x.memory == "ds:W")
    rd = next(i for i, x in enumerate(p.code) if x.memory == "ds:R")
    waves = threads // 32
    ops = {
        i: {
            "tile": 0,
            "operand": side,
            "event": ["packet", 0, 0],
            "address": p.code[i].text.split(None, 1)[1],
        }
        for i, side in ((wr, "A"), (rd, "B"))
    }
    loops = [{"positions": list(range(a, b)), "period": 2 if split else 1}]
    steps = [[a, rd], [rd, b]] if split else [[a, b]]
    attrs = {
        "waves": waves,
        "slots": {"A": {"lds": 1}, "B": {"lds": 1}},
        "operator": "gemm",
    }
    doc = contract(
        p,
        entry="entry",
        design="test",
        steps=steps,
        loops=loops,
        operations=ops,
        attributes=attrs,
    )
    if split:
        ops[rd]["tile"] = 1
    cand = {"threads": threads, "lds": 4096, "kernel_symbol": "entry"}
    pipe = {"waves_per_tg": waves, "rings": attrs["slots"], "tiles_per_round": 1}
    space = Obj(
        program=p,
        mapped=Obj(doc=doc, base=Obj(cand=cand, pipe=pipe)),
        loops=loops,
        scopes=[list(range(i + 1, j)) for i, j in steps],
    )
    return space, (wr, rd)


def pairs(s, p=None, *, frame=None, loops=None):
    n = len(s.program.code)
    return disjoint(
        s,
        p or s.program,
        list(range(n)),
        {"disjoint": [[0, 1]]},
        loops or s.loops,
        frame=frame or Frame.initial(n),
    )


@pytest.mark.parametrize("base", [1, 9, 129])
def test_full_tg_not_lane_by_lane(base):
    s, pair = example(base=base)
    assert pairs(s) == frozenset([pair])
    # Same instruction stream. An additional wave makes the write overlap
    # precisely the section read by a different wave.
    s, _ = example(base=base, threads=96)
    assert not pairs(s)
    s, _ = example(base=base, offset=512)
    assert not pairs(s)
    # Four bytes overlap at the end of the final 16-byte write.
    s, _ = example(base=base, read="ds_load_b32 v40, v12 offset:1020")
    assert not pairs(s)
    # Equal slot names are not themselves evidence of a byte collision.
    s, pair = example(base=base)
    s.mapped.doc["instructions"][pair[1]]["operation"]["operand"] = "A"
    assert pairs(s) == {pair}


def test_all_path_setup_and_version_kills():
    both = "s_cbranch_scc0 join\nv_lshlrev_b32 v12, 4, v0\njoin:"
    s, pair = example(extra=both)
    assert pairs(s) == {pair}
    for kw in (
        {"extra": both.replace("4, v0", "5, v0")},
        {"extra": "v_mov_b32 v12, s7"},
        {"extra": "v_sub_nc_u32 v12, 0, v0"},
        {"extra": "s_mov_b32 exec_lo, -1"},
        {"cut": "v_mov_b32 v12, 0\n" + DRAIN},
        {"cut": "s_barrier"},
        {"cut": "s_cbranch_scc0 join\njoin:"},
        {"offset": 1025},
        {"offset": 3088},
        {"split": True},
    ):
        s, _ = example(**kw)
        assert not pairs(s)


def test_address_binding_after_color_and_frame_edits():
    s, (wr, rd) = example()
    p = s.program
    # An inserted guard shifts the read PC. A recolored data result still
    # has the original address, so only the new coordinate can be used.
    text = p.source.replace("ds_load_b128 v[32:35]", DRAIN + "\nds_load_b128 v[44:47]")
    q = parse(text)
    frame = Frame.initial(len(p.code)).apply(list(range(len(p.code))), [rd])
    positions = s.loops[0]["positions"]
    loops = [dict(s.loops[0], positions=positions + [positions[-1] + 1])]
    assert pairs(s, q, frame=frame, loops=loops) == {(wr, rd + 1)}
    assert not pairs(s, q, frame=frame)
    assert not pairs(s, q, loops=loops)
    for before, after in (
        ("v12 offset:1024", "v9 offset:1024"),
        ("offset:1024", "offset:0"),
        ("v[32:35]", "v[9:12]"),
        ("v_mov_b32 v12, v9", "v_mov_b32 v12, v0"),
        ("[64, 1, 1]", "[32, 2, 1]"),
        ("workitem_id 0", "workitem_id 1"),
    ):
        assert not pairs(s, parse(p.source.replace(before, after)))
    assert not disjoint(Obj(), p, [], {}, [], frame=None)
    s.mapped.doc["instructions"][rd]["operation"]["tile"] = 1
    assert not pairs(s)


def test_bidirectional_all_pairs_across_wait():
    s, (wr, rd) = example(
        cut="ds_load_b128 v[40:43], v12 offset:2048\ns_waitcnt lgkmcnt(0)"
    )
    # Bind the additional read's metadata by physical ID.
    second = rd + 2
    rows = s.mapped.doc["instructions"]
    rows[second]["operation"] = dict(
        rows[rd]["operation"], address=rows[second]["isa"].split(None, 1)[1]
    )
    assert pairs(s) == {(wr, rd), (wr, second)}
    ids = list(range(len(s.program.code)))
    ids[wr], ids[rd] = ids[rd], ids[wr]
    q = parse(s.program.render(ids))
    frame = Frame.initial(len(ids)).apply(ids)
    assert pairs(s, q, frame=frame) == {(wr, rd), (rd, second)}
