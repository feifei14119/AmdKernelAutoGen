"""One portable result. Search and raw evidence stay in the local run archive."""

from html import escape
from pathlib import Path
import re
import shutil

from asm_opt.core import read, save, require, sha
from asm_opt.frontend import parse
from asm_opt.depctr import validate
from workflow.result_portal import overview


def uniform_request_bytes(program, entry, sizes):
    """ATT can report a predicated memory operation without its active lane count."""
    if any("exec" in op.writes for op in program.code[entry:]):
        return None
    require(len(sizes) == 1, "unequal unmasked trace traffic")
    return next(iter(sizes))


def trace(evidence, source, out, reference=None):
    report = evidence / "winner.att.json"
    if not report.exists():
        return None
    program = parse(source)
    from asm_opt.semantic import cyclic_region
    entry,_=cyclic_region(program,lambda x:x.kind=="wmma")
    meta = read(report)
    directory = evidence / Path(meta["att"]["directory"]).name
    require(directory.name.startswith("winner-att-"), "unexpected trace directory")
    raw_paths = []
    streams = []
    sizes = set()
    for folder in sorted(directory.glob("ui_output*")):
        code = read(folder / "code.json")["code"]
        require(
            len(code) == len(program.code) + 1
            and all(
                line[0].split()[0] in (x.op, x.op + "_e32", x.op + "_e64")
                for x, line in zip(program.code, code[1:])
            ),
            "trace/source alignment",
        )
        for wave in sorted(folder.glob("se*_wv*.json")):
            data = read(wave)
            if data["num_insts"] != data["num_stitched"]:
                continue
            rows = data["wave"]["instructions"]
            start = next(
                j for j, x in enumerate(rows) if x[4] == entry + 1
            )
            stop = max(
                j for j, x in enumerate(rows) if code[x[4]][0].startswith("v_wmma_")
            )
            require(start < stop, "invalid clock boundaries")
            size = 0
            compact = []
            for ts, _, stall, duration, idx in rows[start : stop + 1]:
                require(0 < idx < len(code), "unknown ATT PC")
                op = code[idx][0].split()[0]
                if op.startswith("global_load"):
                    width = re.fullmatch(r"global_load_b(32|64|96|128)", op)
                    require(width, "unknown VMEM width")
                    size += int(width[1]) // 8 * 32
                compact.append([ts - rows[start][0], duration, stall, idx])
            sizes.add(size)
            raw_paths.append(wave)
            streams.append([wave.stem, compact])
    require(
        0 < len(streams) == meta["att"]["complete_waves"],
        "incomplete trace coverage",
    )
    table = [[x.line, x.text] for x in program.code]
    from S5_isaOpt.att_view import write, time_axes
    axes = None
    if any(directory.glob("*/*.att")):
        try:
            axes = time_axes(raw_paths, streams, source)
        except (ValueError, KeyError, IndexError, OSError) as error:
            import warnings
            warnings.warn(f"ATT correction unavailable, keeping raw ticks: {error}")
    write(out, table, streams, reference, meta.get("code_object_sha256"), axes=axes)
    return uniform_request_bytes(program, entry, sizes)


def metrics(row, profile, wave_bytes, waves):
    peak = profile["mem_clock_MHz"] * 16 * profile["bus_bits"] / 8000
    amount = wave_bytes * waves if wave_bytes is not None else None
    rate = (
        amount * profile["clock_MHz"] / row["cycles"] / 1000
        if amount is not None
        else None
    )
    return dict(
        request_bytes=amount,
        theoretical_GBs=peak,
        request_GBs=rate,
        percent=100 * rate / peak if rate is not None else None,
    )


def make(archive, plan, out, batch):
    from S5_isaOpt.diagnostics.online_report import files, verify
    from S5_isaOpt.online import ROOT

    summary = verify(archive)
    ctx = read(archive / "evidence/checkpoint.json")["context"]
    require(
        ctx["plan"] == sha(plan) and summary.get("dep_mode") == 2,
        "plan or mode mismatch",
    )
    row = next(r for r in summary["kernels"] if r["winner"] == summary["winner"])
    key = row["symbol"]
    data = read(plan)
    cand = next(r for r in data["candidates"] if r["symbol"] == key)
    name = cand["kernel_symbol"]
    folder = plan.parent.parent / "candidates" / key
    if not folder.is_dir():
        folder = ROOT
    dest = out / "sources"
    dest.mkdir()
    for origin, target in [
        (folder / "asm/kernels" / (name + ".s"), "asm.s"),
        (folder / "hip" / (name + ".hip"), "kernel.hip"),
    ]:
        require(origin.is_file(), "missing baseline " + str(origin))
        if folder != ROOT:
            receipt = read(
                folder
                / "verification"
                / ("hip.json" if target.endswith("hip") else "asm.json")
            )
            require(receipt["source_sha256"] == sha(origin), "baseline source drift")
        shutil.copyfile(origin, dest / target)
    prefix = plan.stem + ("" if data["validation_order"][0] == key else "." + key)
    shutil.copyfile(plan.parent / (prefix + ".pipeline.html"), dest / "pipeline.html")
    design = re.sub(
        r"\[([^\]]+)\]\(<[^>]*>\)", r"\1", plan.with_suffix(".md").read_text()
    )
    # Retain frozen plan evidence. Earlier report templates described synthesis
    # as Design-only, even when the contract had passed device verification.
    if data["constraints"].get("products_only"):
        design=design.replace("合成分组仅供设计评估。","合成分组的性能为设计上界。")
    (dest / "design.html").write_text(
        "<!doctype html><meta charset=utf-8><title>Design</title>"
        "<style>body{max-width:1150px;margin:auto;padding:24px}pre{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.6}</style>"
        f'<a href="pipeline.html">最终设计 {escape(key)} · Pipeline</a>'
        f"<p>入选内核的设计吞吐 {row['design']:.2f} TFLOPS。下方是完整设计阶段报告，原始排名与真机排名可能不同。</p>"
        f"<pre>{escape(design)}</pre>"
    )

    if data.get("constraints", {}).get("n_permutation"):
        from S3_asm.lower import check_full_width
        check_full_width(parse((archive / "recommended.s").read_text()))
    shutil.copyfile(archive / "recommended.s", out / "recommended.s")
    wave_bytes = trace(archive / "evidence", (out / "recommended.s").read_text(), out, row)
    tile = cand["tile"]
    bw = metrics(
        row, data["profile"], wave_bytes, 48 * tile["waves_m"] * tile["waves_n"]
    )
    problem = cand["problem"]
    # Logical unique input size over the clocked interval, not observed DRAM traffic.
    bw["input_GBs"] = (
        2
        * (problem["m"] + problem["n"])
        * problem["k"]
        * data["profile"]["clock_MHz"]
        / row["cycles"]
        / 1000
    )
    bw["input_percent"] = 100 * bw["input_GBs"] / bw["theoretical_GBs"]
    result = dict(
        schema="core-winner/1",
        objective="core_sclk",
        dep_mode=2,
        kernel=name,
        bandwidth=bw,
        **({"writeback": summary["writeback"]} if "writeback" in summary else {}),
        **{k: v for k, v in row.items() if k != "ids"},
    )
    from S5_isaOpt import wmma
    att = read(out / "ttrace.json") if (archive / "evidence/winner.att.json").is_file() else None
    wmma.publish(out, wmma.online(archive / "evidence", result, att))
    rate = row["rate"]
    title = f"{rate:.2f} TFLOPS · 硬件 {row['peak_percent']:.2f}% · 设计 {row['design_percent']:.2f}%"
    traffic = (
        f"{bw['request_GBs']:.2f} GB/s · 理论 {bw['theoretical_GBs']:.2f} GB/s 的 {bw['percent']:.2f}%"
        if wave_bytes is not None
        else "带掩码的请求缺少活跃 lane 数，未推算请求带宽" if att is not None
        else "未采集 ATT，带宽不可用"
    )
    traffic += f"。A/B 各计一次的等效带宽 {bw['input_GBs']:.2f} GB/s（{bw['input_percent']:.2f}%）"
    links = [
        ("最终 Flat ISA", "recommended.s"),
        ("WMMA 等效执行占比", "wmma.html"),
        ("Design 报告", "sources/design.html"),
        ("Pipeline", "sources/pipeline.html"),
        ("HIP", "sources/kernel.hip"),
        ("结构化 ASM", "sources/asm.s"),
    ]
    scheduled = archive / "evidence/preschedule" / key / "prescheduled.s"
    if scheduled.is_file():
        shutil.copyfile(scheduled, dest / "prescheduled.s")
        links.insert(1, ("预排布后 ASM", "sources/prescheduled.s"))
    if (archive / "intervals.json").exists():
        shutil.copyfile(archive / "intervals.json", out / "intervals.json")
        links.append(("周期差距", "intervals.json"))
    if att is not None:
        links.append(("ttrace", "ttrace.html"))
    note = "按 ATT 主循环内的 global_load 次数与宽度推算全卡请求量，假设全掩码且各 wave 同路径。含重复预取及缓存命中，不含首填和输出。百分比以显存理论峰值为参照，可超过 100%，不代表物理 DRAM 利用率。"
    details = f"{cand['frozen_ir']['rounds']} 轮 · {row['cycles']:.1f} SCLK · {data['profile']['clock_MHz']} MHz · 硬件峰值 {rate * 100 / row['peak_percent']:.2f} TFLOPS · 设计 {row['design']:.2f} TFLOPS"
    if "stage_seconds" in summary:
        details += f"。ISA Opt 搜索耗时 {summary['stage_seconds']['search']:.1f} 秒，含预排布和独立确认共 {summary['elapsed']:.1f} 秒"
    if store := summary.get("writeback"):
        details += ("。已冻结主循环，写回阶段真机测试 {tested} 个候选，"
                    "采用 {selected}，用时 {seconds:.1f} 秒").format(**store)
    if "protocol" in row:
        title = "标称折算 " + title
        details += (f"。双时钟测量 · 有效频率约 {row['effective_mhz']:.0f} MHz"
                    f" · 实时外窗 {row['outer_ns']:.1f} ns · 外窗折算 {row['outer_tflops']:.2f} TFLOPS"
                    "。外窗含读钟开销。带宽按标称频率折算。")
    checkpoint = archive / "evidence/checkpoint.json"
    lock = read(checkpoint)["context"].get("clock_lock") if checkpoint.exists() else None
    from S5_isaOpt.workpoint import AUTO, SHORT_AUTO
    if "tools" in summary:
        result["tools"] = summary["tools"]
    if "feedback_protocol" in summary:
        result["feedback_protocol"] = summary["feedback_protocol"]
    if "search_protocol" in summary:
        result["search_protocol"] = summary["search_protocol"]
    if row.get("protocol") == AUTO:
        if "search_protocol" in summary:
            details += " AUTO 未锁频，批前等待 5 ms，搜索与独立确认均整环预热至少 40 ms。自动调频可能影响排序。"
        else:
            details += " AUTO 未锁频，批前等待 5 ms，筛选短预热，独立确认至少预热 40 ms。自动调频可能影响排序。"
    if row.get("protocol") == SHORT_AUTO:
        details += " AUTO 未锁频，每批输入准备前等待 5 ms，短预热。自动调频可能影响排序。"
    if lock:
        mhz = lock["mhz"]
        details += (f" 三域锁频目标 GCLK {mhz['sclk']}、MCLK {mhz['mclk']}、"
                    f"FCLK {mhz['fclk']} MHz。标称折算沿用设计频率。")
        result["clock_lock"] = lock
    save(out / "summary.json", result)
    (out / "summary.md").write_text(
        f"# {name}\n\n{title}\n\n{details}\n\n读取请求带宽 {traffic}\n\n{note}\n\n"
        + " · ".join(f"[{k}]({v})" for k, v in links)
        + "\n"
    )
    nav = "".join(f'<a href="{v}">{k}</a>' for k, v in links)
    (
        out / "index.html"
    ).write_text(f"""<!doctype html><html lang=zh-CN><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>GEMM · Online</title>
<style>body{{margin:8vh auto;padding:20px;max-width:960px;font:17px/1.7 system-ui;color:#123549;background:#f3f6fa}}
main{{background:white;padding:5%;border-top:6px solid #08776d;border-radius:12px}}h1{{font-size:clamp(24px,4vw,36px)}}code{{overflow-wrap:anywhere}}small{{color:#466071}}a{{display:inline-block;padding:10px;color:#08695e}}a:first-child{{background:#075d56;color:white;border-radius:6px}}</style>
<main><b>GFX1100　/　Online　/　Coreloop　/　Mode 2</b><h1>{title}</h1><code>{escape(name)}</code>
<p>{details}</p><h2>读取请求带宽</h2><b>{traffic}</b><p><small>{note}</small></p><nav>{nav}</nav></main></html>""")
    overview(out, "hardware", title, [links[0]])
    save(
        out / "manifest.json",
        dict(
            version=4,
            batch=batch,
            audit_sha256=sha(archive / "manifest.json"),
            files=files(out),
        ),
    )


def audit_path(folder):
    m = read(folder / "manifest.json")
    if m["version"] != 4:
        return folder
    batch = m["batch"]
    require(batch == "external" or re.fullmatch("[0-9]+", batch), "invalid batch")
    base = folder.parent
    if base.name == "history":
        base = base.parent.parent
    archive = (
        base / "audit" if batch == "external" else base / "online" / batch / "audit"
    )
    require(
        archive.is_dir() and sha(archive / "manifest.json") == m["audit_sha256"],
        "local audit missing or changed",
    )
    return archive


def verify_result(folder, raw):
    from S5_isaOpt.diagnostics.online_report import verify

    summary = read(folder / "summary.json")
    source = (folder / "recommended.s").read_text()
    validate(parse(source), mandatory=True)
    require(
        summary["schema"] == "core-winner/1"
        and summary["dep_mode"] == 2
        and summary["kernel"] + ":" in source,
        "invalid winner",
    )
    if raw:
        archive = audit_path(folder)
        original = verify(archive)
        if (archive / "intervals.json").exists():
            require(sha(folder / "intervals.json") == sha(archive / "intervals.json"),
                    "delivery intervals changed")
        ctx = read(archive / "evidence/checkpoint.json")["context"]
        require(ctx.get("clock_lock") == summary.get("clock_lock"), "clock target drift")
        require(
            original.get("search_protocol") == summary.get("search_protocol")
            and original.get("feedback_protocol") == summary.get("feedback_protocol")
            and original.get("tools") == summary.get("tools")
            and original.get("writeback") == summary.get("writeback")
            and original["winner"] == summary["winner"]
            and sha(archive / "recommended.s") == sha(folder / "recommended.s"),
            "winner drift",
        )
        best = next(x for x in original["kernels"] if x["winner"] == summary["winner"])
        require(
            all(summary[k] == v for k, v in best.items() if k != "ids"), "metrics drift"
        )
        if (folder/"wmma.json").exists():
            from S5_isaOpt import wmma
            att = read(folder/"ttrace.json") if (folder/"ttrace.json").exists() else None
            require(wmma.online(archive/"evidence", summary, att)==read(folder/"wmma.json"),
                    "WMMA profile drift")
    return summary
