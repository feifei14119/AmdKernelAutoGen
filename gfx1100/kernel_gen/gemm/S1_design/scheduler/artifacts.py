"""Index independent gzip members so any scored schedule can become a plan v3."""

import json
import os
from hashlib import sha256
from pathlib import Path

from scheduler.coverage import table
from scheduler.search import encode, unpack


def prepare(plan, dest, rows, frozen):
    blob = bytearray()
    for row in rows:
        data = frozen[row["id"]]
        row.update(offset=len(blob), size=len(data), member_sha256=sha256(data).hexdigest())
        blob.extend(data)
    archive = dest.with_suffix(".search.jsonl.gz")
    index = dest.with_suffix(".candidates.json")
    digest = sha256(blob).hexdigest()
    payload = encode(dict(archive_sha256=digest, candidates=rows))
    plan["automatic"]["archive"] = dict(
        archive=archive.name, index=index.name, sha256=digest, index_sha256=sha256(payload).hexdigest()
    )
    return {archive: bytes(blob), index: payload}


def extract(source, cid):
    plan = json.loads(source.read_bytes())
    from contract import validate_plan

    validate_plan(plan)
    if "archive" not in plan.get("automatic", {}):
        raise ValueError("需要自动调度 plan")
    a = plan["automatic"]["archive"]
    path = source.with_suffix(".candidates.json")
    if not path.is_file():
        path = source.with_name(a["index"])
    index = path.read_bytes()
    if sha256(index).hexdigest() != a["index_sha256"]:
        raise ValueError("候选索引校验失败")
    row = next((r for r in json.loads(index)["candidates"] if r["id"] == cid), None)
    if not row:
        raise ValueError(f"不存在的候选 {cid}")
    archive = source.with_suffix(".search.jsonl.gz")
    if not archive.is_file():
        archive = source.with_name(a["archive"])
    with archive.open("rb") as f:
        f.seek(row["offset"])
        data = f.read(row["size"])
    if sha256(data).hexdigest() != row["member_sha256"]:
        raise ValueError("候选归档校验失败")
    candidate = unpack(data, row)
    if candidate["symbol"] != cid:
        raise ValueError("候选索引与归档不匹配")
    plan.update(
        problem=candidate["problem"],
        model_reference=candidate["model_reference"],
        candidates=[candidate],
        design_order=[cid],
        validation_order=[cid],
        validation=dict(policy="extracted", requested=1),
    )
    if "knowledge_manifest" in plan:
        from knowledge_review import attach
        attach(plan, plan["knowledge_manifest"])
    # A plan-level relaxation belongs to its leading problem and layout.
    previous = plan.pop("pressure_floor", None)
    if previous is not None:
        from gemm_types import Problem
        from scheduler.pressure_floor import diagnose

        spec = candidate["problem"]
        problem = Problem(*(spec[k] for k in ("m", "n", "k", "dtype", "layout")), tuple(spec["padding"]))
        floor = diagnose(
            candidate["frozen_ir"], problem, plan["profile"],
            shared=previous["assumptions"].startswith("one-staged-pool"),
        )
        if floor:
            plan["pressure_floor"] = floor
    plan["automatic"]["extracted_from"] = plan["automatic"].pop("archive")
    return plan


def report(plan, dest, report_path, rows, *, have_archive=True):
    auto = plan["automatic"]
    probes = report_path.with_suffix(".missing_probes.json")
    web = report_path.with_suffix(".candidates.html")
    html = Path(__file__).with_name("candidates.html").read_text()
    embedded = (
        encode(dict(objective=plan["objective"], dtype=plan["problem"]["dtype"], candidates=rows))
        .decode()
        .replace("<", r"\u003c")
    )
    html = html.replace("<!--DATA-->", embedded)

    def link(path):
        return os.path.relpath(path, report_path.parent)

    stats = auto["coverage"]
    r = plan["candidates"][0]["assessment"]
    bound = r["bound"]
    scenarios = ", ".join(auto["best_rates"])
    unit = "TOPS" if plan["problem"]["dtype"] == "int8" else "TFLOP/s"
    lines = [
        "### 离线自动排程与搜索覆盖",
        "",
        f"共 {stats['eligible_before_budget']:,} 个通过初筛的结构组合（含重叠范围），"
        f"候选池 {stats['pool']} 个，评估 {stats['attempts']} 个结构，保留 {len(rows)} 个不同的合法流水。"
        "未进入预算的结构仍可能有更优解。停止条件见 automatic.stop，结构反馈见 automatic.structures。",
        "",
        "资源及依赖淘汰 " + json.dumps(plan["rejected_counts"], ensure_ascii=False),
        "",
        *table(stats["groups"], unit),
        f"首选每轮资源下界 {bound['resource']:.2f} 周期，循环依赖下界 {bound['recurrence']:.2f} 周期。"
        f"在固定操作和同步结构下的稳态上限 {bound['upper_Tops']:.2f} {unit}，"
        f"资源下界 / 稳态下界为 {bound['efficiency']:.2%}。该上限不保证可达。",
        "",
        f"首选 LDS 操作数为 {r['structure']['staged'] or '无'}。"
        f"VMEM 最小窗口余量 {bound['vmem_margin']:.2f} sclk。",
        "",
        f"场景 {scenarios}。敏感性场景是独立假设，不代表概率或硬件实测。"
        f"场景非支配解 {sum('scenario_front' in x['reasons'] for x in rows)} 个。"
        "同分候选、不同结构和资源权衡保留在全量索引中。",
        "",
        "|候选|结构|预取 / copy / 片段 / 提前写 / 提前读|名义吞吐上界|最大相对损失|保留原因|",
        "|---|---|---|---:|---:|---|",
    ]
    relevant = sorted(
        rows, key=lambda x: ("scenario_front" not in x["reasons"], "robust" not in x["reasons"], x["rank"])
    )
    for x in relevant[:12]:
        lines.append(
            f"|{x['id']}|{x['family']}|{x['tile']['prefetch']} / {x['structure']['copies']} / {x['tile']['vgpr_buffers']} / {x['structure']['write_lead']} / {x['structure']['read_lead']}|{x['rates']['nominal']:.3f}|"
            f"{x['worst_loss']:.2%}|{', '.join(x['reasons']) or '按分数保留'}|"
        )
    lines += [
        "",
        "后续优先比较同分结构的隐藏余量、各场景排名翻转和不同资源预算。"
        "静态检查通过只说明模型内的槽、依赖与累加覆盖合格。",
        "",
        f"[全部候选](<{web.name}>) · [探针缺项](<{probes.name}>) · "
        f"[索引](<{link(dest.with_suffix('.candidates.json'))}>)"
        + (f" · [冻结归档](<{link(dest.with_suffix('.search.jsonl.gz'))}>)" if have_archive else ""),
        "",
    ]
    return "\n".join(lines), {
        web: html,
        probes: json.dumps(auto["missing_probes"], ensure_ascii=False, indent=2),
    }
