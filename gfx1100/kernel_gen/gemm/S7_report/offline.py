"""Render the offline summary and HTML from validated candidates."""

from html import escape
from pathlib import Path
from shutil import copyfile
from asm_opt.core import require, sha
from workflow.result_portal import overview
from workflow.bundle import controls, explain, mixes, rank, throughput


def write_summary(root, summary, items):
    """Keep a named representative per implemented design as well as group winners."""
    s = summary
    names = []
    lines = [
        "# GEMM 离线汇总",
        "",
        "**HIP、结构化 ASM 和 Flat ASM 已通过真机全量校验。ISA 优化候选仅模拟，性能未实测。** [完整报告](index.html) · [所有候选](alternatives.json) · [上机队列](handoff.json)",
        "",
        f"执行到 {s['until']}，状态 {s['status']}。{s['cache']} 情景，{s['scored']}/{s['variants']} 项可评分，耗时 {s['seconds']:.2f} 秒。稳态全卡 FLOP/sclk = 2 × M × N ÷ (sclk/K)，越高越好。sclk/K 仅用于相同 M、N 的比较。",
        "",
    ]
    if s.get("kernel_format") == "flat":
        lines += ["最终交付为 Flat ISA，阶段列标明采用的排程来源。", ""]
    for pick in s["recommendations"]:
        default = pick["group"] == s["default_group"]
        path = pick["label"] + ".s" if default else pick["file"]
        label = "默认" if default else "分组"
        label += "推荐" if pick["label"] == "recommended" else "回退"
        value = pick["sclk_per_k"]
        lines.append(
            f"- [{label} {pick['group']}]({path}) · {pick['symbol']} · {pick['stage']} · {throughput(pick)} FLOP/sclk · {value if value is not None else '未评分'} sclk/K"
        )
        if default:
            names.append((label + " .s" + (f" · {value:.5f} sclk/K" if value is not None else ""), path))
    lines += [
        "",
        "|候选|TG tile / LDS 路径与槽|设计 sclk/K|ASM sclk/K|isa_opt 最低 sclk/K|导出 FLOP/sclk|导出版本|",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for c in s["candidates"]:
        symbol = c["symbol"]
        if c["status"] != "generated":
            lines.append(f"|{symbol}|—|—|—|—|—|{c['status']} {c.get('reason', '')}|")
            continue
        own = [r for r in items if r["symbol"] == symbol]
        best = own[0] if s["until"] == "asm" else (rank(own) or own)[0]
        kernel = c["kernel_symbol"]
        require(Path(kernel).name == kernel and kernel.startswith("gemm_"), "bad kernel entry")
        dst = f"kernels/{kernel}.s"
        require(sha(root / best["source"]) == best["source_sha256"], "kernel source drift")
        copyfile(root / best["source"], root / dst)
        if s["until"] == "asm":
            flat = Path(best["source"]).with_suffix(".flat.s")
            copyfile(root / flat, root / "kernels" / flat.name)
        c["exported"] = dict(
            file=dst, stage=best["stage"], variant=best["variant"], sha256=best["source_sha256"]
        )
        tile = "×".join(map(str, c.get("block_mnk", [c["tile_k"]])))
        label = f"{tile} / {c.get('staged', 'AB') or '直读'} {c['slots']} 槽"
        names.append((label, dst))
        scores = [c["stages"].get(k, {}).get("best_sclk_per_k") for k in ("asm", "isa_opt")]
        cells = "|".join("—" if v is None else f"{v:.5f}" for v in scores)
        lines.append(
            f"|{symbol}|{label}|{c['design_sclk_per_k']:.5f}|{cells}|{throughput(best)}|[{best['stage']}]({dst})|"
        )
    lines += [
        "",
        "单 WGP 单 TG，源码 PC 为估算值。BK16 高低波分别模拟后取较慢值，和单路径分组展示。误差界未知，同分时优先变换较少的源码。",
    ]
    for c in s["candidates"]:
        own = [x for x in items if x["symbol"] == c["symbol"]]
        if not own:
            continue
        mixed = rank(mixes(own))
        note = explain(own)
        if mixed:
            note += f" · [最快穿插对照]({mixed[0]['source']}) {mixed[0]['sclk_per_k']:.5f} sclk/K"
        if c.get("fragment_depths"):
            note += f" · 片段深度 `{c['fragment_depths']}`"
        lines.append(f"- {c['symbol']} · {note}")
        for label, candidate in controls(own):
            lines.append(f"  - [{label}]({candidate['source']}) · {throughput(candidate)} FLOP/sclk")
    (root / "summary.md").write_text("\n".join(lines) + "\n")
    state = {"complete": "已完成", "partial": "部分完成", "failed": "失败"}[s["status"]]
    overview(
        root,
        "offline",
        f"{s['until']} · {state} · {s['scored']}/{s['variants']} 项可评分 · {s['cache']}",
        names,
    )


def page(root, s, items):
    def link(path, label):
        return f'<a href="{escape(path)}">{escape(label)}</a>'

    def cycles(x):
        return f"{x['sclk_per_k']:.5f}" if x["sclk_per_k"] is not None else escape(x["reason"] or "无预测")

    parts = [
        """<!doctype html><html lang="zh"><meta charset="utf-8"><title>gfx1100 GEMM 离线候选</title>
    <style>body{font:16px system-ui;max-width:1150px;margin:auto;padding:2em;color:#143348}
    td,th{padding:.45em;text-align:left;border-bottom:1px solid #ccdadd}a{color:#075c9e}
    section{background:#e8f5f1;padding:1em;margin:1em 0}strong{color:#943809}</style>
    <h1>gfx1100 GEMM · coreloop</h1><strong>HIP / ASM 真机全量校验通过 · ISA 优化候选仅模拟 · 性能未实测</strong>""",
        f"<p>{s['status']} · {s['scored']}/{s['variants']} 项可评分 · {s['seconds']:.2f} 秒 · {s['cache']} · 按全卡稳态 2 × M × N ÷ (sclk/K) 降序排名，单位 FLOP/sclk</p>",
        "<p>单 WGP 单 TG，源码 PC 估计，默认连续访问与 LDS 无冲突。双路径取同质波预测较慢值，单独分组。误差界未知，保留全部备选。</p>",
    ]
    parts.append(link("summary.md", "汇总 Markdown"))
    if s.get("default_group"):
        parts.append(
            "<p>默认组 " + escape(s["default_group"]) + "。优先选择有预测的单路径，组间不按周期比较。</p>"
        )
    for x in s["recommendations"]:
        parts.append(
            f"<section>{x['group']} · {link(x['file'], x['label'] + '.s')} · {x['symbol']} · {x['stage']} · {throughput(x)} FLOP/sclk · {cycles(x)} sclk/K · 同分 {len(x['ties'])}</section>"
        )
    if (root / "design/plan.pipeline.html").exists():
        parts.append(
            "<p>"
            + link("design/plan.pipeline.html", "Design 流水图")
            + " · "
            + link("design/plan.md", "Design 报告")
            + "</p>"
        )
    for filename, title in [
        ("plan.candidates.html", "设计候选"),
        ("plan.probe_requests.md", "硬件参数需求"),
        ("plan.missing_probes.json", "缺失参数"),
    ]:
        if (root / "design" / filename).is_file():
            parts.append(link("design/" + filename, title) + " ")
    for c in s["candidates"]:
        sym = c["symbol"]
        label = (
            link(f"candidates/{sym}/predictions.json", sym) if c["status"] == "generated" else escape(sym)
        )
        parts.append(
            f"<p>{label} · {escape(str(c['problem']))} · {escape(c.get('reason', c['status']))}</p>"
        )
        if c["status"] == "generated":
            parts.append(
                " · ".join(
                    link(f"candidates/{sym}/verification/{stage}.json", stage + " 真机校验")
                    for stage in c["verified_stages"]
                )
            )
            own = [x for x in items if x["symbol"] == sym]
            mixed = rank(mixes(own))
            comparison = link(mixed[0]["source"], "最快穿插对照") if mixed else ""
            parts.append(f"<p>{explain(own)} {comparison}</p>")
            parts.append(
                f"<p>LDS {escape(c.get('staged', 'AB') or '无')} · 片段深度 {escape(str(c.get('fragment_depths', '—')))}</p>"
            )
            parts.append(" · ".join(link(row["source"], label) for label, row in controls(own)))
            folder = f"candidates/{sym}/"
            parts.append(
                " · ".join(
                    [
                        link(folder + "hip/" + c["kernel_symbol"] + ".hip", "HIP"),
                        link(folder + "asm/kernels/" + c["kernel_symbol"] + ".s", "ASM 基准"),
                        link(folder + "asm/kernels/" + c["kernel_symbol"] + ".flat.s", "Flat ISA"),
                        link(folder + "predictions.json", "组调度与指令证明"),
                        link(folder + "static.json", "静态检查"),
                        link(
                            c["exported"]["file"],
                            "导出 "
                            + c["exported"]["stage"]
                            + (" Flat ISA" if s.get("kernel_format") == "flat" else " .s"),
                        ),
                        "理论下界 %.4f" % c["design_sclk_per_k"],
                        *(
                            f"{k} ({c['stages'][k]['count']}) {c['stages'][k]['best_sclk_per_k']}"
                            for k in ("asm", "isa_opt")
                            if k in c["stages"]
                        ),
                    ]
                )
            )
    parts.append(
        " · ".join(
            link(f + ".json", f) for f in ["summary", "handoff", "alternatives", "frozen", "probe_requests"]
        )
    )
    parts.append(
        "<p>D 为 LDS 读，M 为 WMMA。连续区段至少切换两次计作穿插。对照列分别切换缓存层（默认 GL2 改为 DRAM，DRAM 改为 GL2）或限制 VMEM 等待前序 LDS 开始服务，仅用于敏感性分析。空白表示无收敛结果。</p><table><tr><th>候选</th><th>阶段</th><th>排程</th><th>穿插片段</th><th>FLOP/sclk</th><th>sclk/K</th><th>切换缓存</th><th>顺序发射</th><th>源码</th></tr>"
    )
    for x in rank(items) + [x for x in items if x["sclk_per_k"] is None]:
        patterns = sorted({p for path in x.get("interleaving", {}).values() for p in path})
        values = x.get("sensitivities", {})
        parts.append(
            f"<tr><td>{x['symbol']}</td><td>{x['stage']}</td><td>{escape(x['family'])}</td><td>{escape(' '.join(patterns))}</td><td>{throughput(x)}</td><td>{cycles(x)}</td><td>{values.get('alternate_cache', '')}</td><td>{values.get('ordered_lds_dispatch', '')}</td><td>{link(x['source'], x['variant'][:12] + '.s')}</td></tr>"
        )
    (root / "index.html").write_text("".join(parts) + "</table></html>\n")
