"""Replay evidence on one common SCLK / TileK axis; no promotion decisions."""

from asm_opt.core import require
from asm_opt.micro.screening import trusted


def _estimate(row):
    if row and trusted(row):
        return row["model_assessment"]["period"]


def report(summary, rounds, cfg):
    result = []
    margin = cfg.get("trace_policy", {}).get("error")
    for final in summary["kernels"]:
        symbol = final["symbol"]
        history = [r for r in rounds if r["symbol"] == symbol]
        if not history or not history[0]["stats"].get("periodic"):
            continue
        first = history[0]
        log = first["stats"]["periodic"]
        steps = log["steps"]
        paths = log["paths"]
        targets = {p["target_ii"] for p in paths}
        target = targets.pop() if len(targets) == 1 else None
        require(type(steps) is int and steps > 0, "invalid timed TileK count")
        best = min(first["rows"], key=lambda r: r["cycles"], default=None)
        rows = [first["base"], *(r for rec in history for r in rec["rows"])]
        winner = next(r for r in rows if r["id"] == final["winner"])
        info = winner["model_assessment"]
        issue = info.get("issue_floor")
        estimate = _estimate(winner)
        measured = final["cycles"] / steps
        proxy = first["stats"].get("model_scope", {}).get("shared_simd_proxy")
        if not final.get("eligible", True):
            status = "ineligible_clocks"
        elif proxy is not False or estimate is None or margin is None:
            status = "unknown_model_scope"
        elif abs(estimate / measured - 1) > margin:
            status = "probe_model"
        elif target is None:
            status = "unknown_design_target"
        elif measured <= target * (1 + cfg["resolution"]):
            status = "within_resolution"
        elif issue is not None and issue / steps > target:
            status = "review_instruction_count"
        else:
            status = "unattributed_gap"
        result.append(dict(
            symbol=symbol, winner=winner["id"], steps=steps, design=target,
            issue=issue / steps if issue is not None else None,
            flat_res_mii=max((p["res_mii"] for p in paths), default=None),
            flat_rec_mii=max((p["rec_mii"] for p in paths), default=None),
            constructed=best["id"] if best else None,
            constructed_ii=_estimate(best),
            constructed_trial=best["cycles"] / steps if best else None,
            simulated=estimate, measured=measured, proxy=proxy, status=status,
            gap=measured / target - 1 if target else None,
            error=estimate / measured - 1 if estimate is not None else None,
        ))
    return dict(unit="SCLK/TileK", scope="core window, not launch", rows=result,
                model_error_margin=margin)


def markdown(data):
    def fmt(v):
        return "—" if v is None else f"{v:.2f}"

    return [
        "", "## 周期差距 · SCLK / TileK", "",
        "必经发射下界仅计最终 ISA 完整必经路径。资源与递归为原 Flat 的简化模型下界。",
        "构造列取首轮实测最快的预排布。最终模拟为收敛的稳态估计，实测为独立确认主循环总周期除以 K 块数。",
        "首尾与稳态范围不同，各列不能相减归因。共享 SIMD 代理仅供观察，缺证据用 —。", "",
        "|设计|目标|必经发射|Flat 资源|Flat RAW|构造模拟|构造初测|最终模拟|最终实测|诊断|",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
        *["|" + row["symbol"] + "|" + "|".join(fmt(row[k]) for k in (
            "design", "issue", "flat_res_mii", "flat_rec_mii", "constructed_ii",
            "constructed_trial", "simulated", "measured")) + "|" + row["status"] + "|"
          for row in data["rows"]],
    ]
