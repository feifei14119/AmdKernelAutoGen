"""GPU admission for portable GEMM baselines. Never execute an imported binary."""

import re
import shutil
import subprocess
from pathlib import Path

from asm_opt.core import read, require, save, sha
from asm_opt.frontend import parse
from S3_asm.generate import render
from S3_asm.lower import emit, flat_program
from S3_asm.gap import check_identity

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("hip", "asm", "flat")


def sources(folder, name):
    require(re.fullmatch(r"gemm_[A-Za-z0-9_]+", name), "unsafe kernel symbol")
    kernel = folder / "asm/kernels" / name
    return dict(
        hip=folder / "hip" / (name + ".hip"),
        asm=kernel.with_suffix(".s"),
        flat=kernel.with_suffix(".flat.s"),
    )


def semantic_file(folder,cand):
    return sources(folder,cand["kernel_symbol"])["asm"].with_suffix(".semantic.json")


def check_stage(cand, folder, stage):
    src = sources(folder, cand["kernel_symbol"])[stage]
    proof = folder / "verification"
    receipt = read(proof / (stage + ".json"))
    check_identity(cand, receipt, "hip" if stage == "hip" else "verify")
    require(
        receipt.get("stage") == stage and "gfx1100" in receipt.get("device", ""),
        f"{stage} missing gfx1100 verification",
    )
    require(receipt.get("source_sha256") == sha(src), f"{stage} source drift")
    require(
        receipt["code_object_sha256"] == sha(proof / (stage + ".co")), f"{stage} verified binary drift"
    )
    if stage != "hip":
        if "semantic_file_sha256" in receipt:
            require(sha(semantic_file(folder,cand)) == receipt["semantic_file_sha256"], "semantic file drift")
        require(receipt.get("dep_mode") == 2, "legacy ASM receipt, rerun fresh with SCHED_MODE=2")
    return receipt


def check(cand, folder):
    records = {stage: check_stage(cand, folder, stage) for stage in STAGES}
    paths = sources(folder, cand["kernel_symbol"])
    flat_program(parse(paths["asm"].read_text()), paths["flat"].read_text())
    return records


def validate(plan, b, folder, *, through="flat", resume=False):
    from S3_asm.bench import prepare_code_object, ROCM

    cand = b.cand
    paths = sources(folder, cand["kernel_symbol"])
    proof = folder / "verification"
    require(through in STAGES, "unknown verification stage")
    proof.mkdir(parents=True, exist_ok=resume)
    for stage, src in paths.items():
        if resume and (proof / (stage + ".json")).exists():
            check_stage(cand, folder, stage)
            if stage != "flat":
                require(src.read_text() == render(b, "s" if stage == "asm" else "hip"), "generator drift")
            if stage == through:
                break
            continue
        if resume and any(
            (proof / (later + ".json")).exists() for later in STAGES[STAGES.index(stage) + 1 :]
        ):
            raise ValueError("non-contiguous verification receipts")
        if stage == "flat":
            flat_program(parse(paths["asm"].read_text()), src.read_text())
        if stage == "hip":
            src.parent.mkdir(exist_ok=resume)
            src.write_text(render(b, "hip"))
        elif stage == "asm":
            emit(b, src.parent)

        binary = proof / (stage + ".co")
        receipt = proof / (stage + ".json")
        before = sha(src)
        if stage == "hip":
            subprocess.run(
                [
                    ROCM / "bin/hipcc",
                    "--offload-arch=gfx1100",
                    "-std=c++17",
                    "-O3",
                    "--genco",
                    "--no-gpu-bundle-output",
                    "-mno-wavefrontsize64",
                    src,
                    "-o",
                    binary,
                ],
                check=True,
            )
            cmd = [ROOT / "S2_hip/run.sh"]
        else:
            from tempfile import TemporaryDirectory

            with TemporaryDirectory() as tmp:
                obj = prepare_code_object(cand["kernel_symbol"], src, None, Path(tmp))
                shutil.copyfile(obj["code_object"], binary)
            cmd = [ROOT / "S3_asm/run.sh", "verify"]
        co_hash = sha(binary)
        subprocess.run(
            [*cmd, plan, "--kernel", cand["symbol"], "--code-object", binary, "--json", receipt],
            check=True,
        )
        data = read(receipt)
        require(
            sha(src) == before and data["code_object_sha256"] == co_hash,
            "changed input during GPU verification",
        )
        data.update(stage=stage, source_sha256=before)
        if stage != "hip":
            data["dep_mode"] = 2
            data["semantic_file_sha256"] = sha(semantic_file(folder,cand))
        save(receipt, data)
        check_stage(cand, folder, stage)
        if stage == through:
            break


def inherit(cand, source, folder):
    check(cand, source)
    for path in sources(source, cand["kernel_symbol"]).values():
        target = folder / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    shutil.copyfile(semantic_file(source,cand),semantic_file(folder,cand))
    target = folder / "verification"
    target.mkdir()
    for stage in STAGES:
        for ext in (".json", ".co"):
            name = stage + ext
            shutil.copyfile(source / "verification" / name, target / name)
    if (source / "writeback.json").exists():
        shutil.copyfile(source / "writeback.json", folder / "writeback.json")
    check(cand, folder)
