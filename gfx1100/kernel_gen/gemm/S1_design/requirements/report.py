"""Produce an offline work list, including when Design cannot produce a plan."""

import argparse
import json
from collections import Counter
from pathlib import Path

from design_artifacts import publish_files
from hardware import PROFILE_PATH
from requirements.audit import Snapshot
from requirements.collector import Scope
from requirements.sensitivity import assess
from scheduler.coverage import table


def assumptions(scope, stats):
    groups = list(scope.groups.values())
    if not groups:
        return []
    staged = [g for g in groups if g["staged"]]
    rows = []

    def add(key, probe, unit, which, basis, task, action, priority="P2"):
        if which:
            rows.append(
                dict(
                    id=key,
                    field=key,
                    probe=probe,
                    unit=unit,
                    kind="model_assumption",
                    priority=priority,
                    action=action,
                    groups=[g["id"] for g in which],
                    alternative=dict(basis=basis),
                    impact="后续指令优化" if priority == "P3" else "宏观上界假设",
                    measurement=task,
                    conditions={"see": "groups"},
                    sensitivity="unknown",
                    evidence=[],
                )
            )

    if "operand_layout" not in scope.snap.profile:
        add(
            "operand_layout", "operand_layout", "GFX SCLK/instruction",
            [g for g in groups if g["dtype"] == "fp16" and g["waves_per_tg"] == 4],
            "保留原累加吞吐，不假定寄存器布局收益",
            "使用 hardware.py operand_layout 独立测量 Mode 2 操作数布局及轮换源验证组",
            "collect_existing_probe",
        )
    add(
        "vmem_outstanding_capacity",
        "vmem",
        "requests/wave",
        groups,
        "只按依赖窗口、chase 延迟和持续带宽估计",
        "按读宽、缓存层和 wave 数扫描独立请求深度，记录饱和点与完成周期",
        "develop_new_probe",
    )
    add(
        "bank_b128",
        "lds",
        "GFX cycles",
        [g for g in staged if g["lds_layout"] == "xor16" and g["dtype"] != "fp32"],
        "xor16 片段读按无冲突估计",
        "对实际 lane 地址测 b128 读冲突与广播",
        "extend_existing_probe",
    )
    add(
        "barrier_skew",
        "lds",
        "GFX cycles",
        [g for g in staged if g["waves_per_tg"] > 1],
        "使用同 wave 数的平均屏障成本",
        "扫描各 wave 到达偏差，记录 barrier 额外开销",
        "extend_existing_probe",
    )
    add(
        "independent_services",
        "issue_trace",
        "GFX cycles",
        staged,
        "独立资源可理想重叠",
        "核对现有对照序列是否足以约束共享资源总服务时间",
        "improve_design_model",
    )
    add(
        "mixed_issue",
        "wmma_issue",
        "GFX cycles",
        staged,
        "只检查宏观窗口",
        "在 ASM 实现中比较 VMEM、DS 和计算指令交错、部分等待与背压",
        "defer_to_asm",
        "P3",
    )
    if stats.get("scenarios", {}).get("selection_sensitive"):
        cases = [c["case"] for c in stats["scenarios"]["cases"] if c["changed"]]
        if all(set(scope.query["scenarios"][k]) == {"latency"} for k in cases):
            cache = scope.query["cache"].upper()
            field = "chase_cycles." + cache
            value, source = scope.snap.lookup(field)
            add(
                field,
                "gl2" if cache == "GL2" else "infinity",
                "GFX cycles",
                groups,
                f"用 {cache} pointer chase 延迟 {value} 估计 VMEM 完成",
                f"按 {cache} 命中层复核实际访问宽度与并发深度下的加载完成延迟",
                "extend_existing_probe",
                "P1",
            )
            rows[-1]["alternative"].update(field=field, value=value, source=source)
            rows[-1]["conditions"].update(cache=cache)
        else:
            add(
                "scenario_dependence",
                "profile",
                "TOPS",
                groups,
                "名义值选优",
                "场景首选集合变化，按 scenarios 核对变动项与命中层，联合场景不能单独归因",
                "improve_design_model",
                "P1",
            )
        rows[-1].update(sensitivity="scenarios", impact="首选集合变化", evidence=cases)
    return rows


def build(scope, plan=None, index=None, frozen=None, error=None):
    snap = scope.snap
    stats = assess(scope, plan, index, frozen) if plan else {}
    groups = list(scope.groups.values())
    blocked = sum(g["combinations"] for g in groups if not g["eligible"])
    reqs = list(scope.requests.values()) + assumptions(scope, stats)
    for r in reqs:
        if r["probe"] in ("wmma_issue", "lds_residency", "issue_trace", "operand_layout"):
            r["provider"] = "gpu_sim_prob"
        matches = [g for g in groups if g["id"] in r["groups"] or "all" in r["groups"]]
        r["affected_combinations"] = sum(g["combinations"] for g in matches)
        r["affected_candidates"] = sorted(cid for g in matches for cid in g["candidates"])
    reqs.sort(
        key=lambda r: (r["priority"], -len(r["affected_candidates"]), -r["affected_combinations"], r["id"])
    )
    counts = Counter(r["priority"] for r in reqs)
    status = "ok"
    if scope.query is None:
        status = (
            "incomplete" if counts["P0"] or snap.errors or any(r["kind"] == "missing" for r in reqs) else "ok"
        )
    elif snap.fatal or (blocked and all(not g["eligible"] for g in groups)):
        status = "blocked"
    elif error or not groups:
        status = "no_candidates"
    elif blocked:
        status = "partial"
    summary = dict(
        status=status,
        coverage_limited=bool(counts["P0"]),
        blocked_combinations=blocked,
        combinations=sum(g["combinations"] for g in groups),
        priorities={f"P{i}": counts[f"P{i}"] for i in range(4)},
    )
    return dict(
        schema_version=1,
        target=dict(arch="gfx1100", wave=32, wgp=48),
        mode="audit" if scope.query is None else "check" if scope.check_only else "search",
        profile=dict(path=str(snap.path), sha256=snap.digest),
        summary=summary,
        query=scope.query,
        error=error,
        diagnostics=dict(snap.errors),
        groups=groups,
        search_groups=scope.search_groups,
        requirements=list(scope.inventory.values()),
        requests=reqs,
        sensitivity=stats,
    )


def headline(data):
    s = data["summary"]
    return (
        f"标定检查 {s['status']}，"
        + "，".join(f"{k} {v}" for k, v in s["priorities"].items())
        + f"，受阻组合 {s['blocked_combinations']}/{s['combinations']}。"
    )


def markdown(data):
    def fmt(value):
        return json.dumps(value, ensure_ascii=False).replace("|", "&#124;")

    lines = [
        "# GEMM 硬件参数需求",
        "",
        headline(data),
        "",
        f"目标 gfx1100，48 WGP，wave32。快照 `{data['profile']['path']}`，SHA-256 `{data['profile']['sha256']}`。仅离线分析。",
        "",
        "P0 阻塞对应范围，P1 影响首选集合，P2 近似或待研究，P3 留给 ASM。组合数按枚举次数计，含重叠范围，不能跨需求累加。",
        "",
    ]
    if data["error"]:
        lines.extend([data["error"], ""])
    if data["query"]:
        lines.extend(
            ["## 检查条件", "", "```json", json.dumps(data["query"], ensure_ascii=False, indent=2), "```", ""]
        )
    if data["search_groups"]:
        lines.extend(table(data["search_groups"], "TOPS" if data["query"]["dtype"] == "int8" else "TFLOP/s"))
    lines += [
        "## 测量与处理建议",
        "",
        "|优先级|字段与条件|来源及动作|测量目标|影响和替代依据|范围|",
        "|---|---|---|---|---|---|",
    ]
    for r in data["requests"]:
        alt = (r["alternative"] or {}).get("basis", "无替代")
        target = r["measurement"] if r["kind"] == "model_assumption" else f"{r['operation']}，{r['unit']}"
        lines.append(
            f"|{r['priority']}|`{r['field']}` {fmt(r['conditions'])}|{r.get('provider',r['probe'])} / {r['action']}|{target}"
            f"|{r['impact']}，{alt}|{','.join(r['groups'])}，{r['affected_combinations']} 个组合，{len(r['affected_candidates'])} 个候选|"
        )
    if not data["requests"]:
        lines.append("当前契约无缺项。")
    if not data["groups"]:
        lines.append("")
    else:
        lines += [
            "",
            "## 结构范围",
            "",
            "|组|类型|wave/TG|LDS 路径|A、B 宽度 B|可估价|组合数|候选数|",
            "|---|---|---|---|---|---|---|---|",
        ]
    for g in data["groups"]:
        lines.append(
            f"|{g['id']}|{g['dtype']}|{g['waves_per_tg']}|{g['staged'] or 'direct'} / {g['lds_layout']}|{g['global_widths_B']}|{g['eligible']}|{g['combinations']}|{len(g['candidates'])}|"
        )
    if data["sensitivity"]:
        stats = data["sensitivity"]
        unit = "TOPS" if data["query"]["dtype"] == "int8" else "TFLOP/s"
        lines += [
            "",
            "## 选择敏感性",
            "",
            f"固定 {stats['count']} 个候选（{stats['scope']}）。替代参数单独乘 0.9 / 1.1，仅为假设。未复算项的影响未知。",
            "",
        ]
        for k, v in [("scenarios", stats.get("scenarios")), *stats["tests"].items()]:
            if v:
                lines.append(
                    f"- {k}，名义 {v['nominal_best_Tops']:.5g} {unit}，并列第一 {len(v['nominal_leaders'])} 个。"
                )
                for case in v["cases"]:
                    effect = "全部替换" if case["disjoint"] else "集合变化" if case["changed"] else "集合不变"
                    lines.append(
                        f"  - {case['case']}，{case['best_Tops']:.5g} {unit}，{len(case['rank_changes'])} 个名次变化，"
                        f"第一名 {len(case['leaders'])} 个（{effect}），{', '.join(case['leaders'][:5])}"
                        + (" 等。" if len(case["leaders"]) > 5 else "。")
                    )
                if "pair_crossing" in v:
                    lines.append("  - 两方案交点区间 " + fmt(v["pair_crossing"]))
    if data["diagnostics"]:
        lines += [
            "",
            "## 快照诊断（含本次未使用项）",
            "",
            *(f"- {k} {fmt(v)}" for k, v in data["diagnostics"].items()),
        ]
    lines += ["", "## 参数及来源", "", "|字段|单位|值|来源或状态|", "|---|---|---|---|"]
    lines.extend(
        f"|{r['id']}|{r['unit']}|{r['value']}|{r['source'] or r['status']}|" for r in data["requirements"]
    )
    return "\n".join(lines) + "\n"


def files(data, report):
    return {
        report.with_suffix(".probe_requests.json"): json.dumps(
            data, ensure_ascii=False, indent=2, allow_nan=False
        )
        + "\n",
        report.with_suffix(".probe_requests.md"): markdown(data),
    }


def publish(data, report, reserved):
    out = files(data, report)
    if (
        len({p.resolve() for p in out}) != 2
        or {p.resolve() for p in out} & {p.resolve() for p in reserved if p}
        or any(p.is_dir() for p in out)
    ):
        raise ValueError("探针需求报告不能覆盖输入或其他产物")
    publish_files(out)
    print(headline(data), *out, sep="\n")


def audit_cli(argv):
    parser = argparse.ArgumentParser(description="离线审计完整快照，不运行 hw_prob")
    parser.add_argument("--profile", "--json", type=Path, default=PROFILE_PATH)
    parser.add_argument("--report", type=Path, default=PROFILE_PATH.parent.parent / "out" / "audit.md")
    args = parser.parse_args(argv)
    try:
        data = build(Scope(Snapshot(args.profile)))
        publish(data, args.report, [args.profile, PROFILE_PATH, args.report])
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc) + "\n")
    if data["summary"]["status"] != "ok":
        parser.exit(1)
