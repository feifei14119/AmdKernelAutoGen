"""Join native verify, event timing and sampled ATT evidence without running the GPU."""

import json
import math
import re
import statistics
from pathlib import Path

from contract import load_candidate
from design_artifacts import publish_files


def check_identity(cand, data, step):
    for key in ("symbol", "kernel_symbol", "semantic_sha256", "plan_sha256", "problem", "output_type"):
        if data.get(key) != cand[key]:
            raise ValueError(f"{step} 的 {key} 与冻结候选不一致")
    if data.get("shape_overridden") is not False:
        raise ValueError("回归尺寸不能用于模型差异报告")
    if not re.fullmatch("[0-9a-f]{64}", data.get("code_object_sha256", "")):
        raise ValueError(f"{step} 缺少代码对象摘要")
    launch = {key: cand[key] for key in ("grid", "threads", "lds")}
    if step == "hip":
        if any(data.get(k) != v for k, v in launch.items()):
            raise ValueError("HIP launch 不一致")
    elif data.get("step") != step or data.get("launch") != launch:
        raise ValueError(f"{step} 步骤或 launch 不一致")
    if step in ("verify", "hip"):
        p = cand["problem"]
        v = data["verification"]
        padding = p["padding"][2] * (p["m"] if p["layout"][2] == "r" else p["n"])
        if (
            v.get("passed") is not True
            or v["verified_outputs"] != p["m"] * p["n"]
            or v["padding_elements"] != padding
            or (step == "verify" and v.get("mode") != "full")
        ):
            raise ValueError(f"{step} 需要完整输出和 padding 校验通过")


def analyze(cand, verify, bench, trace):
    for step, data in (("verify", verify), ("bench", bench), ("ttrace", trace)):
        check_identity(cand, data, step)
        for key in ("device", "compiled", "code_object_sha256"):
            if not data.get(key) or data[key] != bench[key]:
                raise ValueError(f"{step} 的 {key} 与 bench 不一致")
    m = cand["model"]
    p = cand["problem"]
    measured = bench["measured"]
    samples = measured["ms"]
    if (
        bench["model"] != m
        or len(samples) != measured["rounds"]
        or len(samples) < 2
        or measured["repeats"] < 1
        or any(not math.isfinite(x) or x <= 0 for x in samples)
    ):
        raise ValueError("模型或多轮样本无效")
    us = statistics.median(samples) * 1000
    rate = 2 * p["m"] * p["n"] * p["k"] / us / 1e6
    if not math.isclose(us, measured["median_us"]) or not math.isclose(rate, measured["rate_Tops"]):
        raise ValueError("样本中位数或有效吞吐与 bench 不符")
    att = trace["att"]
    if att["complete_waves"] < 1 or att["mean_wave_cycles"] <= 0:
        raise ValueError("缺少完整 ATT wave")
    compiled = bench["compiled"]
    if compiled["group_segment_fixed_size"] != m["lds_bytes"] or compiled["wavefront_size"] != 32:
        raise ValueError("代码对象的 LDS 或 wave 大小不匹配")
    hw = cand["profile"]
    props = bench["device_props"]
    loop = m["coreloop"]
    # Match the compiled allocation, not Design's speculative VGPR count.
    control = None
    if "lds_residency" in hw.get("sources", {}).get("lds_per_wgp", ""):
        rows = hw["calibration"]["captures"]["lds_residency"]["samples"]["rows"]
        for row in rows:
            if (row["waves"], row["static_B"], row["vgpr"]) == (
                m["waves"], m["lds_bytes"], compiled["vgpr_count"]
            ) and row["static_B"]:
                control = dict(
                    peak_tg_per_wgp=max(int(k) for hist in row["peak_histograms"] for k in hist),
                    hip_tg_per_mp=row["hip_tg_per_mp"],
                )
                break
    flags = []
    if m["resident_blocks_per_wgp_est"] != measured["hip_active_blocks_per_mp"]:
        flags.append(
            "模型驻留与 HIP occupancy 估计不同。结合分配粒度、实际 VGPR 与 grid 核查。"
            "HIP MP 的估计值不能直接用作 WGP 并发实测值。"
        )
    if (
        props["wgp"] != hw["wgp"]
        or props["gfx_clock_khz"] != hw["clock_MHz"] * 1000
        or props["mem_clock_khz"] != hw["mem_clock_MHz"] * 1000
    ):
        flags.append("设备属性与快照不同。核查设备和时钟，设备属性不代表运行中频率。")
    if rate > m["model_Tops"]:
        flags.append("实测超过整核模型上界。核查缓存、时钟、流量和标定假设。")
    if any(compiled[key] for key in ("vgpr_spill_count", "sgpr_spill_count", "private_segment_fixed_size")):
        flags.append("存在 spill 或 private segment，需对照 ISA 确认实际访存。")
    return dict(
        **{k: cand[k] for k in ("symbol", "kernel_symbol", "plan_sha256", "semantic_sha256", "problem")},
        code_object_sha256=bench["code_object_sha256"],
        device=bench["device"],
        device_props=props,
        launch=bench["launch"],
        compiled=compiled,
        measurement=measured,
        cache_check=bench.get("cache_check"),
        reference=dict(
            steady_cycles=loop["cycles"],
            steady_Tops=loop["rate_Tops"],
            model_us=m["model_us"],
            model_Tops=m["model_Tops"],
            device_us=m["device_us"],
            cache=m["launch"]["cache"],
            vgpr=m["vgpr_est"],
            lds_B=m["lds_bytes"],
            lds_per_wgp_B=hw.get("lds_per_wgp", "未使用"),
            resident_per_wgp=m["resident_blocks_per_wgp_est"],
            lds_residency_control=control,
            wgp=hw["wgp"],
        ),
        gap=dict(
            delta_us=us - m["model_us"], time_ratio=us / m["model_us"], attainment=rate / m["model_Tops"]
        ),
        att=att,
        verification=verify["verification"],
        flags=flags,
    )


def markdown(r):
    p, m, g, v, h, a = (r[k] for k in ("problem", "reference", "gap", "measurement", "compiled", "att"))
    unit = "TOPS" if p["dtype"] == "int8" else "TFLOP/s"
    lines = [
        f"# Design 与 ASM 差异 · {r['symbol']}",
        "",
        f"`{r['kernel_symbol']}` · {r['device']}",
        f"{p['m']}×{p['n']}×{p['k']} · {p['dtype']} {p['layout']} · LD {p['ld']} · {m['cache']} · 全量校验通过",
        "",
        f"Plan `{r['plan_sha256']}`  ",
        f"语义 `{r['semantic_sha256']}`  ",
        f"CO `{r['code_object_sha256']}`",
        "",
        "## 整核计时与模型",
        "",
        "|指标|Design|ASM|",
        "|---|---:|---:|",
        f"|整核时间下界 / 实测中位数 (µs)|{m['model_us']:.4f}|{v['median_us']:.4f}|",
        f"|整核吞吐 ({unit})|{m['model_Tops']:.3f}|{v['rate_Tops']:.3f}|",
        f"|VGPR|{m['vgpr']}|{h['vgpr_count']}|",
        f"|LDS (B)|{m['lds_B']}|{h['group_segment_fixed_size']}|",
        f"|驻留 TG 上限 (WGP / HIP MP)|{m['resident_per_wgp']}|{v['hip_active_blocks_per_mp']}|",
        "",
        f"实测减下界 {g['delta_us']:+.4f} µs，时间比 {g['time_ratio']:.3f}×，整核吞吐达成率 {g['attainment']:.2%}。"
        f"计时 {v['rounds']} 轮 × {v['repeats']} 次，范围 {min(v['ms']) * 1000:.4f}–{max(v['ms']) * 1000:.4f} µs。",
        "",
        f"单轮稳态 {m['steady_cycles']:.2f} sclk，吞吐上界 {m['steady_Tops']:.3f} {unit}，不参与整核差值。",
        "",
        f"grid {r['launch']['grid']} TG，模型 {m['wgp']} WGP。每 WGP LDS {m['lds_per_wgp_B']} B，HIP 每 MP 共享内存 {r['device_props'].get('shared_per_mp_B', '未知')} B。",
        f"SGPR {h['sgpr_count']}，VGPR / SGPR spill {h['vgpr_spill_count']} / {h['sgpr_spill_count']}，private {h['private_segment_fixed_size']} B。",
    ]
    if control := m.get("lds_residency_control"):
        lines += [
            "",
            f"相同 wave 数、静态 LDS 和 VGPR 的独立探针测到每 WGP 并发 {control['peak_tg_per_wgp']} TG，"
            f"探针 HIP API 估计每 MP {control['hip_tg_per_mp']} TG。该对照使用过量 grid，当前 GEMM 的实际并发仍受分派限制。",
        ]
    if r["cache_check"]:
        c = r["cache_check"]
        lines += [
            "",
            f"缓存对照 warm {c['warm_us']:.4f} µs，displaced {c['displaced_us']:.4f} µs，配对比 {c['paired_ratio']:.3f}×。",
        ]
    lines += [
        "",
        "## ATT 采样与待核查项",
        "",
        f"完整 wave {a['complete_waves']} 个，整波平均 {a['mean_wave_cycles']:.1f} ATT tick。原始目录 `{a['directory']}`。",
        "按解码位置分别列出等待。跨 wave 累加停顿不能等同于整核耗时，参数加载、发布和操作数等待需分别核对。",
        "",
        "|位置|等待|次数|采样停顿（ATT tick）|",
        "|---|---|---:|---:|",
    ]
    for site in a["wait_sites"]:
        lines.append(
            f"|{Path(site['ui']).name} / {site['line']}|`{site['instruction']}`|{site['count']}|{site['stall_cycles']}|"
        )
    lines += ["", *["- " + x for x in r["flags"]], ""]
    return "\n".join(lines)


def report(plan, kernel, inputs, output):
    cand = load_candidate(plan, kernel)
    result = analyze(cand, *(json.loads(path.read_bytes()) for path in inputs))
    outputs = [output.with_suffix(ext) for ext in (".json", ".md")]
    if {p.resolve() for p in outputs} & {p.resolve() for p in [plan, *inputs]}:
        raise ValueError("差异报告不能覆盖输入")
    result["sources"] = [str(p.resolve()) for p in inputs]
    publish_files(
        {
            outputs[0]: json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
            outputs[1]: markdown(result),
        }
    )
    print("差异报告", *outputs)
    return result
