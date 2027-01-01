#!/usr/bin/env python3
"""Run a frozen validation queue. Only explicit hardware stages invoke ROCm."""

import argparse
import hashlib
import json
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[1]), str(ROOT / "S1_design")]
from contract import load_candidate, validate_plan
from design_artifacts import publish_files

from S3_asm.gap import check_identity, report

STAGES = ("hip", "verify", "bench", "ttrace", "report")


def retire_results(path, stage):
    """Keep prior evidence, but never let a failed retry reuse a stale success."""
    if stage == "flat":
        existing = [path / name for name in ("flat.json", "flat.co") if (path / name).exists()]
        if existing:
            archive = Path(tempfile.mkdtemp(dir=path, prefix="previous-"))
            for file in existing:
                file.rename(archive / file.name)
        return
    affected = {
        "hip": ("hip.json", "verify.json", "verified.co", "flat.json", "flat.co", "bench.json", "ttrace.json"),
        "verify": ("verify.json", "verified.co", "flat.json", "flat.co", "bench.json", "ttrace.json"),
        "bench": ("bench.json",),
        "ttrace": ("ttrace.json",),
        "report": (),
    }
    existing = [path / name for name in (*affected[stage], "gap.json", "gap.md") if (path / name).is_file()]
    if stage in ("hip", "verify", "ttrace") and (path / "att").exists():
        existing.append(path / "att")
    if stage != "report" and existing and (path / "impl.md").is_file():
        existing.append(path / "impl.md")
    if existing:
        archive = Path(tempfile.mkdtemp(dir=path, prefix="previous-"))
        for file in existing:
            file.rename(archive / file.name)


def check_source(result, source, stage):
    if (
        "gfx1100" not in result.get("device", "")
        or result.get("source_sha256") != hashlib.sha256(source.read_bytes()).hexdigest()
    ):
        raise ValueError(f"源码已变化，请重跑 {stage}")


def verify_flat(args, cand, path):
    src = ROOT / "S3_asm/kernels" / (cand["kernel_symbol"] + ".flat.s")
    receipt = path / "flat.json"
    binary = path / "flat.co"
    cmd = [str(ROOT / "S3_asm/run.sh"), "verify", str(args.plan), "--kernel", cand["symbol"],
           "--code-object", str(binary), "--json", str(receipt)]
    print(shlex.join(cmd), flush=True)
    if args.dry_run:
        return
    for name, source in (("hip", ROOT / "S2_hip" / (cand["kernel_symbol"] + ".hip")),
                         ("verify", src.with_suffix("").with_suffix(".s"))):
        record = json.loads((path / (name + ".json")).read_bytes())
        check_identity(cand, record, name)
        check_source(record, source, name)
    from S3_asm.bench import prepare_code_object

    before = hashlib.sha256(src.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory() as tmp:
        # The normal build cache uses only the kernel symbol. Both forms share it.
        artifact = prepare_code_object(cand["kernel_symbol"], src, None, Path(tmp))
        publish_files({binary: Path(artifact["code_object"]).read_bytes()})
    subprocess.run(cmd, check=True)
    result = json.loads(receipt.read_bytes())
    check_identity(cand, result, "verify")
    result["source_sha256"] = before
    check_source(result, src, "flat")
    if not (hashlib.sha256(binary.read_bytes()).hexdigest()
            == result["code_object_sha256"] == artifact["code_object_sha256"]):
        raise ValueError("Flat CO changed during validation")
    publish_files({receipt: json.dumps(result, indent=2) + "\n"})


def run_one(args, cand, base):
    symbol = cand["symbol"]
    path = base / symbol
    files = {name: path / (name + ".json") for name in STAGES}
    common = [str(args.plan), "--kernel", symbol]
    stages = STAGES if args.stage == "all" else [args.stage]
    for stage in stages:
        if not args.dry_run:
            if (
                stage == "hip"
                and base.resolve() == ROOT / "S3_asm/report" / cand["plan_sha256"]
                and (path / "hip.json").exists()
            ):
                impl = ROOT / "S2_hip/report" / cand["plan_sha256"] / symbol / "impl.md"
                if impl.is_file():
                    prior = Path(tempfile.mkdtemp(dir=impl.parent, prefix="previous-"))
                    impl.rename(prior / impl.name)
            retire_results(path, stage)
        if stage == "flat":
            return verify_flat(args, cand, path)
        if stage == "report":
            inputs = [files[k] for k in ("verify", "bench", "ttrace")]
            if args.dry_run:
                cmd = [str(ROOT / "S3_asm/run.sh"), "report", *common]
                for file in inputs:
                    cmd.extend(["--" + file.stem, str(file)])
                print(shlex.join([*cmd, "--output", str(path / "gap")]))
                continue
            return report(args.plan, symbol, inputs, path / "gap")
        hip = stage == "hip"
        source = ROOT / ("S2_hip" if hip else "S3_asm/kernels") / (cand["kernel_symbol"] + (".hip" if hip else ".s"))
        cmd = [str(ROOT / "S2_hip/run.sh")] if hip else [str(ROOT / "S3_asm/run.sh"), stage]
        cmd.extend([*common, "--json", str(files[stage])])
        if stage in ("hip", "verify"):
            cmd.extend(["--source", str(source)])
        else:
            cmd.extend(["--code-object", str(path / "verified.co")])
        if stage == "bench":
            cmd.extend(["--rounds", str(args.rounds)])
            if args.cache_check:
                cmd.append("--cache-check")
        if stage == "ttrace":
            cmd.extend(["--out-dir", str(path / "att")])
        print(shlex.join(cmd), flush=True)
        if args.dry_run:
            if stage == "verify":
                verify_flat(args, cand, path)
            continue
        if not hip:
            hip_result = json.loads(files["hip"].read_bytes())
            check_identity(cand, hip_result, "hip")
            check_source(hip_result, ROOT / "S2_hip" / (cand["kernel_symbol"] + ".hip"), "hip")
        if stage in ("bench", "ttrace"):
            expanded = json.loads((path / "flat.json").read_bytes())
            check_identity(cand, expanded, "verify")
            check_source(expanded, source.with_suffix(".flat.s"), "flat")
            if hashlib.sha256((path / "flat.co").read_bytes()).hexdigest() != expanded["code_object_sha256"]:
                raise ValueError("Flat CO 已变化")
            verified = json.loads(files["verify"].read_bytes())
            check_identity(cand, verified, "verify")
            check_source(verified, source, "verify")
            if (
                hashlib.sha256((path / "verified.co").read_bytes()).hexdigest()
                != verified["code_object_sha256"]
            ):
                raise ValueError("校验通过的 CO 已变化")
        if stage in ("hip", "verify") and not source.is_file():
            raise ValueError(f"待实现 {source}")
        path.mkdir(parents=True, exist_ok=True)
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest() if stage in ("hip", "verify") else None
        subprocess.run(cmd, check=True)
        result = json.loads(files[stage].read_bytes())
        check_identity(cand, result, stage)
        if source_hash:
            if hashlib.sha256(source.read_bytes()).hexdigest() != source_hash:
                raise ValueError("验证过程中源码已改变")
            result["source_sha256"] = source_hash
            check_source(result, source, stage)
            publish_files({files[stage]: json.dumps(result, ensure_ascii=False, indent=2) + "\n"})
        if stage == "verify":
            co = Path(result["code_object"]).read_bytes()
            if hashlib.sha256(co).hexdigest() != result["code_object_sha256"]:
                raise ValueError("校验后 CO 已变化")
            publish_files({path / "verified.co": co})
            verify_flat(args, cand, path)


def comparison(results, failures):
    groups = {}
    for row in results:
        p = row["problem"]
        key = (
            p["m"],
            p["n"],
            p["k"],
            p["dtype"],
            p["layout"],
            tuple(p["ld"]),
            row["device"],
            row["reference"]["cache"],
        )
        groups.setdefault(key, []).append(row)
    lines = ["# ASM 验证汇总", "", "仅在相同问题、设备和模型缓存假设内按整核时间排序。"]
    for (m, n, k, dtype, layout, ld, device, cache), rows in groups.items():
        lines += [
            "",
            f"## {m}×{n}×{k} · {dtype} {layout} · LD {ld} · {device} · {cache}",
            "",
            "|候选|整核下界 µs|实测中位数 µs|整核达成率|",
            "|---|---:|---:|---:|",
        ]
        for row in sorted(rows, key=lambda r: r["measurement"]["median_us"]):
            s = row["symbol"]
            lines.append(
                f"|[{s}]({s}/gap.md)|{row['reference']['model_us']:.4f}|{row['measurement']['median_us']:.4f}|{row['gap']['attainment']:.2%}|"
            )
    if failures:
        lines += ["", "## 未完成", "", *[f"- {s}  {msg}" for s, msg in failures.items()]]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--stage", choices=(*STAGES, "flat", "all"), required=True)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "S3_asm/report")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--cache-check", action="store_true")
    parser.add_argument("--rounds", type=int, default=51)
    args = parser.parse_args()
    if args.rounds < 2:
        parser.error("--rounds 至少为 2")
    raw = args.plan.read_bytes()
    plan = json.loads(raw)
    validate_plan(plan)
    digest = hashlib.sha256(raw).hexdigest()
    base = args.out_dir / digest
    if not args.dry_run and (base / "comparison.md").is_file():
        prior = Path(tempfile.mkdtemp(dir=base, prefix="previous-"))
        (base / "comparison.md").rename(prior / "comparison.md")
    failures, results = {}, []
    for symbol in plan["validation_order"]:
        try:
            cand = load_candidate(args.plan, symbol)
            if cand["plan_sha256"] != digest:
                raise ValueError("plan 已变化")
            result = run_one(args, cand, base)
            if result:
                results.append(result)
        except (ValueError, OSError, KeyError, TypeError, subprocess.CalledProcessError) as e:
            failures[symbol] = str(e)
            print(symbol, e, file=sys.stderr)
    if not args.dry_run and args.stage in ("report", "all"):
        publish_files({base / "comparison.md": comparison(results, failures)})
        print(base / "comparison.md")
    return int(bool(failures))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError) as exc:
        sys.exit(f"validate: {exc}")
