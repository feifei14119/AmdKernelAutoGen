"""Compare frozen Product cycle intervals with independent, verified S3 clocks."""

import argparse
from contextlib import ExitStack
from io import StringIO
from itertools import combinations
from pathlib import Path
import re
import shutil
from statistics import mean, median
import subprocess
import sys
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[1]), str(ROOT / "S1_design")]

from asm_opt.core import digest, read, require, save, sha
from asm_opt.frontend import parse
from asm_opt.analysis import cfg, wait_limits
from gpu_sim.depctr import wait_limit
from asm_opt_plugin.core_worker import Clock, clock_abi, dual_clock, valid_window
from asm_opt_plugin.measure_core import (
    ROCM, STAMP_SGPRS, WGPS, clock_record, clock_waves, rotation,
)
from S3_asm import gpu_baseline
from S3_asm.bench import prepare_code_object
from S3_asm.generate import admit, render
from S3_asm.inst_prefetch import source_distance
from S3_asm.measure_products import plan_data
from S5_isaOpt import workpoint

SEEDS = (131, 133, 135)
SCOPES = ("epilogue", "kernel")


def instrument(source, scope, m, n):
    """Use the common exit for every tail residue. No timestamp in the loop."""
    p = parse(source)
    code = p.code
    require(scope in SCOPES and not any(x.stack for x in code), "expected Flat ASM")
    busy = {v for x in code for v in x.reads+x.writes}
    require(busy.isdisjoint(f"s{i}" for i in STAMP_SGPRS), "stamp SGPR collision")
    require(code[-2].text == "s_waitcnt_vscnt null, 0" and code[-1].op == "s_endpgm",
            "expected terminal VS drain")
    # The shared S3/S5 timing ABI starts at the input release of the
    # terminal basic block. Local label names are not part of that ABI.
    consume = cfg(p)[1][-2]
    limits = wait_limits(code[consume])
    require(limits.get("vm") == limits.get("lgkm") == 0 and
            max(x.id for x in code if x.kind == "wmma") < consume,
            "missing final operand release")
    entry = 2 if source_distance(source) else 1
    require(code[entry].op.startswith("s_load_"), "expected first kernel argument load")
    require(code[consume+1].op == "s_waitcnt_depctr" and wait_limit(code[consume+1].text) == 0,
            "missing final VALU release")
    lo = consume+2 if scope == "epilogue" else entry
    lines = source.splitlines(keepends=True)
    # Read wall-clock ticks outside the SCLK pair. The entry LGKM drain
    # retires the timestamp, and any outstanding LGKM from the tail.
    lines.insert(code[-1].line-1, """    s_waitcnt_depctr depctr_va_vdst(0)
    s_getreg_b32 s41, hwreg(29,0,20)
    s_sendmsg_rtn_b64 s[46:47], 0x83
""" + clock_record(m, n, clock_waves(source)))
    lines.insert(code[lo].line-1, """    s_sendmsg_rtn_b64 s[38:39], 0x83
    s_waitcnt lgkmcnt(0)
    s_getreg_b32 s40, hwreg(29,0,20)
""")
    return "".join(lines), lo


def words(dump):
    result = []
    for line in dump.splitlines():
        match = re.search(r"//\s*[0-9a-fA-F]+:\s*([0-9a-fA-F ]+)", line)
        if match:
            result.append(match[1].strip().split())
            if line.lstrip().startswith("s_endpgm"):
                return result
    raise ValueError("incomplete disassembly")


def build(folder, name, source, scope, m, n, verified):
    text, lo = instrument(source, scope, m, n)
    src = folder / f"{scope}.clock.s"
    src.write_text(text)
    src_plain = folder / "flat.s"
    src_plain.write_text(source)
    # Rebuild from local source. Never execute a CO from the evidence bundle.
    plain = prepare_code_object(name, src_plain, None, folder / "base")
    timed = prepare_code_object(name, src, None, folder / scope)
    plain_words = words(Path(plain["isa"]).read_text())
    timed_words = words(Path(timed["isa"]).read_text())
    body = plain_words[lo:-1]
    require(body and timed_words[lo+3:lo+3+len(body)] == body,
            "measured instruction bytes changed")
    require(plain["code_object_sha256"] == verified, "verified CO drift")
    for artifact, suffix in ((plain, ".co"), (timed, ".clock.co")):
        shutil.copyfile(artifact["code_object"], folder / (scope+suffix))
    return dict(plain_sha256=verified, clock_sha256=timed["code_object_sha256"],
                source_sha256=sha(src), first_instruction=lo, measured_instructions=len(body),
                body_sha256=digest(body))


def evidence(root, key, row):
    plan = Path(row["plan"])
    data = plan_data(plan, row["plan_sha256"])
    b = admit(plan, data, key)
    clock_abi(b)
    require("rings" in b.pipe, "interval diagnostics need a Product")
    name = b.cand["kernel_symbol"]
    folder = root / key
    checks = gpu_baseline.check(b.cand, folder)
    paths = gpu_baseline.sources(folder, name)
    require(render(b, "s") == paths["asm"].read_text() and
            row["hashes"]["flat"] == checks["flat"]["code_object_sha256"], "baseline drift")
    record = next(r for r in data["candidates"] if r["symbol"] == key)
    require(record["ir_sha256"] == row["ir_sha256"], "candidate drift")
    intervals = {s: record["assessment"][s+"_interval"] for s in SCOPES}
    for iv in intervals.values():
        require(0 < iv["lower"] <= iv["estimate"] <= iv["upper"] and
                type(iv["certified"]) is bool, "invalid prediction")
    m, n, k = (b.cand["problem"][dim] for dim in "mnk")
    source = paths["flat"].read_text()
    waves = clock_waves(source)
    require(waves == b.pipe["waves_per_tg"], "clock wave mismatch")
    config = dict(kernel=name, m=m, n=n, k=k, waves=waves,
                  rotation=rotation(m, n, data["profile"], k))
    return source, config, intervals


def decode(raw, sample, cfg, seed, reps):
    """Reconstruct wave durations, dual clocks, hardware coverage and TG maxima."""
    width = cfg["waves"]
    copies = cfg["rotation"]["copies"]
    ns = sample["envelope_ns"]
    require(len(ns) == reps and sample["seed"] == seed and sample["offset"] == seed % copies,
            "clock request drift")
    cycles, ticks, wgps, simds = [], [], {}, {}
    for idx, line in enumerate(raw.splitlines()):
        row = list(map(int, line.split(",")))
        group, wave = divmod(idx, width)
        rep, tg = divmod(group, WGPS)
        require(len(row) == 11 and row[:5] == [0, seed, rep, tg, wave] and rep < reps,
                "invalid wave identity")
        hw, simd, start, end, tick, elapsed = row[5:]
        require(wgps.setdefault((rep, tg), hw) == hw and 0 <= simd < 4 and
                0 <= start < 2**20 and 0 <= end < 2**20 and
                elapsed == (end-start) % 2**20 and valid_window(elapsed, ns[rep]),
                "invalid raw clocks")
        simds.setdefault((rep, tg), set()).add(simd)
        cycles.append(elapsed)
        ticks.append(tick)
    require(len(cycles) == reps*WGPS*width and all(len(x) == min(width, 4) for x in simds.values())
            and all(len({wgps[i, t] for t in range(WGPS)}) == WGPS for i in range(reps)),
            "incomplete launch")
    point = sample["point"]
    workpoint.verify_cadence(point, workpoint.SHORT_AUTO)
    require(point == dual_clock(cycles, ticks, ns, point["khz"], point["warmed"], point["warm_ms"],
                                copies, point["gap_us"], waves=width), "clock replay drift")
    groups = [max(cycles[i:i+width]) for i in range(0, len(cycles), width)]
    batches = [groups[i:i+WGPS] for i in range(0, len(groups), WGPS)]
    require(median(groups) == sample["p50"] and list(map(median, batches)) == sample["dispatch"],
            "TG aggregation drift")
    return groups, list(map(max, batches))


def evaluate(iv, groups, maxima, scope, cfg):
    measured = median(groups if scope == "epilogue" else maxima)
    units = cfg["m"] * cfg["n"] * (2*cfg["k"] if scope == "kernel" else 1)
    error = abs(iv["estimate"] - measured)
    return dict(interval=iv, measured=measured, tg_median=median(groups),
                dispatch_max_median=median(maxima), work=units, absolute_error=error,
                error_pct=100 * error / measured, covered=iv["lower"] <= measured <= iv["upper"])


def compare(rows, scope, samples):
    points = {key: row[scope] for key, row in rows.items()}
    def cost(k, field):
        r = points[k]
        return (r["measured"] if field == "measured" else r["interval"][field]) / r["work"]

    pairs = []
    for a, b in combinations(points, 2):
        predicted = cost(a, "estimate") - cost(b, "estimate")
        observed = cost(a, "measured") - cost(b, "measured")
        worst, other = (a, b) if predicted > 0 else (b, a)
        separated = cost(worst, "lower") > cost(other, "upper")
        risk = separated and cost(worst, "measured") <= cost(other, "measured")
        certified = all(points[k]["interval"]["certified"] for k in (a, b))
        pairs.append(dict(a=a, b=b, comparable=workpoint.comparable(samples[a], samples[b]),
                          inversion=predicted*observed < 0, tied=not predicted or not observed,
                          separated=separated, potential_false_prune=worst if risk else None,
                          certified_false_prune=worst if risk and certified else None))
    return dict(predicted=sorted(points, key=lambda k: cost(k, "estimate")),
                observed=sorted(points, key=lambda k: cost(k, "measured")),
                mae=mean(p["absolute_error"] for p in points.values()),
                covered=sum(p["covered"] for p in points.values()), pairs=pairs)


def report(dest, rows, stats):
    lines = [
        "# S3 写回与整核区间核验", "",
        "仅测量本次冻结且通过全量校验的候选。AUTO 未锁频，批前等待 5 ms，按至少 128 次的最小完整输入环预热。",
        "写回从最后一轮 WMMA 与输入依赖排空后开始，含输出屏障。整核从 Mode 2 和取指设置后的参数加载开始。"
        "两个独立的 SCLK 窗口均在最终 VS 清零后结束。保留测量区间内的原始机器指令，插桩会移动 PC。",
        "写回取每 TG 最慢波的中位数。整核取逐次派发最慢波耗时的中位数，估计最慢 TG，"
        "不包含派发和 TG 起点偏移。外窗只核验，不以 HIP 事件代替 SCLK。",
        "排序按写回每输出元素、整核每 FLOP 周期归一化，数字越小越好。列出的次序仅供诊断。"
        "区间严格分离但实测相反或并列时标为误剪风险。未证明的区间不能据此剔除候选。", "",
    ]
    for scope in SCOPES:
        st = stats[scope]
        pairs = st["pairs"]
        valid = [p for p in pairs if p["comparable"]]
        risk = [p for p in pairs if p["potential_false_prune"]]
        lines.extend([
            "## " + ("写回" if scope == "epilogue" else "整核"), "",
            f"平均绝对误差 {st['mae']:.1f} SCLK，区间覆盖 {st['covered']}/{len(rows)}。"
            f"工作点可比 {len(valid)}/{len(pairs)} 对，其中逆序 {sum(p['inversion'] for p in valid)} 对。"
            f"全部组合中潜在误剪 {len(risk)} 对，涉及已证明区间 {sum(bool(p['certified_false_prune']) for p in risk)} 对。", "",
            "|候选|预测下界|预测|预测上界|已证明|实测 SCLK|绝对误差|相对误差|覆盖|预测名次|实测名次|",
            "|---|---:|---:|---:|---|---:|---:|---:|---|---:|---:|",
        ])
        for key in st["observed"]:
            point = rows[key][scope]
            iv = point["interval"]
            def rank(field):
                def cost(k):
                    p = rows[k][scope]
                    return (p["measured"] if field == "measured" else p["interval"][field])/p["work"]
                return 1 + sum(cost(k) < cost(key) for k in rows)
            lines.append(f"|[{key}]({key}/{scope}.json)|{iv['lower']:.1f}|{iv['estimate']:.1f}|"
                         f"{iv['upper']:.1f}|{'是' if iv['certified'] else '否'}|{point['measured']:.1f}|"
                         f"{point['absolute_error']:.1f}|{point['error_pct']:.2f}%|"
                         f"{'是' if point['covered'] else '否'}|{rank('estimate')}|{rank('measured')}|")
        lines.append("")
    lines.append("[完整排序、逐对比较和误剪风险](summary.json)")
    return "\n".join(lines) + "\n"


def verify(dest, clock=None):
    manifest = read(dest / "manifest.json")
    root = dest.parent
    records = read(root / "summary.json")
    keys = manifest["keys"]
    reps = manifest["reps"]
    require(keys and len(set(keys)) == len(keys) and type(reps) is int and reps > 0 and
            all(re.fullmatch(r"[a-zA-Z0-9_]+", k) and k in records and "error" not in records[k]
                for k in keys), "invalid product selection")
    require(digest({k: records[k] for k in keys}) == manifest["selection"], "selection changed")
    rows, samples = {}, {s: {} for s in SCOPES}
    for key in keys:
        folder = dest / key
        source, cfg, intervals = evidence(root, key, records[key])
        rows[key] = dict(config=cfg, ir_sha256=records[key]["ir_sha256"])
        if clock:
            folder.mkdir()
        for scope in SCOPES:
            item = folder / (scope + ".json")
            verified = records[key]["hashes"]["flat"]
            if clock:
                proof = build(folder, cfg["kernel"], source, scope, cfg["m"], cfg["n"], verified)
                receipt = dict(proof=proof, runs=[])
            else:
                receipt = read(item)
                proof = receipt["proof"]
                text, lo = instrument(source, scope, cfg["m"], cfg["n"])
                require(lo == proof["first_instruction"] and text == (folder / f"{scope}.clock.s").read_text()
                        and sha(folder / f"{scope}.clock.s") == proof["source_sha256"]
                        and sha(folder / f"{scope}.co") == verified == proof["plain_sha256"]
                        and sha(folder / f"{scope}.clock.co") == proof["clock_sha256"]
                        and len(receipt["runs"]) == len(SEEDS), "clock proof drift")
            groups, maxima = [], []
            for i, seed in enumerate(SEEDS):
                path = folder / f"{scope}.{seed}.csv"
                if clock:
                    buf = StringIO()
                    request = dict(id=f"{key}/{scope}", **cfg, **proof)
                    sample = clock.sample(request, reps, seed, seed % cfg["rotation"]["copies"], buf)
                    path.write_text(buf.getvalue())
                    receipt["runs"].append(dict(sample, raw_sha256=sha(path)))
                    save(item, receipt)
                sample = receipt["runs"][i]
                require(sha(path) == sample["raw_sha256"], "wave checksum drift")
                g, m = decode(path.read_text(), sample, cfg, seed, reps)
                groups.extend(g)
                maxima.extend(m)
            samples[scope][key] = receipt["runs"]
            rows[key][scope] = evaluate(intervals[scope], groups, maxima, scope, cfg)
            rows[key][scope]["receipt_sha256"] = sha(item)
            print(key, scope, rows[key][scope]["measured"], flush=True)
    stats = {s: compare(rows, s, samples[s]) for s in SCOPES}
    summary = dict(rows=rows, statistics=stats, manifest_sha256=sha(dest / "manifest.json"))
    text = report(dest, rows, stats)
    if clock:
        save(dest / "summary.json", summary)
        (dest / "index.md").write_text(text)
    else:
        require(summary == read(dest / "summary.json") and text == (dest / "index.md").read_text(),
                "diagnostic report drift")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--gpu", action="store_true")
    action.add_argument("--replay", action="store_true")
    parser.add_argument("--symbol", action="append")
    parser.add_argument("--reps", type=int)
    args = parser.parse_args()
    root = args.directory.resolve()
    if args.replay:
        require(args.symbol is None and args.reps is None, "replay needs the original selection")
        verify(root)
        print("已重放全部时钟记录及区间报告", root)
        return
    require(workpoint.auto_requested(), "interval diagnostics require AUTO")
    records = read(root / "summary.json")
    keys = args.symbol or list(records)
    require(args.reps is None or args.reps > 0, "invalid sample count")
    dest = Path(mkdtemp(prefix="intervals-", dir=root))
    print(dest, flush=True)
    save(dest / "manifest.json", dict(keys=keys, reps=args.reps or 21,
                                      selection=digest({k: records[k] for k in keys})))

    def run(_):
        host = dest / "clock"
        subprocess.run([ROCM / "bin/hipcc", "--offload-arch=gfx1100", "-O3",
                        ROOT / "asm_opt_plugin/measure_core.cpp", "-o", host], check=True)
        with ExitStack() as stack:
            stack.callback(host.unlink)
            clock = Clock(stack, dest, 0)
            require(clock.auto5 and not clock.settle, "unexpected cadence")
            verify(dest, clock)

    workpoint.measure(0, dest, run)
    verify(dest)
    print(dest / "index.md")


if __name__ == "__main__":
    main()
