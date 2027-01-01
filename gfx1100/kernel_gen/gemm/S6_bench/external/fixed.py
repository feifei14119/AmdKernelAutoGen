"""Run a single fixed-shape, rotating-input HIP graph comparison."""
import argparse
import csv
import hashlib
import json
import math
import os
import re
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

from S6_bench.pytorch.comparison import digest

HERE = Path(__file__).resolve().parent
S6 = HERE.parent
TYPES = ("fp16", "bf16", "fp32")


def revision(repo):
    return subprocess.check_output(["git", "-C", S6 / repo, "rev-parse", "HEAD"], text=True).strip()


def build(directory, llama=False):
    rocm = Path(os.environ.get("ROCM_PATH", "/opt/rocm"))
    compiler = rocm / "bin/hipcc"
    src = HERE / "fixed.cpp"
    cmd = [compiler, "-O3", "-std=c++17", "--offload-arch=gfx1100",
           "-I" + str(S6 / "rocWMMA/library/include"), src, "-lhipblas"]
    spec = dict(command=list(map(str, cmd)), source=digest(src), rocWMMA=revision("rocWMMA"),
                hipcc=compiler.resolve().stat().st_mtime_ns)
    if llama:
        srcdir = S6 / "llama.cpp/ggml"
        libdir = S6 / "out/llama-hip/bin"
        if not (libdir / "libggml-hip.so").is_file():
            raise ValueError("build the llama.cpp HIP backend with bash S6_bench/external/build_ggml.sh")
        cmd += ["-I" + str(srcdir / x) for x in ("src", "include")]
        cmd += ["-DUSE_GGML", "-DGGML_USE_HIP", "-DGGML_HIP_NO_VMM", "-DGGML_CUDA_NO_FA",
                "-L" + str(libdir), "-Wl,-rpath," + str(libdir), "-lggml-hip", "-lggml-base"]
        spec.update(command=list(map(str, cmd)), ggml_header=digest(HERE / "fixed_ggml.h"),
                    llama_revision=revision("llama.cpp"),
                    ggml_so={f: digest(libdir / f) for f in ("libggml-hip.so", "libggml-base.so")})
    key = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
    exe = directory / ("fixed-" + key)
    directory.mkdir(parents=True, exist_ok=True)
    if not exe.exists():
        with TemporaryDirectory(dir=directory) as d:
            tmp = Path(d) / "bench"
            subprocess.run(cmd + ["-o", tmp], check=True)
            tmp.replace(exe)
    return exe, spec


def options(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mnk", type=int, nargs=3, metavar=("M", "N", "K"))
    p.add_argument("--dtype", choices=TYPES, default="fp16")
    p.add_argument("--layout", choices=("rcr", "rrr"), default="rcr")
    p.add_argument("--ld", nargs=3, type=int, metavar=("LDA", "LDB", "LDC"))
    p.add_argument("--output", choices=TYPES, default="fp32")
    p.add_argument("--llama", action="store_true", help="add actual llama.cpp GGML HIP graph (RCR only)")
    p.add_argument("--ring-cap", type=int, default=1024)
    p.add_argument("--candidate", nargs=5, action="append", default=[],
                   metavar=("NAME", "CO", "SYMBOL", "GRID", "THREADS"))
    p.add_argument("--rounds", type=int, default=12)
    p.add_argument("--ours-only", action="store_true")
    p.add_argument("--out", type=Path)
    p.add_argument("--build-dir", type=Path, default=S6 / "out/fixed-build")
    p.add_argument("--build-only", action="store_true")
    args = p.parse_args(argv)
    if args.build_only:
        return args
    if not args.mnk or min(args.mnk) < 1 or args.mnk[2] > 2**18 or not args.out or args.rounds < 1:
        p.error("require --out, positive M/N/K/rounds and K <= 262144")
    m, n, k = args.mnk
    tight = [k, k if args.layout == "rcr" else n, n]
    args.ld = args.ld or tight
    if (not 2 <= args.ring_cap <= 65536 or any(x<y for x,y in zip(args.ld,tight))
            or max(*args.mnk,*args.ld) >= 2**31 or m > 4*65535):
        p.error("invalid leading dimensions, size or ring cap")
    if args.output not in ("fp32", args.dtype):
        p.error("output must be fp32 or the input dtype")
    if args.llama and (args.ours_only or args.layout != "rcr" or args.dtype=="fp32" or args.ld[2]!=n):
        p.error("--llama requires RCR half/bfloat inputs and compact C and cannot use --ours-only")
    if not args.candidate and args.ours_only:
        p.error("--ours-only requires one or more candidates")
    names = {"hipblas", "rocwmma", "llama.cpp"}
    for name, co, symbol, grid, threads in args.candidate:
        if (not name or name in names or not symbol or not Path(co).is_file()
                or not 0 < int(grid) < 2**31 or not 0 < int(threads) <= 1024):
            p.error(f"invalid candidate {name!r}, repeated name, launch, or absent CO")
        names.add(name)
    return args


def summarize(rows, names, rounds, mnk):
    points = {name: [] for name in names}
    if len(rows) != rounds * len(names):
        raise ValueError("incomplete graph timings")
    for i, row in enumerate(rows):
        r, j = divmod(i, len(names))
        arm = (r + j) % len(names)
        us = float(row["us"])
        if (int(row["round"]), int(row["arm"])) != (r, arm) or not math.isfinite(us) or us <= 0:
            raise ValueError("unexpected timing or arm order")
        points[names[arm]].append(us)
    return {name: dict(samples_us=xs, median_us=median(xs), tflops=2 * math.prod(mnk) / median(xs) / 1e6)
            for name, xs in points.items()}


def rotation(mnk, dtype, cap):
    m, n, k = mnk
    useful = (4 if dtype == "fp32" else 2) * k * (m+n)
    target = 192 << 20
    ring = min(cap, 2 + target // useful)
    distance = (ring-1)*useful
    return dict(ring=ring, warm=math.ceil(128 / ring)*ring, ring_cap=cap,
                intervening_ab_bytes=distance, exceeds_twice_mall=distance > target,
                reuse="rotating" if distance > target else "limited_rotation_cache_reuse_possible")


def candidate_abi(co, symbol):
    """Require both the versioned symbol and the declared flag argument."""
    if "__b128_guard_" not in symbol:
        return "gemm9"
    if not symbol.endswith("__b128_guard_v1"):
        raise ValueError("unsupported guard ABI")
    llvm = Path(os.environ.get("ROCM_PATH", "/opt/rocm")) / "llvm/bin"
    notes = subprocess.check_output([llvm/"llvm-readobj", "--notes", "--symbols",
                                     "--hex-dump=.rodata", co], text=True)
    # Guarded artifacts are single-kernel objects. No inference from size alone.
    tokens = " ".join(notes.split())
    if (tokens.count(".kernarg_segment_size:") != 1
            or f".symbol: {symbol}.kd " not in tokens
            or ".kernarg_segment_size: 56 " not in tokens
            or ".address_space: global .name: b128_guard_v1 .offset: 48 .size: 8 .value_kind: global_buffer " not in tokens):
        raise ValueError("invalid b128_guard_v1 metadata")
    # Read the actual kernel descriptor as well as its metadata. Wave32 on
    # gfx11 allocates eight VGPRs per granule. The descriptor is 64 bytes.
    kd = re.search(r"Name: " + re.escape(symbol) + r"\.kd \(\d+\) Value: (0x[0-9a-fA-F]+) Size: 64 ", tokens)
    vgpr = re.search(r"\.vgpr_count: (\d+) ", tokens)
    if kd is None or vgpr is None:
        raise ValueError("missing guard descriptor")
    words = {int(line[0],16): bytes.fromhex("".join(line[1:5]))
             for line in (x.split() for x in notes.splitlines()) if line and line[0].startswith("0x")}
    base = int(kd[1],16)
    raw = b"".join(words.get(base+i,b"") for i in range(0,64,16))
    if (len(raw)!=64 or int.from_bytes(raw[8:12],"little")!=56
            or not raw[57]&4 or ((raw[48]&63)+1)*8 != ((int(vgpr[1])+7)//8)*8):
        raise ValueError("guard kernel descriptor mismatch")
    # Recheck actual executable bytes on rematch too. A stale Mode 2
    # fixed-study CO can carry the same symbol suffix and descriptor.
    dump = subprocess.check_output([llvm/"llvm-objdump", "-d", co], text=True)
    entry = re.search(r"(?m)^[0-9a-fA-F]+ <" + re.escape(symbol) +
                      r">:\s*s_setreg_imm32_b32 hwreg\(26, 0, 2\), 0\s*"
                      r"// [0-9a-fA-F]+: B980081A 00000000\s*$", dump)
    if not entry or len(re.findall(r"(?m)^\s*s_setreg", dump)) != 1:
        raise ValueError("fixed guarded kernel requires SCHED_MODE=0")
    return "b128_guard_v1"


def main(argv=None):
    args = options(argv)
    exe, spec = build(args.build_dir, args.llama)
    if args.build_only:
        print(exe)
        return
    m, n, k = args.mnk
    protocol = rotation(args.mnk, args.dtype, args.ring_cap)
    candidates = {name: dict(co=str(Path(co).resolve()), sha256=digest(Path(co)), symbol=symbol,
                             grid=int(grid), threads=int(threads), abi=candidate_abi(co, symbol))
                  for name, co, symbol, grid, threads in args.candidate}
    names = list(candidates)
    if not args.ours_only:
        names.append("hipblas")
        if args.dtype != "fp32":
            names.append("rocwmma")
        if args.llama:
            names.append("llama.cpp")
    args.out.mkdir(parents=True, exist_ok=True)
    if any((args.out / f).exists() for f in ("summary.json", "samples.csv", "failure.json")):
        raise ValueError("choose a new output directory to preserve previous benchmark results")
    with TemporaryDirectory(dir=args.out) as temp:
        device = Path(temp) / "device"
        samples = Path(temp) / "samples.csv"
        cmd = [exe, m, n, k, protocol["ring"], protocol["warm"], args.rounds,
               args.layout, int(not args.ours_only), args.dtype, device, *args.ld, args.output]
        for name, co, symbol, grid, threads in args.candidate:
            cmd += [co, symbol, grid, threads]
        stderr = Path(temp) / "stderr.log"
        try:
            with samples.open("w") as stream, stderr.open("w") as log:
                subprocess.run(list(map(str, cmd)), stdout=stream, stderr=log, check=True)
        except subprocess.CalledProcessError as error:
            # Preserve the arm map and diagnostics outside the temporary directory.
            # Partial timings must never become an eligible summary or samples file.
            failure = dict(verified=False, returncode=error.returncode, index=names, candidates=candidates,
                           mnk=args.mnk, ld=args.ld, dtype=args.dtype, layout=args.layout, output=args.output,
                           executable=digest(exe), stderr=stderr.read_text(errors="replace"), **protocol)
            (args.out / "failure.json").write_text(json.dumps(failure, indent=2) + "\n")
            sys.stderr.write(failure["stderr"])
            raise
        if stderr.stat().st_size:
            sys.stderr.write(stderr.read_text(errors="replace"))
        with samples.open() as stream:
            arms = summarize(list(csv.DictReader(stream)), names, args.rounds, args.mnk)
        verification = (Path(temp) / "device.verification").read_text().splitlines()
        if len(verification) != len(names):
            raise ValueError("incomplete validation receipt")
        for idx, line in enumerate(verification):
            arm, err, scaled = line.split()
            if int(arm) != idx or not all(math.isfinite(float(x)) and float(x) >= 0 for x in (err, scaled)):
                raise ValueError("invalid validation statistics")
            arms[names[idx]].update(checked=2*m*n, max_abs=float(err), max_scaled=float(scaled))
        for data in candidates.values():
            if digest(Path(data["co"])) != data["sha256"]:
                raise ValueError("candidate binary changed during measurement")
        result = dict(mnk=args.mnk, dtype=args.dtype, output=args.output, layout=args.layout,
                      ld=args.ld, accumulator="fp32", clock="auto", **protocol, rounds=args.rounds, index=names, arms=arms,
                      device=device.read_text(), verified=True, candidates=candidates,
                      graph_execution="one in flight, synchronize reset and each warm graph before timed events",
                      reference="independent scalar GPU, first/last, 2e-5*max(1,abs(ref))",
                      rounding="nearest 1/64 also required" if args.output=="fp32" else "cast interval endpoints",
                      llama=("GGML HIP mul_mat with GGML_PREC_F32, includes any conversions and final cast"
                             if args.llama else "not measured"),
                      benchmark=spec, executable=digest(exe),
                      hipblas="GemmEx library baseline, independent of llama.cpp")
        summary = Path(temp) / "summary.json"
        summary.write_text(json.dumps(result, indent=2) + "\n")
        samples.replace(args.out / "samples.csv")
        summary.replace(args.out / "summary.json")
        print(json.dumps(arms))


if __name__ == "__main__":
    main()
