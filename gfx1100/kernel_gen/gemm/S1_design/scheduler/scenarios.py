"""Deterministic sensitivity analysis. All metrics are predicted, never measured here."""

from collections import defaultdict
from math import isclose, isfinite

DEFAULT = {"low_latency": {"latency": 0.9}, "high_latency": {"latency": 1.1}}


def profiles(hw, scenarios):
    if not isinstance(scenarios, dict) or "nominal" in scenarios:
        raise ValueError("场景必须是对象，nominal 留给原始快照")
    yield "nominal", hw
    for name, settings in scenarios.items():
        if not name or not isinstance(settings, dict) or not settings:
            raise ValueError("场景需要名称和非空参数表")
        h = dict(hw)
        for key, value in settings.items():
            if key == "cache" and value in ("dram", "gl2", "mall"):
                h["cache_scenario"] = value
            elif type(value) not in (int, float) or not isfinite(value) or value <= 0:
                raise ValueError(f"场景参数无效 {name}/{key}")
            elif key.endswith("_GBs") and key in hw and isinstance(hw[key], (int, float)):
                h[key] = hw[key] * value
            elif key in ("barrier_cycles", "lds_completion_cycles", "lds_stream_GBs"):
                h[key] = {op: x * value for op, x in hw.get(key, {}).items()}
                if key == "lds_stream_GBs" and "lds_read_GBs" in hw:
                    h["lds_read_GBs"] = hw["lds_read_GBs"] * value
            elif key != "latency":
                raise ValueError(f"不支持的场景参数 {key}")
        layer = h["cache_scenario"].upper()
        h["chase_cycles"] = {
            **hw["chase_cycles"],
            layer: hw["chase_cycles"][layer] * settings.get("latency", 1),
        }
        yield name, h


def pareto(rows, key):
    """Minimize every component. Keep distinct schedules at identical points."""
    points = defaultdict(list)
    for r in rows:
        points[tuple(round(x, 10) for x in key(r))].append(r)
    front = []
    for point in sorted(points):
        if not any(all(x <= y for x, y in zip(other, point)) for other in front):
            front.append(point)
            yield from points[point]


def cohorts(rows, metric, *, descending=False):
    """Compare with the group leader, avoiding both rounding edges and chains."""
    leader = None
    for i, row in enumerate(sorted(rows, key=metric, reverse=descending), 1):
        value = metric(row)
        if leader is None or not isclose(value, leader, rel_tol=1e-10):
            rank, leader = i, value
        yield rank, row


def steady_ranks(rows):
    """Order the pressure ties only within each nominal throughput cohort."""
    tied = defaultdict(list)
    for rank, row in cohorts(rows, lambda r: r["rates"]["nominal"], descending=True):
        tied[rank].append(row)
    return {
        r["id"]: (rank, p)
        for rank, group in tied.items()
        for p, r in cohorts(group, lambda r: r["bound"].get("transfer_pressure", 0))
    }


def classify(rows, near):
    names = list(rows[0]["rates"])
    best = {}
    ties = defaultdict(list)
    families = set()
    for name in names:
        best[name] = max(r["rates"][name] for r in rows)
        for rank, r in cohorts(rows, lambda row: row["rates"][name], descending=True):
            r["ranks"][name] = rank
            if rank == 1:
                r["reasons"].append("best:" + name)
    for r in rows:
        rates = r["rates"]
        r["worst_loss"] = max(best[k] / v - 1 for k, v in rates.items())
        if best["nominal"] / rates["nominal"] - 1 <= near:
            r["reasons"].append("near")
        if r["family"] not in families:
            r["reasons"].append("structure")
            families.add(r["family"])
        ties[tuple(round(x, 9) for x in rates.values())].append(r)
    least = min(x["worst_loss"] for x in rows)
    for r in rows:
        if isclose(r["worst_loss"], least, abs_tol=1e-10):
            r["reasons"].append("robust")
    for reason, field in (("low_vgpr", "vgpr"), ("low_lds", "lds_B"), ("low_sync", "barriers_per_tile")):
        min(rows, key=lambda r: r[field])["reasons"].append(reason)
    max(rows, key=lambda r: r["math_issue_fraction"])["reasons"].append("compute")
    max(rows, key=lambda r: r["bound"]["vmem_margin"])["reasons"].append("vmem_overlap")
    for equal in ties.values():
        if len(equal) > 1:
            for r in equal:
                r["tie_group"] = equal[0]["id"]
                r["reasons"].append("tie")
    for r in pareto(rows, lambda x: [-v for v in x["rates"].values()]):
        r["reasons"].append("scenario_front")
    for r in pareto(rows, lambda x: (-x["rates"]["nominal"], x["vgpr"], x["lds_B"], x["barriers_per_tile"])):
        r["reasons"].append("resource_front")
    return best


def probe_gaps(rows, hw):
    missing = defaultdict(set)
    for row in rows:
        s = row["structure"]["staged"]
        waves = row["waves"]
        gaps = ["vmem_retirement"]
        if s:
            gaps += ["bank_b128", "mixed_math_lds", "lds_mixed_order"]
            if waves > 1:
                gaps.append("barrier_skew")
            curves = hw.get("lds_issue", {})
            if waves != curves.get("waves_per_tg") and str(waves) not in curves.get("other_waves", {}):
                gaps.append("lds_issue")
        row["risks"] = gaps
        for key in gaps:
            missing[key].add((waves, s))
    descriptions = {
        "vmem_retirement": ("用 chase 延迟与分层带宽近似", "不同在途深度和部分等待时的 VMEM 退休顺序与延迟"),
        "bank_b128": ("xor16 读按无冲突估计", "按实际片段布局测 DS b128 的读冲突与广播"),
        "mixed_math_lds": (
            "独立计算与搬运资源，ASM 阶段验证混排",
            "按候选相邻的 DS 与 WMMA/FMA 分组测混合发射",
        ),
        "lds_mixed_order": (
            "按共享持续带宽计量，ASM 阶段验证混排",
            "补测未覆盖的 R/W 交错次序和多 slot 背压",
        ),
        "barrier_skew": ("使用相同 wave 数的平均开销", "在各 wave 到达时间不同的情况下测 barrier 成本"),
        "lds_issue": ("退回持续服务带宽和完成延迟", "补测该 wave 数的 LDS 突发曲线"),
    }
    return [
        dict(
            id=key,
            approximation=descriptions[key][0],
            measurement=descriptions[key][1],
            waves_and_staged=sorted(values),
            affected=[r["id"] for r in rows if key in r["risks"]],
        )
        for key, values in missing.items()
    ]
