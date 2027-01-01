"""Diagnostic per-wave clocks for verified products, separate from ISA selection."""

import argparse
from contextlib import ExitStack
from functools import lru_cache
from io import StringIO
from pathlib import Path
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[1]), str(ROOT / "S1_design")]
from asm_opt.core import read, require, save, sha
from S3_asm.generate import admit, render
from asm_opt_plugin.measure_core import build, rotation, clock_waves, ROCM, LLVM, WGPS
from asm_opt_plugin.core_worker import Clock, OversizedWindow, clock_abi
from S5_isaOpt import workpoint
from S3_asm import gpu_baseline


@lru_cache(maxsize=2)
def plan_data(path, expected):
    require(sha(path) == expected, "changed Design plan")
    return read(path)


def collect(clock, request, reps, seed):
    """Read the same per-wave clock records and envelopes as the online worker."""
    width = request["waves"]
    offset = seed % request["rotation"]["copies"]
    raw = StringIO()
    try:
        sample = clock.sample(request, reps, seed, offset, raw)
    except OversizedWindow as exc:
        return dict(seed=seed, offset=offset, invalid=str(exc)), []
    waves, ticks = [], []
    for index, line in enumerate(raw.getvalue().splitlines()):
        row = list(map(int, line.split(",")))
        group, wave = divmod(index, width)
        rep, tg = divmod(group, WGPS)
        require(len(row) == 11 and row[:5] == [0, seed, rep, tg, wave],
                "unexpected wave record order")
        ticks.append(row[-2])
        waves.append(row[-1])
    maxima = [max(waves[i : i + width]) for i in range(0, len(waves), width)]
    require(
        len(sample["dispatch"]) == reps
        and len(waves) == WGPS * reps * width
        and statistics.median(maxima) == sample["p50"],
        "incomplete or inconsistent TG clocks",
    )
    return dict(sample, waves=waves, ticks=ticks), maxima


def measure(clock, tmp, key, row, folder, reps):
    plan = Path(row["plan"])
    data = plan_data(plan, row["plan_sha256"])
    from S3_asm.legacy_receipt import selected
    base = selected(admit(plan, data, key), folder)
    c = base.cand
    require("rings" in base.pipe, "expected synthesized product")
    clock_abi(base)
    width = base.pipe["waves_per_tg"]
    checks = gpu_baseline.check(c, folder)
    paths = gpu_baseline.sources(folder, c["kernel_symbol"])
    require(paths["asm"].read_text() == render(base, "s"), "generator drift")
    m, n, k = (c["problem"][dim] for dim in "mnk")
    name = c["kernel_symbol"]
    profile = data["profile"]
    source = paths["flat"].read_text()
    require(clock_waves(source) == width, "clock width differs from design")
    proof = build(tmp, source, key, m, n, name)
    original = tmp / (key + ".verified.text")
    subprocess.run(
        [
            LLVM / "llvm-objcopy",
            "--dump-section",
            f".text={original}",
            folder / "verification/flat.co",
            tmp / (key + ".verified.co"),
        ],
        check=True,
    )
    require(
        original.read_bytes() == (tmp / (key + ".text")).read_bytes(),
        "verified machine code changed",
    )
    rot = rotation(m, n, profile, k)
    result = dict(
        symbol=key,
        verified=checks["flat"]["code_object_sha256"],
        proof=proof,
        rotation=rot,
        shape=[m, n, k],
        waves_per_tg=width,
        pre_shuffle=base.pipe.get("pre_shuffle", ""),
        clock_MHz=profile["clock_MHz"],
        design=c["model"]["coreloop"]["rate_Tops"],
        peak=data["model_reference"]["compute_Tops"],
        runs=[],
    )
    samples = []
    # Exact FP16 multiples of 1/16. Even seeds in this worker use 1/1024,
    # which can accumulate significant FP32 roundoff for large K.
    request = dict(id=key, kernel=name, m=m, n=n, k=k, waves=width, rotation=rot, **proof)
    for seed in (131, 133, 135):
        entry, maxima = collect(clock, request, reps, seed)
        result["runs"].append(entry)
        samples.extend(maxima)
    valid = sum("invalid" not in x for x in result["runs"])
    result["valid"] = valid
    if valid >= 2:
        cycles = statistics.median(samples)
        rate = 2 * m * n * k * profile["clock_MHz"] / cycles / 1e6
        result.update(
            cycles=cycles,
            nominal_tflops=rate,
            design_pct=100 * rate / result["design"],
            peak_pct=100 * rate / result["peak"],
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--gpu", action="store_true", required=True)
    parser.add_argument("--symbol", action="append")
    parser.add_argument("--reps", type=int, default=21)
    args = parser.parse_args()
    root = args.directory.resolve()
    rows = read(root / "summary.json")
    keys = args.symbol or list(rows)
    require(
        args.reps > 0
        and keys
        and len(set(keys)) == len(keys)
        and set(keys) <= rows.keys()
        and all("error" not in rows[key] for key in keys),
        "unknown selection or invalid repetitions",
    )
    lines = [
        "# 合成流水 coreloop 真机诊断",
        "",
        "时钟测试使用 1/16 网格的 FP16 输入，保证累加可精确表示。按快照标称频率折算。每 TG 取全部 wave 的最大耗时，再取 TG 中位数。每组使用独立输入和地址轮转。任何 wave 超过时间窗时丢弃整组，三组中至少两组有效才报告。包括最后一块计算，排除首填和写回。",
        "",
        "|候选|wave/TG|有效组|周期|折算 TFLOPS|设计 TFLOPS|占设计|占硬件峰值|复用前其他 A/B 读取 MiB|",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    dest = root / "measurements"
    if dest.exists():
        from tempfile import mkdtemp

        dest = Path(mkdtemp(prefix="measurements-", dir=root))
    else:
        dest.mkdir()
    print(dest, flush=True)

    def run(_):
        with TemporaryDirectory() as work, ExitStack() as stack:
            tmp = Path(work)
            host = tmp / "clock"
            log = tmp / "worker.log"

            def save_log():
                if log.exists():
                    (dest / "worker.log").write_bytes(log.read_bytes())

            stack.callback(save_log)
            subprocess.run(
                [
                    ROCM / "bin/hipcc",
                    "--offload-arch=gfx1100",
                    "-O3",
                    ROOT / "asm_opt_plugin/measure_core.cpp",
                    "-o",
                    host,
                ],
                check=True,
            )
            clock = Clock(stack, tmp, 0)
            for key in keys:
                item = measure(clock, tmp, key, rows[key], root / key, args.reps)
                save(dest / (key + ".json"), item)
                metrics = (
                    f"{item['cycles']} | {item['nominal_tflops']:.2f} | {item['design']:.2f} | {item['design_pct']:.2f}% | {item['peak_pct']:.2f}%"
                    if item["valid"] >= 2
                    else "— | — | — | — | —"
                )
                lines.append(
                    f"| [{key}]({key}.json) | {item['waves_per_tg']} | {item['valid']}/3 | {metrics} | {item['rotation']['intervening_bytes'] / 2**20:.1f} |"
                )
                (dest / "index.md").write_text("\n".join(lines) + "\n")
                print(lines[-1], flush=True)

    workpoint.measure(0, dest, run)


if __name__ == "__main__":
    main()
