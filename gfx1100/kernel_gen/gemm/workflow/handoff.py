"""GEMM asset identities shared by the workflow and both optimization levels."""

import json
import re
from pathlib import Path

from asm_opt.core import digest, read, require, safe, sha, snapshot

ROOT = Path(__file__).resolve().parents[1]


def dependencies(plan, queue, selected=None):
    """Pin consumed evidence, not a working tree, other runs, caches or docs."""
    plan = Path(plan).resolve()
    data = read(plan)
    paths = [plan]
    if selected:
        paths.append(Path(selected).resolve())
    for key in queue:
        i = data["validation_order"].index(key)
        row = data["candidates"][i]
        name = row["kernel_symbol"]
        require(row["symbol"] == key and Path(name).name == name, "bad candidate")
        folder = ROOT / "S3_asm/report" / sha(plan) / key
        paths += [
            plan.with_suffix(("." + key if i else "") + ".pipeline.json"),
            ROOT / "S3_asm/kernels" / (name + ".s"),
            ROOT / "S3_asm/kernels" / (name + ".flat.s"),
            ROOT / "S2_hip" / (name + ".hip"),
        ]
        paths.extend(
            folder / n
            for n in (
                "hip.json",
                "verify.json",
                "verified.co",
                "flat.co",
                "flat.json",
                "bench.json",
                "ttrace.json",
                "gap.json",
                "impl.md",
            )
        )
        trace = read(folder / "ttrace.json")["att"]
        att = Path(trace["directory"]).resolve()
        require(att.is_relative_to((folder / "att").resolve()), "ATT outside candidate")
        paths.append(att)
        for stage, src in [
            ("hip", ROOT / "S2_hip" / (name + ".hip")),
            ("verify", ROOT / "S3_asm/kernels" / (name + ".s")),
            ("flat", ROOT / "S3_asm/kernels" / (name + ".flat.s")),
        ]:
            rec = read(folder / (stage + ".json"))
            require(sha(src) == rec.get("source_sha256"), "stale source " + str(src))
    return paths


def check_pins(root, job, tools):
    plan = Path(job["plan"])
    paths = dependencies(plan, job["queue"], job.get("selected"))
    current = {str(p): snapshot(p) for p in paths}
    if job.get("input_schema") == 2:
        require(current == job["inputs"], "changed frozen inputs")
        transitions = {}
    else:
        # Only the explicitly sealed pre-workflow experiments have a migration.
        # The projection was captured while the old full-tree hashes still matched.
        migration = read(ROOT / "workflow/legacy_inputs.json")
        key = sha(root / "evidence.json")
        require(
            key in migration["runs"] and digest(current) == migration["runs"][key],
            "unknown legacy experiment or changed dependencies",
        )
        transitions = migration["tools"]
    for path, h in tools.items():
        f = Path(path)
        if f.is_relative_to(ROOT):
            pair = transitions.get(str(f.relative_to(ROOT)))
            if pair and h == pair["before"]:
                h = pair["after"]
        require(sha(f) == h, "changed tool " + str(f))


def selection_path(here, plan_hash, evidence):
    # Keep the first, historically published path immutable. Later exports are
    # addressed by their evidence. Consumers must use the exact returned path.
    dest = safe(here / "selected" / plan_hash)
    if dest.exists() and read(dest / "manifest.json")["evidence_sha256"] != evidence:
        dest = safe(here / "selected" / "versions" / evidence / plan_hash)
    return dest


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def check_queue(queue):
    require(queue and len(set(queue)) == len(queue)
            and all(re.fullmatch(r"s_[0-9a-f]{16}", key) for key in queue),
            "bad candidate queue")


def check_files(root):
    expected = read(root / "evidence.json")
    paths = [p for p in root.rglob("*") if p.is_file() and p != root / "evidence.json"]
    require(len(paths) == len(expected), "incomplete or extra files")
    for p in paths:
        require(not p.is_symlink() and sha(p) == expected.get(str(p.relative_to(root))),
                f"changed {p}")


def baselines(plan):
    # No selection or persisted handoff package. Reconstruct directly from
    # the plan, the two kernels and the GPU verification evidence.
    from S3_asm.lower import flat_program
    from asm_opt.frontend import parse
    from asm_opt_plugin.baseline import Baseline

    queue = read(plan)["validation_order"]
    check_queue(queue)
    rows = []
    for key in queue:
        b = Baseline(plan, key)
        c = b.cand
        source = b.source
        flat = source.with_suffix(".flat.s")
        require(not source.is_symlink() and not flat.is_symlink(), "linked ASM kernel")
        require(sha(source) == read(b.report / "verify.json")["source_sha256"], "stale ASM")
        flat_program(parse(source.read_text()), flat.read_text())
        rows.append(dict(
            symbol=key, kernel_symbol=c["kernel_symbol"], source=source.name,
            source_sha256=sha(source), flat_sha256=sha(flat), co_sha256=sha(b.co),
            parent="baseline", problem=c["problem"], semantic_sha256=c["semantic_sha256"],
            launch_contract=c["launch_contract"], slots=b.slots,
        ))
    return rows
