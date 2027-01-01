"""Generate and CPU-assemble small-M RCR GEMV candidates, without running GPU work.

From the GEMM root use python3 -B -m S3_asm.decode --mnk M N K --dtype fp16
--output fp32 --layout rcr --out DIR. Pass the manifest's candidate arrays
as --candidate NAME CO SYMBOL GRID THREADS to S6_bench.external.fixed.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from S3_asm import address_guard as guard
from S1_design.decode import Problem, explore
from S2_hip.decode import render as hip_source

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[1]))
from S3_asm.fixed_mode import MODE0, binary, protect, parse

ROCM = Path(os.environ.get("ROCM_PATH", "/opt/rocm"))
LLVM = ROCM / "llvm/bin"
SCHEDULES = ("staged", "striped", "split", "rotate")


def _bits(x):
    return x.bit_length() - 1


def _advance(pair, step):
    return [f"s_add_u32 s{pair}, s{pair}, {step}"]


def _entry(plan):
    p = plan.problem
    yield "s_load_b64 s[40:41], s[0:1], 0"
    yield "s_load_b64 s[44:45], s[0:1], 8"
    yield "s_load_b64 s[48:49], s[0:1], 16"
    yield "s_load_b128 s[12:15], s[0:1], 24"
    yield "s_load_b64 s[16:17], s[0:1], 40"
    yield "s_load_b64 s[52:53], s[0:1], 48"
    yield "s_waitcnt lgkmcnt(0)"
    yield from guard.resources(p)
    for i, value in enumerate((p.m, p.n, p.k, p.lda, p.ldb, p.ldc), 12):
        yield f"s_cmp_eq_u32 s{i}, {value}"
        yield "s_cbranch_scc0 .Lendpgm"


def _addresses(plan):
    p = plan.problem
    tiles = plan.row_tiles
    if p.m == 1 or p.n == 1:
        yield f"s_mul_i32 s11, s2, {plan.tile_n}"
    else:
        if tiles == 1:
            yield "s_mov_b32 s10, s2"
            yield "s_mov_b32 s11, 0"
        else:
            # floor(2^32/d) gives a quotient at most one below exact.
            yield f"s_mul_hi_u32 s10, s2, {(1 << 32)//tiles}"
            yield f"s_mul_i32 s11, s10, {tiles}"
            yield "s_sub_u32 s11, s2, s11"
            yield f"s_cmp_ge_u32 s11, {tiles}"
            yield "s_cselect_b32 s18, 1, 0"
            yield "s_add_u32 s10, s10, s18"
            yield f"s_mul_i32 s11, s10, {tiles}"
            yield "s_sub_u32 s11, s2, s11"
            yield f"s_mul_i32 s11, s11, {plan.tile_n}"
        yield f"s_mul_i32 s18, s10, {16 if p.outer else 2*p.lda}"
        yield from _advance(4, "s18")
        yield f"s_mul_i32 s18, s10, {(16 if p.outer else 16//p.width)*p.ldc}"
        yield from _advance(8, "s18")
    if p.outer:
        yield "s_lshl_b32 s18, s11, 2"
        yield from _advance(4 if p.n == 1 else 6, "s18")
        yield from _advance(8, "s18")
        yield f"s_sub_u32 s18, s{12 if p.n == 1 else 13}, s11"
        yield "v_lshlrev_b32 v1, 2, v0"
        yield "v_cmp_lt_u32_e64 s19, v1, s18"
        yield "s_and_b32 exec_lo, exec_lo, s19"
        yield "s_cbranch_execz .Lendpgm"
        yield "v_lshlrev_b32 v1, 2, v1"
        yield "v_mov_b32 v2, 0"
        return
    yield f"s_mul_i32 s18, s11, {2*p.ldb if p.layout == 'rcr' else 2}"
    yield from _advance(6, "s18")
    yield f"s_lshl_b32 s18, s11, {_bits(16//p.width)}"
    yield from _advance(8, "s18")
    yield f"v_and_b32 v1, {plan.lanes-1}, v0"
    yield "v_lshlrev_b32 v1, 4, v1"
    yield f"v_lshrrev_b32 v2, {_bits(plan.lanes)}, v0"
    if plan.columns > 1:
        yield f"v_lshlrev_b32 v2, {_bits(plan.columns)}, v2"
    if p.n % plan.tile_n:
        # N is a multiple of a complete result vector. Never mask a partial reduction.
        yield "s_sub_u32 s18, s13, s11"
        yield "v_cmp_lt_u32_e64 s19, v2, s18"
        yield "s_and_b32 exec_lo, exec_lo, s19"
        yield "s_cbranch_execz .Lendpgm"
    yield f"v_lshlrev_b32 v10, {_bits(16//p.width)}, v2"
    if p.layout == "rrr":
        yield f"v_mul_lo_u32 v11, {p.ldb}, v1"
        yield "v_lshl_add_u32 v2, v2, 1, v11"
    else:
        yield f"v_mul_lo_u32 v2, {2*p.ldb}, v2"
        yield "v_add_nc_u32 v2, v1, v2"
    for col in range(1, plan.columns):
        yield f"v_add_nc_u32 v{2+col}, {2*p.ldb*col}, v2"


def _loads(plan, first):
    p = plan.problem
    if p.outer:
        if p.m == 1:
            yield "s_buffer_load_b32 s21, s[40:43], 0"
        else:
            yield from guard.check(1 if p.n==1 else 2, "s36" if p.n==1 else 0)
            yield f"buffer_load_b128 v[32:35], v{1 if p.n == 1 else 2}, s[40:43], s4 offen"
        if p.n == 1:
            yield "s_buffer_load_b32 s21, s[44:47], 0"
        else:
            yield from guard.check(1,"s36")
            yield "buffer_load_b128 v[36:39], v1, s[44:47], s6 offen"
        return
    for step in range(plan.unroll):
        offset = step*plan.tile_k*2
        for operand in range(plan.columns+1):
            dst = first + 4*(step*(plan.columns+1) + operand)
            ptr = "s[40:43], s4 offen" if operand == 0 else "s[44:47], s6 offen"
            yield f"buffer_load_b128 v[{dst}:{dst+3}], v{1+operand}, {ptr} offset:{offset}"


def _expand(dtype, src, high, dst):
    if dtype == "bf16":
        if high:
            yield f"v_and_b32 v{dst}, 0xffff0000, v{src}"
        else:
            yield f"v_lshlrev_b32 v{dst}, 16, v{src}"
    else:
        if high:
            yield f"v_lshrrev_b32 v{dst}, 16, v{src}"
            src = dst
        yield f"v_cvt_f32_f16 v{dst}, v{src}"


def _rows(p):
    return 1 if p.n == 1 else min(4, p.m)


def _consume(plan, schedule, first):
    p = plan.problem
    if p.outer:
        yield "s_waitcnt vmcnt(0) lgkmcnt(0)"
        order = range(4*_rows(p))
        if schedule == "striped":
            order = sorted(order, key=lambda i: i % 4)
        elif schedule == "split":
            order = reversed(order)
        for i in order:
            a = "s21" if p.m == 1 else f"v{32+(i if p.n == 1 else i//4)}"
            b = "s21" if p.n == 1 else f"v{36+i%4}"
            yield f"v_mul_f32 v{16+i}, {a}, {b}"
        return
    if p.layout == "rrr":
        if schedule != "staged":
            yield "s_waitcnt vmcnt(0)"
        for j in range(8):
            if schedule == "staged":
                yield f"s_waitcnt vmcnt({7-j})"
            yield from _expand(p.dtype, first+j//2, j%2, 11)
            for i in range(8):
                yield from _expand(p.dtype, first+4+4*j+i//2, i%2, 12)
                acc = 16 + i + (8*(j%4) if schedule == "split" else 0)
                yield f"v_fma_f32 v{acc}, v11, v12, v{acc}"
        return
    op = "v_dot2_f32_f16" if plan.problem.dtype == "fp16" else "v_dot2_f32_bf16"
    for step in range(plan.unroll):
        a = first + 4*step*(plan.columns+1)
        remaining = (plan.unroll - step - 1)*(plan.columns+1)
        if schedule == "staged":
            # Wait only for A and this column of B. One queue, all B128 loads.
            for col in range(plan.columns):
                yield f"s_waitcnt vmcnt({remaining + plan.columns - 1 - col})"
                for word in range(4):
                    b = a + 4*(1+col)
                    yield f"{op} v{16+col}, v{a+word}, v{b+word}, v{16+col}"
        else:
            yield f"s_waitcnt vmcnt({remaining})"
            for word in range(4):
                for col in range(plan.columns):
                    b = a + 4*(1+col)
                    acc = 16 + col + (plan.columns*word if schedule == "split" else 0)
                    yield f"{op} v{acc}, v{a+word}, v{b+word}, v{acc}"


def _reduce(plan, schedule):
    if plan.problem.outer:
        return
    if schedule == "split":
        for step in (2, 1):
            for j in range(step*plan.columns):
                yield f"v_add_f32 v{16+j}, v{16+j}, v{16+j+step*plan.columns}"
    for bit in range(_bits(plan.lanes)):
        for j in range(16, 16+plan.columns):
            yield (f"v_add_f32_dpp v{j}, v{j}, v{j} row_xmask:{1 << bit} "
                   "row_mask:0xf bank_mask:0xf")
    if plan.parts > 1:
        for j in range(plan.problem.width):
            group, col = divmod(j, plan.columns)
            yield f"v_readlane_b32 s{24+j}, v{16+col}, {group*plan.lanes}"
    leaders = sum(1 << i for i in range(0, 32, plan.lanes*plan.parts))
    yield f"s_and_b32 exec_lo, exec_lo, {leaders:#x}"
    if plan.parts > 1:
        for j in range(plan.problem.width):
            yield f"v_mov_b32 v{16+j}, s{24+j}"


def _store(plan):
    p = plan.problem
    if p.outer:
        for i in range(_rows(p)):
            if i:
                yield f"v_add_nc_u32 v1, {4*p.ldc}, v1"
                yield f"s_add_u32 s36, s36, {p.ldc//4}"
            yield from guard.check(1, "s36")
            yield f"buffer_store_b128 v[{16+4*i}:{19+4*i}], v1, s[48:51], s8 offen"
        yield "s_waitcnt_vscnt null, 0"
        return
    out = plan.problem.output
    if out != "fp32":
        for i in range(16, 24):
            if out == "fp16":
                yield f"v_cvt_f16_f32 v{i}, v{i}"
                # FP16 conversion on gfx11 may preserve the original upper half.
                yield f"v_and_b32 v{i}, 0xffff, v{i}"
            else:
                # Round to nearest even, preserving a quiet NaN for tiny payloads.
                yield f"v_bfe_u32 v14, v{i}, 16, 1"
                yield f"v_add3_u32 v14, v{i}, v14, 0x7fff"
                yield f"v_cmp_u_f32_e64 s23, v{i}, v{i}"
                yield f"v_or_b32 v15, 0x00400000, v{i}"
                yield "v_cndmask_b32_e64 v14, v14, v15, s23"
                yield f"v_lshrrev_b32 v{i}, 16, v14"
        for j in range(4):
            yield f"v_lshl_or_b32 v{16+j}, v{17+2*j}, 16, v{16+2*j}"
    yield from guard.check(10, "s36")
    yield "buffer_store_b128 v[16:19], v10, s[48:51], s8 offen"
    if p.layout == "rrr" and p.output == "fp32":
        yield "buffer_store_b128 v[20:23], v10, s[48:51], s8 offen offset:16"
    yield "s_waitcnt_vscnt null, 0"


def _macro(name, body):
    return ".macro " + name + "\n" + "".join(f"    {op}\n" for op in body) + ".endm\n"


def _rotation(rounds, step):
    """Cyclic RCR traversal in full unrolled chunks, staggered by TG ID.

    Preserve both row bases. Only the in-row displacement wraps. This keeps
    the same B128 bounds for padded leading dimensions and partial N tiles.
    """
    if rounds & (rounds - 1):
        # Reciprocal multiply underestimates by at most one for uint32 IDs.
        start = [f"s_mul_hi_u32 s21, s2, {(1 << 32)//rounds}",
                 f"s_mul_i32 s21, s21, {rounds}", "s_sub_u32 s21, s2, s21",
                 f"s_cmp_ge_u32 s21, {rounds}", f"s_cselect_b32 s22, {rounds}, 0",
                 "s_sub_u32 s21, s21, s22"]
    else:
        start = [f"s_and_b32 s21, s2, {rounds-1}"]
    offsets = ["s_add_u32 s4, s22, s21", "s_add_u32 s6, s23, s21"]
    start.extend([f"s_mul_i32 s21, s21, {step}", "s_mov_b32 s22, s4",
                  "s_mov_b32 s23, s6", *offsets])
    advance = [f"s_add_u32 s21, s21, {step}", f"s_cmp_eq_u32 s21, {step*rounds}",
               "s_cselect_b32 s21, 0, s21", *offsets]
    return start, advance


def render(plan, schedule):
    """Return a structured kernel and its identical expanded Flat source."""
    plan.validate()
    if schedule not in SCHEDULES:
        raise ValueError("unknown decode schedule")
    issue = schedule
    if schedule == "rotate":
        # Reuse the four independent dot chains. Only K traversal changes.
        schedule = "split"
        if plan.problem.layout != "rcr" or plan.steps == plan.unroll:
            issue = "split"
    name = plan.symbol + guard.SUFFIX
    accumulators = plan.columns*(4 if schedule == "split" else 1)
    first = max(24, 16+accumulators)
    vgprs = first + 4*plan.requests
    if plan.problem.outer:
        first, vgprs, accumulators = 32, 40, 0
    rounds = plan.steps // plan.unroll
    step = 2*plan.tile_k*plan.unroll
    prime = ["address_vectors"]
    if not plan.problem.outer:
        prime.extend(guard.check(1, 2*(plan.tile_k-8)))
        for operand in range(plan.columns):
            prime.extend(guard.check(2+operand, "s35"))
    advance = [*_advance(4, step), *_advance(6, step * (plan.problem.ldb if plan.problem.layout == "rrr" else 1))]
    if issue == "rotate":
        start, advance = _rotation(rounds, step)
        prime.extend(start)
    prime.append("load_chunk")
    prime.extend(f"v_mov_b32 v{i}, 0" for i in range(16, 16+accumulators))
    prime.append(f"s_mov_b32 s20, {rounds}")
    core = [".Lcore:", "consume_chunk"]
    if rounds > 1:
        core.extend(["s_sub_u32 s20, s20, 1", "s_cmp_eq_u32 s20, 0", "s_cbranch_scc1 .Lreduce",
                     *advance, "load_chunk", "s_branch .Lcore"])
    desc = guard.descriptor(vgprs, 0)
    if plan.problem.outer:
        mapping = "v1 vector offset, v2 zero, v16:31 products, v32:39 inputs. s21 singleton."
    else:
        mapping = (f"v1 A byte offset, v2..{1+plan.columns} B, v10 C. "
                   f"v16.. accumulators. v{first}.. packs.")
    text = f"""// {plan.problem.dtype} {plan.problem.layout.upper()} -> {plan.problem.output}, {issue} issue.
// s[40:51] A/B/C SRDs, s4/6/8 byte offsets. s10:11 row and first column. s20 remaining chunks.
// {mapping}
.amdhsa_code_object_version 6
{_macro("read_args", _entry(plan))}
{_macro("address_vectors", [*_addresses(plan), *guard.decode_limits(plan)])}
{_macro("load_chunk", _loads(plan, first))}
{_macro("consume_chunk", _consume(plan, schedule, first))}
{_macro("reduce_lanes", _reduce(plan, schedule))}
{_macro("publish_c", _store(plan))}
{_macro("prologue", prime)}
{_macro("coreloop", core)}
{_macro("epilogue", [".Lreduce:", "reduce_lanes", "publish_c"])}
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
    .group_segment_fixed_size: 0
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


def _run(command):
    return subprocess.check_output(command, text=True)


def _digest(path):
    return sha256(path.read_bytes()).hexdigest()


def _audit(co, plan, kind):
    dump = _run([LLVM/"llvm-objdump", "-d", co])
    if kind != "hip":
        binary(dump, plan.symbol + guard.SUFFIX)
        guard.audit_raw(dump, plan.problem)
    ops = Counter(re.findall(r"(?m)^\s*((?:global_|ds_|flat_|buffer_|scratch_|v_permlane|v_swap|v_dot2_|v_add_f32_dpp|v_readlane)\w+)", dump))
    memory = {x for x in ops if not x.startswith(("v_dot2", "v_add_f32_dpp", "v_readlane"))}
    wanted = {"global_load_b128", "global_store_b128"} if kind=="hip" else {"buffer_load_b128", "buffer_store_b128"}
    if memory != wanted:
        raise ValueError(f"{co} violates B128 contract: {sorted(memory)}")
    if kind != "hip":
        dot = "v_dot2_f32_f16" if plan.problem.dtype == "fp16" else "v_dot2_f32_bf16"
        p = plan.problem
        assert ops[dot] == (4*plan.unroll*plan.columns if p.layout == "rcr" else 0)
        assert ops["buffer_load_b128"] == plan.requests * (2 if plan.steps > plan.unroll else 1)
        assert ops["buffer_store_b128"] == 1 + (_rows(p) if p.outer else plan.columns * plan.parts // p.width)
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


def generate(problem, output, count=4, schedules=SCHEDULES):
    """Write an auditable plan and S6-ready artifacts for every design."""
    output = Path(output).resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"choose an empty output directory: {output}")
    output.mkdir(parents=True, exist_ok=True)
    plans = explore(problem, count)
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
            if schedule == "rotate" and (problem.layout != "rcr" or plan.steps == plan.unroll):
                if "split" in schedules:
                    continue
                schedule = "split"
            structured, flat = render(plan, schedule)
            # One column has the same VM and dot order in staged and striped.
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
    parser.add_argument("--dtype", choices=("fp16", "bf16", "fp32"), required=True)
    parser.add_argument("--output", choices=("fp32", "fp16", "bf16"), default="fp32")
    parser.add_argument("--layout", choices=("rcr", "rrr"), default="rcr")
    parser.add_argument("--count", type=int, default=4)
    parser.add_argument("--schedules", nargs="+", choices=SCHEDULES, default=SCHEDULES)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    m, n, k = args.mnk
    problem = Problem(m, n, k, args.dtype, args.output, *(args.ld or (k, k if args.layout == "rcr" else n, n)), args.layout)
    result = generate(problem, args.out, args.count, args.schedules)
    print(args.out / "candidates.json", len(result["candidates"]), "compiled variants")


if __name__ == "__main__":
    main()
