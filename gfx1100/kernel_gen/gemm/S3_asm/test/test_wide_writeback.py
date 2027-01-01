"""Replay the generated transfer instructions with each FP32 tagged by its C address."""

import operator
from pathlib import Path

import pytest

from asm_opt.depctr import validate
from gemm_pipeline import analyze_resources, lds_writeback
from hardware import PROFILE_PATH, load_profile
from scheduler.search import pair_lds
from S3_asm.lower import emit
from S3_asm.product import Product, admit
from S3_asm.product_isa import accumulator_base, addresses
from S3_asm.test.test_products import baseline


def wide(path, grid, repeats, width=16, group=1, layout="compact", n_permutation=None, slots=None, *, core_entry=False):
    b = baseline(path, grid, repeats)
    hw = load_profile(PROFILE_PATH)
    b.pipe["writeback"] = b.cand["writeback"] = lds_writeback(b.pipe, width, group, layout, n_permutation, slots, core_entry=core_entry)
    b.pipe["launch_contract"]["ld_multiple"][2] = width // 4
    b.cand["lds"] = analyze_resources(b.pipe, hw)["lds_bytes"]
    if path in ("A", "B"):
        assert pair_lds(b.pipe, hw) == path
    return b


def initialize(r, wave, lane, ldc, acc):
    # Nonzero TG origin and LD padding, independent of emitted byte arithmetic.
    regs = dict(s3=32*wave, s15=ldc, s16=r.bm, s17=r.bn)
    row, col = divmod(wave, r.wn)
    for cell in range(r.m*r.n):
        i, j = divmod(cell, r.n)
        if r.pair_axis == "A":
            i ^= wave % 2
        if r.pair_axis == "B":
            j ^= wave % 2
        for e in range(8):
            m = r.bm + 16*(row*r.m+i) + 2*e + lane//16
            n = r.bn + 16*(col*r.n+j) + lane%16
            if r.n16:
                physical = 2*e + lane//16
                m = r.bm + 16*(row*r.m+i) + lane%16
                n = r.bn + 16*(col*r.n+j) + physical//2 + 8*(physical%2)
            regs[f"v{acc+8*cell+e}"] = 4*(m*ldc+n)
    return regs


def execute(x, regs, lane, wave, scratch, seen, wb, acc):
    width = wb["width_B"]
    op, dst, *args = x.text.replace(",", "").split()
    if op == "v_mbcnt_lo_u32_b32":
        regs[dst] = lane
    elif op.startswith("ds_"):
        offset = int(args[-1].split(":")[1])
        store = op.startswith("ds_store_")
        addr = regs[dst if store else args[0]] + offset
        first = (int(args[0][1:]) if op == "ds_store_b32"
                 else int(args[0][2:].split(":")[0]) if store
                 else min(int(reg[1:]) for reg in x.writes))
        cell, e = divmod(first - acc, 8)
        slot = cell % wb["fragments_per_pass"]
        count = 1 if op == "ds_store_b32" else width//4
        row, col = divmod(32*e + lane*count, 16)
        if store and wb.get("n_permutation") == 16:
            row, col = lane%16, 8*(lane//16) + e
        if wb["layout"] == "xor" and row%2:
            col ^= 8
        assert addr == (wave*wb["wave_stride_B"] + slot*wb["fragment_stride_B"]
                        + row*wb["row_stride_B"] + 4*col)
        assert (addr + 4*count - 1)//wb["wave_stride_B"] == wave
        if store:
            for k in range(count):
                assert addr + 4*k not in scratch
                scratch[addr + 4*k] = regs[f"v{first+k}"]
        else:
            assert op == f"ds_load_b{8*width}" and addr % width == 0 and len(x.writes) == width//4
            for k, reg in enumerate(sorted(x.writes, key=lambda reg: int(reg[1:]))):
                regs[reg] = scratch.pop(addr + 4*k)
    elif op == f"global_store_b{8*width}":
        assert args[1] == "s[8:9]" and regs[dst] % width == 0
        first = int(args[0][1:]) if width == 4 else int(args[0][2:].split(":")[0])
        for k in range(width//4):
            address = regs[dst] + 4*k
            assert address == regs[f"v{first+k}"] and address not in seen
            seen.add(address)
    else:
        fn = {
            "s_and_b32": operator.and_, "s_lshr_b32": operator.rshift,
            "s_lshl_b32": operator.lshift, "s_add_u32": operator.add,
            "s_mul_i32": operator.mul, "s_mov_b32": lambda a: a,
            "s_xor_b32": operator.xor, "v_xor_b32": operator.xor, "v_and_b32": operator.and_,
            "v_mul_lo_u32": operator.mul, "v_add_nc_u32": operator.add,
            "v_sub_nc_u32": operator.sub, "v_lshrrev_b32": lambda a, b: b >> a,
            "v_lshlrev_b32": lambda a, b: b << a,
            "v_lshl_add_u32": lambda a, b, c: (a << b) + c,
        }[op]
        regs[dst] = fn(*(regs[a] if a in regs else int(a) for a in args))


@pytest.mark.parametrize("path,grid,repeats", [
    ("", (1, 1), (2, 2)), ("A", (1, 4), (4, 1)),
    ("B", (4, 1), (1, 4)), ("AB", (3, 2), (2, 3)),
    ("", (1, 2), (3, 3)),  # Odd count leaves a short tail even with two physical slots.
])
@pytest.mark.parametrize("width", [4, 8, 16])
@pytest.mark.parametrize("layout,group", [
    ("compact", 1), ("compact", 2), ("padded", 3), ("xor", 3), ("compact", None),
    ("padded", None), ("xor", None),
])
def test_scatter_gather_and_store(path, grid, repeats, width, layout, group, tmp_path):
    group = group or repeats[0]*repeats[1]
    replay(path, grid, repeats, width, layout, group, tmp_path)


@pytest.mark.parametrize("path,grid,repeats", [
    ("", (1, 1), (2, 2)), ("A", (1, 4), (4, 1)),
    ("B", (4, 1), (1, 4)), ("AB", (3, 2), (2, 3)),
    ("", (1, 2), (3, 3)),
])
@pytest.mark.parametrize("group", [1, 2])
def test_n16_output(path, grid, repeats, group, tmp_path):
    replay(path, grid, repeats, 16, "compact", group, tmp_path, 16)


def replay(path, grid, repeats, width, layout, group, tmp_path, n_permutation=None):
    b = admit(wide(path, grid, repeats, width, group, layout, n_permutation))
    wb = b.pipe["writeback"]
    r = Product(b)
    assert r.lds >= wb["scratch_B"]
    structured, flat = emit(b, tmp_path)
    for p in (structured, flat):
        validate(p, mandatory=True)
    code = flat.code[flat.labels[".Lconsume"]:]
    if r.n16:
        assert all(x.op.endswith("_b128") for x in flat.code if x.memory in
                   ("global:R", "global:W", "ds:R", "ds:W"))
        assert not any(x.op.startswith(("v_mov", "v_perm", "ds_perm", "ds_bperm", "ds_swizzle"))
                       for x in code)
        load = next(x.id for x in flat.code if x.op == "global_load_b128")
        zero = next(x.id for x in flat.code if x.op == "v_mov_b32" and x.text.endswith(", 0"))
        wait = next(x.id for x in flat.code if "vmcnt(" in x.text)
        assert load < zero < wait
        assert_n16_inputs(r, flat, load)
    assert code[0].text == "s_waitcnt vmcnt(0) lgkmcnt(0)"
    assert code[2].op == "s_barrier"
    assert sum(x.op == f"global_store_b{8*width}" for x in code) == 32//width*r.m*r.n
    # Every pass must drain all publications before the first reload. A short
    # tail uses only its own live slots and never reads stale accumulators.
    accesses = [x.memory for x in code if x.memory in ("ds:W", "ds:R", "global:W")]
    expected = []
    for i in range(0, r.m*r.n, group):
        count = min(group, r.m*r.n-i)
        expected.extend(["ds:W"]*((2 if r.n16 else 8)*count))
        expected.extend(["ds:R"]*(32//width*count))
        expected.extend(["global:W"]*(32//width*count))
    assert accesses == expected
    acc = accumulator_base(r, addresses(r)[1])
    seen = set()
    for wave in range(r.waves):
        lanes = [initialize(r, wave, lane, 2*r.bn+width//4, acc) for lane in range(32)]
        scratch = {}
        pending = None
        for x in code[3:-1]:
            if x.op == "s_waitcnt_depctr":
                continue
            if x.op in ("s_waitcnt", "s_waitcnt_vscnt"):
                assert x.text == ("s_waitcnt_vscnt null, 0" if pending == "global:W"
                                  else "s_waitcnt lgkmcnt(0)")
                pending = None
                continue
            assert not pending or pending == x.memory and pending.startswith("ds:")
            pending = x.memory
            for lane, regs in enumerate(lanes):
                execute(x, regs, lane, wave, scratch, seen, wb, acc)
        assert not pending and not scratch
    assert len(seen) == r.bm*r.bn


@pytest.mark.parametrize("slots", [1, 2])
def test_pipeline_tail(slots, tmp_path):
    b = wide("", (1, 2), (3, 3), 16, 4, "compact", 16, slots)
    _, flat = emit(admit(b), tmp_path)
    wb = b.pipe["writeback"]
    r = Product(b)
    code = flat.code[flat.labels[".Lconsume"]+3:-1]
    sequence = [x.memory if x.memory else "wait" for x in code
                if x.memory or x.text == "s_waitcnt lgkmcnt(0)"]
    expected = []
    batch = 4 // slots
    stripes = (9 + batch - 1) // batch
    for t in range(stripes + 2):
        if t:
            expected.append("wait")
        for stage in ("WRS" if slots == 2 else "RWS"):
            i = t - "WRS".index(stage)
            if 0 <= i < stripes:
                if slots == 1 and stage == "W" and t:
                    expected.append("wait")
                expected.extend([dict(W="ds:W", R="ds:R", S="global:W")[stage]]
                                * (2 * min(batch, 9 - i*batch)))
    assert sequence == expected
    acc = accumulator_base(r, addresses(r)[1])
    seen = set()
    for wave in range(r.waves):
        lanes = [initialize(r, wave, lane, 2*r.bn+4, acc) for lane in range(32)]
        scratch = {}
        for x in code:
            if not x.op.startswith("s_wait"):
                for lane, regs in enumerate(lanes):
                    execute(x, regs, lane, wave, scratch, seen, wb, acc)
        assert not scratch
    assert len(seen) == r.bm*r.bn
    wb["pipeline"]["events"][1]["wait"] = False
    with pytest.raises(ValueError, match="writeback contract"):
        Product(b)


def test_reject_writeback_drift():
    b = wide("", (1, 1), (2, 2))
    b.cand["writeback"] = dict(b.pipe["writeback"], width_B=4)
    with pytest.raises(ValueError, match="writeback handoff"):
        Product(b)
    b.pipe["writeback"] = b.cand["writeback"]
    with pytest.raises(ValueError, match="writeback contract"):
        Product(b)


@pytest.mark.parametrize("width", [4, 8, 16])
@pytest.mark.parametrize("layout", ["compact", "padded", "xor"])
def test_linked_writeback_preserves_prefetch(width, layout, tmp_path):
    from asm_opt.harness import ROCM
    from S3_asm.bench import prepare_code_object
    from S3_asm.inst_prefetch import source_distance

    if not (ROCM / "llvm/bin/clang").is_file():
        pytest.skip("ROCm LLVM required for gfx1100 CO tests")
    b = wide("AB", (2, 2), (2, 3), width, 4, layout)
    b.pipe["inst_prefetch_distance"] = 2
    name = b.cand["kernel_symbol"]
    structured, flat = emit(admit(b), tmp_path)
    assert source_distance(structured.source) == source_distance(flat.source) == 2
    for suffix in (".s", ".flat.s"):
        source = tmp_path / (name + suffix)
        # The ordinary build path audits Mode 2, linked prefetch bytes and guard.
        artifact = prepare_code_object(name, source, None, tmp_path / ("build" + suffix))
        m, n = b.pipe["wave_repeat_mn"]
        assert Path(artifact["isa"]).read_text().count(f"global_store_b{8*width}") == 32//width*m*n


def test_archive_single_fragment_has_identical_isa(tmp_path):
    from gemm_pipeline import replay_writeback

    b = wide("", (1, 1), (2, 2))
    _, current = emit(admit(b), tmp_path / "current")
    b.cand["writeback"] = b.pipe["writeback"] = replay_writeback(b.pipe, dict(width_B=16))
    program, old = emit(admit(b), tmp_path / "legacy")
    assert ".macro store_lds_c src" in program.source
    assert [x.text for x in old.code] == [x.text for x in current.code]


@pytest.mark.parametrize("field", ["wave_stride_B", "fragment_stride_B", "row_stride_B", "passes", "tail_fragments", "fragments_per_pass"])
def test_reject_changed_geometry(field):
    b = wide("", (1, 1), (2, 2), group=3, layout="padded")
    b.pipe["writeback"][field] += 1
    with pytest.raises(ValueError, match="writeback contract"):
        Product(b)


def assert_n16_inputs(r, flat, load):
    """Replay the emitted B consumers, including odd-wave fragment pairing."""
    start = next(x.id for x in flat.code if x.op == "v_readfirstlane_b32") + 1
    setup = [x for x in flat.code[start:load] if x.op.startswith("v_")]
    owners = addresses(r)[1]
    for tid in range(r.threads):
        wave, lane = divmod(tid, 32)
        regs = dict(v0=tid, s13=320, s14=328, s16=r.bm, s17=r.bn)
        for x in setup:
            execute(x, regs, lane, wave, None, None, r.p["writeback"], None)
        for side, axis, ld, repeats in (("A", wave//r.wn, 320, r.m),
                                         ("B", wave%r.wn, 328, r.n)):
            physical = lane % 16
            local = physical if side == "A" or r.permute_copy else physical//2 + 8*(physical%2)
            origin = 16*axis*repeats + local
            for (kind, owner, index), reg in owners.items():
                if owner != side:
                    continue
                if kind.startswith("read"):
                    flip = (r.pair_axis == side and wave%2) ^ (kind == "read_odd")
                    row = origin + 16*flip
                    expected = 16*(row ^ (index*r.factor % 8))
                elif kind == "global" and side == "B" and r.permute_copy:
                    row, k = divmod(tid + index*r.threads, r.chunks)
                    col = (row & ~15) + (row%16)//2 + 8*(row%2)
                    expected = 2*ld*(r.bn + col) + 16*k
                elif kind == "global" and side not in r.rings:
                    expected = 2*ld*(r.rows[side] + origin + 16*index)
                else:
                    continue
                assert regs[f"v{reg}"] == expected
    for x in flat.code:
        if x.kind != "wmma":
            continue
        _, b, a, _ = x.text.split(None, 1)[1].split(", ")
        for src, side in ((b, "B"), (a, "A")):
            assert int(src[2:].split(":")[0]) in {
                r.slot(side, j, q, u) for j in range(len(r.depths[side]))
                for q in range(r.period) for u in range(r.slices)
            }


@pytest.mark.parametrize("path", ["", "A", "B", "AB"])
def test_core_entry_and_n16_copy(path, tmp_path):
    from S3_asm.generate import render
    b = wide(path, (2, 2), (2, 2), 16, 2, "compact", 16, 2, core_entry=True)
    r = Product(b)
    assert r.permute_copy == ("B" in path)
    hip = render(b, "hip")
    assert ("row & ~15u" in hip) == r.permute_copy
    assert ("lane_row16 >> 1" in hip) != r.permute_copy
    _, flat = emit(admit(b), tmp_path)
    i = flat.labels[".Lperiod"]
    assert flat.code[i-3].text == "s_waitcnt_depctr depctr_va_vdst(0)"
    load = next(x.id for x in flat.code if x.op == "global_load_b128")
    clear = next(x.id for x in flat.code if x.op == "v_mov_b32" and x.text.endswith(", 0"))
    assert load < clear < i-3
    assert_n16_inputs(r, flat, load)
