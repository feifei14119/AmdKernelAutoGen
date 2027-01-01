"""Publish audited L2 sources. A tested challenger is promoted only if every gate passes."""

import argparse
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT.parents[1]), str(ROOT)]
from asm_opt.comparison import compare
from asm_opt.core import digest, read, require, save, sha, snapshot
from asm_opt.frontend import parse
from asm_opt.micro import portfolio
from asm_opt.reorder import edit

from workflow.handoff import selection_path
from workflow.handoff import check_queue, write, baselines
from S5_isaOpt.engine import decision


def collect(run, selected, row, out):
    key = row["symbol"]
    folder = run / key
    r = read(folder / "result.json")
    tested = r["tested"]
    trial = folder / "candidates" / tested
    variant = next(
        v
        for f in [folder / "archive.json", *sorted(folder.glob("refine_*.json"))]
        for v in read(f)["legal"]
        if v["id"] == tested
    )

    def identity(d):
        return dict(source_sha256=sha(d / "build/kernel.s"), co_sha256=sha(d / "build/kernel.co"))

    def proof(d, reference):
        receipt = read(d / f"verify_{reference}.json")
        return dict(
            identity=receipt["identity"],
            cases=len(receipt["cases"]),
            outputs=receipt["verified"],
            seeds=receipt["bitwise_seeds"],
        )

    promoted = r["status"] == "WIN"
    chosen = trial if promoted else folder / "baseline"
    source = trial / "kernel.s" if promoted else selected / row["source"]
    (out / row["source"]).write_bytes(source.read_bytes())
    report = f"report/{key}.json"
    detail = dict(
        symbol=key,
        problem=r["problem"],
        device=r["device"],
        model_us=r["model_us"],
        asm=identity(folder / "baseline"),
        l1=identity(folder / "baseline") | dict(id=row["parent"]),
        tested=identity(trial) | {k: variant[k] for k in ("id", "family", "actions")},
        verification=dict(
            used=proof(chosen, "asm"), vs_asm=proof(trial, "asm"), vs_l1=proof(trial, "l1")
        ),
        timings=r["timings"],
        finalists=r["finalists"],
        trials=r["trials"],
        stop=r["stop"],
        pending=len(r["pending"]),
        projection=variant["projection"],
        baseline_projection=r["baseline_projection"],
        att_ticks={k: v["median"] for k, v in r["traces"].items()},
        coverage=r["coverage"],
    )
    save(out / report, detail)
    return (
        row
        | identity(chosen)
        | dict(
            report=report,
            report_sha256=sha(out / report),
            status=r["status"],
            tested=tested,
            adopted=r["recommended"],
        )
    )


def comparison(folder, m):
    lines = [
        "# GEMM isa_opt 选用清单",
        "",
        f"计划 `{m['plan_sha256']}`。链接指向最终可汇编源码，右侧数据对应受测 L2。",
        "",
        "|槽|K|最终源码|采用|L1 μs|L2 μs|L1/L2（区间）|复测|ASM/L2|判定与样本|",
        "|---:|---:|---|---|---:|---:|---|---:|---:|---|",
    ]
    for row in m["candidates"]:
        t = read(folder / row["report"])["timings"]
        c = t["confirm"]
        lo, hi = c["interval"]
        ci = f"{lo:.4f}–{hi:.4f}" if lo is not None else "未确定"
        adopted = (
            "L2" if row["adopted"] != "l1" else ("原 ASM" if row["parent"] == "baseline" else "L1")
        )
        lines.append(
            f"|{row['slots']}|{row['problem']['k']}|[{row['source']}]({row['source']})|{adopted}|{c['baseline_us']:.4f}|{c['candidate_us']:.4f}|{c['ratio']:.4f} ({ci})|{t['replicate']['ratio']:.4f}|{t['asm']['ratio']:.4f}|[{row['status']}]({row['report']})|"
        )
    lines += [
        "",
        "倍率取配对时间比的中位数，大于 1 表示受测版本更快。仅 WIN 采用 L2，其余沿用直接父版本，不跨 K 排名。",
        "",
        "父版本、受测版本与最终采用版本分别见 [manifest.json](manifest.json) 的 `parent`、`tested`、`adopted`。",
        "",
    ]
    text = "\n".join(lines)
    if m["version"] == 2:
        return text.replace("GEMM isa_opt", "GEMM optL2")
    return text.replace("L1", "组调度" if m["version"] == 3 else "ASM 基准").replace("L2", "isa_opt")


def verify(folder, rebuild=False):
    require(
        folder.is_dir()
        and not folder.is_symlink()
        and not any(p.is_symlink() for p in folder.rglob("*")),
        "invalid selection directory",
    )
    m = read(folder / "manifest.json")
    require(
        m["version"] in (2, 3, 4)
        and re.fullmatch("[0-9a-f]{64}", folder.name)
        and m["plan_sha256"] == folder.name,
        "selection format",
    )
    check_queue(m["queue"])
    policy = m["config"]["policy"]
    rows = m["candidates"]
    require(
        [r["symbol"] for r in rows] == m["queue"] and policy["max_confirmations"] >= 8 * len(rows),
        "incomplete selection",
    )
    if m["config"].get("scheduler"):
        portfolio.validate(m["config"], len(rows))
    files = {"comparison.md", "manifest.json"}
    for row in rows:
        key = row["symbol"]
        require(
            re.fullmatch(r"[A-Za-z_]\w*", row["kernel_symbol"])
            and row["source"] == row["kernel_symbol"] + ".s"
            and row["source"] not in files
            and row["report"] == f"report/{key}.json"
            and key == "s_" + row["semantic_sha256"][:16],
            "invalid path or symbol",
        )
        for field in ["source", "report"]:
            require(sha(folder / row[field]) == row[field + "_sha256"], "changed " + row[field])
            files.add(row[field])
        d = read(folder / row["report"])
        t = d["timings"]
        require(
            d["symbol"] == key
            and d["problem"] == row["problem"]
            and row["parent"] == d["l1"]["id"]
            and row["tested"] == d["tested"]["id"],
            "identity mismatch",
        )
        for tag in ("aa", "confirm", "replicate", "asm"):
            sample = t[tag]
            require(
                sample
                == dict(
                    problem=row["problem"],
                    samples=sample["samples"],
                    **compare(sample["samples"], policy),
                ),
                "invalid primary timing",
            )
        series = t["series"]
        ks = [r["problem"]["k"] for r in series["rows"]]
        require(
            series["policy"] == policy
            and len(series["rows"]) == 4
            and row["problem"] in [r["problem"] for r in series["rows"][:2]]
            and ks[1] > ks[0]
            and ks == [ks[0] + i * (ks[1] - ks[0]) for i in range(4)],
            "invalid K coverage",
        )
        for sample in series["rows"]:
            require(
                sample
                == dict(
                    problem=sample["problem"],
                    samples=sample["samples"],
                    **compare(sample["samples"], policy),
                ),
                "invalid K timing",
            )
        if m["config"].get("scheduler"):
            group = d["finalists"]
            hist = {z["id"]: z.get("ratio", 0) for z in d["trials"]}
            expected = portfolio.finalists(d["trials"], hist, m["config"]["scheduler"]["top_k"])
            require([z["id"] for z in group] == expected, "shortlist drift")
            for item in group:
                other = item["timings"]
                require(
                    other["aa"] == t["aa"]
                    and item["screen"] == hist[item["id"]]
                    and other["series"]["policy"] == policy
                    and [x["problem"] for x in other["series"]["rows"]]
                    == [x["problem"] for x in series["rows"]]
                    and all(
                        other[k]["problem"] == row["problem"]
                        for k in ("confirm", "replicate", "asm")
                    )
                    and item["status"] == decision(other, d["model_us"]),
                    "confirmation drift",
                )
                for sample in [other[k] for k in ("confirm", "replicate", "asm")] + other["series"][
                    "rows"
                ]:
                    require(
                        sample
                        == dict(
                            problem=sample["problem"],
                            samples=sample["samples"],
                            **compare(sample["samples"], policy),
                        ),
                        "invalid finalist timing",
                    )
            picked = portfolio.winner(group)
            require(
                picked["id"] == row["tested"] and picked["timings"] == t, "finalist selection drift"
            )
        status = decision(t, d["model_us"])
        require(
            row["status"] == status
            and row["adopted"] == (row["tested"] if status == "WIN" else "l1"),
            "unconfirmed promotion",
        )
        picked = d["tested" if status == "WIN" else "l1"]
        require(
            all(row[k] == picked[k] for k in ["co_sha256", "source_sha256"]), "source or CO drift"
        )
        for name, obj, ref in [
            ("used", picked, "asm"),
            ("vs_asm", d["tested"], "asm"),
            ("vs_l1", d["tested"], "l1"),
        ]:
            v = d["verification"][name]
            require(
                v["identity"] == d["device"] | dict(base=d[ref]["co_sha256"], co=obj["co_sha256"])
                and v["seeds"] == [0, 37]
                and v["cases"] >= 4
                and v["outputs"] > 0,
                "missing verification",
            )
        p = parse((folder / row["source"]).read_text())
        order, fixes = edit(len(p.code), d["tested"]["actions"], "L2", [])
        require(digest([order, fixes])[:20] == row["tested"], "action mismatch")
        if status != "WIN":
            require(
                digest(p.render(order, fixes).encode()) == d["tested"]["source_sha256"],
                "trial drift",
            )
        if rebuild:
            from asm_opt.harness import build

            with TemporaryDirectory() as tmp:
                built = build(
                    Path(tmp) / "build", p.source, row["kernel_symbol"], list(range(len(p.code)))
                )
                require(built["co"] == row["co_sha256"], "rebuilt CO mismatch")
    require(
        {str(f.relative_to(folder)) for f in folder.rglob("*") if f.is_file()} == files
        and (folder / "comparison.md").read_text() == comparison(folder, m),
        "selection inventory or report drift",
    )
    return rows


def export(run):
    from S5_isaOpt.audit import audit

    run = run.resolve()
    job = read(run / "run.json")
    require(job["gpu"] is True, "need GPU confirmation")
    selected = Path(job["kernels"])
    require(
        job["gpu"] is True and job["queue"] == read(Path(job["plan"]))["validation_order"],
        "need complete GPU queue",
    )
    evidence = sha(run / "evidence.json")
    audit(run)
    plan = Path(job["plan"])
    dest = selection_path(HERE, sha(plan), evidence)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp) / dest.name
        (out / "report").mkdir(parents=True)
        rows = [collect(run, selected, row, out) for row in baselines(plan)]
        write(
            out / "manifest.json",
            dict(
                version=4,
                plan=os.path.relpath(plan, ROOT),
                plan_sha256=dest.name,
                run=os.path.relpath(run, ROOT),
                evidence_sha256=evidence,
                baseline_sha256=job["baseline_sha256"],
                queue=job["queue"],
                config=job["config"],
                model=job["model"],
                advisor=job["advisor"],
                candidates=rows,
            ),
        )
        (out / "comparison.md").write_text(comparison(out, read(out / "manifest.json")))
        verify(out)
        require(sha(run / "evidence.json") == evidence, "changed evidence")
        if dest.exists():
            verify(dest)
            require(snapshot(out) == snapshot(dest), "different selection already exists")
        else:
            out.rename(dest)
    return dest


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("action", choices=["export", "verify", "rebuild"])
    a.add_argument("directory", type=Path)
    args = a.parse_args()
    folder = export(args.directory) if args.action == "export" else args.directory
    print("selected", folder)
    for row in verify(folder, args.action == "rebuild"):
        print(row["symbol"], row["adopted"], folder / row["source"])
