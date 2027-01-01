"""Standalone offline Design/ASM/ASM 基准/isa_opt report from an immutable experiment."""

from html import escape
from pathlib import Path

from asm_opt.analysis import dependencies
from asm_opt.core import canonical, read, save
from asm_opt.frontend import parse

from asm_opt_plugin.baseline import Baseline

HERE = Path(__file__).resolve().parent
HEAD = [
    "候选",
    "槽",
    "K",
    "下界 μs",
    "ASM 基准 μs",
    "受测 isa_opt μs",
    "ASM 基准/isa_opt",
    "复测",
    "ASM/isa_opt",
    "判定",
    "采用",
]


def form(x):
    return "—" if x is None else f"{x:.4f}"


def line(r):
    t = r["timings"]
    c = t.get("confirm", {})
    return [
        r["symbol"],
        str(r["slots"]),
        str(r["problem"]["k"]),
        form(r["model_us"]),
        form(c.get("baseline_us")),
        form(c.get("candidate_us")),
        *[form(t.get(k, {}).get("ratio")) for k in ("confirm", "replicate", "asm")],
        r["status"],
        r.get("recommended", "待测"),
    ]


def table(header, rows):
    return (
        "\n".join(
            "| " + " | ".join(map(str, row)) + " |"
            for row in [header, ["---"] * len(header), *rows]
        )
        + "\n"
    )


def report(folder, job, r, dest):
    dest.mkdir(parents=True, exist_ok=True)
    b = Baseline(job["plan"], r["symbol"])
    p = parse(b.source.read_text())
    ids = read(folder / "manifest.json")["l1_to_asm"]
    rows = {t["id"]: t for t in r["trials"]}
    variants = {}
    for file in [folder / "archive.json", *sorted(folder.glob("refine_*.json"))]:
        for v in read(file)["legal"]:
            key = v["id"]
            changes = [
                [i, ids[i], ids[j], v["fixes"].get(str(j))]
                for i, j in enumerate(v["order"])
                if i != j or str(j) in v["fixes"]
            ]
            variants.setdefault(
                key,
                dict(
                    id=key,
                    family=v["family"],
                    changes=changes,
                    model=v["model"],
                    projection=v["projection"],
                    score=v["score"],
                    interleaved=v["interleaved"],
                    proof=v["proof"],
                    ratio=rows.get(key, {}).get("ratio"),
                ),
            )
    notes = [
        "Design 的时间线是模型示例。混合指令队列只提供搜索顺序。实际判定使用独立 HIP event 样本。"
    ]
    trace = {}
    for k, path in [("asm", "baseline"), ("l1", "baseline"), ("l2", "candidates/" + r.get("tested", ""))]:
        if k in r["traces"]:
            trace[k] = read(folder / path / "diagnostics.json")
    text = f"""# GEMM isa_opt · {r["symbol"]}

[查看 ASM 与 isa_opt 对照](report.html) · [动作与拒绝证据](archive.json) · [父版本及适用范围](manifest.json)

{table(HEAD, [line(r)])}
直接父版本 `{r["parent"]}`。合法排程 {r["legal"]}，拒绝 {r["rejected"]}，待测 {len(r["pending"])}。受测 isa_opt 只有在两次独立确认和对 ASM 的确认均超过门槛、各 K 点非劣检查通过后才能采用。所有倍率为逐对时间比的中位数。

"""
    t = r["timings"]
    if t:
        text += f"""受测版本 [`{r["tested"]}`](candidates/{r["tested"]}/kernel.s)。原生问题 `{canonical(r["problem"])}`，设备与资源 `{canonical(r["device"])}`。

"""
        text += table(
            ["独立批次", "对照 μs", "受测 μs", "倍率", "下界", "上界", "判定"],
            [
                [
                    k,
                    form(t[k]["baseline_us"]),
                    form(t[k]["candidate_us"]),
                    form(t[k]["ratio"]),
                    *map(form, t[k]["interval"]),
                    t[k]["verdict"],
                ]
                for k in ("aa", "confirm", "replicate", "asm")
            ],
        )
        text += "\n## K 回归\n\n" + table(
            ["K", "ASM 基准 μs", "isa_opt μs", "倍率", "下界"],
            [
                [
                    v["problem"]["k"],
                    form(v["baseline_us"]),
                    form(v["candidate_us"]),
                    form(v["ratio"]),
                    form(v["interval"][0]),
                ]
                for v in t["series"]["rows"]
            ],
        )
        text += "\n## ATT 诊断\n\n" + table(
            [
                "版本",
                "完整 wave",
                "TileK 间隔",
                "入口等待",
                "LGKM",
                "VM",
                "矩阵 stall",
                "读 − 末 WMMA",
            ],
            [
                [
                    k,
                    v["complete"],
                    *[
                        v["median"][s]
                        for s in [
                            "interval",
                            "entry_wait",
                            "lgkm",
                            "vm",
                            "matrix_stall",
                            "next_read_minus_last_wmma",
                        ]
                    ],
                ]
                for k, v in trace.items()
            ],
        )
        a, z = [trace[k]["median"] for k in ("l1", "l2")]
        notes.append(
            f"相对 ASM 基准，采样 TileK 间隔变化 {z['interval'] - a['interval']:+g}、LGKM 变化 {z['lgkm'] - a['lgkm']:+g}、矩阵 stall 变化 {z['matrix_stall'] - a['matrix_stall']:+g} ATT ticks。窗口相关，不能推算整卡收益。"
        )
        if r["status"] != "WIN":
            notes.append("保留 ASM 基准。当前预算内没有满足全部条件的晋升证据。")
        if r["status"] == "REVIEW_BOUND":
            notes.append("低于模型下界，先核对身份、频率、计时单位和缓存条件。")
    if r.get("finalists"):
        text += "\n## 独立确认名单\n\n" + table(
            ["候选", "策略", "DS 与 WMMA 穿插", "初筛", "确认", "复测", "对 ASM", "判定"],
            [
                [
                    f"[{x['id']}](candidates/{x['id']}/kernel.s)",
                    rows[x["id"]]["family"],
                    "是" if rows[x["id"]]["interleaved"] else "否",
                    form(x["screen"]),
                    *[form(x["timings"][k]["ratio"]) for k in ("confirm", "replicate", "asm")],
                    x["status"],
                ]
                for x in r["finalists"]
            ],
        )
        text += f"\n停止原因 {r['stop']}。初筛仅用于分配确认预算。\n"
    text += "\n## 筛选与覆盖\n\n" + table(
        ["轮次", "变体", "策略", "稳态排序分", "穿插", "筛选倍率"],
        [
            [
                v["round"],
                f"[{k}](candidates/{k}/kernel.s)",
                v["family"],
                form(v["score"]),
                "是" if v["interleaved"] else "否",
                form(v.get("ratio")),
            ]
            for k, v in rows.items()
        ],
    )
    text += "\n" + table(
        ["策略", "合法", "筛选"],
        [[k, v["legal"], v["screened"]] for k, v in sorted(r["coverage"].items())],
    )
    text += "\n## 反馈\n\n" + "\n".join("- " + s for s in notes) + "\n"
    (dest / "report.md").write_text(text)
    save(dest / "report.json", dict(result=r, feedback=notes, profile=job["model"]))
    save(dest / "pending.json", r["pending"])
    save(
        dest / "handoff.json",
        dict(
            parent=r["parent"],
            tested=r.get("tested"),
            recommended=r.get("recommended"),
            decision=r["status"],
            alternatives=r["trials"],
            pending=r["pending"],
        ),
    )
    request = dict(
        parameter=(
            "gfx1100 混排跨轮消费、VMEM 干扰与多 wave 同步等待"
            if job["model"].get("measured_windows")
            else "gfx1100 WMMA + LDS 混合发射与完成等待"
        ),
        measured_windows=job["model"].get("measured_windows", 0),
        unit="ATT ticks",
        shape=r["problem"],
        source="hw_prob/gpu_sim_prob/baseline",
        scope=job["model"]["reason"],
        evidence={k: v["median"] for k, v in trace.items()},
        fallback="只用实测确认",
        experiment="对照已有窗口，加入下一轮对 DS 数据的消费、并发 VMEM 与同步，记录活跃 wave 和等待分布。",
    )
    save(dest / "probe_requests.json", [request])
    (dest / "probe_requests.md").write_text(
        "# 补测建议\n\n" + "\n".join(f"- **{k}** {v}" for k, v in request.items()) + "\n"
    )
    data = dict(
        result=r | trace,
        pipe=b.pipe,
        code=p.code,
        edges=dependencies(p)["edges"],
        windows=b.pipe["macro_bound"]["windows"],
        trials=list(variants.values()),
        notes=notes,
        header=HEAD,
        row=line(r),
        model=job["model"],
    )
    html = (
        (HERE / "timeline.html")
        .read_text()
        .replace("/*TIMING*/", (HERE.parent / "S1_design/pipeline_timing.js").read_text())
    )
    (dest / "report.html").write_text(
        html.replace("/*DATA*/", canonical(data).replace("<", r"\u003c"))
    )


def generate(root, dest):
    job = read(root / "run.json")
    batch = read(root / "summary.json")
    rows = []
    for r in batch["results"]:
        key = r["symbol"]
        report(root / key, job, r, dest / key)
        rows.append(line(r))
    save(dest / "comparison.json", dict(columns=HEAD, rows=rows, failed=batch["failed"]))
    title = "GEMM · isa_opt"
    notes = "同一行内比较。相同 K 的 ASM 基准 和 isa_opt 使用同一父版本，ASM 另行配对。未完成 " + str(
        batch["failed"]
    )
    (dest / "comparison.md").write_text(
        "# "
        + title
        + "\n\n"
        + notes
        + "\n\n"
        + table(HEAD, [[f"[{row[0]}]({row[0]}/report.md)", *row[1:]] for row in rows])
    )
    body = "".join(
        "<tr>"
        + "".join(
            f"<td>{escape(cell)}</td>"
            if j or not i
            else f'<td><a href="{cell}/report.html">{cell}</a></td>'
            for j, cell in enumerate(row)
        )
        + "</tr>"
        for i, row in enumerate([HEAD, *rows])
    )
    (dest / "index.html").write_text(f"""<!doctype html><meta charset="utf-8"><title>{title}</title>
<style>body{{margin:5vw;font:15px system-ui;color:#163445}}td{{padding:10px;border-bottom:1px solid #ccd9dc}}a{{color:#126c71}}tr:first-child{{background:#ecf3f6}}</style>
<h1>{title}</h1><p>选择候选查看 Design、ASM、isa_opt 的时间线与指令变换。</p><table>{body}</table><p>{escape(notes)}</p>""")
