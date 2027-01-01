"""Wave32 gfx1100. Pair decoded ATT issue times with same-dispatch shader clocks."""
import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROCM = Path(os.environ.get("ROCM_PATH", "/opt/rocm"))
WMMA = ("v_wmma_f32_16x16x16_f16", "v_wmma_f32_16x16x16_bf16", "v_wmma_i32_16x16x16_iu8")
WAVES = (1, 2, 4, 6, 8, 12, 16)
WIDTHS = (4, 8, 12, 16)
DS = {f"{op}{width}": f"ds_{isa}_b{8*width}"
      for op, isa in (("write", "store"), ("read", "load")) for width in WIDTHS}
# Use the same panel repeatedly in each matched comparison.
PATTERNS = ("control", "bank", "segment", "vgpr")
VALU = ("fma_spread", "fma_same_bank")
CASES = [(op, n) for op in ("v_mov_b32_e32", *WMMA) for n in (1, 3, 8, 16, 64)]
CASES += [(op, n) for op in DS for n in (1, 4, 6, 10, 16, 32)]
CASES += [("read4", 64), ("write4", 64)]
# Calibrate the mixed envelope with multiple ratios. Reserve intermediate ratios for comparison.
MIXED = {f"read{k}_write16": k for k in (4, 8, 12, 16, 10)}
CASES += [(op, 32) for op in MIXED if MIXED[op] != 10]
CASES += [("read10_write16", n) for n in (12, 20)]
CASES += [(f"{op}_{pattern}", n) for pattern in PATTERNS for op in DS for n in (16, 32)]
CASES += [(op, n) for op in VALU for n in (16, 64)]
SERIAL = {f"{op}_wait" for op in DS if op.endswith(("8", "12"))}
CASES += [(op, n) for op in sorted(SERIAL) for n in (16, 32)]
REPS = 5


def opcode(key):
    if key in VALU:
        return "v_fma_f32"
    return DS.get(key.partition("_")[0], key)


def address(width, pattern):
    # 4 KiB private to each wave for the fixed-panel experiments.
    stride = 16 if width == 12 else width
    packed = f"threadIdx.x * {stride}"
    if not pattern:
        return packed
    lane = "(threadIdx.x % 32)"
    offset = f"{lane} * {stride}"
    if pattern in ("bank", "segment"):
        offset = f"{lane} * 128" + (f" + ({offset}) % 128" if pattern == "segment" else "")
    return f"(threadIdx.x / 32) * 4096 + {offset}"


def burst(op, n, waves):
    # Each lane accesses a private aligned pack. The largest address ends at 64 KiB.
    # Each load has a distinct destination. Writes initialize the panels before reads.
    init = []
    body = []
    addr = "threadIdx.x"
    key, _, pattern = op.partition("_")
    if op in VALU:
        # Eight independent triples exceed the source cache and reuse window.
        init = [f"v_mov_b32 v{i}, 1.0" for i in range(8, 104)]
        for i in range(n):
            a = 8 + 12*(i % 8)
            d = 4 if op == "fma_same_bank" else 1
            body.append(f"v_fma_f32 v104, v{a}, v{a+d}, v{a+2*d}")
    elif op in WMMA:
        init = [f"v_mov_b32 v{i}, 0" for i in range(8, 56)]
        sources = "v[8:11], v[16:19]" if op.endswith("iu8") else "v[8:15], v[16:23]"
        for i in range(n):
            base = 24 + 8 * (i % 4)
            acc = f"v[{base}:{base+7}]"
            body.append(f"{op} {acc}, {sources}, {acc}")
    elif op in MIXED:
        # Sweep independent read and write counts on disjoint panels where capacity permits.
        init = ["v_lshlrev_b32 v4, 4, %[tid]"] + [f"v_mov_b32 v{i}, 0" for i in range(8, 12)]
        for i in range(n):
            b = 16 + 4*i
            args = f"ds_load_b128 v[{b}:{b+3}], v4" if i < MIXED[op] else "ds_store_b128 v4, v[8:11]"
            body.append(f"{args} offset:{(i % (128 // waves))*512*waves}")
    elif key in DS:
        read = key.startswith("read")
        width = int(key[4 if read else 5:])
        regs = width // 4
        addr = address(width, pattern)
        # Shift the address bank relative to the fixed data register sequence.
        ar = "v4" if pattern == "vgpr" else "v7"
        init = [f"v_mov_b32 {ar}, %[tid]"]
        if not read:
            init.extend(f"v_mov_b32 v{i}, 0" for i in range(8, 12))
        panel = waves * 32 * (16 if width == 12 else width)
        for i in range(n):
            base = 8 + (i * regs if read else 0)
            data = f"v[{base}:{base+regs-1}]" if regs > 1 else f"v{base}"
            args = f"{data}, {ar}" if read else f"{ar}, {data}"
            offset = 0 if pattern else (i % (65536 // panel)) * panel
            body.append(f"{DS[key]} {args} offset:{offset}")
            if op in SERIAL and i < n-1:
                body.append("s_waitcnt lgkmcnt(0)")
    else:
        body = ["v_mov_b32 v8, 0"] * n
    return addr, (init + ["s_waitcnt lgkmcnt(0)", "s_barrier",
                    "s_getreg_b32 %[start], hwreg(HW_REG_SHADER_CYCLES)"] + body +
            ["s_waitcnt lgkmcnt(0)", "s_getreg_b32 %[end], hwreg(HW_REG_SHADER_CYCLES)"])


def generate(waves):
    code = [f"constexpr int waves = {waves};", f"constexpr int cases = {len(CASES)};",
            'extern "C" __global__ void issue_trace(unsigned* ticks) {',
            "unsigned start, end;"]
    regs = ", ".join(f'"v{i}"' for i in range(4, 136))
    # Warm each burst independently so a large suite does not evict its own code.
    for j, case in enumerate(CASES):
        addr, lines = burst(*case, waves)
        code.extend(["#pragma unroll 1", f"for (int rep=0; rep<{REPS}; ++rep) {{", "asm volatile("])
        code.extend(f'"{s}\\n"' for s in lines)
        code.append(f': [start]"=&s"(start), [end]"=&s"(end) : [tid]"v"({addr}) : "memory", ' + regs + ');')
        code.append(f"if (threadIdx.x%32==0) ticks[48*waves*{j}+blockIdx.x*waves+threadIdx.x/32]=(end-start)&0xfffff;")
        code.append("}")
    return "\n".join(code + ["}"])


def compile_bench(root, waves):
    (root / "bursts.inc").write_text(generate(waves))
    subprocess.run([ROCM/"bin/hipcc", "-O2", "--offload-arch=gfx1100", "-I", root,
                    HERE/"bench.hip", "-o", root/"bench"], check=True)


def capture(root, bench, simd, target_cu=None):
    lib = str(ROCM/"lib")
    env = dict(os.environ, HIP_VISIBLE_DEVICES=os.environ.get("HIP_VISIBLE_DEVICES", "0"),
               LD_LIBRARY_PATH=lib + ":" + os.environ.get("LD_LIBRARY_PATH", ""))
    args = [ROCM/"bin/rocprofv3", "--att", "--att-simd-select", str(simd), "--att-target-cu", str(1-simd if target_cu is None else target_cu),
            "--att-library-path", lib, "--att-shader-engine-mask", "63",
            "--kernel-include-regex", "^issue_trace$", "--kernel-iteration-range", "[2-2]",
            "-d", root/"trace", "--", bench, root/"ticks"]
    result = subprocess.run(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    (root/"rocprof.log").write_text(result.stderr)
    if result.returncode:
        raise ValueError(f"rocprofv3 failed: {result.stderr[-800:]}")


def decode(path, simd):
    record = json.loads(path.read_text())
    if (record["wave"]["cu"], record["wave"]["simd"]) != (1-simd, simd):
        raise ValueError(f"unexpected target in {path}")
    code = json.loads((path.parent / "code.json").read_text())["code"]
    names = {row[2]: row[0].split()[0] for row in code if row[0].strip()}
    inst = [(names.get(line), t + stall) for t, _, stall, _, line in record["wave"]["instructions"]]
    markers = [i for i, (op, _) in enumerate(inst) if op == "s_getreg_b32"]
    if len(markers) != 2 * REPS * len(CASES):
        raise ValueError(f"incomplete ATT markers in {path}")
    # Skip the cold iteration. Reject stitched/decoded sequences with any missing operation.
    for j in range(len(markers)//2):
        if j % REPS == 0:
            continue
        key, n = case = CASES[j // REPS]
        start, end = markers[2*j:2*j+2]
        body = inst[start+1:end]
        expected = ([DS["read16"]]*MIXED[key] + [DS["write16"]]*(n-MIXED[key])
                    if key in MIXED else [opcode(key)]*n)
        if key in SERIAL:
            expected = [opcode(key), "s_waitcnt"] * n
        else:
            expected.append("s_waitcnt")
        if [op for op, _ in body] != expected:
            raise ValueError(f"unexpected ISA in {path} {case}: {body[:3]} ... {body[-2:]}")
        offsets = [t - body[0][1] for _, t in body]
        if any(a >= b for a, b in zip(offsets, offsets[1:])):
            raise ValueError(f"non-increasing issue times in {case}")
        times = [t for op, t in body if op != "s_waitcnt"]
        yield case, j % REPS, times, body[-1][1]


def analyze(root, waves, simd):
    ticks = [list(map(int, row.split())) for row in (root/"ticks").read_text().splitlines()]
    if len(ticks) != len(CASES) or any(len(row) != 48*waves or min(row) <= 0 for row in ticks):
        raise ValueError("invalid shader clock samples")
    samples = defaultdict(list)
    paths = sorted((root/"trace").rglob("se*_wv*.json"))
    slots = (waves+3)//4
    if Counter(p.name.split("_")[0] for p in paths) != {f"se{i}": slots for i in range(6)}:
        raise ValueError(f"expected {slots} waves on each of 6 SEs, got {len(paths)} waves")
    # On a shared SIMD combine absolute issue times before taking relative offsets.
    # The IR counts one instruction per resident wave slot on that SIMD.
    merged = defaultdict(list)
    for path in paths:
        se = path.name.split("_")[0]
        for case, rep, times, wait in decode(path, simd):
            samples[case].append([t-times[0] for t in times + [wait]])
            if slots > 1 and case[0] in DS:
                merged[case, se, rep].extend(times)
    rows = {}
    for (op, n), values in zip(CASES, ticks):
        traces = samples[op, n]
        offsets = [median(column) for column in zip(*traces)]
        group_ticks = median(max(values[i:i+waves]) for i in range(0, len(values), waves))
        row = dict(shader_ticks=median(values), tg_max_ticks=group_ticks, wait_offset=offsets[-1], last_issue=offsets[-2])
        if n == (64 if (op, 64) in CASES else 32):
            row["issue_offsets"] = offsets[:-1]
            if slots > 1 and op in DS:
                groups = []
                for se in range(6):
                    for rep in range(1, REPS):
                        times = sorted(merged[(op, n), f"se{se}", rep])
                        if len(set(times)) != n * slots:
                            raise ValueError(f"incomplete or overlapping SIMD timestamps for {op}")
                        groups.append([t-times[0] for t in times])
                row["simd_offsets"] = [median(column) for column in zip(*groups)]
            # Smooth pairs (b128) and triples (b32). Skip the final instruction
            # whose timestamp can be disturbed by the following waitcnt.
            span = 12 if op in ("read4", "write4") else 8
            row["tail_gap"] = median((t[-3]-t[-3-span])/span for t in traces)
        rows.setdefault(op, {})[str(n)] = row
    return dict(arch="gfx1100", wave=32, grid=48, waves_per_tg=waves, se_mask=63, target_cu=1-simd, simd=simd,
                traces_per_case=len(paths)*(REPS-1), shader_samples_per_case=48*waves, rows=rows)


def measure(root, bench, waves):
    simd = int(waves in (1, 2, 6))
    capture(root, bench, simd)
    return analyze(root, waves, simd)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, help="retain raw trace under a new directory")
    parser.add_argument("--waves", type=int, choices=WAVES, default=4)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        root = args.out.resolve() if args.out else Path(tmp)
        if args.out:
            root.mkdir(parents=True)
        compile_bench(root, args.waves)
        print(json.dumps(measure(root, root/"bench", args.waves), indent=2))


if __name__ == "__main__":
    main()
