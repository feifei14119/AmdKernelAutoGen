"""Reconstruct verified parents and evaluate legal ISA schedules without GPU timing."""

from pathlib import Path
from tempfile import TemporaryDirectory
from asm_opt.micro.neighborhood import Limits
from asm_opt.core import digest, read, require, save, sha
from contract import validate_plan
from S3_asm import gpu_baseline
from gpu_sim.api import model_id
from gpu_sim.profile import load
from S3_asm.generate import admit
from workflow.bundle import SCHEMA
from S3_asm.static_search import prepare
from asm_opt_plugin.static_search import extend


def explore(b, folder, profile, budget, seed, cache, parent=None, limits=None):
    if parent:
        gpu_baseline.inherit(b.cand, parent / "candidates" / b.cand["symbol"], folder)
    m, parents, record, seen, result = prepare(b, folder, profile, cache)
    if parent:
        # Recreate the proof from trusted rules before admitting a portable parent.
        original = parent / "candidates" / b.cand["symbol"]
        expected = read(original / "predictions.json")
        # A full proposal can be optimized again. Only its original ASM is a parent.
        if expected["isa_limit_per_parent"]:
            expected = dict(
                expected,
                rows=[r for r in expected["rows"] if r["stage"] == "asm"],
                rejected=[],
                isa_limit_per_parent=0,
            )
        require(
            digest(expected) == digest(dict(**result, isa_limit_per_parent=0)),
            "ASM baseline, prediction or proof drift",
        )
        for path in folder.rglob("*"):
            if path.is_file():
                require(
                    sha(path) == sha(original / path.relative_to(folder)),
                    "ASM source or static proof drift",
                )
    if budget:
        (folder / "isa_opt").mkdir()
        extend(folder / "isa_opt", m, parents, record, seen, result["rejected"], seed, budget, profile, cache, limits)
    save(folder / "predictions.json", dict(**result, isa_limit_per_parent=budget))
    return result["rows"]


def replay(root, summary):
    """Re-prove and re-simulate the generated set. No files in the bundle are executed."""
    frozen = read(root / "frozen.json")
    require(frozen["schema"] == SCHEMA, "GPU-verified bundle required")
    require(frozen["model_id"] == model_id(), "gpu_sim changed")
    plan = root / "design/plan.json"
    data = read(plan)
    validate_plan(data)
    require(
        frozen["plan_sha256"] == sha(plan)
        and frozen["profile_sha256"] == sha(root / "gpu_sim.json"),
        "frozen input drift",
    )
    profile = load(root / "gpu_sim.json") if frozen["profile_valid"] else None
    require(
        [x["symbol"] for x in summary["candidates"]] == data["validation_order"], "incomplete queue"
    )
    with TemporaryDirectory() as tmp:
        for info in summary["candidates"]:
            if info["status"] != "generated":
                continue
            symbol = info["symbol"]
            b = admit(plan, data, symbol)
            target = Path(tmp) / symbol
            explore(b, target, profile, frozen["isa_limit"], frozen["seed"], frozen["cache"], parent=root, limits=Limits(**frozen["search_limits"]))
            for path in target.rglob("*"):
                if path.is_file():
                    require(
                        sha(path) == sha(root / "candidates" / symbol / path.relative_to(target)),
                        f"replay mismatch {symbol} {path.name}",
                    )
