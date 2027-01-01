"""Lower each design to one group-scheduled baseline and its exact flat ISA."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[1]), str(ROOT / "S1_design")]

from asm_opt.analysis import dependencies
from asm_opt.core import read, require
from asm_opt.frontend import parse
from asm_opt.group.proof import certify
from S3_asm.generate import admit, _template
from S3_asm.legacy import Mapping
from asm_opt_plugin.semantics import check
from asm_opt_plugin.strategies import windows


def schedule(mapping, graph):
    """Stable list scheduling of whole macro calls, shared across the slot rotation."""
    original = mapping.p
    lines = original.source.splitlines(keepends=True)
    order = list(range(len(original.code)))
    replacements = {}
    for w in windows(mapping, graph, None):
        # Keep the two operand groups of a read_k16 call together.
        locations = {g: mapping.meta[g]["location"] for g in w["nodes"]}
        calls = list(dict.fromkeys(locations.values()))
        if len(calls) < 2:
            continue
        pred = {x: set() for x in calls}
        for a, b in w["edges"]:
            if locations[a] != locations[b]:
                pred[locations[b]].add(locations[a])
        # Prefer independent async reads before computing the current fragment.
        def priority(line):
            groups = [g for g in locations if locations[g] == line]
            return (
                not any(w["nodes"][g][0].startswith("read_") for g in groups),
                min(w["windows"][g]["latest"] for g in groups),
                line,
            )
        sequence = []
        while len(sequence) < len(calls):
            ready = [x for x in calls if x not in sequence and pred[x].issubset(sequence)]
            require(ready, "operation group cycle")
            sequence.append(min(ready, key=priority))
        for dst, src in zip(calls, sequence, strict=True):
            require(replacements.setdefault(dst, src) == src, "inconsistent shared step")
        order[w["ids"][0]:w["ids"][-1]+1] = [
            i for line in sequence for g in locations if locations[g] == line
            for i in mapping.lookup[g].ids
        ]
    if order != list(range(len(original.code))):
        certify(original, graph, mapping.groups, order)
    check(mapping, order)
    text = "".join(lines[replacements.get(n, n) - 1] for n in range(1, len(lines)+1))
    p = parse(text)
    require(p.labels == original.labels and p.boundaries == original.boundaries
            and [x.text for x in p.code] == [original.code[i].text for i in order],
            "group lowering changed control flow or instructions")
    return p


def flat_program(p, text):
    ids = list(range(len(p.code)))
    require(text == p.render(ids, flat=True), "flat kernel drift")
    flat = parse(text)
    require(flat.code[0].dep_mode == 2, "regenerate ASM and flat baseline with SCHED_MODE=2")
    require(flat.labels == p.labels and flat.boundaries == p.boundaries
            and flat.lines == p.lines
            and [x.text for x in flat.code] == [x.text for x in p.code],
            "flat kernel changed ISA")
    return flat


def emit(b, directory):
    from S3_asm.annotations import export
    obj, flat = _emit(b, directory)
    export(b, getattr(obj,"p",obj), flat, directory)
    return obj,flat


def _emit(b, directory):
    if "rings" in b.pipe:
        from S3_asm.product import render
        return emit_pair(b, directory, render(b, "s"))
    if b.pipe["staged"] != "AB":
        from S3_asm import fragment
        return fragment.emit(b, directory)
    from asm_opt.depctr import protect, MODE2
    template = Mapping(parse(_template(b, "s").replace(MODE2, "s_nop 0")), b)
    scheduled = schedule(template, dependencies(template.p, template.extra))
    p = parse(protect(scheduled.source.replace("s_nop 0", MODE2, 1)))
    m = Mapping(p, b)
    ids = list(range(len(p.code)))
    check(m, ids)
    name = b.cand["kernel_symbol"]
    directory.mkdir(parents=True, exist_ok=True)
    (directory / (name + ".s")).write_text(p.source)
    file = directory / (name + ".flat.s")
    file.write_text(p.render(ids, flat=True))
    return m, flat_program(p, file.read_text())


def generate(plan, dest):
    data = read(plan)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        folder = Path(tmp) / "kernels"
        for symbol in data["validation_order"]:
            emit(admit(plan, data, symbol), folder)
        require(folder.is_dir(), "empty design")
        if dest.exists():
            require(not dest.is_symlink() and dest.is_dir()
                    and {f.name for f in dest.iterdir()} == {f.name for f in folder.iterdir()}
                    and all(not f.is_symlink() and f.read_bytes() == (folder / f.name).read_bytes()
                            for f in dest.iterdir()), "different kernel output exists, use --out")
        else:
            folder.rename(dest)
    return dest


if __name__ == "__main__":
    sys.exit("Use S3_asm/run.sh --gpu PLAN to generate and verify HIP and both ASM forms")

def check_full_width(program):
    """Reject narrow transfers or lane permutations on the N16 zero-swap path."""
    allowed = {"global_load_b128", "global_store_b128", "ds_load_b128", "ds_store_b128"}
    ops = {inst.op for inst in program.code}
    memory = {op for op in ops if op.startswith(("global_", "ds_", "v_permlane"))}
    require(memory == allowed, f"B128 transfer contract mismatch: {sorted(memory ^ allowed)}")


def emit_pair(b,directory,src):
    program = parse(src)
    flat = program.render(list(range(len(program.code))), flat=True)
    expanded = flat_program(program, flat)
    if b.pipe.get("writeback", {}).get("n_permutation"):
        check_full_width(program)
        check_full_width(expanded)
    directory.mkdir(parents=True, exist_ok=True)
    name = b.cand["kernel_symbol"]
    (directory / (name + ".s")).write_text(src)
    (directory / (name + ".flat.s")).write_text(flat)
    return program, expanded
