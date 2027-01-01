#!/usr/bin/env python3
"""Generic gfx1100 ASM host orchestrator with three independent steps:
verify  - assemble .s (or load .co), check ABI/metadata/LDS, run CPU correctness + padding check
bench   - assemble .s (or load .co), run multi-round HIP-event timing and report compute/BW/model gap
ttrace  - assemble .s (or load .co), dump and decode rocprofv3 ATT (ttrace) data
report  - compare the native verification, bench and ttrace results offline
"""

import argparse
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ASM = Path(__file__).resolve().parent
DESIGN = ASM.parent / "S1_design"
sys.path[:0] = [str(DESIGN), str(ASM.parents[2]), str(ASM.parent)]
from ttrace_tools import capture_command, parse_att_directory
from S3_asm.inst_prefetch import OP, source_distance, verify_image
from asm_opt.depctr import binary
from contract import load_candidate  # noqa: E402
from gemm_types import BYTES  # noqa: E402

ROCM = Path(os.environ.get("ROCM_PATH", "/opt/rocm"))


def tool_path(name):
    for candidate in (ROCM / "bin" / name, ROCM / "llvm/bin" / name, shutil.which(name)):
        if candidate and os.access(candidate, os.X_OK):
            return str(candidate)
    raise ValueError(f"找不到 {name}，请设置 ROCM_PATH 或 PATH")


def sha256_bytes(*parts):
    h = hashlib.sha256()
    for part in parts:
        h.update(part)
        h.update(b"\0")
    return h.hexdigest()


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def audit_isa(co, dump, symbol, source=None):
    binary(dump, symbol, metadata=subprocess.check_output([tool_path("llvm-readelf"), "-n", co], text=True))
    # Check the linked bytes, not just the template. Keep the external CO
    # read-only by writing objcopy's output to a separate temporary file.
    if source is None:
        if OP not in dump:
            return
        operand = dump.split(OP, 1)[1].split()[0]
        distance = int(operand, 0)
    else:
        distance = source_distance(source)
        if distance is None and OP not in dump:
            return
    with tempfile.TemporaryDirectory() as td:
        raw = Path(td) / "text"
        subprocess.run([tool_path("llvm-objcopy"), "--dump-section", f".text={raw}",
                        co, Path(td) / "copy"], check=True)
        verify_image(raw.read_bytes(), distance)


def prepare_code_object(kernel_symbol, source_arg, co_arg, build_dir):
    build_dir.mkdir(parents=True, exist_ok=True)
    if co_arg is not None:
        co = Path(co_arg).resolve()
        if not co.is_file():
            raise ValueError(f"找不到 code object: {co}")
        dump = subprocess.check_output([tool_path("llvm-objdump"), "--mcpu=gfx1100", "-d", co], text=True)
        audit_isa(co, dump, kernel_symbol)
        return {
            "backend": str(co),
            "code_object": str(co),
            "isa": None,
            "code_object_sha256": sha256_file(co),
            "assembler": None,
        }

    src = Path(source_arg).resolve() if source_arg is not None else (ASM / "kernels" / f"{kernel_symbol}.s").resolve()
    if not src.is_file():
        raise ValueError(f"找不到汇编源码: {src}")

    clang = tool_path("clang")
    lld = tool_path("ld.lld")
    objdump = tool_path("llvm-objdump")
    clang_ver = subprocess.check_output([clang, "--version"], text=True).strip()

    co_dest = build_dir / f"{kernel_symbol}.co"
    isa_dest = build_dir / f"{kernel_symbol}.isa"
    with tempfile.TemporaryDirectory(dir=build_dir, prefix="asm-build-") as td:
        temp = Path(td)
        obj = temp / f"{kernel_symbol}.o"
        co_tmp = temp / f"{kernel_symbol}.co"
        isa_tmp = temp / f"{kernel_symbol}.isa"
        subprocess.run(
            [clang, "-target", "amdgcn-amd-amdhsa", "-mcpu=gfx1100", "-c", str(src), "-o", str(obj)],
            check=True,
        )
        subprocess.run([lld, "-shared", str(obj), "-o", str(co_tmp)], check=True)
        with isa_tmp.open("w") as f:
            subprocess.run([objdump, "--mcpu=gfx1100", "-d", str(co_tmp)], stdout=f, check=True)
        audit_isa(co_tmp, isa_tmp.read_text(), kernel_symbol, src.read_text())
        co_tmp.replace(co_dest)
        isa_tmp.replace(isa_dest)

    return {
        "backend": str(src),
        "code_object": str(co_dest.resolve()),
        "isa": str(isa_dest.resolve()),
        "code_object_sha256": sha256_file(co_dest),
        "assembler": clang_ver,
    }


def ensure_host_binary(build_dir):
    build_dir.mkdir(parents=True, exist_ok=True)
    hipcc = tool_path("hipcc")
    compiler_ver = subprocess.check_output([hipcc, "--version"], text=True).strip()
    host_src = ASM / "bench.cpp"
    flags = ["-std=c++17", "-O2", "--offload-arch=gfx1100", "-lamd_comgr"]
    key = sha256_bytes(
        str(Path(hipcc).resolve()).encode(),
        compiler_ver.encode(),
        " ".join(flags).encode(),
        os.environ.get("HIPCC_COMPILE_FLAGS_APPEND", "").encode(),
        os.environ.get("HIPCC_LINK_FLAGS_APPEND", "").encode(),
        host_src.read_bytes(),
        (ASM.parent / "common/preshuffle.inc").read_bytes(),
    )[:24]
    exe = build_dir / f"host-{key}"
    if not exe.is_file() or not os.access(exe, os.X_OK):
        with tempfile.TemporaryDirectory(dir=build_dir, prefix="host-build-") as td:
            tmp_exe = Path(td) / "host"
            subprocess.run([hipcc, *flags, str(host_src), "-o", str(tmp_exe)], check=True)
            tmp_exe.replace(exe)
    return str(exe.resolve()), compiler_ver


def host_env():
    env = dict(os.environ)
    rocm_lib = str(ROCM / "lib")
    existing = env.get("LD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = f"{rocm_lib}:{existing}" if existing else rocm_lib
    return env


def host_common_args(exe, mode, co, cand):
    p = cand["problem"]
    return [
        exe,
        mode,
        co,
        cand["kernel_symbol"],
        p["dtype"],
        p["layout"],
        str(p["m"]),
        str(p["n"]),
        str(p["k"]),
        str(p["ld"][0]),
        str(p["ld"][1]),
        str(p["ld"][2]),
        str(cand["grid"]),
        str(cand["threads"]),
        str(cand["lds"]),
        cand["launch_contract"]["shape"],
        *map(str, cand["launch_contract"]["tile"]),
        *map(str, cand["launch_contract"]["ld_multiple"]),
    ]


def check_json_path(json_path, plan_file, backend_file):
    if json_path is None:
        return
    out = Path(json_path).resolve()
    if out == Path(plan_file).resolve() or out == Path(backend_file).resolve():
        raise ValueError("结果 JSON 路径不能覆盖 plan 或实现文件")


def theoretical_peaks(dtype, props, profile):
    wgp = int(props["wgp"])
    gfx_khz = int(props["gfx_clock_khz"])
    mem_khz = int(props["mem_clock_khz"])
    bus_bits = int(props["bus_width_bits"])
    simds_per_wgp = int(profile.get("simds_per_wgp", 4))
    wave = int(profile.get("wave", 32))
    simds = wgp * simds_per_wgp
    ops_per_simd_cycle = wave * 2 * 2 if dtype == "fp32" else 2 * (16**3) // 32
    return {
        "simds": simds,
        "gfx_clock_MHz": gfx_khz / 1000.0,
        "mem_clock_MHz": mem_khz / 1000.0,
        "bus_width_bits": bus_bits,
        "ops_per_simd_cycle": ops_per_simd_cycle,
        "compute_unit": "TOPS" if dtype == "int8" else "TFLOP/s",
        "compute_Tops": simds * ops_per_simd_cycle * gfx_khz / 1e9 if min(wgp, gfx_khz) > 0 else None,
        "dram_GBs": mem_khz * 16 * (bus_bits / 8.0) / 1e6 if min(mem_khz, bus_bits) > 0 else None,
        "source": "hipGetDeviceProperties: multiProcessorCount, clockRate, memoryClockRate, memoryBusWidth; "
        "GFX11 Shader Programming Guide §4.6.10; AMD Matrix Instruction Calculator rdna3; GDDR6 16 transfers/clock",
    }


def prepare_ttrace_dir(out_dir_arg, symbol, build_dir):
    target = (Path(out_dir_arg) if out_dir_arg else build_dir / "ttrace" / symbol).resolve()
    target.mkdir(parents=True, exist_ok=True)
    if not any(target.iterdir()):
        return target
    return Path(tempfile.mkdtemp(prefix=f"{symbol}-", dir=target)).resolve()


def run_verify(args):
    if args.check_points < 0:
        raise ValueError("--check-points 须为非负整数")
    build_dir = ASM / "out/.build"
    cand = load_candidate(args.plan, args.kernel, args.mnk, args.padding)
    artifact = prepare_code_object(cand["kernel_symbol"], args.source, args.code_object, build_dir)
    check_json_path(args.json, cand["plan_file"], artifact["backend"])
    host, compiler_ver = ensure_host_binary(build_dir)

    cmd = host_common_args(host, "--verify", artifact["code_object"], cand)
    if args.check_points > 0:
        cmd += ["--check-points", str(args.check_points)]
    proc = subprocess.run(cmd, env=host_env(), text=True, capture_output=True)
    if proc.returncode != 0:
        raise ValueError(proc.stderr.strip() or f"verify host 退出码 {proc.returncode}")

    host_data = json.loads(proc.stdout)
    ver = host_data["verification"]
    co_info = host_data["compiled"]
    p = cand["problem"]
    result = {
        "step": "verify",
        "plan_file": cand["plan_file"],
        "plan_sha256": cand["plan_sha256"],
        "semantic_sha256": cand["semantic_sha256"],
        "symbol": cand["symbol"],
        "kernel_symbol": cand["kernel_symbol"],
        "problem": p,
        "shape_overridden": cand["shape_overridden"],
        "launch": {"grid": cand["grid"], "threads": cand["threads"], "lds": cand["lds"]},
        "output_type": cand["output_type"],
        **artifact,
        "compiler": compiler_ver,
        **host_data,
    }
    mode_label = "逐元素全量校验" if ver["mode"] == "full" else f"抽样校验（{ver['verified_outputs']} 点）"
    print(f"[verify] {cand['symbol']} → {cand['kernel_symbol']} 通过（{mode_label}）")
    print(f"  设备 {host_data['device']}")
    print(
        f"  形状 {p['m']}×{p['n']}×{p['k']}，{p['dtype']}→{cand['output_type']}，layout {p['layout']}，LD {p['ld']}，"
        f"grid {cand['grid']}，threads {cand['threads']}"
    )
    print(
        f"  校验 C {ver['verified_outputs']}/{ver['total_outputs']} 元素，padding {ver['padding_elements']} 元素"
    )
    print(
        f"  资源 VGPR {co_info.get('vgpr_count')}，SGPR {co_info.get('sgpr_count')}，"
        f"LDS {co_info.get('group_segment_fixed_size')} B/TG，"
        f"scratch {co_info.get('private_segment_fixed_size', 0)} B，"
        f"HIP 驻留上限 {host_data['hip_active_blocks_per_mp']} TG/WGP"
    )
    if args.json:
        save_json(args.json, result)
        print(f"  结果已保存 {Path(args.json).resolve()}")


def run_bench(args):
    if args.rounds < 1:
        raise ValueError("--rounds 须为正整数")
    if args.repeats < 0:
        raise ValueError("--repeats 须为非负整数")
    build_dir = ASM / "out/.build"
    cand = load_candidate(args.plan, args.kernel, args.mnk, args.padding)
    artifact = prepare_code_object(cand["kernel_symbol"], args.source, args.code_object, build_dir)
    check_json_path(args.json, cand["plan_file"], artifact["backend"])
    host, compiler_ver = ensure_host_binary(build_dir)

    cmd = host_common_args(host, "--bench", artifact["code_object"], cand) + [str(args.rounds)]
    if args.repeats > 0:
        cmd += ["--repeats", str(args.repeats)]
    if args.cache_check:
        cmd.append("--cache-check")
    proc = subprocess.run(cmd, env=host_env(), text=True, capture_output=True)
    if proc.returncode != 0:
        raise ValueError(proc.stderr.strip() or f"bench host 退出码 {proc.returncode}")

    host_data = json.loads(proc.stdout)
    p = cand["problem"]
    samples = host_data["ms"]
    if len(samples) != args.rounds or min(samples) <= 0:
        raise ValueError("HIP 计时样本数量或数值无效")

    peaks = theoretical_peaks(p["dtype"], host_data["device_props"], cand["profile"])
    read_bytes = (p["m"] * p["k"] + p["k"] * p["n"]) * BYTES[p["dtype"]]
    write_bytes = p["m"] * p["n"] * 4
    median_ms = statistics.median(samples)
    rate_tops = 2.0 * p["m"] * p["n"] * p["k"] / (median_ms * 1e9)
    effective_gbs = (read_bytes + write_bytes) / (median_ms * 1e6)
    model_us = cand["model"].get("model_us")
    time_over_model = None
    if not cand["shape_overridden"] and model_us and model_us > 0:
        time_over_model = (median_ms * 1000.0) / model_us

    measured = {
        "rotation": host_data["rotation"],
        "ms": samples,
        "rounds": host_data["rounds"],
        "repeats": host_data["repeats"],
        "median_ms": median_ms,
        "median_us": median_ms * 1000.0,
        "min_us": min(samples) * 1000.0,
        "max_us": max(samples) * 1000.0,
        "hip_active_blocks_per_mp": host_data["hip_active_blocks_per_mp"],
        "rate_Tops": rate_tops,
        "effective_GBs": effective_gbs,
        "pct_of_theoretical_compute": (100.0 * rate_tops / peaks["compute_Tops"])
        if peaks["compute_Tops"]
        else None,
        "effective_pct_of_theoretical_dram": (100.0 * effective_gbs / peaks["dram_GBs"])
        if peaks["dram_GBs"]
        else None,
        "time_over_model": time_over_model,
    }

    cache_summary = None
    if "cache_check" in host_data:
        ck = host_data["cache_check"]
        warm, displaced = ck["warm_ms"], ck["displaced_ms"]
        cache_summary = {
            "sweep_bytes": ck["sweep_bytes"],
            "warm_ms": warm,
            "displaced_ms": displaced,
            "warm_us": 1000.0 * statistics.median(warm),
            "displaced_us": 1000.0 * statistics.median(displaced),
            "paired_ratio": statistics.median(b / a for a, b in zip(warm, displaced)),
        }

    result = {
        "step": "bench",
        "plan_file": cand["plan_file"],
        "plan_sha256": cand["plan_sha256"],
        "semantic_sha256": cand["semantic_sha256"],
        "symbol": cand["symbol"],
        "kernel_symbol": cand["kernel_symbol"],
        "problem": p,
        "shape_overridden": cand["shape_overridden"],
        "launch": {"grid": cand["grid"], "threads": cand["threads"], "lds": cand["lds"]},
        "output_type": cand["output_type"],
        **artifact,
        "compiler": compiler_ver,
        "device": host_data["device"],
        "device_props": host_data["device_props"],
        "compiled": host_data["compiled"],
        "theoretical": peaks,
        "logical_bytes_per_gemm": {"read": read_bytes, "write": write_bytes},
        "model": cand["model"],
        "measured": measured,
    }
    if cache_summary is not None:
        result["cache_check"] = cache_summary

    co_info = host_data["compiled"]
    unit = peaks["compute_unit"]
    print(
        f"[bench] {cand['symbol']} → {cand['kernel_symbol']}（{measured['rounds']} 轮 × {measured['repeats']} 次/轮）"
    )
    print(f"  设备 {host_data['device']}")
    print(
        f"  形状 {p['m']}×{p['n']}×{p['k']}，{p['dtype']}→{cand['output_type']}，layout {p['layout']}，LD {p['ld']}，"
        f"WG {cand['model']['block_mnk']}，grid {cand['grid']}，threads {cand['threads']}"
    )
    if time_over_model is not None:
        print(
            f"  模型预测 {model_us:.2f} µs，实测中位 {measured['median_us']:.2f} µs，实测/预测 {time_over_model:.2f}×，"
            f"瓶颈 {cand['model'].get('bottleneck', '未知')}"
        )
    else:
        print(f"  实测中位 {measured['median_us']:.2f} µs（已覆盖形状，跳过冻结模型时间比对）")
    pct_c = (
        f"{measured['pct_of_theoretical_compute']:.2f}%"
        if measured["pct_of_theoretical_compute"] is not None
        else "未知"
    )
    pct_bw = (
        f"{measured['effective_pct_of_theoretical_dram']:.2f}%"
        if measured["effective_pct_of_theoretical_dram"] is not None
        else "未知"
    )
    print(
        f"  算力 {measured['rate_Tops']:.2f} {unit}（理论占比 {pct_c}），"
        f"逻辑有效带宽 {measured['effective_GBs']:.2f} GB/s（理论占比 {pct_bw}）"
    )
    print(f"  多轮范围 {measured['min_us']:.2f}–{measured['max_us']:.2f} µs")
    print(
        f"  资源 VGPR 预计/编译 {cand['model'].get('vgpr_est')}/{co_info.get('vgpr_count')}，"
        f"SGPR {co_info.get('sgpr_count')}，"
        f"LDS 预计/编译 {cand['lds']}/{co_info.get('group_segment_fixed_size')} B/TG，"
        f"驻留上限预计/HIP {cand['model'].get('resident_blocks_per_wgp_est')}/{measured['hip_active_blocks_per_mp']} TG/WGP"
    )
    if cache_summary is not None:
        print(
            f"  缓存对照 热 {cache_summary['warm_us']:.2f} µs，清缓存后 {cache_summary['displaced_us']:.2f} µs，"
            f"比值 {cache_summary['paired_ratio']:.2f}×"
        )
    if args.json:
        save_json(args.json, result)
        print(f"  结果已保存 {Path(args.json).resolve()}")


def run_ttrace(args):
    if args.warmup < 0 or args.iters < 1 or args.timeout < 1:
        raise ValueError("--warmup 须非负，--iters 和 --timeout 须为正整数")
    build_dir = ASM / "out/.build"
    cand = load_candidate(args.plan, args.kernel, args.mnk, args.padding)
    artifact = prepare_code_object(cand["kernel_symbol"], args.source, args.code_object, build_dir)
    check_json_path(args.json, cand["plan_file"], artifact["backend"])
    host, compiler_ver = ensure_host_binary(build_dir)

    rocprof = tool_path("rocprofv3")
    decoder = Path(os.environ.get("AMDGPU_ATT_DECODER_DIR", ROCM / "lib"))
    if not (decoder / "librocprof-trace-decoder.so").is_file():
        raise ValueError(f"找不到 ATT decoder ({decoder / 'librocprof-trace-decoder.so'})")

    dest = prepare_ttrace_dir(args.out_dir, cand["symbol"], build_dir)
    iter_start = args.warmup + 1
    iter_end = args.warmup + args.iters
    host_cmd = host_common_args(host, "--trace", artifact["code_object"], cand) + [
        str(args.warmup),
        str(args.iters),
    ]
    prof_cmd = capture_command(rocprof, host_cmd, symbol=cand["kernel_symbol"],
                               directory=dest, decoder=decoder, simd=args.simd_select,
                               cu=args.target_cu, mask=args.se_mask, first=iter_start, last=iter_end)

    env = host_env()
    env["LD_LIBRARY_PATH"] = f"{decoder}:{env['LD_LIBRARY_PATH']}"
    env.setdefault("HSA_USE_SVM", "0")

    proc = subprocess.run(prof_cmd, env=env, text=True, capture_output=True, timeout=args.timeout)
    log_text = proc.stdout + ("\n" if proc.stdout and not proc.stdout.endswith("\n") else "") + proc.stderr
    (dest / "rocprof.log").write_text(log_text)
    if proc.returncode != 0:
        raise ValueError(f"rocprofv3 --att 失败（退出码 {proc.returncode}），日志见 {dest / 'rocprof.log'}")

    host_data = None
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                host_data = json.loads(line)
                break
            except json.JSONDecodeError:
                pass

    att = parse_att_directory(dest)
    p = cand["problem"]
    result = {
        "step": "ttrace",
        "plan_file": cand["plan_file"],
        "plan_sha256": cand["plan_sha256"],
        "semantic_sha256": cand["semantic_sha256"],
        "symbol": cand["symbol"],
        "kernel_symbol": cand["kernel_symbol"],
        "problem": p,
        "shape_overridden": cand["shape_overridden"],
        "launch": {"grid": cand["grid"], "threads": cand["threads"], "lds": cand["lds"]},
        "output_type": cand["output_type"],
        **artifact,
        "compiler": compiler_ver,
        "ttrace_config": {
            "target_cu": args.target_cu,
            "simd_select": args.simd_select,
            "se_mask": args.se_mask,
            "warmup": args.warmup,
            "iters": args.iters,
            "iteration_range": f"[{iter_start}-{iter_end}]",
            "decoder_dir": str(decoder),
        },
        "att": att,
    }
    if host_data is not None:
        result["device"] = host_data.get("device")
        result["compiled"] = host_data.get("compiled")
        result["hip_active_blocks_per_mp"] = host_data.get("hip_active_blocks_per_mp")

    save_json(dest / "summary.json", result)
    if args.json:
        save_json(args.json, result)

    print(f"[ttrace] {cand['symbol']} → {cand['kernel_symbol']} 采集并解码完成")
    if host_data is not None:
        print(f"  设备 {host_data.get('device')}")
    print(
        f"  形状 {p['m']}×{p['n']}×{p['k']}，{p['dtype']}→{cand['output_type']}，layout {p['layout']}，LD {p['ld']}，"
        f"grid {cand['grid']}，threads {cand['threads']}"
    )
    print(
        f"  配置 CU {args.target_cu}，SIMD {args.simd_select}，SE mask {args.se_mask or 'default'}，"
        f"iteration [{iter_start}-{iter_end}]"
    )
    print(f"  完整解码 wave {att['complete_waves']} 个，整波平均 {att['mean_wave_cycles']:.1f} ATT tick")
    top_stalls = list(att["stall_cycles_by_instruction"].items())[:5]
    if top_stalls:
        summary = "，".join(f"{op} ({cyc})" for op, cyc in top_stalls)
        print(f"  主要停顿指令（ATT tick） {summary}")
    print(f"  trace 目录 {dest}")
    if args.json:
        print(f"  结果已保存 {Path(args.json).resolve()}")


def add_common_args(sub):
    sub.add_argument("plan", type=Path, help="冻结的设计计划 JSON（plan_version = 3）")
    sub.add_argument("--kernel", metavar="SYMBOL", help="候选 symbol（默认 design_order[0]）")
    impl = sub.add_mutually_exclusive_group()
    impl.add_argument("--source", type=Path, help="汇编源码 .s（默认 S3_asm/kernels/<kernel_symbol>.s）")
    impl.add_argument("--code-object", type=Path, help="已有的 gfx1100 ELF code object (.co)")
    sub.add_argument(
        "--mnk",
        type=int,
        nargs=3,
        metavar=("M", "N", "K"),
        help="可选覆盖矩阵尺寸，自动按候选 block_mnk 与 layout 重算 LD 和 grid",
    )
    sub.add_argument(
        "--padding",
        type=int,
        nargs=3,
        metavar=("PA", "PB", "PC"),
        help="可选覆盖 A/B/C 的 LD padding（元素数）",
    )
    sub.add_argument("--json", type=Path, help="将结构化结果保存到 JSON 文件")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="S3_asm/run.sh",
        description="gfx1100 ASM 通用 host 工具，三个独立步骤（verify / bench / ttrace）和离线差异报告（report）",
    )
    subs = parser.add_subparsers(dest="step", required=True)

    p_verify = subs.add_parser(
        "verify", help="步骤 1：功能验证（元数据/ABI/LDS + CPU 数值对照 + C padding 检查）"
    )
    add_common_args(p_verify)
    p_verify.add_argument(
        "--check-points", type=int, default=0, help="抽查点数；0 表示逐元素全量校验全部 M×N 输出（默认 0）"
    )
    p_verify.set_defaults(func=run_verify)

    p_bench = subs.add_parser("bench", help="步骤 2：多轮性能测试（HIP event 计时 + 算力/带宽/模型对照）")
    add_common_args(p_bench)
    p_bench.add_argument(
        "--rounds",
        type=int,
        default=int(os.environ.get("ROUNDS", "51")),
        help="计时轮数（默认读环境变量 ROUNDS 或 51）",
    )
    p_bench.add_argument(
        "--repeats", type=int, default=0, help="每轮连续发射次数；0 表示按预热耗时自动选取 1..128（默认 0）"
    )
    p_bench.add_argument(
        "--cache-check", action="store_true", help="额外运行 192 MiB 清缓存对照，比较热缓存与清缓存耗时"
    )
    p_bench.set_defaults(func=run_bench)

    p_ttrace = subs.add_parser("ttrace", help="步骤 3：dump ttrace（rocprofv3 --att 采集与解码）")
    add_common_args(p_ttrace)
    p_ttrace.add_argument("--out-dir", type=Path, help="ttrace 输出目录（默认 S3_asm/out/.build/ttrace/<symbol>）")
    p_ttrace.add_argument("--target-cu", type=int, default=1, help="ATT 目标 CU（默认 1）")
    p_ttrace.add_argument("--simd-select", type=int, default=0, help="ATT SIMD 编号（默认 0）")
    p_ttrace.add_argument(
        "--se-mask", default="0x3f", help="Shader Engine 掩码（默认 0x3f，覆盖全部 6 个 SE）"
    )
    p_ttrace.add_argument("--warmup", type=int, default=2, help="采集前预热发射次数（默认 2）")
    p_ttrace.add_argument("--iters", type=int, default=1, help="采集的连续 kernel 迭代数（默认 1）")
    p_ttrace.add_argument("--timeout", type=int, default=120, help="rocprofv3 超时秒数（默认 120）")
    p_ttrace.set_defaults(func=run_ttrace)

    p_report = subs.add_parser("report", help="离线对照冻结模型和同一 CO 的三份实测结果")
    p_report.add_argument("plan", type=Path)
    p_report.add_argument("--kernel")
    for name in ("verify", "bench", "ttrace", "output"):
        p_report.add_argument("--" + name, type=Path, required=True)
    if __package__:
        from .gap import report
    else:
        from gap import report
    p_report.set_defaults(func=lambda a: report(a.plan, a.kernel, [a.verify, a.bench, a.ttrace], a.output))
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"gemm asm: {error}")
