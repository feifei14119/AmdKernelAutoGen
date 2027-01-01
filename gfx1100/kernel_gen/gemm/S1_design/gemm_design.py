#!/usr/bin/env python3
"""Rank gfx1100 GEMM designs from a hardware snapshot and describe the selected solutions."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import algorithm_input
import knowledge_review
from contract import ABI
from design_artifacts import publish_files
from design_trace import NULL_TRACE, SUFFIX, TraceLog, summary_destination
from gemm_costs import references
from gemm_pipeline import build_pipeline, frozen_digest, render_web, serialize
from gemm_strategies import (
    CATALOG,
    MODES,
    MULTI_AXES,
    PEAK_CORELOOPS,
    catalog_ranges,
    load_strategies,
    peak_axes,
    pipeline_ranges,
)
from gemm_types import BYTES, OP, Problem, divup, instruction_family, instruction_mnk
from hardware import PROFILE_PATH
from requirements import report as feedback
from requirements.audit import Snapshot
from requirements.collector import Scope
from scheduler import cli as auto_cli
from scheduler.coverage import description, resolve_axes


def implementation_notes(p, tile, m):
    bm, bn, bk = m["block_mnk"]
    steps = divup(p.k, bk)
    notes = {
        "grid": f"每组计算 C 的 {bm}×{bn} 块，工作组编号先递增 {'M' if tile.m_fast else 'N'}，每组完成全部 {steps} 个 K 步。",
        "wave": f"组内 {tile.waves_m}×{tile.waves_n} 个 wave，wave 编号先递增 N。每个 lane 持有 {m['outputs_per_lane']} 个 C 累加值。",
        "edge": "全部为整块。" if m["full_tiles"] else "A/B 的 M、N、K 边缘越界补零，仅写回合法 C 元素。",
    }
    notes["k_order"] = (
        f"相邻 WG 的起始 K 步错开 {tile.stagger} 步，按 {steps} 步循环。"
        if tile.stagger
        else "从第一个 K 步顺序累加。"
    )
    return notes


def assemble_plan(summary, rows, profile, peak, *, shared=False):
    spec = rows[0]["problem"]
    p = Problem(*(spec[k] for k in ("m", "n", "k", "dtype", "layout")), tuple(spec["padding"]))
    if peak and "transfer_pressure" in rows[0]["model"]["coreloop"]["bound"]:
        from scheduler.pressure_floor import diagnose
        floor = diagnose(rows[0]["frozen_ir"], p, profile, shared=shared)
        if floor:
            summary = dict(summary, pressure_floor=floor)
    return dict(
        summary,
        schema_version=2,
        plan_version=3,
        target="gfx1100",
        wave_size=32,
        problem=rows[0]["problem"],
        output_type=algorithm_input.gemm.ACCUMULATOR[p.dtype],
        abi=ABI,
        profile=profile,
        profile_sha256=frozen_digest(profile),
        model_reference=references(p, profile),
        strategy="peek-perf" if peak else "all",
        design_order=[r["symbol"] for r in rows],
        candidates=rows,
        lane_mapping=(
            "每个 wave 的 32 个 lane 排成 4×8，每 lane 按行距 4、列距 8 累加标量 C。"
            if p.dtype == "fp32"
            else "每个 16×16 片段中 lane l 读取 A 第 l mod 16 行与 B 第 l mod 16 列，持有 C 第 l mod 16 列、第 2i + floor(l/16) 行的 8 个值。"
        ),
    )


def count_range(bounds):
    low, high = bounds
    return f"{low:,}" if low == high else f"{low:,}–{high:,}"


def space_values(rule, field):
    """Render one strategy-dictionary dimension; absent fields fall back to enumerator defaults."""
    values = rule.get(field)
    if values is None:
        return "—"
    return "、".join(map(str, values))


def peak_dimensions(rule, dtype, filters):
    """Show the same instruction-scaled axes as the enumerator."""
    grids, repeats, widths = peak_axes(rule, dtype, filters)
    m, n, k = instruction_mnk(dtype)

    def values(numbers):
        return "、".join(map(str, dict.fromkeys(numbers))) or "—"

    text = (
        f"每 TG 的 wave 数 {values(a * b for a, b in grids)}，共 {len(grids)} 种排列。"
        f"{instruction_family(dtype).upper()} 单条指令的 M×N×K 为 {m}×{n}×{k}，"
        f"WaveM 为 {values(a * m for a, _ in repeats)}，WaveN 为 {values(b * n for _, b in repeats)}，"
        f"共 {len(repeats)} 种重复组合。TileK 为 {values(widths)}。"
    )
    return text, values(widths)


def markdown_report(plan, plan_path, report_path, digest, pipeline_path=None, web_path=None):
    problem, query, profile = plan["problem"], plan["constraints"], plan["profile"]
    first = plan["candidates"][0]
    tile, model = first["tile"], first["model"]
    loop = model["coreloop"]
    clock, mem_clock = profile["clock_MHz"], profile["mem_clock_MHz"]
    peak = plan["model_reference"]
    peak_compute, peak_bw = peak["compute_Tops"], peak["dram_GBs"]
    layout = "、".join(
        f"{name} {'行主序' if axis == 'r' else '列主序'}" for name, axis in zip("ABC", problem["layout"])
    )
    mode = (
        f"最高性能（peek-perf），6×8 TG 反推 M/N，K = {PEAK_CORELOOPS} × coreloop K"
        if query["mode"] == "peek-perf"
        else "固定 M/N/K"
    )
    if query["mode"] == "peek-perf" and query["k"]:
        mode += f"，K 过滤 {query['k']}"
    if query["mode"] == "peek-perf" and query["mnk"]:
        mode += f"，MNK 过滤 {query['mnk']}"
    if query.get("implementation"):
        mode += "。实现约束 " + "，".join(f"{k}={v}" for k, v in query["implementation"].items())
    unit = "TOPS" if problem["dtype"] == "int8" else "TFLOP/s"
    buffers, operands = model["lds_buffers"], loop["operand_vgpr_sets"]
    copies = model.get("copy_slots", max(tile["panels_per_batch"], tile["prefetch"]) if buffers else 0)
    lds = {0: "旁路，0 个缓冲", 1: "单缓冲，1 个 TileK 槽"}.get(buffers, f"多缓冲，{buffers} 个 TileK 槽")
    vgpr = "多缓冲" if operands > 1 else "单缓冲"
    def synthesis_detail(ir):
        structure = ir["schedule"]["structure"]
        groups = "/".join(str(len(p)) for p in (structure["cells"],*structure.get("phases",())))
        sides = []
        for x, leads in zip("AB", structure["leads"]):
            r = ir["rings"].get(x)
            path = (
                f"LDS {r['lds']} 槽，copy {r['copy']} 槽，提前读/写 {r['load']}/{r['write']} 个 TileK"
                if r else "直读"
            )
            storage = f"逻辑深度 {ir['fragment_depths'][x]}"
            for side, size, order in ir.get("fragment_pools", ()):
                if x == side:
                    storage += f"，共享 {size} 个物理槽，片段顺序 {list(order)}"
            sides.append(f"{x} {path}，{storage}，提前 {list(leads)} 个 sub-K")
        return f"每个 sub-K 合成 {groups} 个计算组。" + "。".join(sides) + "。"

    ir = first["frozen_ir"]
    copy_note = f"，copy VGPR 每个操作数 {copies} 个槽"
    path_note = [
        f"VMEM 向 VGPR 提前预取 {tile['prefetch']} 个 TileK。",
        f"LDS {lds}。VGPR 中的 A/B 计算片段采用{vgpr}，共 {operands} 套。",
    ]
    if "rings" in ir:
        copy_note = f"，每线程 copy 最多占 {model['prefetch_vgpr']} 个 VGPR"
        path_note = [synthesis_detail(ir), first["implementation"]["lds"]]
    resources = model["resources"]
    dedicated = resources.get("vgpr_slot_allocation")
    slot_note = f"物理数据槽 {dedicated}，" if dedicated is not None else ""
    life = first.get("assessment", {}).get("lifetime")
    if life:
        slot_note += (f"稳态活跃峰值 {life['peak']}，最短提前 {life['min_lead']} 个操作，"
                      f"末用到复用最短 {life['min_gap']} 个操作，余量最多 {life['spare_fragments']} 个片段，")
    spill = model.get("spill_risk_vgpr", 0)
    spill_note = f"，超出上限 {spill} 个，有溢出风险" if spill else ""
    launch = model["launch"]
    bound = loop["bound"]
    path = bound["critical_path"]
    compute = loop["compute"]
    link = Path(os.path.relpath(plan_path, report_path.parent)).as_posix()
    exploration=profile.get("war_release")=="last_issue"
    lines = [
        "# GEMM 设计报告",
        "",
        "## 硬件目标",
        "",
        f"{profile['card']}，{profile['wgp']} WGP。GFX CLK {clock} MHz，MEM CLK {mem_clock} MHz。"
        f"{problem['dtype'].upper()} 理论峰值算力 {peak_compute:,.3f} {unit}，"
        f"显存理论带宽 {peak_bw:,.3f} GB/s。",
        "",
        "## 设计约束",
        "",
        f"{mode}。在 {plan['search_size']:,} 个可行候选中{plan['ranking']}。缓存假设为 {launch['cache']}。",
        "",
        *([f"稳态计算占比 {bound['math_fraction']:.2%}，未被计算覆盖的周期下界 "
           f"{bound['uncovered_cycles']:.2f} sclk。移除计算耗时后，搬运及同步的重叠周期下界 "
           f"{bound['transfer_cycles']:.2f} sclk，搬运压力 {bound['transfer_pressure']:.2%}"
           "（除以计算周期，可超过 100%，不等于实际停顿比例）。", ""]
          if "transfer_pressure" in bound else []),
        "## 计算问题",
        "",
        f"M×N×K = **{problem['m']}×{problem['n']}×{problem['k']}**。A/B 为 {problem['dtype'].upper()}，"
        f"累加与 C 为 {plan['output_type'].upper()}。",
        "",
        f"{layout}。按 A/B/C 顺序，LD = {list(problem['ld'])}，padding = {list(problem['padding'])}（元素）。",
        "",
        "## 策略",
        "",
        f"- 排程 `{tile['pipeline']}`{copy_note}。",
        f"- TG tile M×N×TileK = **{'×'.join(map(str, model['block_mnk']))}**，每 TG {model['waves']} 个 wave"
        f"（M×N 为 {tile['waves_m']}×{tile['waves_n']}）。",
        f"- 每轮消费 {tile['panels_per_batch']} 个 TileK，沿 K 推进 {loop['coreloop_k']}。"
        f"{path_note[0]}",
        f"- {path_note[1]}",
        f"- 计算指令 `{model['instruction']}`。",
        "",
        *knowledge_review.report(plan),
        "## 资源分析",
        "",
        "| 指标 | 模型估算 |",
        "| --- | --- |",
        f"| VGPR / lane | 需要 {model['vgpr_est']} 个，寻址上限 {profile['vgpr_limit']} 个，"
        f"剩余 {resources['vgpr_remaining_per_lane']} 个{spill_note} |",
        f"| 每线程 VGPR 构成 | {slot_note}数据存活峰值 {resources['vgpr_data_peak']}，"
        f"临时寄存器预留 {resources['vgpr_temp_reserve']}，额外搬运地址预留 {resources['vgpr_address_reserve']} |",
        "| LDS / TG | 未使用 |"
        if resources["lds_remaining_per_tg_B"] is None
        else f"| LDS / TG | 分配 {model['lds_allocated_B'] / 1024:g} KiB，上限 {profile['lds_per_block'] / 1024:g} KiB，"
        f"剩余 {resources['lds_remaining_per_tg_B'] / 1024:g} KiB |",
        *(
            [
                f"| LDS / WGP | {profile['lds_per_wgp'] // 1024} KiB，按 {profile['lds_granule']} B 分配，"
                f"来源 {profile['sources'].get('lds_per_wgp', '基础值')} |"
            ]
            if buffers
            else []
        ),
        f"| LDS 存活峰值 / TG | {resources['lds_live_peak_B'] / 1024:g} KiB |",
        f"| 驻留 wave / SIMD | {count_range(resources['resident_waves_per_simd'])} |",
        f"| TG / WGP | 共分到 {count_range(resources['assigned_tgs_per_wgp'])} 个，"
        f"同时驻留 {count_range(resources['resident_tgs_per_wgp'])} 个，资源上限 {model['resident_blocks_per_wgp_est']} 个 |",
        f"| TG 总数 | {model['grid_mn'][0]} × {model['grid_mn'][1]} = {model['grid']:,} |",
        f"| TG 轮数 / WGP | {count_range(resources['tg_rounds_per_wgp'])} 轮 |",
        "",
        "按 TG 在 WGP 间、wave 在 SIMD 间均匀分派估算。轮数为一次 kernel launch 中，"
        "每个 WGP 分到的 TG 数除以其同时驻留上限，向上取整。",
        "",
        "## 性能分析",
        "",
        f"稳态主循环每轮 **{loop['us']:.4f} µs，{loop['rate_Tops']:.3f} {unit}**。"
        "不计派发、首填和写回。短 K 可能无法达到稳态。",
        "",
        f"单轮资源下界 {loop['bound']['resource']:.2f}，循环依赖下界 {loop['bound']['recurrence']:.2f}，"
        f"窗口容量额外约束 {loop['bound']['window_gap']:.2f}，最终下界 {loop['cycles']:.2f} sclk。"
        "所有上界依赖快照和宏观模型假设，不能保证实测可达。",
        "",
        "关键依赖链 "
        + " → ".join(f"`{name}[{q},{sub}]`" for name, q, sub in path["nodes"])
        + f"。{path['latency']:.2f} sclk 跨 {path['distance']} 个分析周期，"
        f"每周期 {bound['period_tiles']} 个 TileK。按资源目标，该链缺口 {path['deficit_at_resource']:.2f} sclk。",
        "",
        f"最小 VMEM 余量 {bound['vmem_margin']:.2f} sclk。以下按最终周期列出每笔搬运的单项极值，不能将余量相加。",
        "",
        "| 搬运 | 最早启动 | 最晚启动 | 完成所需 | 消费截止 | 余量（sclk） |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
        *(
            f"| {w['id'][0]}[{w['id'][1]},{w['id'][2]}] | {w['earliest']:.2f} | {w['latest']:.2f} | "
            f"{w['ready_after']:.2f} | {w['deadline']:.2f} | {w['margin']:.2f} |"
            for w in bound["windows"]
            if "margin" in w
        ),
        "",
        f"一轮稳态 coreloop，{loop['active_tgs']} 个活跃 WGP 各推进一个 TG。",
        "",
        "| 操作与范围 | 指令数或数据量 | 时钟域 | 服务周期 | 服务时间（ns） |",
        "| --- | ---: | --- | ---: | ---: |",
        f"| 计算 / wave | {compute['instructions']} 条 | GFX | {compute['cycles']:,.1f} | {compute['ns']:,.1f} |",
    ]
    for name, field in (
        ("读 LDS / wave", "lds_wave"),
        ("写 LDS / TG", "lds_write_tg"),
        ("读 L1（GL1）/ TG", "gl1_tg"),
        ("读 L2（GL2）/ 全部活跃 WGP", "gl2_chip"),
        ("读显存 / 全部活跃 WGP", "dram_chip"),
    ):
        item = loop[field]
        domain, cycles = ("MEM", item["mem_cycles"]) if field == "dram_chip" else ("GFX", item["cycles"])
        lines.append(f"| {name} | {item['bytes']:,.0f} B | {domain} | {cycles:,.1f} | {item['ns']:,.1f} |")
    limit = loop["service_limit"]
    lines += [
        "",
        f"**瓶颈为{loop['bottleneck']}。** 单项服务需求最高的是{limit}"
        f"（{loop['service_cycles'][limit]:,.1f} 个 GFX 周期）。",
        "",
        "| 单轮指标 | 模型上界 | 硬件理论峰值 | 占峰值 |",
        "| --- | ---: | ---: | ---: |",
        f"| {problem['dtype'].upper()} 算力 | {loop['rate_Tops']:.2f} {unit} | {peak_compute:.3f} {unit} | "
        f"{100 * loop['rate_Tops'] / peak_compute:.1f}% |",
        f"| 显存读带宽（按整轮时间） | {loop['dram_read_GBs']:.2f} GB/s | {peak_bw:.3f} GB/s | "
        f"{100 * loop['dram_read_GBs'] / peak_bw:.1f}% |",
        "",
    ]
    lines += [f"[实施 plan](<{link}>) · SHA-256 `{digest}`", ""]
    selection = plan["validation"]
    lines.extend(
        [
            "## Design 探索代表" if exploration else "## HIP / ASM 验证队列",
            "",
            "按覆盖分组各取一个已评分的最优候选，组间分数可以不同。"
            if selection["policy"] == "group_winners"
            else f"仅从全局名义并列第一的 {selection['nominal_ties']} 项中选择代表和布局对照，共交接 {len(plan['validation_order'])} 项。"
            if plan.get("automatic", {}).get("coverage", {}).get("peak_only")
            else "按 wave 数、路径、合成与原始、方形与矩形、统一与混合深度取组内最优。剩余方案可从归档提取。" if exploration and selection["policy"]=="portfolio"
            else "按路径、方形与矩形、槽数、片段深度和延迟读取分组，按设计排名选择组内代表。允许不同模型排名。"
            if selection["policy"] == "portfolio"
            else "从冻结归档提取一个候选。" if selection["policy"] == "extracted"
            else f"名义并列第一 {selection['nominal_ties']} 个，申请 {selection['requested']} 个，实际交接 {len(plan['validation_order'])} 个。",
        ]
    )
    floor = plan.get("pressure_floor")
    if floor and floor["waves"] == first["frozen_ir"]["waves_per_tg"]:
        values = "、".join(f"{path or '直读'} {item['pressure']:.4%}"
                            for path, item in sorted(floor["paths"].items()))
        domain = ("允许单侧共享物理槽" if floor["assumptions"].startswith("one-staged-pool")
                  else "独立物理槽")
        diff = bound["transfer_pressure"] - floor["minimum"]
        lines.extend([
            f"同波数、同计算间隔、{domain}的放宽问题中，搬运压力下界为 {floor['minimum']:.4%}，"
            f"首选高出 {diff*100:.4f} 个百分点。各路径下界为 {values}。",
            "此处允许所有几何及更大的环，忽略缓存带宽、屏障、部分依赖和 LDS 容量。"
            "下界不保证可达，也不能推导实际硬件效率。", "",
        ])
        if continuous := floor.get("continuous_math"):
            lines.extend([
                f"若要求计算管线连续满发射，搬运压力下界为 {continuous['minimum']:.4%}。"
                f"单片最短 LDS 读取占用 {continuous['min_read_span']:.2f} 拍，计算发射间隔 {floor['gap']} 拍。"
                "若读取更慢，所有计算都需要同一个共享槽时，切换所有者必然打断连续发射。"
                "此约束仅用于满发射的必要条件分析。", "",
            ])
            if panel := continuous.get("separate_both_gl2"):
                lines.extend([
                    f"连续满发射且同时取消两种局部共享时，按现有整面板 copy 分配，"
                    f"仅 GL2 服务的压力下界为 {panel['minimum']:.4%}。"
                    "此值只与同一情景、相同计算间隔的满发射时间表比较，不能用于名义排名或实测预测。", "",
                ])
            if held := continuous.get("full_group_gl2"):
                lines.extend([
                    f"若操作组完整释放后方可覆盖源槽，同一对照的 GL2 压力下界为 {held['minimum']:.4%}。", "",
                ])
    for row in plan["candidates"][: len(plan["validation_order"])]:
        ir = row["frozen_ir"]
        depths = ir.get("fragment_depths", ir["fragment_sets"])
        detail = synthesis_detail(ir) if "rings" in ir else f"LDS `{ir['staged'] or '无'}`，片段深度 `{depths}`。"
        proof = row.get("assessment", {}).get("joint_service")
        note = ""
        if proof:
            note = ("。联合时间表已构造" if proof["status"] == "constructed"
                    else f"。未构造联合时间表，受阻于 {proof['stage']}")
        if axis := ir.get("lds_pair_axis"):
            note += f"。奇数 wave 交换 {axis} 相邻片段并复原写回，多用 {ir['block_mnk'][2] // 8} 个读地址 VGPR"
        elif reason := row.get("assessment", {}).get("wave_pair_lds"):
            note += f"。未应用 LDS 配对（{reason}）"
        if packed := ir.get("pre_shuffle"):
            note += f"。{packed} 按 [K/TileK, M或N, TileK] 紧凑预排布，打包耗时不计入主循环"
        if wb := ir.get("writeback"):
            if wb.get("n_permutation"):
                site = "全局搬入 LDS 前" if wb.get("b_permute_at") == "global_copy" else "片段消费时"
                note += f"。B {site} P(n)=(n>>1)+8*(n&1)，WMMA(B,A)，每 lane 以两个 B128 发布连续八列"
            ring = wb.get("pipeline", {})
            note += (f"。输入 LDS 释放后，{wb['scratch_B']} B 暂存区分给各 wave，"
                     f"每 wave 经 {ring.get('stripes', wb['passes'])} 批转排并按 {wb['width_B']} B 写回 C。")
            if "layout" in wb:
                note += f"{wb['layout']} 布局，物理容量 {wb['fragments_per_pass']} 片，流水槽数 {ring.get('slots', 0)}"
                for route in row["assessment"].get("product_space", {}).get("outputs", []):
                    if all(route.get(k) == wb[k] for k in ("layout", "width_B", "fragments_per_pass")):
                        for choice in route.get("store_pipelines", []):
                            note += (f"。写回流水 {choice['slots']} 槽 × {choice['batch']} 片，"
                                     f"填充/稳态/排空 {choice['fill']}/{choice['steady']}/{choice['drain']} 拍，"
                                     f"末批 {choice['tail']} 片，预计 {choice['estimate']:.1f} SCLK（仅设计）")
        if interval := row["assessment"].get("kernel_interval"):
            note += (f"。整卡设备周期约 {interval['estimate']:.1f}，经验区间 "
                     f"[{interval['lower']:.1f}, {interval['upper']:.1f}]，不含派发")
        if distance := ir.get("inst_prefetch_distance"):
            note += f"。ASM 指令预取前瞻 {distance} 行"
        rotation = row.get("assessment", {}).get("rotation_tiles")
        if rotation:
            note += f"。物理轮换周期 {rotation} TileK，问题共 {ir['tiles']} TileK"
            if rotation >= ir["tiles"]:
                note += "，完整展开时须核对循环回跳和末轮处理"
        from scheduler.locality import CASES
        for case, label in CASES.items():
            local = row.get("assessment", {}).get(case)
            if local:
                note += (f"。「{label}」假设下搬运压力 {local['pressure']:.2%}，"
                         f"上界 {local['rate_Tops']:.3f} TOP/s，"
                         + ("原周期保守构造成功" if local["service"]["status"] == "constructed"
                            else "原周期未获保守构造"))
        common = row.get("assessment", {}).get("common_calendar")
        if common and common["status"] == "constructed":
            names = [CASES.get(name, "名义") for name in common["sources"]]
            note += "。可在所有对照中保持同一份宏观时间表，来源为" + "、".join(names)
        elif common:
            note += "。未验证跨情景通用时间表"
        control = row.get("assessment", {}).get("control_calendar")
        if control:
            note += "。计入地址基址复用和逐 TileK 循环控制后，" + (
                "四情景同表可构造" if control["status"] == "constructed"
                else f"未获四情景同表（{control['stage']}）")
            if control.get("address_order"):
                note += f"，基址组顺序 `{control['address_order']}`"
            if control.get("attempts"):
                note += "，各顺序受阻阶段 " + "、".join(
                    f"`{order}` {stage}" for order, stage in control["attempts"].items()
                )
            counters = control.get("counter_calendar")
            if counters:
                original = counters["original"]
                note += (f"。原表 LDS 全排空冲突 {original['lds']['drain_conflicts']}"
                         f"/{original['lds']['waits']}，VMEM 前缀冲突 "
                         f"{original['vmem']['prefix_conflicts']}/{original['vmem']['waits']}")
                if counters["status"] == "constructed":
                    final = counters["final"]
                    note += (f"。四情景同表通过等待检查 `{counters['method']}`，"
                             f"LDS 全排空 {final['lds']['waits']} 次，"
                             f"VMEM 未完成整组后缀峰值 {final['vmem']['grouped_suffix']} 条/波（模型估计）")
                    if counters.get("masks", {}).get("partial"):
                        note += "。部分 wave 搬运按保证发出的完整请求核对了共用等待值"
                else:
                    note += "。未构造兼容计数等待的时间表"
                    for failure in counters.get("attempts", {}).values():
                        if isinstance(failure, dict) and failure.get("reason") == "partial_panel":
                            point = failure["example"]
                            note += (f"，部分 wave 在 {point['wait']} 所需下限 {point['minimum']}"
                                     f" 超过可保证的上限 {point['maximum']}")
                            break
        stress = row.get("assessment", {}).get("service_stress")
        if stress:
            note += f"。假设读带宽下调、延迟与屏障上调 {profile['service_stress']:.2%}"
            if stress["status"] == "constructed":
                note += "，同一计数表通过原始和扰动端各四种流量核验"
            else:
                note += f"，未构造联合表（{stress['stage']}）"
        nominal = row.get("assessment", {}).get("nominal_control")
        if nominal:
            local_counters = nominal.get("counter_calendar", {})
            if local_counters.get("status") == "constructed":
                note += (f"。单独按名义流量通过基址与计数检查，顺序 `{nominal['address_order']}`，"
                         f"等待策略 `{local_counters['method']}`。此证明只覆盖名义情景")
            elif nominal["status"] == "constructed":
                note += "。名义控制可构造，未获得满足计数等待的时间表"
            else:
                note += f"。名义控制未构造，受阻于 {nominal['stage']}"
        conservative = row.get("assessment", {}).get("conservative_service")
        if conservative:
            if conservative.get("panel_policy"):
                note += f"。按完整向量包分组验证面板服务 `{conservative['panel_policy']}`"
            if conservative.get("control_policy"):
                note += "。保守对照计入等待发射与屏障期间的发射阻塞"
            note += ("。完整释放和按序服务可构造" if conservative["status"] == "constructed"
                     else f"。完整释放和按序服务未构造，受阻于 {conservative['stage']}")
            demands = conservative.get("demand_windows")
            if demands:
                name, tight = max(demands.items(), key=lambda item: item[1]["fraction"])
                kind = "全周期" if tight["start"] is None else f'从 {tight["start"]:.2f} 拍开始'
                note += (f"。按当前计算顺序，最紧搬运窗口为 {name}，{kind}，"
                         f'{tight["work"]:.2f}/{tight["span"]:.2f} 拍，占 {tight["fraction"]:.2%}')
            stress = conservative.get("sensitivity")
            if stress:
                tests = [kind + "/" + axis for kind, result in stress["operations"].items()
                         for axis, status in result.items() if axis.startswith("extra_") and status != "constructed"]
                note += f'。各类操作分别增加 {stress["quantum"]} 拍后重新构造'
                note += "，未解项 " + "、".join(tests) if tests else "，均可构造"
        window = row.get("assessment", {}).get("reuse_window", {}).get("last_issue")
        if window and window["margin"] < -1e-6:
            note += (f"。按 K 切片依次计算时，前 {window['prefix']} 个乘积的寄存器复用"
                     f"至少缺 {-window['margin']:.2f} 拍，需检查跨切片重叠")
        lines.append(f"- `{row['symbol']}`  {detail}{row['selection_reason']}{note}")
    lines.append("")
    if len(plan["candidates"]) > 1:
        pos = lines.index("## 计算问题")
        table = [
            "| 模型排名 | 候选 | MNK | TG tile | LDS 槽 / 片段深度（最大） | 排名吞吐 " + unit + " | 计算占比 | 搬运压力 |",
            "| ---: | --- | --- | --- | --- | ---: | ---: | ---: |",
        ]
        for row in plan["candidates"]:
            spec, cost = row["problem"], row["model"]
            shape = "×".join(str(spec[k]) for k in ("m", "n", "k"))
            tile_shape = "×".join(map(str, cost["block_mnk"]))
            metrics = cost["coreloop"]["bound"]
            ratios = (f"{metrics['math_fraction']:.2%} | {metrics['transfer_pressure']:.2%}"
                      if "transfer_pressure" in metrics else "— | —")
            table.append(
                f"| {row['model_rank']} | {row['symbol']} | {shape} | {tile_shape} | "
                f"{cost['lds_buffers']} / {cost['operand_vgpr_sets']} | {row['score_Tops']:.2f} | {ratios} |"
            )
        lines[pos:pos] = table + [""]
    if exploration:
        notes=["## 独立 Design 探索","",
               "合成分组的性能为设计上界。WAR 取末条源操作发射结束的乐观下界，完整计算占用和 RAW 仍保留。真机必须独立验证等待与寄存器释放。",""]
        if resources["vgpr_remaining_per_lane"] == 0:
            notes.extend(["**首选方案的 VGPR 估算没有余量。** 地址计算或等待处理增加临时寄存器时可能无法分配，实施前请同时检查相同吞吐下有寄存器余量的方案。",""])
        cov=plan.get("automatic",{}).get("coverage",{})
        if cov.get("synthesis_paths"):
            notes.extend([f"本次评估 {cov['attempts']} 个结构。去重后生成 {cov['derived']} 个派生方案，"
                          f"初筛淘汰 {cov.get('derived_rejected',0)} 个，预算暂缓 {cov['derived_deferred']} 个，"
                          f"实际评估 {cov['derived_pool']} 个，其中 {cov['derived_legal']} 个合法。"
                          f"其中共享片段槽提案 {cov.get('streamed_proposals', 0)} 个，"
                          f"评估 {cov.get('streamed_pool', 0)} 个，合法 {cov.get('streamed_legal', 0)} 个。"
                          "下表只统计已评分方案，未生成组合未计入暂缓数。","",
                          "| wave | LDS 侧 | 全部 | 合成 | 合成 TileK | 非对称环 | 提前量不等 | 跨块换组 | 共享槽 | 最优合成 ID |",
                          "|---:|---|---:|---:|---|---:|---:|---:|---:|---|"])
            for row in cov["synthesis_paths"]:
                notes.append(f"| {row['waves']} | {row['path'] or '直读'} | {row['total']} | {row['derived']} | {row['tile_k']} | {row['asymmetric']} | {row['unequal_leads']} | {row['rotating']} | {row.get('streamed',0)} | {row['best'] or '—'} |")
            notes.append("")
        lines[2:2]=notes
    lines[2:2] = algorithm_input.report(plan)
    if pipeline_path is not None and web_path is not None:
        pipeline_link = Path(os.path.relpath(pipeline_path, report_path.parent)).as_posix()
        web_link = Path(os.path.relpath(web_path, report_path.parent)).as_posix()
        lines[-1:] = ["", f"[流水步骤 JSON](<{pipeline_link}>) · [交互式流水图](<{web_link}>)", ""]
    return "\n".join(lines)


def log_destination(value, stem, report_path):
    """Resolve --log into a gzip JSONL path beside the report unless given explicitly."""
    if value == "auto":
        return (report_path.parent / f"{stem}{SUFFIX}").resolve()
    dest = Path(value)
    if dest.is_dir() or value.endswith(("/", os.sep)):
        dest = dest / f"{stem}{SUFFIX}"
    elif not str(dest).endswith(".gz"):
        dest = Path(str(dest) + SUFFIX)
    return dest.resolve()


def main():
    if sys.argv[1:2] == ["extract"]:
        return auto_cli.extract_cli(sys.argv[2:])
    manifest = knowledge_review.prepare()
    controls = manifest["controls"]
    parser = argparse.ArgumentParser(
        allow_abbrev=False,
        description="离线搜索 gfx1100 GEMM 排程并生成 plan 和报告",
        epilog="提取归档候选用 gemm_design.py extract PLAN ID NEW_PLAN",
    )
    parser.add_argument("dimensions", type=int, nargs="*", metavar="DIM", help="固定 M N K，也可使用 --mnk")
    parser.add_argument("--mode", choices=MODES, default="fixed")
    parser.add_argument("--objective", choices=("steady", "kernel"), default="steady",
                        help="steady（默认）优先主循环吞吐，kernel 优先整核速度，仅用于固定 MNK")
    parser.add_argument(
        "--cache", choices=("dram", "mall", "gl2"), default="dram", help="A/B 请求的最远读取层级"
    )
    parser.add_argument("--diverse", action="store_true", help="Top-K 优先选择不同流水和 wave 几何")
    parser.add_argument("--mnk", nargs=3, type=int, metavar=("M", "N", "K"))
    parser.add_argument("--k", nargs="+", type=int, help="过滤反推得到的 K（20 × coreloop_k）")
    parser.add_argument("--dtype", choices=BYTES)
    parser.add_argument("--layout", help="A/B/C 各一位 r 或 c")
    parser.add_argument("--pad", nargs=3, type=int, metavar=("A", "B", "C"))
    parser.add_argument("--strategies", "--search-space", type=Path, default=CATALOG, help="策略字典 JSON")
    parser.add_argument("--list-strategies", action="store_true", help="列出字典中的所有策略")
    numeric = (
        "stagger",
        "tile_m",
        "tile_n",
        "tile_k",
        "lds_buffers",
        "vgpr_buffers",
        "tiles_per_round",
        "prefetch_tiles",
        "waves_per_tg",
        "waves_m",
        "waves_n",
        "wave_m",
        "wave_n",
    )
    impl = parser.add_argument_group("可选实现约束，未指定的维度由策略搜索")
    for field in numeric:
        help_text = (
            "每轮主循环消费的 TileK 数，每轮 K 步长 = TileK × 此值" if field == "tiles_per_round" else None
        )
        impl.add_argument(
            "--" + field.replace("_", "-"),
            type=int,
            nargs="+" if field in MULTI_AXES else None,
            help=((help_text or "") + " 可给多个值，覆盖字典中的同名轴")
            if field in MULTI_AXES
            else help_text,
        )
    impl.add_argument("--data-path", choices=("lds", "direct"))
    opcodes = {op.split()[0]: dtype for dtype, op in OP.items()}
    impl.add_argument("--instruction", choices=opcodes)
    parser.add_argument("--candidates", "--trials", "--top-k", help="入选个数或 all，默认 8")
    parser.add_argument("--top", type=int, default=3, help="终端显示候选数")
    parser.add_argument("--profile", type=Path, default=PROFILE_PATH, help="只读硬件快照")
    parser.add_argument("--service-stress", type=float, default=0.05,
                        help="峰值合成读带宽下调、完成延迟和屏障开销上调的假设比例，0 关闭")
    parser.add_argument("--portfolio",action="store_true",help="按路径、槽数、片段深度和延迟读取覆盖可验证结构")
    parser.add_argument("--materialize-seeds", action="store_true",
                        help="评分前用统一片段 IR 表达未分区种子，和分区方案共同交接")
    parser.add_argument("--wave-range", type=int, nargs=2, metavar=("MIN", "MAX"),
                        help="FP16 峰值 Product，逐波数覆盖后加深吞吐领先组的搜索")
    parser.add_argument("--pre-shuffle", action="store_true",
                        help="保留原布局并追加 A、B、AB 的 TileK 预排布对照")
    parser.add_argument("--wave-pair-lds", action="store_true",
                        help="可行时让奇数 wave 交换 LDS 侧相邻片段，并恢复逻辑写回坐标")
    parser.add_argument("--n-permutation", type=int, choices=[16],
                        help="转置 WMMA，B 按 16 列置换，FP32 全 B128 发布与写回")
    parser.add_argument("--inst-prefetch-distance", type=int, choices=controls["inst_prefetch_distance"],
                        help="Product ASM 的指令预取前瞻行数，省略时比较硬件默认与全部合法档位")
    parser.add_argument("--products-only", action="store_true",help="只交接合成代表，完整评估仍进入归档")
    parser.add_argument("--representatives", type=int, help="从所有名义第一的候选中选至多 N 个代表进入验证")
    parser.add_argument("--json", "--plan", dest="plan_path", type=Path)
    parser.add_argument("--report", type=Path, help="输出 Markdown 设计报告")
    parser.add_argument("--check-profile", action="store_true", help="仅检查匹配结构的标定需求，不评分")
    parser.add_argument(
        "--log",
        nargs="?",
        const="auto",
        metavar="PATH",
        help="保存全量决策日志（gzip JSONL）；不带路径时写入报告所在目录，默认不保存",
    )
    parser.add_argument("--pipeline-probes", type=int, metavar="N",
                        help="内置 FP16 探索字典各轴的额外探测层数，默认 1，0 仅搜索原字典")
    auto_cli.add_options(parser)
    args = parser.parse_args()
    if args.mode == "peek-perf" and args.objective == "kernel":
        parser.error("峰值模式只允许稳态主循环优先")
    if args.wave_range:
        low, high = args.wave_range
        if not 1 <= low <= high <= 16 or args.waves_per_tg or args.coverage:
            parser.error("--wave-range 需为 1..16 的闭区间，与 --waves-per-tg 和 --coverage 互斥")
        args.waves_per_tg = list(range(low, high + 1))
    if (args.wave_range or args.pre_shuffle) and not args.materialize_seeds:
        parser.error("--wave-range / --pre-shuffle require --materialize-seeds")
    if args.pre_shuffle and args.layout not in (None, "rcr"):
        parser.error("--pre-shuffle requires FP16 RCR")
    if (args.wave_pair_lds or args.inst_prefetch_distance) and not args.materialize_seeds:
        parser.error("--wave-pair-lds / --inst-prefetch-distance require --materialize-seeds")
    # Full-width output is intrinsic to new FP16 Peek Perf portfolios.
    if args.mode == "peek-perf" and args.materialize_seeds:
        args.n_permutation = 16
    if args.n_permutation and not args.materialize_seeds:
        parser.error("--n-permutation requires --materialize-seeds")
    if args.materialize_seeds and not (
        args.synthesize and args.portfolio and not args.products_only
        and (args.dtype or opcodes.get(args.instruction, "fp16")) == "fp16"
    ):
        parser.error("--materialize-seeds requires FP16 --synthesize --portfolio without --products-only")
    if args.products_only and not (args.synthesize and args.portfolio):
        parser.error("--products-only requires --synthesize --portfolio")
    if args.synthesize < 0 or args.synthesis_space and not args.synthesize:
        parser.error("--synthesis-space 需要正数 --synthesize")
    synthesis_space=None
    if args.synthesize:
        from scheduler.synthesis import DEFAULT_SPACE,load_space
        args.synthesis_space=args.synthesis_space or DEFAULT_SPACE
        try:
            synthesis_space=load_space(args.synthesis_space)
        except (ValueError,OSError) as exc:
            parser.error(str(exc))
    if args.synthesize or args.mode == "peek-perf" and args.portfolio:
        args.sweep = True
    budget, more_filters = auto_cli.configure(parser, args)
    overrides = {}
    for key in MULTI_AXES:
        values = getattr(args, key)
        if values:
            overrides[key] = list(dict.fromkeys(values))
            # Scalar filters remain available to existing plan readers.
            setattr(args, key, values[0] if len(overrides[key]) == 1 else None)
    if args.portfolio:
        if args.group_winners or args.representatives is not None or args.candidates or args.diverse:
            parser.error("--portfolio 与其他候选选择策略互斥")
        if args.strategies == CATALOG and args.mode == "peek-perf":
            args.strategies = CATALOG.with_name("exploration.json" if args.synthesize and args.mode=="peek-perf" else "portfolio.json")
    explore = (args.mode == "peek-perf" and args.strategies.resolve() == CATALOG.with_name("exploration.json")
               and (args.dtype or opcodes.get(args.instruction, "fp16")) == "fp16")
    if args.pipeline_probes is None:
        args.pipeline_probes = int(explore)
    if args.pipeline_probes < 0 or (args.pipeline_probes and not explore):
        parser.error("--pipeline-probes 需要内置 FP16 探索字典和非负预算")
    if explore:
        for key, value in (("bk", args.tile_k), ("stagger", args.stagger)):
            if value is not None:
                overrides[key] = [value]
    rules = load_strategies(
        args.strategies,
        overrides=overrides,
        dtype=args.dtype or opcodes.get(args.instruction, "fp16"),
    )
    snapshot = None
    if args.pipeline_probes:
        snapshot = Snapshot(args.profile.resolve())
        rules["peek-perf"] = pipeline_ranges(
            rules["peek-perf"], dict(snapshot.profile, cache_scenario=args.cache),
            overrides, args.pipeline_probes,
        )
    if args.group_winners and (args.representatives or args.candidates or args.diverse or args.check_profile):
        parser.error("--group-winners 与其他选择方式和 --check-profile 互斥")
    if args.representatives is not None and (
        args.representatives < 1 or args.candidates or args.diverse or args.check_profile
    ):
        parser.error("--representatives 要求正整数，不能与 --candidates / --diverse / --check-profile 同用")
    if args.list_strategies:
        listing = {k: getattr(args, k) for k in numeric if getattr(args, k) is not None}
        for name, preset in rules.items():
            print(f"{name}  mode={preset['mode']}")
            seen_dimensions = set()
            for rule in catalog_ranges(preset):
                if rule["mode"] == "peek-perf":
                    text, _ = peak_dimensions(
                        rule, args.dtype or opcodes.get(args.instruction, "fp16"), listing
                    )
                    if text not in seen_dimensions:
                        print("  " + text)
                        seen_dimensions.add(text)
                constraint = "  one_wg" if rule.get("one_wg") else ""
                print(
                    f"  waves_per_tg={rule.get('waves_per_tg', '按 wave_grid')}  VGPR={rule.get('vgpr_buffers', '自动')}"
                    f"  tiles_per_round={rule.get('tiles_per_round', [1])}  LDS={rule['lds_buffers']}  路径={rule.get('paths', ['AB', 'A', 'B', ''])}"
                    f"  预取={space_values(rule, 'prefetch_tiles')} 错峰={rule.get('stagger', '自动')}{constraint}"
                )
        return
    selected = {name: rule for name, rule in rules.items() if rule["mode"] == args.mode}
    if not selected:
        parser.error(f"策略字典中没有适用于 {args.mode} 模式的条目")
    coverage_axes = resolve_axes(selected, args.coverage, args.group_winners)
    if args.dimensions and args.mnk:
        parser.error("M N K 与 --mnk 只能指定一次")
    mnk = args.dimensions or args.mnk
    fixed = args.mode == "fixed"
    if (mnk and len(mnk) != 3) or (fixed and (not mnk or args.k)):
        parser.error("固定模式使用 M N K 或 --mnk M N K，--k 供反推模式使用")
    if mnk and args.k and set(args.k) != {mnk[2]}:
        parser.error("--mnk 中的 K 与 --k 不一致")
    ks = [mnk[2]] if mnk else sorted(set(args.k or []))
    if any(v < 1 or v > 2**31 - 1 for v in (mnk or []) + ks):
        parser.error("M/N/K 须为有符号 32 位正整数")
    layout = args.layout or ("rrr" if fixed else "rcr")
    padding = tuple(args.pad or (0, 0, 0))
    if not re.fullmatch("[rc]{3}", layout) or min(padding) < 0:
        parser.error("layout 需为三个 r/c，padding 非负")
    args.dtype = args.dtype or opcodes.get(args.instruction, "fp16")
    if args.instruction and args.dtype != opcodes[args.instruction]:
        parser.error("计算指令与输入 dtype 不匹配")
    algorithm = algorithm_input.prepare(args.dtype)
    filters = {
        k: getattr(args, k) for k in (*numeric, "data_path", "instruction") if getattr(args, k) is not None
    }
    for key in numeric:
        if key in filters and filters[key] < (
            0 if key in ("stagger", "lds_buffers", "prefetch_tiles") else 1
        ):
            parser.error(f"{key} 数值越界")
    count = args.candidates or str(args.representatives or 8)
    filters.update(more_filters)
    if count != "all" and (not count.isdecimal() or int(count) < 1):
        parser.error("candidates 需为正整数或 all")
    if args.top < 1:
        parser.error("top 须为正整数")
    problem = Problem(*mnk, args.dtype, layout, padding) if fixed else None
    if problem and (max(problem.ld) > 2**31 - 1 or problem.allocation_bytes > 2**63 - 1):
        parser.error("LD 或分配大小超出支持范围")
    source = args.profile.resolve()
    here = Path(__file__).resolve().parent
    snapshot = snapshot or Snapshot(source)
    profile = dict(snapshot.profile, cache_scenario=args.cache, bound_revision=3, kernel_model="phase-interval-v1")
    if args.synthesize:
        profile["war_release"]="last_issue"
        from scheduler.locality import CASES, SERVICE_CONTRACT
        profile["service_contract"] = SERVICE_CONTRACT
        from scheduler.control_envelope import POLICY
        profile["control_envelope"] = POLICY
        from scheduler.counter_calendar import POLICY as COUNTER_POLICY
        profile["counter_envelope"] = COUNTER_POLICY
        from scheduler.cadence import POLICY as CADENCE_POLICY
        profile["math_cadence"] = CADENCE_POLICY
        profile["independent_control"] = True
        profile["nominal_control"] = True
        if not 0 <= args.service_stress < 1:
            parser.error("--service-stress 要求 0 ≤ 比例 < 1")
        profile["service_stress"] = args.service_stress
        from scheduler.counter_masks import POLICY as MASK_POLICY
        profile["mask_policy"] = MASK_POLICY
        from operand_profile import STORE_POLICY, GLOBAL_POLICY
        profile["store_addressing"] = STORE_POLICY
        profile["global_addressing"] = GLOBAL_POLICY
        profile["locality_cases"] = list(CASES)
    if args.mode == "peek-perf":
        profile["transfer_objective"] = True
        profile["transfer_phase_policy"] = "equal-tile-issue-v1"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    check_report = args.report or (
        args.plan_path.with_suffix(".md") if args.plan_path else here / "out" / f"{args.mode}-{stamp}.md"
    )
    inputs = {source, PROFILE_PATH.resolve(), args.strategies.resolve(), CATALOG.resolve()}
    inputs.update(knowledge_review.ROOT / name for name in (*manifest["sources"], "strategies.json"))
    if args.synthesis_space: inputs.add(args.synthesis_space.resolve())
    from scheduler import artifacts
    from scheduler.scenarios import DEFAULT
    from scheduler.search import search as auto_search

    if args.scenarios:
        inputs.add(args.scenarios.resolve())
        scenarios, origin = json.loads(args.scenarios.read_text()), str(args.scenarios)
    elif "sensitivity_scenarios" in profile:
        scenarios, origin = profile["sensitivity_scenarios"], "profile.sensitivity_scenarios"
    else:
        scenarios, origin = DEFAULT, "assumed_latency_0.9_1.1"
    if not isinstance(scenarios, dict):
        snapshot.fail("sensitivity_scenarios", "场景必须是对象")
        scenarios = {}
    query = dict(
        ks=ks,
        mnk=mnk,
        filters=filters,
        objective=args.objective,
        diverse=args.diverse,
        dtype=args.dtype,
        layout=layout if fixed else args.layout,
        padding=padding if fixed else args.pad,
    )
    scope = Scope(
        snapshot,
        dict(
            query,
            mode=args.mode,
            cache=args.cache,
            scenarios=scenarios,
            scheduler="auto",
            strategies=str(args.strategies),
            overrides=overrides,
            coverage_axes=coverage_axes,
        ),
        args.check_profile,
    )
    trace = TraceLog() if args.log is not None and not args.check_profile else NULL_TRACE
    log_path = None
    finalized = False
    index = frozen = None
    try:
        try:
            result = auto_search(
                selected,
                problem,
                profile,
                count,
                budget=budget, synthesize=args.synthesize,synthesis_space=synthesis_space,
                portfolio=args.portfolio, products_only=args.products_only,
                materialize_seeds=args.materialize_seeds,
                wave_range=args.wave_range,
                knowledge_controls=controls,
                pre_shuffle=args.pre_shuffle,
                wave_pair_lds=args.wave_pair_lds, n_permutation=args.n_permutation,
                inst_prefetch_distance=args.inst_prefetch_distance,
                representatives=args.representatives,
                group_winners=args.group_winners,
                coverage_axes=coverage_axes,
                scenarios=scenarios,
                trace=trace,
                describe=implementation_notes,
                scope=scope,
                **query,
            )
            if not args.check_profile:
                rows, summary, index, frozen = result
                plan = assemble_plan(
                    summary, rows, profile, not fixed,
                    shared=bool(synthesis_space and "streamed" in synthesis_space["allocations"]),
                )
                plan["algorithm"] = algorithm
                plan["automatic"]["algorithm_sha256"] = frozen_digest(algorithm)
                algorithm_input.validate(plan)
                plan["automatic"]["scenario_source"] = origin
        except ValueError as exc:
            feedback.publish(
                feedback.build(scope, error=str(exc)), check_report, [*inputs, args.plan_path, check_report]
            )
            raise
        if args.check_profile:
            data = feedback.build(scope)
            feedback.publish(data, check_report, [*inputs, args.plan_path, check_report])
            for group in data["search_groups"]:
                print(description(group)[0], group["status"], "结构数", group["structures"])
            if data["summary"]["status"] != "ok":
                raise ValueError("检查未通过，详见 probe_requests")
            return
        data = feedback.build(scope, plan, index, frozen)
        plan["profile_check"] = dict(data["summary"], sha256=snapshot.digest)
        plan["profile_source"] = str(source.relative_to(here) if source.is_relative_to(here) else source)
        plan["constraints"] = dict(
            mode=args.mode,
            dtype=args.dtype,
            layout=layout if fixed else args.layout,
            padding=padding if fixed else args.pad,
            mnk=mnk,
            k=ks,
            candidates=len(rows) if args.group_winners or args.portfolio else count,
            overrides=overrides,
            objective=plan["objective"],
            cache=args.cache,
            diverse=args.diverse,
        )
        if explore:
            plan["constraints"]["pipeline_probes"] = args.pipeline_probes
        if synthesis_space:
            plan["constraints"]["synthesis_space"]=synthesis_space
            if args.materialize_seeds: plan["constraints"]["materialize_seeds"] = True
            if args.products_only: plan["constraints"]["products_only"]=True
        if args.wave_range:
            plan["constraints"]["wave_range"] = args.wave_range
        if args.pre_shuffle:
            plan["constraints"]["pre_shuffle"] = True
        if args.n_permutation:
            plan["constraints"]["n_permutation"] = args.n_permutation
        if args.wave_pair_lds:
            plan["constraints"]["wave_pair_lds"] = True
        if args.inst_prefetch_distance:
            plan["constraints"]["inst_prefetch_distance"] = args.inst_prefetch_distance
        if filters:
            plan["constraints"]["implementation"] = filters
        if not fixed:
            plan["constraints"]["coreloop_iterations"] = PEAK_CORELOOPS
        knowledge_review.attach(plan, manifest)
        p = plan["problem"]
        stem = f"{args.mode}-{p['m']}x{p['n']}x{p['k']}-{stamp}"
        dest = args.plan_path or (
            args.report.with_suffix(".json") if args.report else here / "out" / f"{stem}.json"
        )
        report = args.report or dest.with_suffix(".md")
        pipeline_path = dest.with_suffix(".pipeline.json")
        web_path = report.with_suffix(".pipeline.html")
        extra = artifacts.prepare(plan, dest, index, frozen)
        detail, more = artifacts.report(plan, dest, report, index)
        extra.update(more)
        extra.update(feedback.files(data, report))
        probe_md = report.with_suffix(".probe_requests.md")
        probe_json = report.with_suffix(".probe_requests.json")
        plan["automatic"]["probe_requests_sha256"] = hashlib.sha256(extra[probe_json].encode()).hexdigest()
        detail += f"\n{feedback.headline(data)} [参数需求](<{probe_md.name}>) · [JSON](<{probe_json.name}>)\n"
        if data["summary"]["coverage_limited"]:
            detail += "部分组合因标定缺失而跳过，排名仅覆盖可估价的候选。\n"
        paths = (dest, report, pipeline_path, web_path, *extra)
        outputs = {path.resolve() for path in paths}
        if len(outputs) != len(paths) or outputs & inputs:
            parser.error("plan、report 与输入文件须使用不同路径")
        if any(path.is_dir() for path in paths):
            parser.error("plan 和 report 需要文件路径")
        log_path = log_destination(args.log, stem, report) if args.log is not None else None
        if log_path is not None:
            logs = {log_path, summary_destination(log_path)}
            if len(logs) != 2 or logs & (outputs | inputs):
                parser.error("日志或摘要不能覆盖输入文件、plan、report 或流水产物")
            if any(path.is_dir() for path in logs):
                parser.error("日志或摘要需要文件路径")
        payload = json.dumps(plan, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        digest = hashlib.sha256(payload.encode()).hexdigest()
        pipeline = serialize(build_pipeline(plan, digest))
        for candidate in plan["validation_order"][1:]:
            text = serialize(build_pipeline(plan, digest, candidate))
            for path, content in (
                (dest.with_suffix(f".{candidate}.pipeline.json"), text),
                (report.with_suffix(f".{candidate}.pipeline.html"), render_web(text)),
            ):
                if path.resolve() in outputs | inputs or (log_path and path.resolve() in logs):
                    parser.error("候选流水输出路径冲突")
                outputs.add(path.resolve())
                extra[path] = content
        markdown = markdown_report(plan, dest, report, digest, pipeline_path, web_path)
        publish_files(
            {
                dest: payload,
                pipeline_path: pipeline,
                report: markdown + detail,
                web_path: render_web(pipeline),
                **extra,
            }
        )
        summary = trace.finalize(log_path) if log_path is not None else None
        finalized = True
        print(f"{plan['ranking']}。可行 {plan['search_size']}，入选 {len(plan['candidates'])}。")
        for row in plan["candidates"][: args.top]:
            print(
                f"{row['symbol']}  {','.join(row['strategies'])}  {row['kernel_symbol']}  "
                f"{row['score_us']:.3f} µs  {row['selection_reason']}"
            )
        for group in plan["automatic"]["coverage"]["groups"]:
            axes, winner = description(group)
            print(
                axes, group["status"], "尝试", group["attempts"], "合法", group["legal"], "组内最佳", winner
            )
        print("验证队列", *plan["validation_order"])
        if len(plan["validation_order"]) < plan["validation"]["requested"]:
            print("名义并列第一数量不足，仅交接实际同分候选")
        print(feedback.headline(data), probe_md, probe_json, sep="\n")
        print(f"Plan  {dest}\nPipeline  {pipeline_path}\nReport  {report}\nWebUI  {web_path}")
        print(
            f"全部候选  {report.with_suffix('.candidates.html')}\n归档  {dest.with_suffix('.search.jsonl.gz')}"
        )
        if summary is not None:
            print(f"Log  {log_path}  ({summary['records']:,} 条记录，摘要 {summary['summary']})")
    finally:
        trace.close()
        if isinstance(trace, TraceLog) and not finalized and trace.path != log_path:
            trace.path.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"gemm design: {error}")
