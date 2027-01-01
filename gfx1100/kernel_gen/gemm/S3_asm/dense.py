"""Emit Wave32 dense kernels and an S6 fixed-problem candidate manifest."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from S3_asm import address_guard as guard
from S1_design.dense import Problem, explore
from S2_hip.dense import render as hip_source
from S3_asm.decode import (ROOT, LLVM, ROCM, MODE0, binary, protect, parse,
                           _entry, _advance, _macro, _bits, _run, _digest)

SCHEDULES = ("column", "row", "batch")
# Explicit additional trials only. Existing searches retain their original budget.
PAIRED = ("stream", "refill")


def _paired(t, schedule):
    return t.ahead_b and schedule in ("batch", *PAIRED)


def _divmod(src, q, r, d):
    if d==1:
        yield f"s_mov_b32 {q}, {src}"
        yield f"s_mov_b32 {r}, 0"
    elif d & (d-1) == 0:
        yield f"s_lshr_b32 {q}, {src}, {_bits(d)}"
        yield f"s_and_b32 {r}, {src}, {d-1}"
    else:
        # Multiply by the truncated reciprocal, then correct a possible undercount.
        yield f"s_mul_hi_u32 {q}, {src}, {(1<<32)//d}"
        yield f"s_mul_i32 {r}, {q}, {d}"
        yield f"s_sub_u32 {r}, {src}, {r}"
        yield f"s_cmp_ge_u32 {r}, {d}"
        yield "s_cselect_b32 s18, 1, 0"
        yield f"s_add_u32 {q}, {q}, s18"
        yield f"s_mul_i32 {r}, {q}, {d}"
        yield f"s_sub_u32 {r}, {src}, {r}"


def _addresses(t):
    p = t.problem
    if t.group_m==1:
        yield from _divmod("s2", "s10", "s11", p.n//t.bn)
    elif t.group_m==p.m//t.bm:
        yield from _divmod("s2", "s11", "s10", t.group_m)
    else:
        yield from _divmod("s2", "s19", "s10", t.group_m)
        yield from _divmod("s19", "s21", "s11", p.n//t.bn)
        yield f"s_mul_i32 s21, s21, {t.group_m}"
        yield "s_add_u32 s10, s10, s21"
    yield f"s_mul_i32 s10, s10, {t.bm}"
    yield f"s_mul_i32 s11, s11, {t.bn}"
    if t.stagger_k:
        # All M tiles sharing a B panel begin at the same K block.
        yield f"s_lshr_b32 s4, s11, {_bits(t.bn)}"
        yield f"s_mul_i32 s4, s4, {2*t.stagger_k}"
        yield f"s_and_b32 s4, s4, {2*p.k-1}"
        yield "s_mov_b32 s6, s4"
    yield "v_and_b32 v1, 31, v0"
    yield "v_lshrrev_b32 v2, 5, v0"
    yield f"v_lshrrev_b32 v3, {_bits(t.waves_n)}, v2"
    yield f"v_and_b32 v4, {t.waves_n-1}, v2"
    yield f"v_lshl_add_u32 v3, v3, {_bits(t.rows)+4}, s10"
    yield f"v_lshl_add_u32 v4, v4, {_bits(t.cols)+4}, s11"
    yield "v_and_b32 v5, 15, v1"
    yield "v_lshrrev_b32 v6, 1, v5"
    yield "v_and_b32 v13, 1, v5"
    yield "v_lshl_add_u32 v6, v13, 3, v6"
    yield "v_add_nc_u32 v7, v5, v3"
    yield "v_add_nc_u32 v8, v6, v4"
    for i in range(t.rows):
        yield f"v_add_nc_u32 v{16+i}, {16*i}, v7"
        yield f"v_mul_lo_u32 v{16+i}, {p.lda*2}, v{16+i}"
    if not t.rrr:
        for j in range(t.cols):
            v = 16+t.rows+j
            yield f"v_add_nc_u32 v{v}, {16*j}, v8"
            yield f"v_mul_lo_u32 v{v}, {p.ldb*2}, v{v}"
    else:
        # A wave owns 2*depth K8 slabs, each with 16*cols column packs.
        yield f"v_lshrrev_b32 v10, {_bits(2*t.cols)}, v1"
        yield f"v_mul_lo_u32 v10, {8*p.ldb}, v10"
        yield f"v_and_b32 v13, {2*t.cols-1}, v1"
        yield "v_lshl_add_u32 v10, v13, 3, v10"
        yield "v_add_nc_u32 v10, v4, v10"
        yield "v_lshlrev_b32 v10, 1, v10"
        yield f"v_lshlrev_b32 v12, {_bits(512*t.cols*t.depth)}, v2"
        yield "v_lshl_add_u32 v11, v1, 7, v12"
        yield "v_lshl_add_u32 v12, v6, 4, v12"
        yield "s_mov_b32 s21, 0x05040100"
        yield "s_mov_b32 s22, 0x07060302"
    if t.relay:
        yield "v_lshlrev_b32 v12, 11, v2"
        yield "v_lshl_add_u32 v11, v5, 6, v12"
        yield "v_and_b32 v13, 16, v1"
        yield "v_lshl_add_u32 v11, v13, 1, v11"
        yield "v_lshl_add_u32 v12, v1, 4, v12"
        yield "v_lshrrev_b32 v7, 2, v1"
        yield "v_add_nc_u32 v7, v7, v3"
        yield "v_and_b32 v13, 3, v1"
        yield "v_lshl_add_u32 v13, v13, 2, v4"
    else:
        yield "v_lshrrev_b32 v13, 4, v1"
        yield "v_lshl_add_u32 v13, v13, 3, v4"
    yield f"v_mul_lo_u32 v9, {p.ldc}, v7"
    yield "v_add_nc_u32 v9, v13, v9"
    yield f"v_lshlrev_b32 v9, {_bits(p.size)}, v9"
    if t.wave_lds:
        # The two half-waves fetch complementary K8 packets. Each wave
        # publishes into its own LDS region; no cross-wave synchronization.
        yield "v_and_b32 v12, 16, v1"
        yield f"v_mul_lo_u32 v10, {512*(t.rows+t.cols)}, v2"
        yield "v_lshl_add_u32 v11, v5, 4, v10"
        yield "v_lshl_add_u32 v10, v1, 4, v10"
        for i in range(t.rows+t.cols):
            yield f"v_add_nc_u32 v{16+i}, v12, v{16+i}"


def _base(t, slot):
    return t.acc+8*t.rows*t.cols+8*slot*(t.rows+t.cols)


def _order(t, schedule):
    a, b = list(range(t.rows)), list(range(t.rows, t.rows+t.cols))
    return b+a if schedule == "row" and not t.rrr else a+b


def _input_checks(t):
    # Address VGPRs remain constant throughout the K loop. Every individual
    # access also has an independent hardware range check against its SRD.
    p = t.problem
    if t.wave_lds:
        for i in range(t.rows+t.cols):
            last = (p.m-1)*p.lda if i<t.rows else (p.n-1)*p.ldb
            yield from guard.check(16+i,2*last+16)
        return
    for i in range(t.rows):
        yield from guard.check(16+i,2*(p.m-1)*p.lda)
    if t.rrr:
        active = 4*t.cols*t.depth
        if active < 32:
            yield f"s_mov_b32 exec_lo, {(1<<active)-1}"
        yield from guard.check(10,2*((16*t.depth-8)*p.ldb+p.n-8))
        if active < 32:
            yield "s_mov_b32 exec_lo, -1"
    else:
        for j in range(t.cols):
            yield from guard.check(16+t.rows+j,2*(p.n-1)*p.ldb)


def _loads(t, schedule, slot, part=None):
    if t.rrr:
        active = 4*t.cols*t.depth
        if active < 32:
            yield f"s_mov_b32 exec_lo, {(1<<active)-1}"
        p = t.problem
        b_limit = 2*((16*t.depth-8)*p.ldb + p.n-8)
        for i in range(8):
            v = t.vgprs-32+4*i
            offset = 2*t.problem.ldb*i
            if offset <= 4095:
                yield f"buffer_load_b128 v[{v}:{v+3}], v10, s[44:47], s6 offen offset:{offset}"
            else:
                yield f"v_add_nc_u32 v13, {offset}, v10"
                yield from guard.check(13,b_limit+offset)
                yield f"buffer_load_b128 v[{v}:{v+3}], v13, s[44:47], s6 offen"
        if active < 32:
            yield "s_mov_b32 exec_lo, -1"
        for step in range(t.depth):
            for i in range(t.rows):
                for h in (0,4):
                    v = _base(t,0)+8*(step*t.rows+i)+h
                    yield f"buffer_load_b128 v[{v}:{v+3}], v{16+i}, s[40:43], s4 offen offset:{32*step+4*h}"
        return
    base = _base(t, 0)+slot*t.cols*8 if t.ahead_b else _base(t,slot)
    for i in _order(t, "row" if t.ahead_b else schedule):
        if part is not None and (i<t.rows)!=(part=="a"):
            continue
        ptr = "s[40:43], s4 offen" if i < t.rows else "s[44:47], s6 offen"
        for h in (0, 4):
            v = base+8*i+h
            yield f"buffer_load_b128 v[{v}:{v+3}], v{16+i}, {ptr} offset:{4*h+(32*slot if t.depth>2 else 0)}"


def _load_pair(t):
    # Adjacent K16 packs from both slots share one request window.
    yield from _loads(t,"row",0,"a")
    for j in range(t.cols):
        for slot in range(2):
            for h in (0,4):
                v = _base(t,0)+8*(t.rows+slot*t.cols+j)+h
                yield f"buffer_load_b128 v[{v}:{v+3}], v{16+t.rows+j}, s[44:47], s6 offen offset:{slot*32+4*h}"


def _transpose(t, schedule):
    # The B requests precede every A request. Transpose while A is in flight.
    yield f"s_waitcnt vmcnt({2*t.rows*t.depth})"
    active = 4*t.cols*t.depth
    if active < 32:
        yield f"s_mov_b32 exec_lo, {(1<<active)-1}"
    batch = {"column": 1, "row": 2, "batch": min(8,2*t.cols*t.depth)}[schedule]
    first = _base(t, 0)+8*t.rows*t.depth
    for start in range(0,8,batch):
        for j in range(start,start+batch):
            v = first+4*(j-start)
            for i in range(4):
                x = t.vgprs-32+8*i+j//2
                yield f"v_perm_b32 v{v+i}, v{x+4}, v{x}, s{21+j%2}"
        for j in range(start,start+batch):
            v = first+4*(j-start)
            yield f"ds_store_b128 v11, v[{v}:{v+3}] offset:{16*j}"
    if active < 32:
        yield "s_mov_b32 exec_lo, -1"
    yield "s_waitcnt lgkmcnt(0)"
    for step in range(t.depth):
        for j in range(t.cols):
            for h in (0, 1):
                b = first+8*(step*t.cols+j)+4*h
                offset = 256*(j+(2*step+h)*t.cols)
                yield f"ds_load_b128 v[{b}:{b+3}], v12 offset:{offset}"


def _consume(t, schedule, slot, future):
    base = _base(t, slot)
    op = "v_wmma_f32_16x16x16_" + ("bf16" if t.problem.dtype == "bf16" else "f16")
    if t.rrr:
        yield from _transpose(t, schedule)
        for step in range(t.depth):
            remaining = t.depth-step-1
            yield f"s_waitcnt vmcnt({2*t.rows*remaining})"
            for j in range(t.cols):
                yield f"s_waitcnt lgkmcnt({2*(remaining*t.cols+t.cols-j-1)})"
                for i in range(t.rows):
                    a = base+8*(step*t.rows+i)
                    b = base+8*(t.rows*t.depth+step*t.cols+j)
                    d = t.acc+8*(i*t.cols+j)
                    yield f"{op} v[{d}:{d+7}], v[{b}:{b+7}], v[{a}:{a+7}], v[{d}:{d+7}]"
        return
    # In a paired load stream the requests are A0, then (B0,B1) for
    # each column. In the second step A1 follows every B1 request.
    streamed = schedule in PAIRED
    refill = schedule == "refill" and slot == 0
    if refill:
        loads = iter(_loads(t, "row", 0, "a"))
    if schedule == "batch" or refill or t.ahead_b and schedule=="column":
        yield f"s_waitcnt vmcnt({future})"
    row = schedule == "row" or streamed and (slot == 1 or refill)
    outer, inner = (t.rows,t.cols) if row else (t.cols,t.rows)
    for x in range(outer):
        # A and B form a single ordered B128 load stream. The trailing packs
        # belong to later outer fragments and (in the steady state) the next K.
        if streamed and not refill:
            # Two packets per operand. B0 leaves the current B1 and all
            # later pairs outstanding. A1 leaves only subsequent A rows.
            pending = 2*(t.rows-1-x) if slot else 2+4*(t.cols-1-x)
            yield f"s_waitcnt vmcnt({pending})"
        elif not streamed and schedule != "batch" and (not t.ahead_b or row):
            yield f"s_waitcnt vmcnt({future+2*(outer-1-x)})"
        for y in range(inner):
            i,j = (x,y) if row else (y,x)
            a,b,d = base+8*i, base+8*(t.rows+j), t.acc+8*(i*t.cols+j)
            if t.ahead_b:
                a = _base(t,0)+8*i
                b = _base(t,0)+8*(t.rows+slot*t.cols+j)
            yield f"{op} v[{d}:{d+7}], v[{b}:{b+7}], v[{a}:{a+7}], v[{d}:{d+7}]"

        if refill:
            # Last use of this A0 row is complete. Reuse only that row,
            # leaving later rows live until their final matrix operation.
            yield next(loads)
            yield next(loads)


def _wave_packets(t):
    for i in range(t.rows+t.cols):
        v = _base(t,1)+4*i
        ptr = "s[40:43], s4" if i<t.rows else "s[44:47], s6"
        yield f"buffer_load_b128 v[{v}:{v+3}], v{16+i}, {ptr} offen"


def _wave_publish(t,group,refill):
    # Each half-wave contributes one complementary K8 packet per fragment.
    count = t.rows+t.cols
    packets = list(_wave_packets(t))
    for start in range(0,count,group):
        end = min(start+group,count)
        future = count-end + (start if refill else 0)
        yield f"s_waitcnt vmcnt({future})"
        for i in range(start,end):
            v = _base(t,1)+4*i
            yield f"ds_store_b128 v10, v[{v}:{v+3}] offset:{512*i}"
        if refill:
            yield from packets[start:end]


def _wave_reads(t):
    yield "s_waitcnt lgkmcnt(0)"
    for i in range(t.rows+t.cols):
        for h in range(2):
            v = _base(t,0)+8*i+4*h
            yield f"ds_load_b128 v[{v}:{v+3}], v11 offset:{512*i+256*h}"


def _wave_pipeline(t,schedule):
    return t.wave_lds and schedule=="row" and t.cols>1 and t.problem.k>=48


def _wave_next(t):
    for reg in (4,6):
        yield from _advance(reg,32)
        if t.stagger_k:
            yield f"s_and_b32 s{reg}, s{reg}, {2*t.problem.k-1}"
    yield from _wave_packets(t)


def _wave_compute(t,overlap=False,refill=False):
    yield from _wave_reads(t)
    # Reads follow the same A then B order as the direct column schedule.
    done = 0
    for op in _consume(t,"column",0,0):
        if op.startswith("s_waitcnt"):
            if not overlap or done < t.rows*t.cols//2:
                yield op.replace("vmcnt","lgkmcnt")
            continue
        if overlap and done == t.rows*t.cols//2:
            # Finish all current reads before reusing this wave's LDS.
            # Remaining WMMA use only VGPRs, hiding the next LDS stores.
            yield "s_waitcnt lgkmcnt(0)"
            yield from _wave_publish(t,t.rows+t.cols,False)
            if refill:
                yield from _wave_next(t)
        yield op
        done += 1


def _wave_cycle(t,schedule,refill):
    if _wave_pipeline(t,schedule):
        yield from _wave_compute(t,True,refill)
    else:
        group = {"batch":t.rows+t.cols,"row":t.rows,"column":t.cols}[schedule]
        yield from _wave_publish(t,group,refill)
        yield from _wave_compute(t)


def _uses_ring(t):
    return t.wave_lds or (not t.rrr and t.depth > 2)


def _prime(t,schedule):
    if t.wave_lds:
        yield from _wave_packets(t)
    elif _uses_ring(t):
        for slot in range(t.depth):
            yield from _loads(t,schedule,slot)
    elif _paired(t, schedule):
        yield from _load_pair(t)
    else:
        yield from _loads(t,schedule,0)


def _deep_cycle(t,schedule,refill):
    if t.wave_lds:
        yield from _wave_cycle(t,schedule,refill)
        return
    for slot in range(t.depth):
        future = t.depth - 1 if refill else t.depth - slot - 1
        yield from _consume(t,schedule,slot,2*future*(t.rows+t.cols))
        if refill:
            yield from _loads(t,schedule,slot)


def _core(t, schedule):
    def advance_k(reg, delta):
        code = _advance(reg,delta)
        if t.stagger_k:
            code.append(f"s_and_b32 s{reg}, s{reg}, {2*t.problem.k-1}")
        return code

    stride = 32*t.depth if t.rrr else 32
    steps = t.problem.k//(stride//2)
    step_b = stride*t.problem.ldb if t.rrr else stride
    advance = advance_k(4,stride)+advance_k(6,step_b)
    if _wave_pipeline(t,schedule):
        # At loop entry LDS contains K[i], VM is fetching K[i+1].
        # The penultimate step publishes the last packets without refilling.
        yield from _wave_publish(t,t.rows+t.cols,False)
        yield from _wave_next(t)
        yield "s_sub_u32 s20, s20, 1"
        yield ".Lcore:"
        yield "s_sub_u32 s20, s20, 1"
        yield "s_cmp_eq_u32 s20, 0"
        yield "s_cbranch_scc1 .Ldrain"
        yield "consume_first"
        yield "s_branch .Lcore"
        yield ".Ldrain:"
        yield "drain_slots"
        yield from _wave_compute(t)
    elif _uses_ring(t):
        if t.problem.k > 16*t.depth:
            yield ".Lcore:"
            yield "s_sub_u32 s20, s20, 1"
            yield "s_cmp_eq_u32 s20, 0"
            yield "s_cbranch_scc1 .Ldrain"
            yield from advance_k(4,32*t.depth)
            yield from advance_k(6,32*t.depth)
            yield "consume_first"
            yield "s_branch .Lcore"
        yield ".Ldrain:"
        yield "drain_slots"
    elif _paired(t, schedule):
        yield ".Lcore:"
        if schedule == "refill":
            yield from advance_k(4,32)
            yield "consume_first"
        else:
            yield "consume_first"
            yield from advance_k(4,32)
            yield "load_a"
        yield "drain_second"
        if steps>2:
            yield "s_sub_u32 s20, s20, 1"
            yield "s_cmp_eq_u32 s20, 0"
            yield "s_cbranch_scc1 .Lpublish"
            yield from advance_k(4,32)
            yield from advance_k(6,64)
            yield "load_first"
            yield "s_branch .Lcore"
    elif t.ahead_b:
        yield ".Lcore:"
        yield from advance_k(6,32)
        yield "load_second"
        yield "consume_first"
        yield from advance_k(4,32)
        yield "load_a"
        if steps>2:
            yield "s_sub_u32 s20, s20, 1"
            yield "s_cmp_eq_u32 s20, 0"
            yield "s_cbranch_scc1 .Ldrain"
            yield from advance_k(6,32)
            yield "load_b"
            yield "consume_second"
            yield from advance_k(4,32)
            yield "load_a"
            yield "s_branch .Lcore"
        yield ".Ldrain:"
        yield "drain_second"
    elif t.rrr or t.depth == 1:
        yield ".Lcore:"
        yield "consume_first"
        if steps > 1:
            yield "s_sub_u32 s20, s20, 1"
            yield "s_cmp_eq_u32 s20, 0"
            yield "s_cbranch_scc1 .Lpublish"
            yield from advance
            yield "load_first"
            yield "s_branch .Lcore"
    else:
        # k0 primed. k1 overlaps k0, k2 overlaps k1. Never issue past K.
        yield ".Lcore:"
        yield from advance
        yield "load_second"
        yield "consume_first"
        if steps > 2:
            yield "s_sub_u32 s20, s20, 1"
            yield "s_cmp_eq_u32 s20, 0"
            yield "s_cbranch_scc1 .Ldrain"
            yield from advance
            yield "load_first"
            yield "consume_second"
            yield "s_branch .Lcore"
        yield ".Ldrain:"
        yield "drain_second"


def _pack(t, d):
    for i in range(d, d+8):
        if t.problem.output == "fp16":
            yield f"v_cvt_f16_f32 v{i}, v{i}"
            yield f"v_and_b32 v{i}, 0xffff, v{i}"
        else:
            yield f"v_bfe_u32 v14, v{i}, 16, 1"
            yield f"v_add3_u32 v14, v{i}, v14, 0x7fff"
            yield f"v_cmp_u_f32_e64 s23, v{i}, v{i}"
            yield f"v_cndmask_b32_e64 v{i}, v14, 0x7fc00000, s23"
            if (i-d)%2==0:
                yield f"v_lshrrev_b32 v{i}, 16, v{i}"
    for j in range(4):
        if t.problem.output=="bf16":
            yield f"v_and_or_b32 v{d+j}, v{d+2*j+1}, 0xffff0000, v{d+2*j}"
        else:
            yield f"v_lshl_or_b32 v{d+j}, v{d+2*j+1}, 16, v{d+2*j}"


def _write(t, frag, d):
    i,j = divmod(frag, t.cols)
    p = t.problem
    yield f"v_add_nc_u32 v13, {(i*p.ldc+j)*16*p.size}, v9"
    last = ((p.m-1)*p.ldc+p.n)*p.size
    yield from guard.check(13,last-(16 if t.relay else 8*p.size))
    yield f"buffer_store_b128 v[{d}:{d+3}], v13, s[48:51], s8 offen"
    if p.size == 4:
        if t.relay:
            yield f"v_add_nc_u32 v13, {8*p.ldc*p.size}, v13"
            yield from guard.check(13,last-16)
        yield f"buffer_store_b128 v[{d+4}:{d+7}], v13, s[48:51], s8 offen offset:{0 if t.relay else 16}"


def _publish(t):
    n = t.rows*t.cols
    if t.relay:
        # Two independent 1 KiB slots. Issue W[t], R[t-1], S[t-2].
        # Returning LDS packets use the retired operand registers.
        for tick in range(n+2):
            if tick:
                yield "s_waitcnt lgkmcnt(0)"
            if tick < n:
                for h in (0,4):
                    v = t.acc+8*tick+h
                    yield f"ds_store_b128 v11, v[{v}:{v+3}] offset:{1024*(tick%2)+4*h}"
            if 0 <= tick-1 < n:
                for h in (0,4):
                    v = _base(t,0)+8*((tick-1)%2)+h
                    yield f"ds_load_b128 v[{v}:{v+3}], v12 offset:{1024*((tick-1)%2)+128*h}"
            if tick >= 2:
                yield from _write(t, tick-2, _base(t,0)+8*(tick%2))
    else:
        for frag in range(n):
            d = t.acc+8*frag
            if t.problem.size == 2:
                yield from _pack(t,d)
            yield from _write(t,frag,d)
    yield "s_waitcnt_vscnt null, 0"


def render(plan, schedule):
    """Emit readable macros and their exact expansion with full hardware checks."""
    plan.validate()
    if schedule not in SCHEDULES and not (schedule in PAIRED and plan.ahead_b):
        raise ValueError("unknown WMMA schedule")
    t, name, vgprs = plan, plan.symbol + guard.SUFFIX, plan.vgprs
    prime = ["address_vectors", "load_first"]
    prime.extend(f"v_mov_b32 v{i}, 0" for i in range(t.acc, _base(t,0)))
    prime.append(f"s_mov_b32 s20, {t.problem.k//(16*t.depth)}")
    future = 2*(t.rows+t.cols) if t.depth == 2 else 0
    second = ""
    if t.ahead_b:
        # Only the two B128 packets for the last B1 fragment follow the last B0.
        future=2 if _paired(t, schedule) else 2*t.cols
    if _uses_ring(t):
        second = _macro("drain_slots", _deep_cycle(t,schedule,False))
    if t.depth == 2 and not t.rrr:
        second = (_macro("load_second", _loads(t,schedule,1,"b" if t.ahead_b else None))
                  + _macro("consume_second", _consume(t,schedule,1,future))
                  + _macro("drain_second", _consume(t,schedule,1,0)))
    if t.ahead_b:
        second += _macro("load_b", _loads(t,schedule,0,"b")) + _macro("load_a", _loads(t,schedule,0,"a"))
    desc = guard.descriptor(vgprs, plan.lds)
    text = f"""// {t.problem.dtype} {t.problem.layout} -> {t.problem.output}, {schedule} issue.
// s[4:9] A/B/C. s10:11 TG origin. s20 remaining periods.
// v1 lane, v2 wave, v3:4 wave origin, v5:6 row and N16, v9 C.
// v10:12 transpose/relay addresses, v13:15 temps. v16.. fragment addresses.
// v{t.acc}.. accumulators. v{_base(t,0)}.. operand registers.
.amdhsa_code_object_version 6
{_macro("read_args", _entry(t))}
{_macro("address_vectors", [*_addresses(t), *_input_checks(t)])}
{_macro("load_first", _prime(t,schedule))}
{_macro("consume_first", _deep_cycle(t,schedule,True) if _uses_ring(t) else _consume(t,schedule,0,future))}
{second}
{_macro("publish_c", _publish(t))}
{_macro("prologue", prime)}
{_macro("coreloop", _core(t,schedule))}
{_macro("epilogue", [".Lpublish:", "publish_c"])}
.text
.globl {name}
.type {name},@function
.p2align 8
{name}:
    {MODE0}
    read_args
    prologue
    coreloop
    epilogue
{guard.ABORT}
.Lendpgm:
    s_endpgm
.Lend:
.size {name}, .Lend-{name}
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel {name}
{desc}    .name: {name}
    .symbol: {name}.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: {t.lds}
    .private_segment_fixed_size: 0
    .sgpr_count: {guard.SGPRS}
    .vgpr_count: {vgprs}
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [{plan.threads}, 1, 1]
    .max_flat_workgroup_size: {plan.threads}
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
"""
    structured = protect(text)
    p = parse(structured)
    flat = p.render(list(range(len(p.code))), flat=True)
    parse(flat)
    return structured, flat


def _audit(co, plan, kind):
    dump = _run([LLVM/"llvm-objdump", "-d", co])
    if kind != "hip":
        binary(dump, plan.symbol + guard.SUFFIX)
        guard.audit_raw(dump, plan.problem)
    ops = Counter(re.findall(r"(?m)^\s*((?:global_|ds_|flat_|buffer_|scratch_|v_permlane|v_swap|v_wmma_|v_perm_)\w+)", dump))
    memory = {x for x in ops if x != "buffer_gl0_inv" and not x.startswith(("v_wmma_", "v_perm_"))}
    wanted = {"global_load_b128", "global_store_b128"} if kind=="hip" else {"buffer_load_b128", "buffer_store_b128"}
    if plan.rrr or (plan.relay or plan.wave_lds) and kind != "hip":
        wanted.update(("ds_load_b128", "ds_store_b128"))
    if memory != wanted:
        raise ValueError(f"{co} violates B128 contract: {sorted(memory)}")
    op = "v_wmma_f32_16x16x16_" + ("bf16" if plan.problem.dtype == "bf16" else "f16")
    if not ops[op]:
        raise ValueError("missing WMMA")
    if kind != "hip":
        if not plan.rrr and ops["v_perm_b32"]:
            raise ValueError("unexpected RCR lane-local permutation")
        if ops["buffer_store_b128"] != 1 + plan.rows*plan.cols*(plan.problem.size//2):
            raise ValueError("wrong vector output count")
    return dict(ops)


def _compile(directory, plan, kind, text):
    stem = directory / kind
    source = Path(str(stem) + (".hip" if kind == "hip" else ".s"))
    co = Path(str(stem) + ".co")
    source.write_text(text)
    if kind == "hip":
        _run([ROCM/"bin/hipcc", "-std=c++17", "--offload-arch=gfx1100", "-O3", "--genco",
              "--no-gpu-bundle-output", "-mno-wavefrontsize64", source, "-o", co])
    else:
        obj = Path(str(stem) + ".o")
        _run([LLVM/"clang", "-target", "amdgcn-amd-amdhsa", "-mcpu=gfx1100",
              "-c", source, "-o", obj])
        _run([LLVM/"ld.lld", "-shared", obj, "-o", co])
        obj.unlink()
    return dict(source=source.name, sha256=_digest(source), co=co.name, co_sha256=_digest(co),
                sched_mode="compiler" if kind=="hip" else 0, isa=_audit(co, plan, kind))


def generate(problem, output, count=4, schedules=SCHEDULES, *, odd_strides=0):
    """Write an auditable plan and S6-ready artifacts for every design."""
    output = Path(output).resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"choose an empty output directory: {output}")
    output.mkdir(parents=True, exist_ok=True)
    plans = explore(problem, count, odd_strides=odd_strides)
    if not plans or not schedules or len(set(schedules)) != len(schedules):
        raise ValueError("need legal plans and distinct schedules")
    manifest = dict(arch="gfx1100", abi=["A", "B", "C", "M", "N", "K", "lda", "ldb", "ldc"],
                    mode="fixed", plans=[p.as_dict() for p in plans], candidates=[])
    (output/"plan.json").write_text(json.dumps(manifest["plans"], indent=2) + "\n")
    for plan in plans:
        directory = output / plan.symbol
        directory.mkdir()

        def record(kind, receipt):
            name = plan.symbol + "_" + kind
            symbol = plan.symbol if kind=="hip" else plan.symbol + guard.SUFFIX
            receipt["abi"] = manifest["abi"] + ([] if kind=="hip" else [guard.FLAG])
            candidate = [name, str(directory / receipt["co"]), symbol, str(plan.grid), str(plan.threads)]
            manifest["candidates"].append(dict(name=name, kind=kind, candidate=candidate,
                                                directory=plan.symbol, **receipt))

        record("hip", _compile(directory, plan, "hip", hip_source(plan)))
        seen = set()
        for schedule in schedules:
            if schedule in PAIRED and not plan.ahead_b and any(s in SCHEDULES for s in schedules):
                continue
            structured, flat = render(plan, schedule)
            # Distinct schedules may collapse for a single fragment.
            if flat in seen:
                continue
            seen.add(flat)
            asm = _compile(directory, plan, schedule, structured)
            expanded = _compile(directory, plan, schedule+".flat", flat)
            if asm["co_sha256"] != expanded["co_sha256"]:
                raise ValueError("structured and flat code objects differ")
            record(schedule, dict(asm, flat=expanded))
    (output/"candidates.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mnk", nargs=3, type=int, required=True)
    parser.add_argument("--ld", nargs=3, type=int)
    parser.add_argument("--dtype", choices=("fp16", "bf16"), required=True)
    parser.add_argument("--output", choices=("fp32", "fp16", "bf16"), default="fp32")
    parser.add_argument("--layout", choices=("rcr","rrr"), default="rcr")
    parser.add_argument("--odd-strides", type=int, default=0,
                        help="extra odd two-line multipliers per base beyond --count (3, 5, ...; step < K)")
    parser.add_argument("--count", type=int, default=4)
    parser.add_argument("--schedules", nargs="+", choices=(*SCHEDULES, *PAIRED), default=SCHEDULES)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.odd_strides < 0:
        parser.error("--odd-strides must be nonnegative")
    m, n, k = args.mnk
    problem = Problem(m, n, k, args.dtype, args.output, *(args.ld or (k, k if args.layout == "rcr" else n, n)), args.layout)
    result = generate(problem, args.out, args.count, args.schedules, odd_strides=args.odd_strides)
    print(args.out / "candidates.json", len(result["candidates"]), "compiled variants")


if __name__ == "__main__":
    main()
