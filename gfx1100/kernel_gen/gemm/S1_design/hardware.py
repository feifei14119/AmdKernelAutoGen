"""Collect the gfx1100 hw_prob tools' output in a single GEMM hardware profile."""
import argparse
import fcntl
import hashlib
import json
import math
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from tempfile import NamedTemporaryFile, TemporaryDirectory

from gemm_costs import PROFILE

HERE = Path(__file__).resolve().parent
HW_PROB = HERE.parents[2] / "hw_prob"
PROFILE_PATH = HERE / "hw_profile" / "rx7900xtx.json"
BASE = "rx7900xtx-v1"
PROBES = ("lds", "hierarchy", "compute", "gl0", "gl1", "gl2", "infinity",
          "sqc", "bandwidth", "freq", "power", "wmma_issue", "issue_trace", "lds_residency", "dispatch", "operand_layout")
MATH_OPS = {"v_wmma_f32_16x16x16_f16", "v_wmma_f32_16x16x16_bf16", "v_wmma_i32_16x16x16_iu8", "v_fma_f32"}
DS_OPS = {"read4", "read16", "write4", "write16"}
TRACE_DS = DS_OPS | {"read8", "read12", "write8", "write12"}
TRACE_WAVES = {1, 2, 4, 6, 8, 12, 16}


def positive(value, field):
    if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{field} 须为有限正数")
    return value


def base_parameters(record):
    if not isinstance(record, dict) or record.get("profile_version") not in (1, 2) or record.get("base") != BASE:
        raise ValueError(f"需要 base={BASE} 的 v1 或 v2 硬件快照")
    base = record.get("base_parameters") if record["profile_version"] == 2 else PROFILE
    if not isinstance(base, dict):
        raise ValueError("硬件快照缺少 base_parameters")
    for field, default in PROFILE.items():
        value = base.get(field)
        if isinstance(default, (int, float)):
            positive(value, f"hardware: base_parameters.{field}")
            if type(default) is int and type(value) is not int:
                raise ValueError(f"hardware: {field} 需要整数")
        elif field in ("compute_Tops", "chase_cycles"):
            for key in default:
                positive(value.get(key) if isinstance(value, dict) else None, f"hardware: {field}.{key}")
        elif not isinstance(value, type(default)):
            raise ValueError(f"hardware: base_parameters.{field} 缺失或格式错误")
    if not isinstance(record.get("captures"), dict):
        raise ValueError("硬件快照缺少 captures 字典")
    return base


def lds_completions(samples):
    return {f"{row['op']}{row['width_B']}": row["cycles"] for row in samples.get("completion", [])
            if isinstance(row, dict) and {"op", "width_B", "cycles"} <= row.keys()}


def acc_intervals(samples):
    return {row["isa"]: row["acc_reuse_cycles"] for row in samples.get("rows", [])
            if isinstance(row, dict) and "isa" in row and "acc_reuse_cycles" in row}


def bandwidth_parameters(samples, device, *, diagnose=None):
    """Select the same contiguous kernel cases as the historical base."""
    dev = samples.get("device", {})
    if (dev.get("arch", "").split(":")[0], dev.get("mp"), dev.get("warp")) != ("gfx1100", device["mp"], device["warp"]):
        raise ValueError("bandwidth 与 LDS 的设备架构、WGP 或 wave 大小不一致")
    cases = {("width", 256, 4, "read"): "scalar_read_GBs"}
    for group, size, prefix in (("gl2", 4, "gl2"), ("infinity", 64, "mall"), ("dram", 256, "dram")):
        for op in ("read", "write"):
            cases[group, size, 16, op] = f"{prefix}_{op}_GBs"
    selected = {}
    for i, row in enumerate(samples.get("rows", [])):
        if diagnose and (not isinstance(row, dict) or type(row.get("bytes", 0)) not in (int, float)
                         or not isinstance(row.get("group"), str) or not isinstance(row.get("op"), str)
                         or type(row.get("width")) is not int):
            diagnose(f"rows[{i}]", "样本格式错误")
            continue
        if (row.get("engine") != "kernel" or row.get("threads") != 256 or row.get("align") != 0
                or row.get("stride") != row.get("width")):
            continue
        key = (row.get("group"), row.get("bytes", 0)/(1 << 20), row.get("width"), row.get("op"))
        if key in cases:
            field = cases[key]
            try:
                selected.setdefault(field, (positive(row.get("gbps"), field), i))
            except ValueError as exc:
                if not diagnose:
                    raise
                diagnose(field, str(exc))
    missing = set(cases.values()) - selected.keys()
    if diagnose:
        for field in sorted(missing):
            diagnose(field, "缺少对应工作集和宽度的连续访问样本")
    elif missing:
        raise ValueError(f"bandwidth 缺少连续访问样本 {sorted(missing)}")
    return selected


def issue_offsets(row, length, op, field="issue_offsets"):
    offsets = row[field]
    if (len(offsets) != length or offsets[0] != 0
            or any(positive(b, f"issue_trace {op}") < a + 1 for a, b in zip(offsets, offsets[1:]))
            or (field == "issue_offsets" and offsets[-1] != row["last_issue"])):
        raise ValueError(f"issue_trace {op} 发射时刻无效")
    return offsets


def trace_slope(rows, length, field):
    long = positive(rows[str(length)][field], field)
    short = positive(rows["16"][field], field)
    return positive((long - short) / (length - 16), "issue_trace slope")


def check_trace_quality(samples):
    rows, quality = samples["rows"], samples["quality"]
    required = {f"{op}_{kind}" for op in TRACE_DS for kind in ("control", "bank", "segment", "vgpr")}
    required.update({"fma_spread", "fma_same_bank"})
    required.update(f"read{n}_write16" for n in (4, 8, 10, 12, 16))
    required.update(f"{op}_wait" for op in TRACE_DS - DS_OPS)
    if required - rows.keys() or any(not rows[key] for key in required):
        raise ValueError("issue_trace 缺少完整的对照序列")
    waves = samples["waves_per_tg"]
    if (samples["traces_per_case"] != 24 * ((waves + 3) // 4)
            or samples["shader_samples_per_case"] != 48 * waves):
        raise ValueError("issue_trace ATT 或 shader 样本数不符")
    attempts, failed = quality["attempts"], quality["failed"]
    for op in rows:
        audit = quality["series"][op]
        selected = str(audit["selected"])
        if (audit["accepted"] < 3 or audit["accepted"] + len(audit["rejected"]) + len(failed) != attempts
                or selected in failed or selected in audit["rejected"] or not 1 <= audit["selected"] <= attempts):
            raise ValueError(f"issue_trace {op} 有效采集不足 3 次或剔除记录无效")
    for op in TRACE_DS - DS_OPS:
        trace_slope(rows[op + "_wait"], 32, "shader_ticks")


def issue_parameters(samples, waves=4, *, extended=False):
    """Use TG critical-path slopes, with offsets on one fully occupied SIMD."""
    if (samples.get("arch"), samples.get("wave"), samples.get("grid"), samples.get("waves_per_tg")) != (
            "gfx1100", 32, 48, waves):
        raise ValueError(f"issue_trace 需要 gfx1100、wave32、48 TG、{waves} wave/TG")
    slots = (waves + 3) // 4
    ds = TRACE_DS if extended else DS_OPS
    wmma, lds = {}, {}
    try:
        if extended:
            check_trace_quality(samples)
        for op in sorted(ds | (MATH_OPS - {"v_fma_f32"}) | {"v_mov_b32_e32"}):
            rows = samples["rows"][op]
            length = 32 if op in ds and op not in ("read4", "write4") else 64
            long = rows[str(length)]
            period = trace_slope(rows, length, "tg_max_ticks" if slots > 1 else "shader_ticks")
            offsets = issue_offsets(long, length, op)
            tail = positive(long["tail_gap"], op)
            if op == "v_mov_b32_e32":
                if abs(period / slots - 1) > (.25 if slots > 1 else .1) or tail != 1:
                    raise ValueError("issue_trace 时钟对照未通过")
            elif op in ds:
                if waves == 4 and abs(period - tail) > max(0.5, period * 0.1):
                    raise ValueError(f"issue_trace {op} 的 ATT 与 shader 周期不一致")
                if slots > 1:
                    offsets = issue_offsets(long, length * slots, op, "simd_offsets")
                # period covers one instruction on EVERY wave of the TG.
                # The replay counts each slot on its busiest SIMD individually.
                lead = [max(0., i * period / slots - offset) for i, offset in enumerate(offsets)]
                lds[op] = dict(period=period, lead_cycles=lead)
            else:
                wmma[op] = period
        # Multiple resident waves can interleave loads and stores. Only use
        # prefix anchors when the captured SIMD has an unambiguous R...W order.
        if slots == 1:
            write = lds["write16"]
            anchors = {0: write["lead_cycles"]}
            for reads in (4, 8, 12, 16):
                key = f"read{reads}_write16"
                offsets = issue_offsets(samples["rows"][key]["32"], 32, key)
                prefix = reads * lds["read16"]["period"]
                anchors[reads] = [max(0., prefix + i * write["period"] - offset)
                                  for i, offset in enumerate(offsets[reads:])]
            write["after_read"] = list(anchors.items())
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("issue_trace 缺少完整的发射序列或时钟样本") from exc
    return wmma, dict(waves_per_tg=waves, instructions=lds)


LDS_FIELDS = ("lds_per_block", "lds_per_wgp", "lds_granule")
LDS_SOURCE = "captures.lds_residency.samples.rows"


def residency_parameters(capture):
    """Fit a pooled WGP budget and power-of-two allocation unit to repeatable peaks."""
    try:
        samples = capture["samples"]
        dev = samples["device"]
        mp = PROFILE["wgp"]
        block = dev["shared_per_block"]
        if (dev["arch"].split(":")[0], dev["warp"], dev["mp"], block) != ("gfx1100", 32, mp, 65536):
            raise ValueError("lds_residency 需要 gfx1100、wave32、48 WGP、64 KiB/TG")
        if samples["grid"] < 32 * mp or samples["spins"] <= 0 or dev["shared_per_mp"] <= 0:
            raise ValueError("lds_residency 缺少过量 grid 或设备参数")
        required = {(w, kb * 1024, False) for w in (1, 4, 8, 12) for kb in (8, 12, 16, 18, 24, 32, 48, 64)}
        required.update((4, b, False) for b in (21504, 21508, 25600, 25604, 43008, 43012))
        controls = {12288: 248, 24576: 248, 18432: 240, 49152: 248, 65536: None}
        required.update((4, b, True) for b in controls)
        peaks = {}
        for row in samples["rows"]:
            w, b, static, regs = (row[k] for k in ("waves", "bytes", "static_B", "vgpr"))
            key = (w, b, bool(static))
            expected = controls.get(b) if static else None
            if (
                any(type(x) is not int or x <= 0 for x in (w, b, regs, row["hip_tg_per_mp"]))
                or type(static) is not int
                or static not in (0, b)
                or b > block
                or key in peaks
                or (expected is not None and regs != expected)
            ):
                raise ValueError("lds_residency 工作点重复或资源记录异常")
            histograms = row["peak_histograms"]
            if not isinstance(histograms, list) or len(histograms) < 5:
                raise ValueError("lds_residency 至少需要五轮")
            runs = []
            for hist in histograms:
                if (
                    sum(hist.values()) != mp
                    or any(type(n) is not int or n <= 0 for n in hist.values())
                    or any(not k.isdecimal() or int(k) <= 0 for k in hist)
                ):
                    raise ValueError("lds_residency WGP 统计不完整")
                runs.append(max(map(int, hist)))
            peak = max(runs)
            if sum(h.get(str(peak), 0) >= mp * 0.9 for h in histograms) < 3:
                raise ValueError(f"lds_residency {key} 峰值不可复现")
            gran = PROFILE["vgpr_granule_wave32"]
            rounded = ((regs + gran - 1) // gran) * gran
            slots = min(PROFILE["waves_per_simd"], PROFILE["vgpr_per_simd"] // rounded)
            peaks[key] = (peak, slots * PROFILE["simds_per_wgp"] // w)
    except (AttributeError, KeyError, TypeError, IndexError) as exc:
        raise ValueError("lds_residency 缺少有效的设备、工作点或 WGP 计数") from exc
    if missing := required - peaks.keys():
        raise ValueError(f"lds_residency 缺少工作点 {sorted(missing)}")
    capacity = max(b * peak for (_, b, _), (peak, _) in peaks.items())
    fits = [
        g
        for g in (128, 256, 512, 1024, 2048, 4096)
        if all(
            peak == min(limit, capacity // (((b + g - 1) // g) * g))
            for (_, b, _), (peak, limit) in peaks.items()
        )
    ]
    if capacity != 2 * block or len(fits) != 1:
        raise ValueError(f"lds_residency 容量或分配粒度未通过交叉验证 {capacity=} {fits=}")
    result = dict(lds_per_block=block, lds_per_wgp=capacity, lds_granule=fits[0])
    if capture.get("derived", result) != result:
        raise ValueError("lds_residency 推导参数与原始采集不符")
    return result


def resolve_profile(record):
    """Map recorded probe measurements to model fields, preserving their sources."""
    base = base_parameters(record)
    try:
        raw = record["captures"]["lds"]["samples"]
        device = raw["device"]
        if (device["arch"].split(":")[0] != "gfx1100" or device["warp"] != PROFILE["wave"]
                or device["mp"] != PROFILE["wgp"] or base["wave"] != device["warp"] or base["wgp"] != device["mp"]):
            raise ValueError(f"设备与 {BASE} 的架构、wave 大小或 WGP 数不符")
        bandwidth = positive(raw["chip"]["gbps"], "CHIP.gbps")
        latency = positive(raw["lat"]["cycles"], "LAT.cycles")
    except (AttributeError, KeyError, TypeError) as error:
        raise ValueError("LDS 采集文件缺少有效的 DEVICE、CHIP 或 LAT 记录") from error
    gl1 = record["captures"].get("gl1", {}).get("samples")
    measured, sources = {}, {}
    if "operand_layout" in record["captures"]:
        from operand_profile import reduce_layout
        measured["operand_layout"] = reduce_layout(record["captures"]["operand_layout"], base["wmma_issue_cycles"])
        sources["operand_layout"] = "calibration.captures.operand_layout, Mode 2 four-wave accumulation"
    if "dispatch" in record["captures"]:
        measured["dispatch_us"] = dispatch_us(record["captures"]["dispatch"])
        sources["dispatch_us"] = "calibration." + DISPATCH_SOURCE
    if "lds_residency" in record["captures"]:
        measured.update(residency_parameters(record["captures"]["lds_residency"]))
        sources.update(dict.fromkeys(LDS_FIELDS, "calibration." + LDS_SOURCE))
    # Text-only captures remain replayable without triggering a new GPU run.
    bw = record["captures"].get("bandwidth", {}).get("samples")
    if bw is not None:
        for field, (value, index) in bandwidth_parameters(bw, device).items():
            measured[field] = value
            sources[field] = f"calibration.captures.bandwidth.samples.rows[{index}].gbps"
    # Older, explicitly selected snapshots can still be replayed offline.
    dependency = record["captures"].get("dependency", {}).get("samples")
    if dependency is not None:
        if (dependency.get("arch", "").split(":")[0], dependency.get("wave"), dependency.get("unit")) != (
                "gfx1100", device["warp"], "GFX cycles"):
            raise ValueError("dependency 的设备架构、wave 大小或时钟单位不一致")
        for key, field in (("lds_completion", "lds_completion_cycles"), ("acc_reuse", "acc_reuse_cycles")):
            measured[field] = {op: positive(value, f"hw_prob/dependency: {key}.{op}")
                               for op, value in dependency.get(key, {}).items()}
            sources[field] = f"calibration.captures.dependency.samples.{key}"
    if gl1 is not None:
        dev = gl1.get("device", {})
        if (dev.get("arch", "").split(":")[0], dev.get("mp"), dev.get("warp")) != ("gfx1100", device["mp"], device["warp"]):
            raise ValueError("GL1 与 LDS 的设备架构、WGP 或 wave 大小不一致")
        measured["gl1_read_GBs"] = positive(gl1.get("bw", {}).get("gbps"), "hw_prob/gl1: BW.gbps")
        sources["gl1_read_GBs"] = "calibration.captures.gl1.samples.bw.gbps"
    compute = record["captures"].get("compute", {}).get("samples")
    if compute is not None:
        dev = compute.get("device", {})
        if (dev.get("arch", "").split(":")[0], dev.get("multiprocessor"), dev.get("warp")) != ("gfx1100", device["mp"], device["warp"]):
            raise ValueError("compute 与 LDS 的设备架构、WGP 或 wave 大小不一致")
        measured["math_wave_cycles"] = {
            row["isa"]: positive(row.get("single_wave_cycles_per_inst"), "hw_prob/compute: single_wave_cycles_per_inst")
            for row in compute.get("rows", []) if isinstance(row, dict) and row.get("isa")}
        sources["math_wave_cycles"] = "calibration.captures.compute.samples.rows[].single_wave_cycles_per_inst"
        if intervals := acc_intervals(compute):
            measured["acc_reuse_cycles"] = {op: positive(value, f"hw_prob/compute: {op}.acc_reuse_cycles")
                                            for op, value in intervals.items()}
            sources["acc_reuse_cycles"] = "calibration.captures.compute.samples.rows[].acc_reuse_cycles"
    trace = record["captures"].get("issue_trace")
    if "completion" in raw:
        measured["lds_completion_cycles"] = {op: positive(value, f"hw_prob/lds: {op}.cycles")
                                            for op, value in lds_completions(raw).items()}
        sources["lds_completion_cycles"] = "calibration.captures.lds.samples.completion"
    if raw.get("stream"):
        measured["lds_stream_GBs"] = {f"{row['op']}{row['width_B']}": positive(row.get("gbps"), "hw_prob/lds: STREAM.gbps")
                                      for row in raw["stream"] if isinstance(row, dict) and "op" in row and "width_B" in row}
        sources["lds_stream_GBs"] = "calibration.captures.lds.samples.stream"
    if trace is not None:
        samples = trace.get("samples", {})
        extended = "other_waves" in samples or "quality" in samples
        wmma, issue = issue_parameters(samples, extended=extended)
        measured["lds_issue"] = issue
        measured.setdefault("math_wave_cycles", {}).update(wmma)
        sources["math_wave_cycles"] = ("WMMA: calibration.captures.issue_trace.samples.rows shader_ticks "
                                       "slope (64-16), other: compute single_wave_cycles_per_inst")
        sources["lds_issue"] = "calibration.captures.issue_trace.samples.rows (4 waves/TG)"
        if extended:
            others = samples.get("other_waves", {})
            if set(others) != {str(w) for w in TRACE_WAVES - {4}}:
                raise ValueError("issue_trace 缺少完整的 wave/TG 标定")
            issue["other_waves"] = {}
            measured["wmma_tg_cycles"] = {}
            for key, group in others.items():
                math_tg, curves = issue_parameters(group, int(key), extended=True)
                issue["other_waves"][key] = curves["instructions"]
                measured["wmma_tg_cycles"][key] = math_tg
            for op in sorted(TRACE_DS - DS_OPS):
                rows = others["1"]["rows"][op + "_wait"]
                measured.setdefault("lds_completion_cycles", {})[op] = trace_slope(rows, 32, "shader_ticks")
            sources["lds_issue"] += " and samples.other_waves (TG slopes, SIMD issue offsets)"
            sources["wmma_tg_cycles"] = "calibration.captures.issue_trace.samples.other_waves shader slopes"
            sources["lds_completion_cycles"] = (sources.get("lds_completion_cycles", "") +
                                                 " + issue_trace.other_waves.1 *_wait (b64/b96)")
    if raw.get("barrier"):
        measured["barrier_cycles"] = {str(row["waves"]): positive(row.get("cycles"), "hw_prob/lds: BARRIER.cycles")
                                      for row in raw["barrier"] if isinstance(row, dict) and "waves" in row}
        sources["barrier_cycles"] = "calibration.captures.lds.samples.barrier"
    return {
        **base, **measured,
        "lds_read_GBs": bandwidth,
        "chase_cycles": {**base["chase_cycles"], "LDS": latency},
        "sources": {
            **base["sources"], **sources,
            "lds_read_GBs": "calibration.captures.lds.samples.chip.gbps",
            "chase_cycles.LDS": "calibration.captures.lds.samples.lat.cycles",
        },
        "calibration": {k: record[k] for k in ("profile_version", "base", "captures")},
    }


def require_coreloop_calibration(profile, path):
    if not profile.get("gl1_read_GBs"):
        raise ValueError(f"硬件快照缺少 gl1_read_GBs，运行 python3 hardware.py gl1 --json {path}")
    if MATH_OPS - profile.get("math_wave_cycles", {}).keys():
        raise ValueError(f"硬件快照缺少计算指令的单 wave 周期，运行 python3 hardware.py compute --json {path}")
    if {"read16", "write16", "write4"} - profile.get("lds_stream_GBs", {}).keys():
        raise ValueError(f"硬件快照缺少 LDS 读写带宽，运行 python3 hardware.py lds --json {path}")
    missing = set(map(str, range(1, 33))) - profile.get("barrier_cycles", {}).keys()
    if missing:
        raise ValueError(f"硬件快照缺少 barrier_cycles，运行 python3 hardware.py lds --json {path}")
    if DS_OPS - profile.get("lds_completion_cycles", {}).keys():
        raise ValueError(f"硬件快照缺少 LDS 读写完成周期，运行 python3 hardware.py lds --json {path}")
    if MATH_OPS - profile.get("acc_reuse_cycles", {}).keys():
        raise ValueError(f"硬件快照缺少累加器复用周期，运行 python3 hardware.py compute --json {path}")


def load_profile(path, *, output=None):
    if path and output and path.resolve() == output.resolve():
        raise ValueError("请将 plan 和硬件快照写入不同文件")
    record = json.loads((path or PROFILE_PATH).read_text())
    profile = resolve_profile(record)
    if "sensitivity_scenarios" in record:
        profile["sensitivity_scenarios"] = record["sensitivity_scenarios"]
    require_coreloop_calibration(profile, path or PROFILE_PATH)
    if path is None:
        # Historical whole-kernel parameters, plus measured inputs for the coreloop.
        for field in PROFILE:
            if field != "sources" and field not in LDS_FIELDS:
                profile[field] = PROFILE[field]
        profile["sources"] = {**PROFILE["sources"], **{key: profile["sources"][key]
                              for key in (*LDS_FIELDS, "operand_layout", "gl1_read_GBs", "barrier_cycles", "math_wave_cycles", "lds_stream_GBs",
                                          "lds_completion_cycles", "acc_reuse_cycles", "lds_issue", "wmma_tg_cycles") if key in profile["sources"]}}
    return profile


DISPATCH_SOURCE = "captures.dispatch.samples.rows[1].process_medians"


def dispatch_us(capture):
    data = capture.get("samples") if isinstance(capture, dict) else None
    expected = dict(arch="gfx1100", wave=32, mp=48, unit="us", batches=96,
                    warmup=16, args=9, loader="hipModuleLoadData")
    if not isinstance(data, dict) or any(data.get(k) != v for k, v in expected.items()):
        raise ValueError("dispatch 设备、批次、参数或时间单位不符")
    rows = data.get("rows")
    shapes = [(1, 32, 128), (1, 32, 256), (48, 128, 256)]
    if not isinstance(rows, list) or len(rows) != len(shapes):
        raise ValueError("dispatch 缺少工作点")
    for row, shape in zip(rows, shapes):
        if not isinstance(row, dict) or tuple(row.get(k) for k in ("grid", "threads", "repeats")) != shape:
            raise ValueError("dispatch 工作点不符")
        samples = row.get("process_medians")
        if not isinstance(samples, list) or len(samples) != 9:
            raise ValueError("dispatch 需要 9 次独立空核测量")
        for x in samples:
            positive(x, "dispatch")
    # One wave, external module and the default L2 batch size.
    return median(rows[1]["process_medians"])


SIM_PROB = HW_PROB / "gpu_sim_prob"
SIM_FAMILIES = {"operand_layout":"operand_layout", "issue_trace":"calibrate", "lds_residency":"residency", "wmma_issue":"baseline"}


def sim_sample(kind, filename):
    with TemporaryDirectory() as tmp:
        out = Path(tmp) / "samples"
        subprocess.run([sys.executable, "-B", "-m", "hw_prob.gpu_sim_prob", kind, "--gpu", "--out", out],
                       cwd=HW_PROB.parent, check=True)
        return json.loads((out / filename).read_text())


def collect_probe(name):
    if name == "operand_layout":
        from operand_profile import extract
        with TemporaryDirectory() as tmp:
            paths = []
            for i in range(3):
                out = Path(tmp) / str(i)
                subprocess.run([sys.executable, "-B", "-m", "hw_prob.gpu_sim_prob", name, "--gpu", "--out", out],
                               cwd=HW_PROB.parent, check=True)
                paths.append(out / "operand_layout.json")
            return extract(paths)
    if name == "dispatch":
        script = HW_PROB / name / "probe.py"
        return json.loads(subprocess.check_output([sys.executable, "-B", script], text=True))
    if name == "issue_trace":
        source = SIM_PROB / "streams/probe.py"
        calibration = source.with_name("calibrate.py")
        samples = sim_sample("calibrate","streams.json")
        if "other_waves" not in samples:
            raise ValueError("issue_trace 未返回多次采集的完整标定")
        return dict(captured_at_utc=datetime.now(timezone.utc).isoformat(),
                    source=str(source.relative_to(HW_PROB.parents[1])),
                    source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                    calibration_sha256=hashlib.sha256(calibration.read_bytes()).hexdigest(),
                    bench_sha256=hashlib.sha256(source.with_name("bench.hip").read_bytes()).hexdigest(),
                    hip_visible_devices=os.environ.get("HIP_VISIBLE_DEVICES", "0"), samples=samples)
    if name == "wmma_issue":
        # Legacy field retained for existing profile readers. No new measurement.
        source = SIM_PROB / "baseline/steady_throughput.json"
        data = source.read_bytes()
        return {"source": str(source.relative_to(HW_PROB.parents[1])),
                "source_sha256": hashlib.sha256(data).hexdigest(),
                "samples": json.loads(data)}

    if name == "lds_residency":
        source = SIM_PROB / "residency/bench.hip"
        capture = dict(captured_at_utc=datetime.now(timezone.utc).isoformat(),
                       source=str(source.relative_to(HW_PROB.parents[1])),
                       source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                       script_sha256=hashlib.sha256(source.with_name("run.sh").read_bytes()).hexdigest(),
                       hip_visible_devices=os.environ.get("HIP_VISIBLE_DEVICES", "0"),
                       samples=sim_sample("residency","lds0.json"))
        capture["derived"] = residency_parameters(capture)
        return capture

    script = HW_PROB / name / "run.sh"
    args = {"bandwidth": ["--json"], "lds": ["--json"], "gl1": ["--json"], "compute": ["--json"], "hierarchy": ["--gfx", "gfx1100"]}.get(name, [])
    proc = subprocess.run([script, *args], cwd=script.parent, stdout=subprocess.PIPE, text=True, check=True)
    if not proc.stdout.strip():
        raise ValueError(f"{script} 没有输出")
    capture = {"captured_at_utc": datetime.now(timezone.utc).isoformat(),
               "source": str(script.relative_to(HW_PROB.parents[1])),
               "hip_visible_devices": os.environ.get("HIP_VISIBLE_DEVICES", "0")}
    if name in ("lds", "gl1", "compute", "bandwidth"):
        data = json.loads(proc.stdout)
        source = script.with_name("bench.hip")
        capture.update(data if name == "lds" else {"samples": data},
                       source=str(source.relative_to(HW_PROB.parents[1])),
                       source_sha256=hashlib.sha256(source.read_bytes()).hexdigest())
    else:
        capture["report"] = proc.stdout.splitlines()
    return capture


def write_record(path, record):
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as tmp:
        staging = Path(tmp.name)
        try:
            json.dump(record, tmp, ensure_ascii=False, indent=2, allow_nan=False)
            tmp.write("\n")
            tmp.flush()
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)


def update_capture(path, mode):
    """Collect only missing sections on ensure, then atomically publish one file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if path.exists():
            record = json.loads(path.read_text())
            base_parameters(record)
        else:
            record = {"base": BASE, "captures": {}}
        captures = record["captures"]
        if mode == "dispatch":
            if not path.is_file():
                raise ValueError("dispatch 只更新已有完整快照")
            captures["dispatch"] = collect_probe("dispatch")
            require_coreloop_calibration(resolve_profile(record), path)
            write_record(path, record)
            return path
        pending = [name for name in PROBES if name not in captures or mode == "refresh" or mode == name]
        for name, sample in (("lds", "barrier"), ("lds", "stream"), ("gl1", "bw"), ("compute", "rows")):
            if name not in pending and not captures[name].get("samples", {}).get(sample):
                pending.append(name)
        if "lds_residency" not in pending and mode == "ensure":
            try:
                residency_parameters(captures["lds_residency"])
            except ValueError:
                pending.append("lds_residency")
        if "issue_trace" not in pending:
            samples = captures["issue_trace"].get("samples", {})
            if set(samples.get("other_waves", {})) != {str(w) for w in TRACE_WAVES - {4}}:
                pending.append("issue_trace")
        if "lds" not in pending and DS_OPS - lds_completions(captures["lds"]["samples"]).keys():
            pending.append("lds")
        if "compute" not in pending and MATH_OPS - acc_intervals(captures["compute"]["samples"]).keys():
            pending.append("compute")
        if not pending and "dependency" not in captures and record.get("profile_version") == 2:
            load_profile(path)
            return path
        record["profile_version"] = 2
        record.setdefault("base_parameters", PROFILE)
        for name in pending:
            provider = f"gpu_sim_prob/{SIM_FAMILIES[name]}" if name in SIM_FAMILIES else name
            print(f"hw_prob/{provider}", file=sys.stderr, flush=True)
            captures[name] = collect_probe(name)
        captures.pop("dependency", None)
        require_coreloop_calibration(resolve_profile(record), path)
        write_record(path, record)
        return path
    finally:
        os.close(fd)


def ensure_capture(directory=PROFILE_PATH.parent):
    return update_capture(directory / PROFILE_PATH.name, "ensure")


def main():
    if sys.argv[1:2] == ["audit"]:
        from requirements.report import audit_cli
        return audit_cli(sys.argv[2:])
    parser = argparse.ArgumentParser(description="汇总 hw_prob 的测量结果到单个 gfx1100 GEMM 硬件快照",
                                     epilog="只读审计请用 python3 -B hardware.py audit --help")
    parser.add_argument("probe", choices=["ensure", "refresh", "dispatch", "lds_residency", "lds", "gl1", "compute", "bandwidth", "issue_trace", "operand_layout"],
                        help="ensure 复用并补齐，refresh 全部更新，也可点名更新探针并补齐缺项")
    parser.add_argument("--json", type=Path, default=PROFILE_PATH, help="快照路径，默认 hw_profile/rx7900xtx.json")
    args = parser.parse_args()
    try:
        print(update_capture(args.json, args.probe))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"gemm hardware: {error}\n")


if __name__ == "__main__":
    main()
