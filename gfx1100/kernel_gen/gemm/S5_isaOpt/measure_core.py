"""Recheck a verified offline package on gfx1100. Delegate the timer ABI to the plugin."""

import argparse
import fcntl
import gzip
import os
import re
import shutil
import subprocess as sp
import sys
from collections import defaultdict
from html import escape
from urllib.parse import quote
from pathlib import Path
from random import Random
from statistics import median, quantiles
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT.parents[1]), str(ROOT), str(ROOT / "S1_design")]
from workflow import bundle
from asm_opt.core import read, require, save, sha

from asm_opt_plugin.measure_core import ROCM, WGPS, clock_waves, stamp, rotation, build


def select(rows, all_rows=False):
    """Select separately per design, using the frozen offline order for ties."""
    selected = {}

    def add(row, why):
        selected.setdefault(row["variant"], dict(row, roles=[]))["roles"].append(why)

    def best(group, why):
        if group:
            add((bundle.rank(group) or group)[0], why)

    for row in rows:
        if row["stage"] == "asm":
            add(row, "asm")
    best(rows, "recommendation")
    best([x for x in rows if x["stage"] == "isa_opt"], "isa")
    best([x for x in rows if x["family"].startswith("burst_")], "burst")
    width = max(x["clause"] for x in rows)
    if width:
        best([x for x in rows if x["clause"] == width], "longest_clause")
    if all_rows:
        for row in rows:
            add(row, "all")
    for row in list(selected.values()):
        if row["clause"]:
            control = next((r for r in rows if r["variant"] == row["control"]), None)
            require(control, "missing unhinted control")
            add(control, "control")
    return list(selected.values())


def geometry(problem, ir):
    """One full tile per active WGP. Entry stamping replaces a dead one-tile branch."""
    m, n, k = (problem[x] for x in "mnk")
    bm, bn, bk = ir["block_mnk"]
    grid, waves = ir["grid"], ir["waves_per_tg"]
    if not (
        all(type(x) is int and x > 0 for x in (m, n, k, bm, bn, bk, grid, waves))
        and grid <= WGPS and waves <= 16
        and m % bm == n % bn == k % bk == 0
        and k > bk and grid == (m // bm) * (n // bn)
        and k * 225 < 2**24 and max(4*m*n, 2*m*k, 2*n*k) < 2**32
        and problem["dtype"] == "fp16" and problem["layout"] == "rcr"
        and problem["ld"] == [k, k, n]
    ):
        return None
    return dict(m=m, n=n, k=k, grid=grid, waves=waves, tile=[bm, bn, bk])


def prepare(root, all_rows):
    s = bundle.verify(root)
    require(s["until"] == "isa_opt" and s["kernel_format"] == "flat", "finish isa_opt first")
    plan = read(root / "design/plan.json")
    require(plan["output_type"] == "fp32", "unsupported output")
    items = read(root / "alternatives.json")
    jobs, skipped = [], []
    for c in plan["candidates"]:
        key = c["symbol"]
        rows = [row for row in items if row["symbol"] == key]
        if not rows:
            continue
        p, ir = c["problem"], c["frozen_ir"]
        shape = geometry(p, ir)
        if shape is None:
            skipped.append(key)
            continue
        unhinted = {}
        for row in rows:
            src = (root / row["source"]).read_text()
            require(clock_waves(src) == shape["waves"], "wave metadata drift")
            hints = re.findall(r"^\s*s_clause\s+(\S+)", src, re.M)
            row["clause"] = max((int(x, 0) + 1 for x in hints), default=0)
            require(row.get("max_clause", row["clause"]) == row["clause"], "clause width drift")
            if not hints:
                unhinted[src] = row["variant"]
        for row in rows:
            if row["clause"]:
                raw = (root / row["source"]).read_text()
                control = unhinted.get(re.sub(r"(?m)^ *s_clause +\S+\n", "", raw))
                require(control and row.get("control", control) == control, "clause control drift")
                row["control"] = control
        for row in select(rows, all_rows):
            jobs.append(
                dict(
                    row,
                    index=len(jobs),
                    kernel=c["kernel_symbol"],
                    **shape,
                    rotation=rotation(shape["m"], shape["n"], plan["profile"], shape["k"]),
                    staged=ir["staged"] or "direct",
                    depths=ir.get("fragment_depths", ir["fragment_sets"]),
                    peak=c["model_reference"]["compute_Tops"],
                    design=c["model"]["coreloop"]["rate_Tops"],
                )
            )
    require(jobs, "no supported multi-tile FP16 RCR candidates")
    return dict(
        entries=jobs,
        protocol="rotate_abc_v2",
        gl2_bytes=plan["profile"]["gl2_chip"],
        mall_bytes=plan["profile"]["mall_bytes"],
        sim_cache=s["cache"],
        design_cache=plan["profile"]["cache_scenario"],
        skipped_designs=skipped,
        available=len(items),
        manifest_sha256=sha(root / "manifest.json"),
        all=all_rows,
        clock_MHz=plan["profile"]["clock_MHz"],
    )


def metrics(row, samples, clock):
    q = quantiles(samples, n=10)
    mid = median(samples)
    from S5_isaOpt.wmma import budget
    ideal = budget(row["m"], row["n"], row["k"], row["grid"])
    tflops = 2 * row["m"] * row["n"] * row["k"] * clock / mid / 1e6
    row.update(
        p10=q[0],
        p50=mid,
        p90=q[-1],
        tg_samples=len(samples),
        ideal_sclk=ideal,
        peak_percent=100 * ideal / mid,
        nominal_tflops=tflops,
        design_percent=100 * tflops / row["design"],
        sim_sclk=row["k"] * row["sclk_per_k"] if row["sclk_per_k"] else None,
    )


def collect(rows, order, seed, reps, data, samples):
    cursor = 0
    for i in order:
        row = rows[i]
        grid, waves = row["grid"], row["waves"]
        tg = []
        for rep in range(reps):
            for t in range(grid):
                times = []
                for w in range(waves):
                    require(cursor < len(data), "missing wave")
                    fields = list(map(int, data[cursor].split(",")))
                    cursor += 1
                    require(len(fields) == 10 and fields[:5] == [i, seed, rep, t, w],
                            "sample mixup")
                    start, end, elapsed = fields[-3:]
                    require(0 < elapsed <= 200000 and ((end - start) & 0xfffff) == elapsed,
                            "bad timestamp")
                    times.append(elapsed)
                tg.append(max(times))
        samples[i].extend(tg)
        row.setdefault("by_seed", {})[seed] = median(tg)
    require(cursor == len(data), "extra wave")


def verify_standalone(log, rows, order):
    """Bind each completed AUTO batch to the launch order and input ring."""
    markers = re.findall(r"^AUTO5 index=(\d+) gap_us=(\d+) warmed=(\d+) copies=(\d+)$", log, re.M)
    require(len(markers) == len(order), "missing AUTO cadence evidence")
    for index, marker in zip(order, markers, strict=True):
        row = rows[index]
        r = row["rotation"]
        observed, gap, warmed, copies = map(int, marker)
        require(index == row["index"] == observed and gap >= 5000
                and copies == r["copies"] and copies >= 2
                and warmed == r["warmup"] == ((128 + copies - 1) // copies) * copies,
                "standalone AUTO cadence drift")
        header = (f"index={index} copies={copies} warmup={warmed} "
                  f"intervening_AB={r['intervening_bytes']} stride=")
        require(log.count(header) == 1, "missing rotation evidence")


def capture(tmp, out, summary):
    rows = summary["entries"]
    reps = summary["reps"]
    samples = defaultdict(list)
    host = tmp / "host"
    cpp = ROOT / "asm_opt_plugin" / "measure_core.cpp"
    sp.run([ROCM / "bin/hipcc", "-O3", "--offload-arch=gfx1100", cpp, "-o", host], check=True)
    summary.update(
        compiler=sp.check_output([ROCM / "bin/hipcc", "--version"], text=True),
        host_source_sha256=sha(cpp),
        script_sha256=sha(Path(__file__)),
    )
    with gzip.open(out / "samples.csv.gz", "wt") as csv:
        csv.write("index,seed,dispatch,tg,wave,wgp_bits,simd,start,end,sclk\n")
        for seed in summary["seeds"]:
            order = list(range(len(rows)))
            Random(seed).shuffle(order)
            args = "".join(
                f"{i} {rows[i]['kernel']} {rows[i]['m']} {rows[i]['n']} {rows[i]['rotation']['copies']} {i}.co {i}.clock.co "
                f"{rows[i]['k']} {rows[i]['waves']} {rows[i]['grid']}\n"
                for i in order
            )
            print(f"Checking {len(rows)} pairs, seed={seed}", flush=True)
            run = sp.run(
                [host, str(reps), str(seed), "--geometry"],
                cwd=tmp,
                input=args,
                capture_output=True,
                text=True,
                timeout=600,
            )
            (out / f"checks-{seed}.txt").write_text(run.stderr)
            require(run.returncode == 0, f"GPU check failed {run.returncode}: {run.stderr[-500:]}")
            verify_standalone(run.stderr, rows, order)
            csv.write(run.stdout)
            collect(rows, order, seed, reps, run.stdout.splitlines(), samples)
    for row in rows:
        metrics(row, samples[row["index"]], summary["clock_MHz"])


def report(tmp, out, summary):
    rows = summary["entries"]
    order = sorted(rows, key=lambda r: -r["peak_percent"])
    best = order[0]
    winners = {}
    for row in order:
        key = f"{row['m']}x{row['n']}x{row['k']}"
        if key not in winners:
            winners[key] = row["index"]
            shutil.copyfile(tmp / f"{row['index']}.s", out / f"{key}.s")
    shutil.copyfile(tmp / f"{best['index']}.s", out / "winner.s")
    summary.update(
        winner=best["index"],
        by_problem=winners,
        distribution_verified=True,
        seed_dispatches=summary["reps"] * len(summary["seeds"]),
        samples_sha256=sha(out / "samples.csv.gz"),
    )
    from S5_isaOpt.wmma import publish, standalone
    publish(out, standalone(out/"samples.csv.gz", best, summary["seeds"], summary["reps"]))
    save(out / "summary.json", summary)
    lines = [
        "# gfx1100 主循环真机对照",
        "",
        f"已测 {len(rows)} 个候选。归一化效率最高为 [{best['index']}](winner.s)，"
        f"形状 {best['m']}×{best['n']}×{best['k']}。各形状的未插桩源码单独保存。",
        "",
        "每次发射核对各 TG 独占不同 WGP、每 TG 覆盖 min(waves, 4) 个 SIMD。每种输入先验证原版及计时版，"
        f"AUTO 未锁频，批前等待至少 5 ms，预热至少 128 次并向上取整至最少完整输入环，测 {summary['reps']} 次后复验计时版。逐元素 FP64 参考，绝对误差上限 1e-4。"
        f"种子 {summary['seeds']}。每个种子随机化候选顺序，连续轮换 A/B/C，每批最多一圈，批末回读日志。",
        "",
        f"GL2 {summary['gl2_bytes']} B，MALL {summary['mall_bytes']} B。"
        f"两次复用间至少读取 {min(x['rotation']['intervening_bytes'] for x in rows)} B 的其他 A/B，"
        "不计 C 和日志。轮换消除跨发射同址预热优势，单次发射内部仍允许缓存共享。未采集实际命中率。",
        f"Design 假设 {summary['design_cache']}，模拟列引用冻结的 {summary['sim_cache']} 场景。"
        "缓存假设不一致时不能把差异直接归为模型误差。",
        "",
        "窗口自预装 VM/LGKM 排空后到末轮计算路径完成，覆盖 K/BK 个有效计算块，"
        "排除 C 写回。替换固定 K 下不成立的单轮分支，核对两个时标间 .text 字节和 PC 不变。"
        "末时标前执行 VA_VDST 排空。每 wave 取 SHADER_CYCLES 20 位模差，"
        "每 TG 取组内波最大值，再统计全部 TG。组内起点可能不同。结果包含时标扰动。",
        "",
        f"按 {summary['clock_MHz']} MHz 折算 TFLOPS，非整卡墙钟测速。"
        "峰值按每个活跃 WGP 每拍 1024 FLOP。模拟列为稳态 sclk/K × K，"
        "与含末轮的有限窗口有口径差异。不同形状只比较归一化效率。接近的结果需独立复测。",
        "",
        "|编号|设计|LDS|M×N×K / BK / TG×waves|策略|P10 / P50 / P90 sclk|模拟|折算 TFLOPS|峰值占比|设计占比|",
        "|---:|---|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in order:
        sim = round(r["sim_sclk"]) if r["sim_sclk"] else "—"
        lines.append(
            f"|{r['index']}|{r['symbol']}|{r['staged']}|{r['m']}×{r['n']}×{r['k']} / {r['tile'][2]} / {r['grid']}×{r['waves']}|{r['family']}|"
            f"{r['p10']:.1f} / {r['p50']:.1f} / {r['p90']:.1f}|{sim}|"
            f"{r['nominal_tflops']:.2f}|{r['peak_percent']:.2f}%|{r['design_percent']:.2f}%|"
        )
    lines.extend(["", "[WMMA 等效执行占比](wmma.html) · [分层数据](wmma.json)"])
    (out / "README.md").write_text("\n".join(lines) + "\n")
    print(lines[2], lines[-len(order)-2], flush=True)


def register(out, summary):
    """Only update the canonical ISA experiment portal for direct children."""
    if out.parent != ROOT / "S5_isaOpt/out/isa_opt":
        return
    portal = out.parent / "index.html"
    html = portal.read_text()
    key = quote(out.name)
    best = summary["entries"][summary["winner"]]
    section = f"""<section>
<h2>{escape(out.name)} · 主循环实测（轮换输入）</h2>
<p>{best['grid']} WGP × {best['waves']} 波。共测 {len(summary["entries"])} 个候选，最高归一化效率 {best["peak_percent"]:.2f}%，形状 {best["m"]}×{best["n"]}×{best['k']}。</p>
<a href="{key}/README.md">实测分析</a>
<a href="{key}/summary.json">完整数据</a>
<a href="{key}/winner.s">未插桩源码</a>
<span>逐波记录保存在实验目录的 samples.csv.gz（本地文件）</span>
</section>
"""
    require(
        "<section>" in html and f'href="{key}/winner.s"' not in html, "invalid experiment index"
    )
    temp = out / "index.tmp"
    temp.write_text(html.replace("<section>", section + "<section>", 1))
    temp.replace(portal)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--gpu", action="store_true", required=True)
    cli.add_argument("--all", action="store_true", help="all supported variants")
    cli.add_argument("--reps", type=int, default=31)
    args = cli.parse_args()
    root, out = args.root.resolve(), args.out.resolve()
    require(
        args.reps > 0 and not out.is_relative_to(root), "invalid repetitions or output directory"
    )
    summary = prepare(root, args.all)
    print("AUTO 未锁频，批前等待 5 ms，短预热。自动调频可能影响排序。", flush=True)
    summary.update(reps=args.reps, seeds=[173, 882, 1293], clock_policy="AUTO",
                   minimum_gap_us=5000, warmup="minimum complete rings covering 128 dispatches")
    out.mkdir(parents=True)
    with TemporaryDirectory() as d:
        tmp = Path(d)
        for row in summary["entries"]:
            i = str(row["index"])
            row.update(
                build(tmp, (root / row["source"]).read_text(), i, row["m"], row["n"], row["kernel"])
            )
            require(sha(tmp / f"{i}.s") == row["source_sha256"], "source drift")
        save(out / "freeze.json", summary)
        with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            capture(tmp, out, summary)
        report(tmp, out, summary)
        register(out, summary)


if __name__ == "__main__":
    main()
