"""Bounded, proof-carrying schedule generation, separate from production selection."""

from asm_opt.core import digest, read, require, save
from asm_opt.frontend import parse
from asm_opt.micro.scheduling import interleaved_windows

from S3_asm.lower import flat_program
from asm_opt_plugin.mapping import mapping_for
from S3_asm import gpu_baseline
from S3_asm.generate import layout
from S3_asm.predict import design_bound, predict, resources
from asm_opt_plugin.l2.plugin import Plugin, identity
from asm_opt_plugin.semantics import check


def readback(original, source, ids):
    p = parse(source)
    require(
        p.boundaries == original.boundaries
        and len(p.code) == len(ids)
        and all(
            identity(p, x) == identity(original, original.code[j]) for x, j in zip(p.code, ids)
        ),
        "expanded instruction or branch drift",
    )
    return p


class StaticPaths:
    """Only the path and constraint projections. No CO, evaluator or admission API."""

    operation_groups = Plugin.operation_groups
    loops = Plugin.loops
    sync_scopes = Plugin.sync_scopes
    constraints = Plugin.constraints

    def __init__(self, m, ids):
        self.m = m
        self.ids = ids
        self.inverse = {i: j for j, i in enumerate(ids)}
        self.allowed = {pos for pos, i in enumerate(ids) if m.meta[m.roles[i]]["phase"] == "coreloop"}
        self.allowed -= {self.inverse[gs[0].ids[0]] for gs in m.by_step.values()}


def prepare(b, folder, profile, cache):
    from S3_asm.legacy_receipt import selected
    b = selected(b, folder)
    gpu_baseline.check(b.cand, folder)
    symbol = b.cand["kernel_symbol"]
    paths = gpu_baseline.sources(folder, symbol)
    hip = paths["hip"].read_text()
    m = mapping_for(parse(paths["asm"].read_text()), b, read(paths["asm"].with_suffix(".semantic.json")))
    flat = flat_program(m.p, paths["flat"].read_text())
    p = m.p
    asm = p.source
    ids = list(range(len(p.code)))
    static = dict(
        layout=layout(b, hip, asm),
        period=m.period,
        paths=check(m, ids),
        design_bound=design_bound(b.pipe),
        design_sclk_per_k=b.pipe["macro_bound"]["cycles"] / b.bk,
    )
    if profile:
        static["residency"] = resources(profile, b, asm)
    save(folder / "static.json", static)
    rows = []
    seen = set()
    rejected = []

    def record(stage, parent, family, source, order, proof, program, loops, *, proposal=None):
        change = proof.get("clauses") or proof.get("stronger_waits")
        key = digest([order, change]) if change else digest(order)
        seen.add(key)
        if stage == "asm":
            path = folder / "asm/kernels" / (symbol + ".s")
        else:
            path = folder / stage / (key + ".s")
            path.write_text(source)
        pred = (
            predict(profile, program, loops, b.bk, b.pipe["grid"], cache)
            if profile
            else dict(status="unranked", reason="missing profile")
        )
        rows.append(
            dict(
                id=key,
                parent=parent,
                stage=stage,
                family=family,
                order=order,
                proof=proof,
                source=str(path.relative_to(folder)),
                source_sha256=digest(source.encode()),
                prediction=pred,
                interleaving={
                    loop["name"]: interleaved_windows(program, loop["positions"]) for loop in loops
                },
            )
        )
        if proposal is not None:
            rows[-1]["proposal"] = proposal
        return key

    base = record(
        "asm",
        None,
        "group_dag",
        asm,
        ids,
        dict(paths=digest(static["paths"])),
        p,
        StaticPaths(m, ids).loops(),
    )
    return m, [(base, flat, ids)], record, seen, dict(
        rows=rows, rejected=rejected, isa_parents=[base]
    )
