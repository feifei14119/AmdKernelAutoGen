"""Assemble a checked four-stage delivery without running a GPU."""

import argparse
import os
from time import time_ns
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from workflow import clean

ROOT = clean.ROOT
sys.path[:0] = [str(ROOT.parents[1]), str(ROOT / "S1_design")]
from asm_opt.core import canonical, digest, read, require, sha
from asm_opt.frontend import parse
from asm_opt.reorder import edit

from asm_opt_plugin.baseline import Baseline
from peekperf_regression import att_gaps
from peekperf_regression import cost_gap
from workflow.result_portal import flat_isa, overview, install
from workflow.handoff import check_pins
from workflow.handoff import baselines, check_files, write
from S5_isaOpt import selection as l2


def receipt(folder, manifest, level):
    run = (ROOT / manifest["run"]).resolve()
    require(run.is_relative_to((ROOT / level / "runs").resolve()), "expected local experiment")
    require(sha(run / "evidence.json") == manifest["evidence_sha256"], "wrong evidence")
    check_files(run)
    job = read(run / "run.json")
    require(
        job["gpu"]
        and job["queue"] == manifest["queue"]
        and sha(job["plan"]) == manifest["plan_sha256"],
        "experiment mismatch",
    )
    tools = job.get("tools", job.get("tool_files", {})).copy()
    require(job["baseline_sha256"] == manifest["baseline_sha256"], "wrong ASM reference")
    check_pins(run, job, tools)
    return run


def metrics(row, ref, b, base, t2):
    key = row["symbol"]
    require(
        all(
            row[k] == ref[k]
            for k in (
                "symbol",
                "problem",
                "parent",
                "semantic_sha256",
                "kernel_symbol",
                "launch_contract",
                "slots",
                "source",
            )
        ),
        "selection identity mismatch",
    )
    require(
        row["problem"] == base.cand["problem"]
        and row["kernel_symbol"] == base.cand["kernel_symbol"]
        and row["semantic_sha256"] == base.cand["semantic_sha256"]
        and row["launch_contract"] == base.cand["launch_contract"]
        and row["slots"] == base.slots,
        "not this design",
    )
    require(
        b["asm"] == dict(source_sha256=sha(base.source), co_sha256=sha(base.co))
        and b["model_us"] == base.gap["reference"]["model_us"],
        "baseline drift",
    )
    require(
        b["l1"]
        == dict(id=ref["parent"], source_sha256=ref["source_sha256"], co_sha256=ref["co_sha256"]),
        "parent bytes mismatch",
    )
    require(
        b["timings"] == t2["timings"]
        and row["status"] == t2["status"]
        and row["adopted"] == t2["recommended"]
        and row["tested"] == t2["tested"],
        "report mismatch",
    )
    t = b["timings"]
    c = t["confirm"]
    level = "isa_opt" if row["status"] == "WIN" else "asm"
    final = c["candidate_us"] if level == "isa_opt" else c["baseline_us"]
    ratio = t["asm"]["ratio"] if level == "isa_opt" else 1
    p = row["problem"]
    flops = 2 * p["m"] * p["n"] * p["k"] / 1e6

    def paired(v):
        return {k: v[k] for k in ("ratio", "baseline_us", "candidate_us", "interval", "verdict")}

    return dict(
        symbol=key,
        problem=p,
        slots=row["slots"],
        tile=row["launch_contract"]["tile"],
        device=b["device"]["device"],
        resources=b["device"]["compiled"],
        model_us=b["model_us"],
        model_tflops=flops / b["model_us"],
        hip_verified=read(base.report / "hip.json")["verification"]["verified_outputs"],
        asm_us=base.gap["measurement"]["median_us"],
        asm_tflops=base.gap["measurement"]["rate_Tops"],
        l2=paired(c),
        l2_status=row["status"],
        l2_tested=row["tested"],
        family=b["tested"]["family"],
        replicate=paired(t["replicate"]),
        vs_asm=paired(t["asm"]),
        series=[dict(k=x["problem"]["k"], **paired(x)) for x in t["series"]["rows"]],
        att_ticks=b["att_ticks"],
        coverage=b["coverage"],
        level=level,
        final_us=final,
        final_tflops=flops / final,
        final_ratio=ratio,
        attainment=b["model_us"] / final,
        source="kernels/" + row["source"],
        source_sha256=row["source_sha256"],
        co_sha256=row["co_sha256"],
    )


def alternatives(run, evidence, record, out):
    """Keep the confirmed alternatives reproducible even after archiving local traces."""
    if not record.get("finalists"):
        return {}
    require(
        all(
            record[k] == evidence[k] for k in ("finalists", "trials", "stop", "baseline_projection")
        ),
        "search evidence differs from run",
    )
    folder = run / record["symbol"]
    trials = {r["id"]: r for r in record["trials"]}
    scores = sorted(set(t["score"] for t in trials.values()))
    results = []
    for f in record["finalists"]:
        key = f["id"]
        require(
            len(key) == 20 and all(c in "0123456789abcdef" for c in key), "invalid candidate ID"
        )
        candidate = folder / "candidates" / key
        build = read(candidate / "build/build.json")
        require(
            sha(candidate / "kernel.s") == build["source"]
            and sha(candidate / "build/kernel.co") == build["co"] == trials[key]["co"]
            and all(
                read(candidate / ("verify_" + ref + ".json"))["co_sha256"] == build["co"]
                for ref in ("asm", "l1")
            ),
            "alternative proof mismatch",
        )
        src = Path("alternatives") / record["symbol"] / (key + ".s")
        (out / src).parent.mkdir(parents=True, exist_ok=True)
        (out / src).write_bytes((candidate / "kernel.s").read_bytes())
        require(sha(out / src) == build["source"], "alternative source mismatch")
        results.append(
            dict(
                id=key,
                source=str(src),
                sha256=build["source"],
                co=build["co"],
                status=f["status"],
                family=trials[key]["family"],
                interleaved=trials[key]["interleaved"],
                screen=f["screen"],
                confirm=f["timings"]["confirm"]["ratio"],
                replicate=f["timings"]["replicate"]["ratio"],
                vs_asm=f["timings"]["asm"]["ratio"],
            )
        )
    # Preserve the actual cuts in the operator's first mixed window for the chart.
    domain = read(folder / "manifest.json")["domain"]
    regions = domain["regions"]
    code = read(folder / "analysis.json")["code"]
    window = next(
        (
            ws[0]
            for ws in regions
            if len(ws[0]) == 21 and sum(code[j]["op"] == "ds_load_b128" for j in ws[0]) == 12
        ),
        [],
    )
    samples = []
    for file in [folder / "archive.json", *sorted(folder.glob("refine_*.json"))]:
        for variant in read(file)["legal"]:
            key = variant["id"]
            if key not in trials:
                continue
            trial = trials[key]
            if "ratio" not in trial:
                continue
            group = next(
                (
                    w
                    for ws in regions
                    for w in ws
                    if len(w) == 21 and any(variant["order"][i] != i for i in w)
                ),
                window,
            )
            ops = [code[variant["order"][i]]["op"] for i in group]
            pattern = "".join(
                "D" if op == "ds_load_b128" else "M" if op.startswith("v_wmma") else "·"
                for op in ops
            )
            refs = variant["projection"]["windows"]
            samples.append(
                dict(
                    id=key,
                    family=trial["family"],
                    round=trial["round"],
                    ratio=trial["ratio"],
                    pattern=pattern,
                    score=trial["score"],
                    model_rank=scores.index(trial["score"]) + 1,
                    interleaved=trial["interleaved"],
                    reference=refs[0]["reference"]["median"]
                    if refs and refs[0]["reference"]
                    else None,
                )
            )
    require(
        len(samples) == sum("ratio" in t for t in trials.values()), "missing screened alternative"
    )
    return dict(
        finalists=results,
        screened=sorted(samples, key=lambda r: -r["ratio"]),
        pending=len(record["pending"]),
        stop=record["stop"],
        legal=record["legal"],
        rejected=record["rejected"],
        baseline=record["baseline_projection"],
    )


def markdown(data):
    out = [
        "# GEMM 四阶段交付",
        "",
        "最终源码统一为 Flat ISA。CO 摘要对应原始实测版本。",
        "",
        f"计划 `{data['plan_sha256']}` · [真机对照](index.html) · [摘要清单](manifest.json)",
        "",
        "|槽|M × N × K|理论上界 TFLOP/s|HIP|ASM μs|受测 isa_opt μs|采用源码|最终 μs|最终 TFLOP/s|对 ASM 倍率|",
        "|---:|---|---:|---|---:|---:|---|---:|---:|---:|",
    ]
    for r in data["rows"]:
        shape = " × ".join(str(r["problem"][k]) for k in "mnk")
        out.append(
            f"|{r['slots']}|{shape}|{r['model_tflops']:.2f}|通过|{r['asm_us']:.4f}|{r['l2']['candidate_us']:.4f}|[{r['level']}]({r['source']})|{r['final_us']:.4f}|{r['final_tflops']:.2f}|{r['final_ratio']:.4f}×|"
        )
    out.extend(
        [
            "",
            "## 采用版本与 Design 的差距（μs）",
            "",
            "|槽|达成率|理论 / 拟合每 TileK|固定项差|稳态累计差|确认与拟合差|总差距|",
            "|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in data["rows"]:
        g = r["gap"]
        out.append(
            f"|{r['slots']}|{100 * r['attainment']:.2f}%|{g['model_per_tile']:.5f} / {g['fitted_per_tile']:.5f}|{g['fixed_delta']:.4f}|{g['steady_delta']:.4f}|{g['residual']:.4f}|{g['total']:.4f}|"
        )
    out.extend(
        [
            "",
            "固定项差以四点 K 拟合截距减去整核模型时间扣除各轮稳态时间后的余量。稳态累计差为斜率差乘原生 TileK 数。余下为主确认与独立拟合之差。三项相加为最终耗时减模型耗时。截距无法单独识别派发、首填或写回。",
            "",
        ]
    )
    for r in data["rows"]:
        for x in r["gap"]["points"]:
            if x["below_dispatch"] or x["below_device"]:
                issue = "设备模型" if x["below_device"] else "派发参考值"
                out.append(
                    f"- {r['slots']} 槽 K={x['k']} 实测 {x['measured_us']:.4f} μs 低于{issue}，需复核该工作点。"
                )
    if any(r["search"] for r in data["rows"]):
        out.extend(
            [
                "",
                "## isa_opt 独立确认",
                "",
                "下表保留进入确认的源码。正式采用版本见上表，未晋升的源码只供对照。",
                "",
                "|槽|候选源码|策略|DS 与 WMMA 穿插|初筛|确认|复测|判定|",
                "|---:|---|---|---|---:|---:|---:|---|",
            ]
        )
        for r in data["rows"]:
            for x in r["search"].get("finalists", []):
                out.append(
                    f"|{r['slots']}|[{x['id']}]({x['source']})|{x['family']}|{'是' if x['interleaved'] else '否'}|{x['screen']:.4f}|{x['confirm']:.4f}|{x['replicate']:.4f}|{x['status']}|"
                )
    return "\n".join(
        out
        + [
            "",
            data["note"],
            "",
            "各候选的配对区间、K 回归、ATT 与摘要见 [summary.json](summary.json)。",
            "",
        ]
    )


def export_kernel(out, info, measured):
    """Keep the measured source identity separate from the downloadable Flat ISA."""
    require(sha(measured) == info["source_sha256"], "kernel changed")
    source = measured.read_text()
    flat = flat_isa(source)
    info["measured_source_sha256"] = info["source_sha256"]
    if source != flat:
        (out / "evidence" / (info["symbol"] + ".measured.s")).write_bytes(measured.read_bytes())
    dest = out / info["source"]
    dest.write_text(flat)
    info["source_sha256"] = sha(dest)


def kernel_record(row, version):
    keys = ["symbol", "level", "source", "source_sha256", "co_sha256"]
    if version == 2:
        keys.append("measured_source_sha256")
    return {k: row[k] for k in keys}


def generate(plan, second, out):
    n = read(second / "manifest.json")
    parents = baselines(plan)
    require(n["plan_sha256"] == sha(plan) and n["baseline_sha256"] == digest(parents)
            and n["queue"] == read(plan)["validation_order"], "incomplete or mixed batch")
    chosen = l2.verify(second)
    run = receipt(second, n, "S5_isaOpt")
    (out / "kernels").mkdir()
    (out / "evidence").mkdir()
    rows = []
    for ref, row in zip(parents, chosen, strict=True):
        key = row["symbol"]
        b = read(second / row["report"])
        base = Baseline(plan, key)
        t2 = read(run / key / "result.json")
        info = metrics(row, ref, b, base, t2)
        info["search"] = alternatives(run, b, t2, out)
        info["gap"] = cost_gap.analyze(base, b["timings"]["series"], info)
        info["att_gaps"] = att_gaps.analyze(run / key, row["tested"])
        require(
            all(
                v["median_interval"] == info["att_ticks"][k]["interval"]
                for k, v in info["att_gaps"].items()
            ),
            "ATT summary drift",
        )
        p = parse(base.source.read_text())
        order, fixes = edit(len(p.code), b["tested"]["actions"], "L2", [])
        require(
            digest(p.render(order, fixes).encode()) == b["tested"]["source_sha256"],
            "L2 action drift",
        )
        info["l2_report"] = os.path.relpath(run / key / "report.html", ROOT / "S5_isaOpt/out/hardware")
        (out / "evidence" / f"{key}.asm.json").write_bytes((base.report / "verify.json").read_bytes())
        (out / "evidence" / f"{key}.l2.json").write_bytes((second / row["report"]).read_bytes())
        export_kernel(out, info, second / row["source"])
        rows.append(info)
    data = dict(
        plan_sha256=sha(plan),
        rows=rows,
        kernel_format="flat",
        note="各行只比较同一问题。ASM 为基线测量，isa_opt 为指令调度确认批次的受测耗时。最终耗时取 isa_opt 主确认批次中实际采用一侧的中位数。倍率取所采用版本与 ASM 独立配对的时间比中位数。",
    )
    write_reports(out,data)
    write(
        out / "manifest.json",
        dict(
            version=2,
            kernel_format="flat",
            plan_sha256=sha(plan),
            queue=n["queue"],
            selections=[
                dict(
                    path=os.path.relpath(f, ROOT),
                    manifest_sha256=sha(f / "manifest.json"),
                    evidence_sha256=h["evidence_sha256"],
                )
                for f, h in [(second, n)]
            ],
            kernels=[kernel_record(r, 2) for r in rows],
            files={str(f.relative_to(out)): sha(f) for f in sorted(out.rglob("*")) if f.is_file()},
        ),
    )


def write_reports(out, data):
    rows = data["rows"]
    overview(
        out,
        "hardware",
        f"{len(rows)} 个实测版本 · 计划 {data['plan_sha256'][:12]}",
        [
            (f"{r['slots']} 槽 · {r['level']} · {r['final_tflops']:.2f} TFLOPS", r["source"])
            for r in rows
        ],
    )
    write(out / "summary.json", data)
    (out / "summary.md").write_text(markdown(data))
    html = (
        (Path(__file__).with_name("result.html"))
        .read_text()
        .replace("/*DATA*/", canonical(data).replace("<", r"\u003c"))
    )
    (out / "index.html").write_text(html)


def verify(folder):
    clean.check(folder)
    m = read(folder / "manifest.json")
    if m["version"] in (3, 4):
        from S5_isaOpt.diagnostics.online_report import verify as check_core
        return check_core(folder, raw=m["version"] == 3)
    actual = {
        str(f.relative_to(folder)): sha(f)
        for f in clean.formal_files(folder)
        if f.is_file() and f != folder / "manifest.json"
    }
    require(m["files"] == actual, "delivery contents changed")
    d = read(folder / "summary.json")
    require(
        m["version"] in (1, 2)
        and (m["version"] == 1 or m["kernel_format"] == d["kernel_format"] == "flat")
        and m["plan_sha256"] == d["plan_sha256"]
        and m["queue"] == [r["symbol"] for r in d["rows"]]
        and m["kernels"] == [kernel_record(r, m["version"]) for r in d["rows"]],
        "wrong delivery",
    )
    for r in d["rows"]:
        require(actual[r["source"]] == r["source_sha256"], "kernel drift")
        if m["version"] == 2:
            selected = folder / r["source"]
            measured = selected
            if r["measured_source_sha256"] != r["source_sha256"]:
                measured = folder / "evidence" / (r["symbol"] + ".measured.s")
            promoted = r["level"] in ("L2", "isa_opt")
            report = "evidence/" + r["symbol"] + ".l2.json"
            require(report in actual, "missing selection evidence")
            evidence = read(folder / report)
            ref = evidence["tested" if promoted else "l1"]
            require(
                sha(measured) == r["measured_source_sha256"] == ref["source_sha256"]
                and r["co_sha256"] == ref["co_sha256"]
                and selected.read_text() == flat_isa(measured.read_text()),
                "flat kernel differs from measured selection",
            )
        for x in r.get("search", {}).get("finalists", []):
            require(actual[x["source"]] == x["sha256"], "alternative drift")
            if r["level"] in ("L2", "isa_opt") and r["l2_tested"] == x["id"]:
                require(
                    x["status"] == "WIN"
                    and x["sha256"] == r.get("measured_source_sha256", r["source_sha256"]),
                    "promotion mismatch",
                )
    return m


def publish(plan, second):
    dest = ROOT / "S5_isaOpt/out/hardware"
    with TemporaryDirectory(dir=ROOT) as tmp:
        out = Path(tmp) / "hardware"
        out.mkdir()
        generate(plan, second, out)
        verify(out)
        clean.check(dest)
        if (dest / "manifest.json").exists():
            verify(dest)
            if clean.formal_snapshot(dest) == clean.formal_snapshot(out):
                return dest
        install(out,dest,archive="run-"+str(time_ns()))
    return dest


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    for k in ["plan", "isa-opt"]:
        cli.add_argument("--" + k, type=Path)
    args = cli.parse_args()
    with clean.locked():
        if not args.verify:
            require(all([args.plan, args.isa_opt]), "supply --plan --isa-opt")
            publish(args.plan.resolve(), args.isa_opt.resolve())
        result = verify(ROOT / "S5_isaOpt/out/hardware")
        count = 1 if result.get("schema") == "core-winner/1" else len(result["kernels"])
        print("verified", count, ROOT / "S5_isaOpt/out/index.html")
