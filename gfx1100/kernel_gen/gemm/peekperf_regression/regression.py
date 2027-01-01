"""Read-only consumer of finalized Online deliveries. Never imported by search."""

from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from asm_opt.core import digest, read, require, save, sha


def describe(folder, run, plan):
    m = read(folder / "manifest.json")
    audit = run / "audit"
    require(m["batch"] == run.name and run.name.isdecimal(), "wrong batch")
    require(sha(audit / "manifest.json") == m["audit_sha256"], "audit changed")
    files = read(audit / "manifest.json")["files"]
    for name in ("evidence/checkpoint.json", "summary.json", "recommended.s"):
        require(sha(audit / name) == files[name], "changed evidence")
    for name in ("summary.json", "recommended.s", "sources/asm.s",
                 "sources/kernel.hip", "sources/pipeline.html", "sources/design.html"):
        require(sha(folder / name) == m["files"][name], "changed delivery")
    ctx = read(audit / "evidence/checkpoint.json")["context"]
    require(ctx["plan"] == sha(plan), "changed design")
    results = read(audit / "summary.json")
    row = read(folder / "summary.json")
    best = next(k for k in results["kernels"] if k["winner"] == results["winner"])
    require(all(row[k] == v for k, v in best.items() if k != "ids")
            and files["recommended.s"] == m["files"]["recommended.s"]
            and row["objective"] == "core_sclk" and row["dep_mode"] == 2, "winner drift")
    data = read(plan)
    candidate = next(c for c in data["candidates"] if c["symbol"] == row["symbol"])
    ir = candidate["frozen_ir"]
    problem = ir["problem"]
    profile = data["profile"]
    opts = data["constraints"]
    scope = dict(target=data["target"], card=profile["card"], clock=profile["clock_MHz"],
                 mode=opts["mode"], cache=opts["cache"], objective=row["objective"],
                 dep_mode=row["dep_mode"], dtype=problem["dtype"], layout=problem["layout"],
                 output=data["output_type"], wave=data["wave_size"], grid=ir["grid"],
                 waves=ir["waves_per_tg"], rounds=ir["rounds"], protocol=ctx["config"].get("protocol", "rotating-core-v1"))
    if "clock_band" in ctx["config"]:
        scope["clock_band"] = ctx["config"]["clock_band"]
    if "clock_lock" in ctx:
        scope["clock_lock"] = ctx["clock_lock"]
    if opts["mode"] != "peek-perf":
        scope["problem"] = problem
    cfg = ctx["config"]
    job = read(run / "job.json") if (run / "job.json").exists() else {}
    cold = (job.get("mode") == "fresh" and not job.get("source")
            and plan.resolve() == (run / "baseline/design/plan.json").resolve()
            and not cfg.get("references") and not cfg.get("hints"))
    return dict(batch=run.name, scope=scope, cold=cold, mode=job.get("mode", "unknown"),
                metric=row, plan=ctx["plan"], audit=m["audit_sha256"],
                config=digest(cfg), profile=data["profile_sha256"], tested=results["tested"],
                selected=[c["ir_sha256"] for c in data["candidates"]],
                tile=digest(candidate["tile"]), semantic=candidate["semantic_sha256"],
                design=candidate["ir_sha256"], options=job.get("extra", []))


def protocol_history(row, previous):
    """Keep protocol changes visible without changing the actual ranking pool."""
    def workload(entry):
        return {k: v for k, v in entry["scope"].items() if k != "protocol"}

    scope = workload(row)
    current = row["scope"].get("protocol")
    if not current:
        return []
    leaders = {}
    for entry in previous:
        mode = entry["scope"].get("protocol")
        if (not mode or mode == current or workload(entry) != scope
                or not entry["cold"] or not entry["metric"].get("eligible", True)):
            continue
        if mode not in leaders or entry["metric"]["rate"] > leaders[mode]["metric"]["rate"]:
            leaders[mode] = entry
    if not leaders:
        return []

    lines = ["## 跨协议核查 · 仅诊断", "",
             "各历史协议独立列出相同任务范围下的 fresh 最高标称吞吐。"
             "更换协议不能据此判定性能恢复。对相同工作量用新旧机器码分别交叉复测，"
             "核对源码、时钟、A/A 与外窗，未复测时保留未核验状态。", "",
             "|来源|协议|批次|标称 TFLOPS|SCLK|有效 MHz|外窗 ns|",
             "|---|---|---|---:|---:|---:|---:|"]
    for source, entry in [("本次", row), *(("历史", leaders[k]) for k in sorted(leaders))]:
        metric = entry["metric"]
        values = [f"{metric[k]:.3f}" if metric.get(k) is not None else "—"
                  for k in ("rate", "cycles", "effective_mhz", "outer_ns")]
        lines.append("|" + "|".join([source, entry["scope"]["protocol"], entry["batch"], *values]) + "|")
    return lines + [""]


def review(row, previous, scored=None):
    previous = list(previous)
    same = [r for r in previous if r["scope"] == row["scope"] and r["batch"] != row["batch"]]
    lines = [f"# Online 回归审查 · {row['batch']}", "",
             f"本次 {row['metric']['rate']:.3f} TFLOPS，真机搜索 {row['tested']} 次。", ""]
    wins = []
    for key, label in (("overall", "全部交付"), ("cold", "自主 fresh")):
        if key == "cold" and not row["cold"]:
            continue
        pool = [r for r in same if key == "overall" or r["cold"]]
        best = max(pool, key=lambda r: r["metric"]["rate"], default=None)
        if not best or row["metric"]["rate"] > best["metric"]["rate"]:
            wins.append(key)
        if not best:
            lines.append(f"## {label}首次记录")
            continue
        a, b = best["metric"], row["metric"]
        delta = b["rate"] / a["rate"] - 1
        status = "回退待排查" if delta < 0 else "持平或提升"
        lines += [f"## {label} · {status} · {delta:+.2%}", "",
                  f"[历史最佳 {best['batch']}](best/{best['batch']}/pipeline.html) · "
                  f"[最终 ISA](best/{best['batch']}/recommended.s) · {a['rate']:.3f} TFLOPS。",
                  f"胜出方案的 ASM 基准从 {a['baseline']:.3f} 到 {b['baseline']:.3f} TFLOPS，"
                  f"ISA 相对各自基准的增益从 {a['rate']/a['baseline']-1:.2%} 到 "
                  f"{b['rate']/b['baseline']-1:.2%}。", ""]
        if delta < 0:
            lines.append("历史 IR 摘要在交接集中，核查实现、剪裁、预算与确认。"
                         if best["design"] in row["selected"] else
                         "交接集中没有相同 IR 摘要。检查生成、约束、评分、代表选择和 IR 版本，不能据此断言未生成。")
            if scored is not None:
                tiles = sum(digest(c["tile"]) == best["tile"] for c in scored)
                matches = sum(c.get("semantic_sha256") == best["semantic"] for c in scored)
                lines.append(f"本轮评分 {len(scored)} 项，交接 {len(row['selected'])} 项。"
                             f"与该历史方案 Tile 配置完全相同的有 {tiles} 项，"
                             f"语义摘要相同的有 {matches} 项。")
            changed = [k for k in ("mode", "options", "config", "profile", "tested")
                       if best[k] != row[k]]
            lines += ["变化项 " + ("、".join(changed) or "无"),
                      "单次差值是排查信号。先核实计时、缓存与波动，修复通用机制后重新冷启动。", ""]
    lines += protocol_history(row, previous)
    return wins, "\n".join(lines) + "\n"


def record(folder, run, plan, root):
    row = describe(folder, run, plan)
    root.mkdir(parents=True, exist_ok=True)
    ledger = root / "records.json"
    records = read(ledger) if ledger.exists() else {}
    batch = row["batch"]
    require(records.get(batch, row) == row, "batch changed")
    archive = read(plan).get("automatic", {}).get("archive", {})
    index = plan.with_suffix(".candidates.json")
    scored = None
    if index.is_file() and sha(index) == archive.get("index_sha256"):
        scored = read(index)["candidates"]
    wins, report = review(row, records.values(), scored)
    from .movement_audit import report as movement_report
    from .records import snapshots
    previous = dict(records)
    for _, archived in snapshots(root.parent):
        previous[archived["batch"]] = archived
    reference = root.parent / "pinned/reference.json"
    if reference.exists():
        pinned = read(reference)
        previous[pinned["batch"]] = pinned
    report += movement_report(run, row, previous.values())
    if wins:
        dest = root / "best" / batch
        dest.parent.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=root) as tmp:
            stage = Path(tmp) / batch
            stage.mkdir()
            for name in ("recommended.s", "sources/asm.s", "sources/kernel.hip",
                         "sources/pipeline.html", "sources/design.html"):
                copyfile(folder / name, stage / Path(name).name)
            if not dest.exists():
                stage.rename(dest)
            else:
                for path in stage.iterdir():
                    require(sha(path) == sha(dest / path.name), "snapshot drift")
    records[batch] = row
    save(ledger, records)
    (root / "latest.md").write_text(report)
    print(report, root / "latest.md")
