"""Validate the measured window after certified wait deletion."""
from asm_opt import harness
from asm_opt.core import digest, new, read, require, sha
from asm_opt.frontend import parse
from asm_opt.micro import prune_wait as pw
from . import measure_core as mc


def check_clocks(space, d, folder, row, child, proof, stamp):
    """Use actual clock binaries, not an assembly compiled under a different name."""
    edit = proof["prune_wait"]
    p = space.controls[proof["prefix"]][0]
    interval = space.mapped.doc["attributes"]["clock"]
    start = interval["start"]
    stop = interval["stop"] + len(p.code) - len(space.ids)
    require(all(start <= i < stop for i in edit["removed"]), "deletion outside timer")
    args = space.m, space.n, space.name
    source = d / "parent" / "build"
    parent = read(source / "build.json")
    require(
        parent["source"] == digest(p.source.encode()) == sha(source / "kernel.s"),
        "clock parent source drift",
    )
    before = mc.build(d, p.source, "control", *args, source, window=(start, stop))
    require(
        before["plain_sha256"] == parent["co"] == sha(source / "kernel.co"),
        "clock parent mismatch",
    )
    a = parse(mc.stamp(p.source, *args[:2], window=(start, stop)))
    b = parse(
        mc.stamp(child.source, *args[:2], window=(start, stop - len(edit["removed"])))
    )
    keep = pw.kept(len(a.code), edit)
    require(
        [a.code[i].text for i in keep] == [x.text for x in b.code], "stamp source drift"
    )

    def audit(co, name, ids, data):
        compiled = harness.inspect_binary(new(d / name), co.resolve(), space.name, ids)
        require(compiled["co"] == data["clock_sha256"], "clock CO drift")
        return compiled

    old = audit(d / "control.clock.co", "old-clock", list(range(len(a.code))), before)
    new_binary = audit(folder / (row["id"] + ".clock.co"), "new-clock", keep, stamp)
    pw.check_binary(a, old, new_binary, edit)
    lo, hi = before["same_core_bytes"]
    require(
        stamp["same_core_bytes"] == [lo, hi - 4 * len(edit["removed"])],
        "clock window drift",
    )
