"""Verify synthesized Design representatives without replacing production kernels."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[1]), str(ROOT / "S1_design")]
from S3_asm.generate import admit, layout
from asm_opt.core import read, require, save, sha
from contract import validate_plan
from S3_asm import gpu_baseline


def select(plans, symbols):
    selected = {}
    for plan in plans:
        data = read(plan)
        validate_plan(data)
        for row in data["candidates"]:
            name = row["symbol"]
            if name not in data["validation_order"] or "rings" not in row["frozen_ir"]:
                continue
            if symbols and name not in symbols:
                continue
            if name in selected:
                require(
                    selected[name][2]["ir_sha256"] == row["ir_sha256"],
                    "different IR under same ID",
                )
                continue
            selected[name] = (plan, data, row)
    require(
        selected and (not symbols or set(symbols) == selected.keys()),
        "expected synthesized representatives in validation_order",
    )
    return selected


def report(out, rows):
    lines = [
        "# Design 合成方案真机基准",
        "",
        "仅核验所列合成候选。三个版本均全量校验后才记为通过。ASM 为 Mode 2。输出列记录每波物理容量和实际调度。",
        "",
        "|候选与流水|TG tile|输入 LDS|数据预取 (TileK)|取指距离|输出|寄存器|LDS 字节|每版校验元素|HIP|结构化 ASM|Flat ASM|",
        "|---|---|---|---:|---|---|---:|---:|---:|---|---|---|",
    ]
    for key, row in rows.items():
        if "error" in row:
            lines.append(f"|{key}|失败，见 summary.json|||||||||||")
            continue
        links = "|".join(
            f"[源码]({path}) · [校验]({key}/verification/{stage}.json)"
            for stage, path in row["sources"].items()
        )
        name = f"[{key}](<{row['pipeline']}>)" if row.get("pipeline") else key
        lines.append(
            f"|{name}|{'×'.join(map(str, row['tile']))}|{row['staged'] or '直读'}|"
            f"{row.get('prefetch', '—')}|{row.get('fetch', '—')}|{row.get('output', '—')}|"
            f"{row['vgpr']}|{row['lds']}|{row['outputs']}|{links}|"
        )
    save(out / "summary.json", rows)
    (out / "index.md").write_text("\n".join(lines) + "\n")


def run(plans, out, symbols, resume):
    selected = select(plans, symbols)
    manifest = out / "selection.json"
    selection = {
        key: [str(path), sha(path), row["ir_sha256"]]
        for key, (path, _, row) in selected.items()
    }
    rows = {}
    if resume:
        if manifest.exists():
            require(read(manifest) == selection, "resume selection or plan changed")
        if (out / "summary.json").exists():
            rows = read(out / "summary.json")
            require(
                rows.keys() <= selection.keys(), "resume dropped previous candidates"
            )
            for name, item in rows.items():
                if "error" not in item:
                    require(
                        [item["plan"], item["plan_sha256"], item["ir_sha256"]]
                        == selection[name],
                        "resume changed candidate provenance",
                    )
    save(manifest, selection)
    for key, (plan, data, row) in selected.items():
        folder = out / key
        try:
            b = admit(plan, data, key)
            gpu_baseline.validate(plan, b, folder, resume=resume)
            checks = gpu_baseline.check(b.cand, folder)
            paths = gpu_baseline.sources(folder, b.cand["kernel_symbol"])
            static = layout(b, paths["hip"].read_text(), paths["asm"].read_text())
            save(folder / "layout.json", static)
            suffix = "" if key == data["validation_order"][0] else "." + key
            view = plan.with_suffix(suffix + ".pipeline.html")
            access = b.pipe["phases"]["epilogue"][0]["access"]
            path = "LDS 转排" if b.pipe.get("writeback") else "直接写回"
            if wb := b.pipe.get("writeback"):
                capacity = wb.get("fragments_per_pass", 1)
                last = wb.get("tail_fragments") or capacity
                path += (f" {wb.get('layout', 'compact')}，每波 {capacity} 片，" +
                         (f"{ring['slots']} 槽流水 {ring['stripes']} 批，末批 {ring['tail']} 片"
                          if (ring := wb.get("pipeline")) else f"串行 {wb['passes']} 批，末批 {last} 片"))
            rows[key] = dict(
                plan=str(plan),
                pipeline=os.path.relpath(view, out) if view.is_file() else None,
                prefetch=b.pipe["prefetch_tiles"],
                fetch=b.pipe.get("inst_prefetch_distance", "硬件默认"),
                output=f"{path} b{8 * access['width_B']}",
                plan_sha256=sha(plan),
                ir_sha256=row["ir_sha256"],
                tile=b.pipe["block_mnk"],
                staged=b.pipe["staged"],
                lds=b.cand["lds"],
                outputs=checks["hip"]["verification"]["verified_outputs"],
                vgpr=checks["flat"]["compiled"]["vgpr_count"],
                sources={
                    stage: str(path.relative_to(out)) for stage, path in paths.items()
                },
                hashes={k: v["code_object_sha256"] for k, v in checks.items()},
            )
        except (ValueError, OSError, subprocess.CalledProcessError) as exc:
            rows[key] = dict(error=str(exc))
            print(key, exc, file=sys.stderr)
        report(out, rows)
    return int(any("error" in x for x in rows.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plans", nargs="+", type=Path)
    parser.add_argument("--gpu", action="store_true", required=True)
    parser.add_argument("--symbol", action="append")
    parser.add_argument("--resume", type=Path)
    args = parser.parse_args()
    base = ROOT / "S3_asm/out"
    base.mkdir(parents=True, exist_ok=True)
    out = (
        args.resume.resolve()
        if args.resume
        else Path(mkdtemp(prefix="products-", dir=base))
    )
    require(
        out.is_dir() and out.parent == base and out.name.startswith("products-"),
        "expected S3_asm/out/products-* directory",
    )
    print(out, flush=True)
    return run([p.resolve() for p in args.plans], out, args.symbol, bool(args.resume))


if __name__ == "__main__":
    sys.exit(main())
