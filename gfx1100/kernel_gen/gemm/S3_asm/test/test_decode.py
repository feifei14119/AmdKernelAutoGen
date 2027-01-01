"""CPU replay of generated GEMV Flat ISA on padded, non-model geometries."""

from collections import Counter
import operator
import struct

import pytest

from S1_design.decode import Plan, Problem, explore
from S3_asm.decode import LLVM, SCHEDULES, generate, parse, render


def binary32(value):
    return int.from_bytes(struct.pack("<f", value), "little")


def narrow(value, kind):
    if kind == "fp32":
        return value
    if kind == "fp16":
        return int.from_bytes(struct.pack("<e", value), "little")
    # Independent integer round-to-nearest-even.
    hi, lo = divmod(binary32(value), 65536)
    return hi + int(lo > 32768 or (lo == 32768 and hi % 2))


def replay(plan, schedule):
    """Interpret instructions, including EXEC, VM readiness, branches and lane reads."""
    p = plan.problem
    _, flat = render(plan, schedule)
    program = parse(flat)
    a = [((11*i+5) % 29-14)/8 for i in range(p.m*p.lda)]
    b = [((19*i+2) % 31-15)/8 for i in range((p.n if p.layout == "rcr" else p.k)*p.ldb)]
    expected = {
        i*p.ldc+j: narrow(sum(a[i*p.lda+t]*b[j*p.ldb+t if p.layout == "rcr" else t*p.ldb+j] for t in range(p.k)), p.output)
        for i in range(p.m) for j in range(p.n)
    }
    actual = {}
    for tg in range(plan.grid):
        for wave in range(plan.waves):
            s = dict(s41=0, s45=0, s49=0, s53=0, s2=tg, s4=0, s5=0, s6=0, s7=0, s8=0, s9=0, s12=p.m, s13=p.n, s14=p.k,
                     s15=p.lda, s16=p.ldb, s17=p.ldc, exec_lo=0xffffffff)
            regs = [dict(v0=32*wave+i) for i in range(32)]
            pc = 0
            queue = []
            while True:
                inst = program.code[pc]
                pc += 1
                op, *args = inst.text.replace(",", "").split()
                if op == "s_endpgm":
                    break
                if op == "s_getreg_b32":
                    s[args[0]] = 0
                    continue
                if op == "s_buffer_load_b32":
                    assert p.outer and (p.m == 1 or p.n == 1)
                    s[args[0]] = (a if args[1] == "s[40:43]" else b)[0]
                    continue
                if op.startswith(("s_load", "s_setreg", "s_waitcnt_depctr", "s_waitcnt_vscnt")):
                    continue
                if op == "s_waitcnt":
                    if args[0].startswith("vmcnt"):
                        left = int(args[0][6:-1])
                        assert left <= len(queue)
                        queue = queue[len(queue)-left:]
                    continue
                if op.startswith("s_") and "branch" in op:
                    take = {"s_branch": True, "s_cbranch_scc0": not s.get("scc"),
                            "s_cbranch_scc1": s.get("scc"), "s_cbranch_execz": not s["exec_lo"]}
                    if take[op]:
                        pc = program.labels[args[0]]
                    continue
                dst, *src = args
                def get(x):
                    if x in s:
                        return s[x]
                    if x in v:
                        assert not any(x in writes for writes in queue)
                        return v[x]
                    return int(x, 0)
                v = {}
                if op.startswith("s_cmp"):
                    s["scc"] = {"s_cmp_lt_u32": operator.lt, "s_cmp_lg_u32": operator.ne, "s_cmp_ge_u32": operator.ge, "s_cmp_eq_u32": operator.eq}[op](
                        get(dst), get(src[0]))
                    continue
                if op.startswith("s_"):
                    values = list(map(get, src))
                    s[dst] = {
                        "s_cselect_b32": lambda x, y: x if s["scc"] else y,
                        "s_add_u32": operator.add, "s_addc_u32": lambda x,y: 0,
                        "s_sub_u32": operator.sub, "s_mul_i32": operator.mul,
                        "s_mul_hi_u32": lambda x,y: x*y >> 32, "s_lshl_b32": operator.lshift, "s_lshr_b32": operator.rshift,
                        "s_mov_b32": lambda x: x, "s_and_b32": operator.and_,
                    }[op](*values)
                    continue
                if op == "v_readlane_b32":
                    s[dst] = regs[int(src[1])][src[0]]
                    continue
                active = [i for i in range(32) if s["exec_lo"] >> i & 1]
                if op == "v_cmp_u_f32_e64":
                    # The mask overwrites the entire scalar register, including
                    # registers previously used as scalar row offsets.
                    s[dst] = sum(1 << i for i in active if any(
                        regs[i][x] != regs[i][x] for x in src))
                    continue
                if op == "v_cmp_gt_u32_e64":
                    bound = get(src[1])
                    s[dst] = sum(1 << i for i in active if regs[i][src[0]] > bound)
                    assert s[dst] == 0
                    continue
                if op == "v_cmp_lt_u32_e64":
                    s[dst] = sum(1 << i for i in active if regs[i][src[0]] < s[src[1]])
                    continue
                if op == "v_add_f32_dpp":
                    vals = [r.get(src[0]) for r in regs]
                    mask = int(src[2].split(":")[1])
                    for i in active:
                        regs[i][dst] += vals[i ^ mask]
                    continue
                if op == "buffer_load_b128":
                    names = [f"v{int(dst[2:].split(':')[0])+j}" for j in range(4)]
                    queue.append(names)
                for i in active:
                    v = regs[i]
                    if op == "buffer_load_b128":
                        data, size, offset = ((a, s["s42"], "s4") if src[1]=="s[40:43]"
                                              else (b, s["s46"], "s6"))
                        assert src[2:4] == [offset, "offen"]
                        addr = s[offset]+get(src[0])+(int(src[4].split(":")[1]) if len(src)>4 else 0)
                        assert addr+16 <= size
                        if p.outer:
                            assert addr % 16 == 0 and addr//4+4 <= len(data)
                            for j, reg in enumerate(names):
                                v[reg] = data[addr//4+j]
                            continue
                        assert addr % 16 == 0 and addr//2+8 <= len(data)
                        for j, reg in enumerate(names):
                            lo = addr//2 + 2*j
                            if p.layout == "rrr":
                                v[reg] = narrow(data[lo], p.dtype) | (narrow(data[lo+1], p.dtype)<<16)
                            else:
                                v[reg] = data[lo:lo+2]
                    elif op == "buffer_store_b128":
                        assert src[1:4] == ["s[48:51]", "s8", "offen"] and not queue
                        start = int(dst[2:].split(":")[0])
                        pos = s["s8"]+get(src[0])+(int(src[4].split(":")[1]) if len(src)>4 else 0)
                        assert pos % 16 == 0 and pos+16 <= s["s50"]
                        for j in range(p.width):
                            index = pos//16*p.width+j
                            assert index not in actual
                            reg = v[f"v{start+j*4//p.width}"]
                            actual[index] = reg if p.width == 4 else (reg >> (16*(j%2))) & 65535
                    elif op.startswith("v_dot2"):
                        x,y,z = map(get, src)
                        v[dst] = z + x[0]*y[0] + x[1]*y[1]
                    else:
                        values = list(map(get, src))
                        if op in ("v_bfe_u32", "v_add3_u32", "v_or_b32"):
                            j = int(op == "v_or_b32")
                            values[j] = binary32(values[j])
                        if op == "v_fma_f32" and p.dtype == "bf16":
                            values[:2] = [struct.unpack("<f", (x & 0xffffffff).to_bytes(4,"little"))[0]
                                          for x in values[:2]]
                        v[dst] = {
                            "v_alignbit_b32": lambda a,b,c: ((a<<32 | b)>>c)&0xffffffff,
                            "v_mul_f32": operator.mul, "v_fma_f32": lambda x,y,z: x*y+z,
                            "v_lshl_add_u32": lambda x,y,z: (x<<y)+z,
                            "v_cvt_f32_f16": lambda x: struct.unpack("<e", (x&65535).to_bytes(2,"little"))[0],
                            "v_and_b32": operator.and_, "v_or_b32": operator.or_,
                            "v_lshrrev_b32": lambda x,y: y >> x, "v_lshlrev_b32": lambda x,y: y << x,
                            "v_mul_lo_u32": operator.mul, "v_add_nc_u32": operator.add,
                            "v_add_f32": operator.add, "v_mov_b32": lambda x: x,
                            "v_lshl_or_b32": lambda x,y,z: (x<<y) | z,
                            "v_cvt_f16_f32": lambda x: narrow(x, "fp16"),
                            "v_bfe_u32": lambda x,y,z: x >> y & ((1<<z)-1),
                            "v_add3_u32": lambda x,y,z: (x+y+z) % 2**32,
                            "v_cndmask_b32_e64": lambda x,y,z: y if (z >> i) & 1 else x,
                        }[op](*values)
    assert actual == expected


@pytest.mark.parametrize("schedule", SCHEDULES)
@pytest.mark.parametrize("plan", [
    Plan(Problem(1, 36, 384, "fp16", "fp32", 384, 400, 40), 16, 2, 2, 1),
    Plan(Problem(3, 72, 320, "bf16", "bf16", 328, 336, 88), 8, 4, 2, 5),
    Plan(Problem(3, 120, 64, "fp16", "fp16", 80, 72, 128), 4, 1, 1, 2),
    Plan(Problem(2, 60, 48, "bf16", "fp32", 56, 56, 68), 2, 1, 1, 3),
])
def test_emitted_coordinates_and_reduction(plan, schedule):
    replay(plan, schedule)


@pytest.mark.parametrize("n,k,lda", [(13, 24, 24), (12, 22, 24), (12, 24, 26), (12, 24, 16)])
def test_never_round_up_or_narrow(n, k, lda):
    with pytest.raises(ValueError):
        Problem(1,n,k,"fp16","fp32",lda,24,n)


@pytest.mark.skipif(not (LLVM/"clang").exists(), reason="ROCm compiler required")
def test_co_and_flat_match(tmp_path):
    p = Problem(3, 72, 320, "bf16", "bf16", 328, 336, 88)
    assert len({plan.symbol for plan in explore(p)}) == 4
    variants = generate(p, tmp_path, count=1)["candidates"]
    assert Counter(r["kind"] for r in variants) == Counter(["hip", *SCHEDULES])
    for r in variants:
        if r["kind"] != "hip":
            assert r["sched_mode"] == r["flat"]["sched_mode"] == 0
            assert r["co_sha256"] == r["flat"]["co_sha256"]


@pytest.mark.parametrize("count", [2, 4])
def test_avoid_gather(count):
    p = Problem(1, 192, 256, "fp16", "fp16", 256, 256, 192)
    plans = explore(p, count)
    assert len(set(plans)) == count
    assert all(plan.parts == 1 for plan in plans[:2])


@pytest.mark.parametrize("schedule", SCHEDULES)
@pytest.mark.parametrize("plan", [
    Plan(Problem(2, 72, 64, "fp16", "fp32", 80, 88, 76, "rrr"), 4, 1, 1, 1),
    Plan(Problem(3, 24, 32, "bf16", "bf16", 40, 40, 32, "rrr"), 2, 1, 1, 1),
    Plan(Problem(8, 132, 1, "fp32", "fp32", 1, 132, 136, "rrr"), 1, 1, 1, 1),
    Plan(Problem(1, 12, 1, "fp32", "fp32", 1, 12, 12, "rrr"), 1, 1, 1, 1),
    Plan(Problem(140, 1, 1, "fp32", "fp32", 1, 1, 1, "rrr"), 1, 1, 1, 1),
])
def test_rrr(plan, schedule):
    replay(plan, schedule)


@pytest.mark.parametrize("rounds", [3, 4, 5])
def test_rotation_preserves_padded_rows_and_wraps(rounds):
    # More TG IDs than phases, with a partial last N tile in each row.
    k = rounds*64
    p = Problem(2, 56, k, "bf16", "bf16", k+8, k+24, 64)
    plan = Plan(p, 4, 8, 2, 2)
    assert render(plan, "rotate")[1] != render(plan, "split")[1]
    replay(plan, "rotate")
