"""Audit frozen core and subsequent writeback decisions before publishing."""

from collections import defaultdict
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time_ns
import shutil
from asm_opt.core import read, require, save, sha
from S5_isaOpt import intervals, prefetch, workpoint, trace_policy, source_guard
from S5_isaOpt.diagnostics import position_report
from S5_isaOpt.diagnostics.coverage_report import coverage, markdown, page
from asm_opt.micro.screening import review
from asm_opt.preschedule import warm_start
from S4_preSchedule.stage import timing, best as best_seed
from asm_opt.online import nominees, freeze_panel
from S5_isaOpt.online import decide, selection, ROOT
from workflow.result_portal import install, overview


def replay_samples(root, symbol, panels, cfg, *, waves=4, selected=None, observe=None):
    """Reconstruct each paired observation from its individual wave stamps."""
    import gzip
    from asm_opt_plugin.core_worker import valid_window, dual_clock
    from statistics import median

    from asm_opt_plugin.measure_core import SIMDS, dispatch_width
    dispatch_width(waves)
    seen = set()
    for panel, data in enumerate(panels):
        for block, group in enumerate(zip(*data["samples"], strict=True)):
            require(
                sorted(x["position"] for x in group) == list(range(len(group)))
                and len({(x["seed"], x["offset"]) for x in group}) == 1,
                "unpaired inputs",
            )
            token = (group[0]["seed"], group[0]["offset"])
            require(token not in seen, "reused confirmation block")
            seen.add(token)
            for j, sample in enumerate(group):
                if selected is not None and j != selected:
                    continue
                envelope = sample.get("envelope_ns")
                if envelope is not None or cfg.get("dispatch_guard"):
                    require(isinstance(envelope, list) and len(envelope) == cfg["final_reps"],
                            "missing dispatch envelope")
                path = root / symbol / f"panel{panel}" / f"{block}-{j}.csv.gz"
                times, cycles, ticks = [], [], []
                with gzip.open(path, "rt") as f:
                    for rep in range(cfg["final_reps"]):
                        wgps = set()
                        for tg in range(48):
                            simds = set()
                            group_times = []
                            for wave in range(waves):
                                fields = list(map(int, f.readline().split(",")))
                                require(
                                    fields[:5] == [0, sample["seed"], rep, tg, wave],
                                    "trace coordinates",
                                )
                                if cfg.get("protocol") in (workpoint.PROTOCOL, *workpoint.AUTO_MODES):
                                    ticks.append(fields.pop(-2))
                                    cycles.append(fields[-1])
                                wgp, simd, start, end, elapsed = fields[5:]
                                if not wave:
                                    first = wgp
                                require(
                                    wgp == first and 0 <= simd < SIMDS
                                    and ((end - start) & 0xFFFFF) == elapsed
                                    and (valid_window(elapsed, envelope[rep]) if envelope is not None else 0 < elapsed <= 200000),
                                    "bad timestamp",
                                )
                                if observe is not None:
                                    observe(panel,block,rep,tg,wave,wgp,simd,elapsed)
                                simds.add(simd)
                                group_times.append(elapsed)
                            require(len(simds) == min(waves, SIMDS), "incomplete SIMD coverage")
                            wgps.add(first)
                            times.append(max(group_times))
                        require(len(wgps) == 48, "WGP coverage")
                    require(not f.readline(), "extra dispatch")
                if ticks:
                    point = sample["point"]
                    workpoint.verify_cadence(point, cfg["protocol"])
                    require(point == dual_clock(cycles, ticks, envelope, point["khz"],
                            point["warmed"], point["warm_ms"], point["copies"], point.get("gap_us"), waves=waves,
                            settle=cfg["protocol"] == workpoint.AUTO),
                            "dual clock replay drift")
                require(
                    sample["p50"] == median(times)
                    and sample["dispatch"]
                    == [median(times[i : i + 48]) for i in range(0, len(times), 48)],
                    "period disagreement",
                )


def verify_source(ctx, summary):
    if "source_guard" not in ctx and "tools" not in summary:
        return  # Legacy archives bind tools only in the checkpoint.
    require(ctx.get("source_guard") == source_guard.VERSION
            and isinstance(ctx.get("tools"), str) and len(ctx["tools"]) == 64
            and summary.get("tools") == ctx["tools"], "source snapshot drift")


def audit(root, raw=False):
    summary = read(root / "summary.json")
    job = read(root / "checkpoint.json")
    ctx = job["context"]
    verify_source(ctx, summary)
    if "clock_lock" in ctx:
        from clock_control.lease import replay
        logs = list(root.glob("lock-*.jsonl"))
        require(logs, "missing clock evidence")
        for log in logs:
            replay(log, ctx["clock_lock"])
    cfg = ctx["config"]
    require(summary.get("search_protocol") == cfg.get("search_protocol"), "search protocol drift")
    require(summary.get("feedback_protocol") == cfg.get("feedback_protocol"), "feedback protocol drift")
    require(summary.get("dep_mode") == ctx.get("dep_mode") in (None, 2), "scheduling mode mismatch")
    require(
        summary["objective"] == "core_sclk"
        and summary["schema"] == "core-online/1"
        and [x["symbol"] for x in summary["kernels"]] == ctx["queue"],
        "coverage mismatch",
    )
    rounds = []
    for key, v in sorted(job["steps"].items()):
        require(sha(root / key) == v, "evidence drift")
        if key.startswith("round-"):
            rec = read(root / key)
            require(
                rec["sequence"] == len(rounds) and rec["symbol"] in ctx["queue"],
                "round order",
            )
            if "confirmation_blocks" in cfg:
                blocks = cfg["confirmation_blocks"]
                samples = [rec["asm_confirm"], rec["incumbent_confirm"]]
                samples.extend(x["confirm"] for x in rec["rows"] if x["confirmed"])
                require(all(len(group) == blocks and all(
                    a["position"] + b["position"] == len(samples) - 1
                    for a, b in zip(group[::2], group[1::2])) for group in samples),
                    "unbalanced search confirmation")
            workpoint.verify_search(rec, cfg)
            rounds.append(rec)
    prefetch.audit(ctx, rounds)
    trace_policy.audit(root, ctx, rounds)
    review(rounds)
    if "stage_seconds" in summary:
        require(summary["stage_seconds"] == timing(rounds), "stage timing drift")
        for rec in rounds:
            if "periodic" in rec["stats"] and rec["rows"]:
                seed = best_seed(rec)
                require(sha(root / "preschedule" / rec["symbol"] / "prescheduled.s")
                        == seed["source_sha256"], "prescheduled source drift")
    require(summary.get("periodic", []) == warm_start.review(rounds, cfg),
            "periodic measurements changed")
    require(
        sum(len(r["rows"]) for r in rounds) == summary["tested"] <= cfg["max_gpu"],
        "trial budget",
    )
    for item in summary["kernels"]:
        s = item["symbol"]
        final = read(root / (s + ".final.json"))
        reg = read(root / (s + ".regression.json"))
        states = [r for r in rounds if r["symbol"] == s]
        base = states[0]["base"]
        require(
            reg["identity"]["base"] == base["plain_sha256"]
            and reg["bitwise_seeds"] == [0, 37]
            and all(
                x["verification"]["passed"] and x["verification"]["mode"] == "full"
                for x in reg["checks"]
            ),
            "regression mismatch",
        )
        hist = workpoint.final_history(cfg, states, s)
        waves = base.get("waves", 4)
        require(all(x.get("waves", 4) == waves for x in hist), "mixed clock geometries")
        rows = [base, base, *nominees(hist, cfg)]
        frozen = freeze_panel(cfg, final.get("pilot"))
        if "pilot" in final:
            for a, b in zip(*final["pilot"], strict=True):
                if cfg.get("protocol") in workpoint.AUTO_MODES:
                    for x in (a, b):
                        workpoint.verify_cadence(x["point"], cfg["protocol"])
                require(
                    {a["position"], b["position"]} == {0, 1}
                    and (a["seed"], a["offset"]) == (b["seed"], b["offset"]),
                    "unpaired pilot",
                )
                require(
                    all(
                        x["p50"] > 0 and len(x["dispatch"]) == cfg["final_reps"]
                        for x in (a, b)
                    ),
                    "bad pilot",
                )
            for r in states:
                for x in r["rows"]:
                    samples = x["confirm"] if x["confirmed"] else x["screen"]
                    baseline = r["asm_confirm"] if x["confirmed"] else r["asm_screen"]
                    require(
                        x["ratios"]
                        == [
                            a["p50"] / b["p50"]
                            for a, b in zip(baseline, samples, strict=True)
                        ],
                        "relative score changed",
                    )
        if "strategy" in cfg:
            require(
                (
                    rows[2]["id"]
                    if len(rows) > 2 and rows[2]["origin"] == "reference"
                    else None
                )
                == cfg["references"].get(s, {}).get("id"),
                "missing reference",
            )
        require(len(final["panels"]) == 2, "independent confirmation missing")
        for p in final["panels"]:
            if "clock_lock" in ctx:
                from asm_opt_plugin.core_worker import check_workpoint
                for group in p["samples"]:
                    for sample in group:
                        check_workpoint(sample["point"], sample["mclk_after_hz"],
                                        ctx["clock_lock"]["mhz"])
            if cfg.get("protocol"):
                for group in p["samples"]:
                    for sample in group:
                        workpoint.verify_cadence(sample["point"], cfg["protocol"])
                require(cfg["protocol"] in (workpoint.PROTOCOL, *workpoint.AUTO_MODES) and all(
                    ("gap_us" in sample["point"]) == (cfg["protocol"] in workpoint.AUTO_MODES)
                    and sample["point"]["copies"] == row["rotation"]["copies"]
                    for row, group in zip(rows, p["samples"], strict=True)
                    for sample in group), "changed rotation or clock protocol")
            aa, trials, stable = decide(rows, p["samples"], frozen)
            require(
                p == dict(samples=p["samples"], aa=aa, trials=trials, stable=stable),
                "decision drift",
            )
        if raw:
            replay_samples(root, s, final["panels"], frozen, waves=waves)
        expected = selection(rows, final["panels"])
        require(
            {k: v for k, v in final.items() if k != "pilot"} == expected
            and item == {k: v for k, v in expected.items() if k != "panels"},
            "selection drift",
        )
        for row in rows:
            if ctx.get("dep_mode") == 2:
                from asm_opt.frontend import parse
                from asm_opt.depctr import validate

                source = (root / s / (row["id"] + ".s")).read_text()
                if "waves" in base:
                    from asm_opt_plugin.measure_core import clock_waves
                    require(clock_waves(source) == waves, "launch metadata drift")
                validate(parse(source), mandatory=True)
            for ext, key in [("s", "source_sha256"), ("co", "plain_sha256")]:
                require(
                    sha(root / s / (row["id"] + "." + ext)) == row[key],
                    "finalist changed",
                )
    require(summary.get("clock_band") == cfg.get("clock_band"), "clock policy drift")
    best = workpoint.best_of(summary["kernels"], cfg.get("clock_band"))
    require(best["winner"] == summary["winner"], "incorrect normalized winner")
    from S5_isaOpt import store_selection
    if cfg.get("store_graph"):
        require("writeback.json" in job["steps"], "missing store selection checkpoint")
    delivered = store_selection.delivery(root, best, cfg, raw=raw)
    if cfg.get("store_protocol") or "writeback" in summary:
        from S5_isaOpt import stages
        require(cfg.get("store_graph") and cfg.get("store_protocol") == stages.PROTOCOL,
                "incorrect store protocol")
        require(stages.verify_output(root, job, best, summary["stop"], delivered)
                == summary.get("writeback"), "writeback result drift")
    if cfg["att"]:
        for label, key in [("asm", best["ids"][0]), ("winner", best["winner"])]:
            require(
                read(root / (label + ".att.json"))["code_object_sha256"]
                == sha(delivered.with_suffix(".co") if label == "winner"
                       else root / best["symbol"] / (key + ".co")),
                "ATT mismatch",
            )
    return summary, rounds


def files(folder):
    return {
        str(p.relative_to(folder)): sha(p)
        for p in folder.rglob("*")
        if p.is_file()
        and p != folder / "manifest.json"
        and p.relative_to(folder).parts[0] != "history"
    }


def verify(folder, raw=True):
    manifest = read(folder / "manifest.json")
    require(manifest["files"] == files(folder), "online delivery changed")
    if manifest["version"] == 4:
        from S5_isaOpt.diagnostics.final_report import verify_result
        return verify_result(folder, raw)
    summary, rounds = audit(folder / "evidence", raw=raw)
    if (folder / "intervals.json").is_file():
        cfg = read(folder / "evidence/checkpoint.json")["context"]["config"]
        require(read(folder / "intervals.json") == intervals.report(summary, rounds, cfg),
                "interval diagnosis drift")
    if any("cuts" in rec["stats"] for rec in rounds):
        require(read(folder / "coverage.json") == coverage(rounds), "coverage drift")
    if any("positions" in rec["stats"] for rec in rounds):
        require(
            read(folder / "positions.json")
            == position_report.summary(folder / "evidence", rounds),
            "position drift",
        )
    require(read(folder / "summary.json") == summary, "summary drift")
    for r in summary["kernels"]:
        target = folder / "kernels" / (r["symbol"] + ".s")
        require(
            sha(target)
            == sha(folder / "evidence" / r["symbol"] / (r["winner"] + ".s")),
            "kernel drift",
        )
        if r["winner"] == summary["winner"]:
            require(
                sha(_recommended(folder / "evidence", r)) == sha(folder / "recommended.s"),
                "wrong recommendation"
            )
    return summary


def _recommended(root, best):
    from S5_isaOpt import store_selection
    cfg = read(root / "checkpoint.json")["context"]["config"]
    return store_selection.delivery(root, best, cfg).with_suffix(".s")


def report(root, out):
    summary, rounds = audit(root)
    shutil.copytree(root, out / "evidence")
    (out / "kernels").mkdir()
    save(out / "summary.json", summary)
    title = f"GFX1100 · 主循环 · {summary['tested']} 个新排程"
    if summary.get("dep_mode") == 2:
        title += " · SCHED_MODE 2"
    lines = [
        "# " + title,
        "",
        "FP16 RCR，48 WGP，每 WGP 一个 TG。轮换 A/B/C。周期为 TG 内最慢一波的时长，按批取中位数。TFLOPS 用配置时钟折算。排除首填、写回和派发。",
        "",
        f"ISA Opt 搜索耗时 {timing(rounds)['search']:.1f} 秒，预排布 {timing(rounds)['preschedule']:.1f} 秒。",
        f"停止原因 {summary['stop']}，已记录工作耗时 {summary['elapsed']:.1f} 秒。",
        "",
        "|设计|wave/TG|采用|ASM TFLOPS|实测 TFLOPS|周期|设计 TFLOPS|设计达成|硬件峰值比|",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    import difflib

    (out / "changes").mkdir()
    links = []
    requests = []
    points = []
    for r in summary["kernels"]:
        s = r["symbol"]
        x = r["winner"]
        base = r["ids"][0]
        changes = []
        for other in r["ids"][2:]:
            diff = difflib.unified_diff(
                *[
                    (root / s / (key + ".s")).read_text().splitlines(True)
                    for key in (base, other)
                ],
                fromfile="asm",
                tofile=other,
            )
            changes.extend(diff)
        (out / "changes" / (s + ".diff")).write_text(
            "".join(changes) or "No legal challenger.\n"
        )
        links.append(f'<a href="changes/{s}.diff">{s} 入围 ISA 变化</a>')
        file = "kernels/" + s + ".s"
        shutil.copyfile(root / s / (x + ".s"), out / file)
        if x == summary["winner"]:
            shutil.copyfile(_recommended(root, r), out / "recommended.s")
        lines.append(
            f"|[{s}]({file})|{r.get('waves', 4)}|{r['stage']}|{r['baseline']:.2f}|{r['rate']:.2f}|{r['cycles']:.1f}|{r['design']:.2f}|{r['design_percent']:.2f}%|{r['peak_percent']:.2f}%|"
        )
        links.append(
            f'<a href="{file}">{s}</a> · <a href="evidence/{s}.final.json">配对统计</a> · <a href="evidence/{s}.regression.json">回归</a>'
        )
    lines += [
        "",
        "## 搜索过程",
        "",
        "|设计|轮|快速评估|提案池|证明拒绝|上机|轮内最佳 TFLOPS|模型同分|排序一致率|Top4 召回|损失|秒|",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    families = defaultdict(list)

    def pct(v):
        return "—" if v is None else f"{v:.1%}"

    for rec in rounds:
        q = rec["quality"]
        a = rec["stats"]
        rows = rec["rows"]
        lines.append(
            f"|{rec['symbol']}|{rec['round']}|{a['fast']}|{a['pool']}|{len(a['rejected'])}|{len(rows)}|{rec['rate']:.2f}|"
            + "|".join(
                pct(q.get(k)) for k in ["tie", "pair_accuracy", "recall", "regret"]
            )
            + f"|{rec['elapsed']:.2f}|"
        )
        if q["n"] >= 8 and (q["tie"] > 0.6 or q["mape"] > 0.25 or q["regret"] > 0.05):
            requests.append(
                dict(
                    symbol=rec["symbol"],
                    round=rec["round"],
                    quality=q,
                    hypothesis="Check mixed-unit issue, wait and queue contention with independent synthetic traces",
                    evidence=f"evidence/round-{rec['sequence']:05}.json",
                )
            )
        for row in rows:
            families[row["family"]].append(row["gain"])
            if row["prediction"]:
                points.append([row["prediction"], row["cycles"], rec["symbol"]])
    seeds = summary.get("periodic")
    if seeds:
        lines += ["", "## 周期预排布", "",
                  "按每步 SCLK 比较设计目标、同批 ASM 和预排布复测最低值。"
                  "预排布全部经过独立正确性校验和同批复测，最终结果另见独立复验。",
                  "", "|设计|快速评估池|选中|实测|目标|ASM|预排布最佳|晋升|",
                  "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for seed in seeds:
            def period(key):
                return "—" if seed[key] is None else f"{seed[key]:.2f}"
            lines.append(f"|{seed['symbol']}|{seed['pool']}|{seed['selected']}|"
                         f"{seed['measured']}|{period('target')}|{period('baseline')}|"
                         f"{period('best')}|{seed['advanced']}|")
    if store := summary.get("writeback"):
        lines += ["", "## 冻结主循环后的写回优化", "",
                  "生成 {generated} 个候选，gpu_sim 剪枝 {pruned} 个，"
                  "真机测试 {tested} 个，采用 {selected}，耗时 {seconds:.2f} 秒。".format(**store)]
        if "serial_cycles" in store:
            lines += ["最后一条 WMMA 后至 VS 排空的周期中位数，串行 {serial_cycles:.1f}，"
                      "交付 {selected_cycles:.1f} SCLK。".format(**store)]
    feedback = trace_policy.summary(rounds)
    if feedback:
        lines += ["", "## ATT 在线反馈", "",
                  f"基准 {feedback.get('baseline', 0)} 次，提升 {feedback.get('advance', 0)} 次，"
                  f"停滞 {feedback.get('plateau', 0)} 次，预测偏差 {feedback.get('prediction_error', 0)} 次。",
                  "完整波 {waves}，提出 {proposed}，选中 {selected}，实际测量 {measured}，晋升 {promoted}。"
                  "停顿按 ATT tick 记录，所有归因均为待验证假设。".format(**feedback)]
    screening = review(rounds)
    if screening:
        lines += ["", "## 模拟预筛", "",
                  "参与筛选轮次的提案池 {pool}，必经发射下界排除 {issue}，模拟慢档排除 {excluded}，降权未入选 {deferred}，"
                  "模型不确定放行 {unknown}，CPU 中间排布继续探索 {cpu_walk}。"
                  "审计抽取 {sampled}，实际审计上机 {audited}，全部上机 {measured}。"
                  "提案数包含跨轮重复，不能按排除数推算节约的真机次数。".format(**screening)]
    lines += [
        "",
        "## 搜索方法",
        "",
        "|类型|数量|相对 ASM 初测提升超过 1%|",
        "|---|---:|---:|",
    ]
    lines += [
        f"|{name}|{len(v)}|{sum(g > 0.01 for g in v)}|"
        for name, v in sorted(families.items())
    ]
    from S5_isaOpt.lineage import history

    save(out / "feedback.json", history(rounds))
    cut_report = coverage(rounds)
    save(out / "coverage.json", cut_report)
    (out / "coverage.html").write_text(page(cut_report))
    lines += markdown(cut_report)
    positions = position_report.summary(root, rounds)
    save(out / "positions.json", positions)
    (out / "positions.html").write_text(position_report.page(positions))
    lines += position_report.markdown(positions)
    lines += [
        "",
        "## 独立复验",
        "",
        "每行按配对中位比值报告。上一版仅在显式导入对照时参与。",
        "",
        "|设计|候选|批|配对数|相对 ASM|判定|相对上版|判定|",
        "|---|---|---:|---:|---:|---|---:|---|",
    ]
    for r in summary["kernels"]:
        s = r["symbol"]
        for j, panel in enumerate(read(root / (s + ".final.json"))["panels"], 1):
            for trial in panel["trials"]:
                c = trial["comparison"]
                ref = trial.get("vs_reference")
                gain = pct(ref["ratio"] - 1) if ref else "—"
                verdict = ref["verdict"] if ref else "—"
                lines.append(
                    f"|{s}|{trial['id'][:12]}|{j}|{len(panel['samples'][0])}|{pct(c['ratio'] - 1)}|{c['verdict']}|{gain}|{verdict}|"
                )
    cfg = read(root / "checkpoint.json")["context"]["config"]
    gaps = intervals.report(summary, rounds, cfg)
    if gaps["rows"]:
        save(out / "intervals.json", gaps)
        lines += intervals.markdown(gaps)
        for gap in gaps["rows"]:
            if gap["status"] == "probe_model":
                requests.append(dict(
                    symbol=gap["symbol"], winner=gap["winner"], error=gap["error"],
                    hypothesis="Check steady versus finite-window latency with independent probes",
                    evidence="intervals.json",
                ))
    save(out / "probe_requests.json", requests)
    md = "\n".join(lines) + "\n"
    (out / "summary.md").write_text(md)
    charts = []
    for item in summary["kernels"]:
        vals = [r["rate"] for r in rounds if r["symbol"] == item["symbol"]]
        line = " ".join(
            f"{15 + 450 * i / max(1, len(vals) - 1)},{145 - v}"
            for i, v in enumerate(vals)
        )
        charts.append(
            f'<div>{item["symbol"]}<svg viewBox="0 0 480 160"><polyline stroke="#047967" stroke-width="3" fill="none" points="{line}"/></svg></div>'
        )
    limit = max([1] + [max(x, y) for x, y, _ in points])
    scatter = "".join(
        f'<circle cx="{480 * x / limit}" cy="{480 - 480 * y / limit}" r="3" opacity=".5"><title>{s} {x:.0f} / {y:.0f}</title></circle>'
        for x, y, s in points
    )
    traces = " ".join(
        f'<a href="evidence/{label}.att.json">{label} ATT</a>'
        for label in ["asm", "winner"]
        if (root / (label + ".att.json")).exists()
    )
    (
        out / "index.html"
    ).write_text(f"""<!doctype html><meta charset=utf-8><title>{title}</title>
<style>body{{max-width:1150px;margin:3em auto;color:#12364a;font:16px/1.6 system-ui}}a{{color:#007963}}pre{{overflow:auto;background:#eef5f6;padding:1em}}article{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr))}}svg{{width:100%;max-width:480px;background:#f4f6fa}}</style>
<h1>{title}</h1><a href="recommended.s">推荐 Flat ISA</a> · <a href="summary.json">JSON</a> · <a href="summary.md">Markdown</a> · <a href="positions.html">逐指令位置</a> · <a href="coverage.html">逐切点覆盖</a> · <a href="feedback.json">动作与瓶颈</a> · <a href="probe_requests.json">待验证假设</a> {traces}
<pre>{escape(md)}</pre><h2>每轮确认吞吐 · TFLOPS</h2><article>{"".join(charts)}</article>
<h2>模拟与实测 · sclk</h2>横轴为稳态估算 × 实际 TileK 块数，纵轴为实测。两轴上限 {limit:.0f}。<br>
<svg viewBox="0 0 480 480"><path d="M0 480L480 0" stroke="gray"/>{scatter}</svg><h2>逐设计证据</h2>{"<br>".join(links)}""")
    overview(out, "hardware", title, [["推荐 Flat ISA", "recommended.s"]])
    save(out / "manifest.json", dict(version=3, kernel_format="flat", files=files(out)))
    verify(out, raw=False)


def publish(root, plan, external=False):
    from S5_isaOpt.diagnostics.final_report import make

    run = root.parent
    archive = run / "audit"
    dest = run / "delivery" if external else ROOT / "S5_isaOpt/out/hardware"
    with TemporaryDirectory(dir=run) as tmp:
        if not archive.exists():
            stage = Path(tmp) / "audit"
            stage.mkdir()
            report(root, stage)
            source_guard.check()
            stage.rename(archive)
        require(sha(archive / "summary.json") == sha(root / "summary.json"), "stale audit")
        if external and dest.exists():
            verify(dest)
            return dest
        stage = Path(tmp) / "delivery"
        stage.mkdir()
        make(archive, plan, stage, "external" if external else run.name)
        verify(stage, raw=False)
        source_guard.check()
        if external:
            stage.rename(dest)
        else:
            install(stage, dest, archive="run-" + str(time_ns()))
    return dest
