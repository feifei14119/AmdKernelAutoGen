"""Normalize macro instances and attach frozen operation IDs."""

import re
from collections import defaultdict
from itertools import groupby

from asm_opt.core import Edge, Group, require
from asm_opt.group.proof import DS
from asm_opt.isa import MATRIX


def call(x, name):
    return next(
        (int(k.split("@")[1].split("#")[0]) for k in x.stack if k.startswith(name + "@")), None
    )


def role(x):
    if x.op in MATRIX:
        return "acc"
    if x.op.startswith("global_store"):
        return "store"
    if x.op == DS:
        prefix, tag = "load_lds_", "read_"
    elif x.op.startswith("ds_store"):
        prefix, tag = "store_lds_", "write_"
    elif x.op.startswith("global_load"):
        prefix, tag = "load_global_", "load_"
    elif x.kind == "wait":
        return "wait"
    elif x.kind == "barrier":
        return "barrier"
    elif call(x, "prologue") and x.op == "v_mov_b32":
        return "zero"
    else:
        return "control/address"
    for side in "ab":
        if call(x, prefix + side):
            return tag + side.upper()
    raise ValueError("unknown memory macro " + x.text)


def opkey(node):
    return "/".join(map(str, node))


class Mapping:
    def __init__(self, p, baseline):
        self.p = p
        self.base = baseline
        pipe = baseline.pipe
        # Archived unrolls may also have a non-repeating copy of the step body.
        self.steps = sorted(
            {call(x, "step") for x in p.code if call(x, "step") and not call(x, "remainder")}
        )
        self.tail_steps = sorted(
            {call(x, "step") for x in p.code if call(x, "step") and call(x, "remainder")}
        )
        # Detect the peeled tile independently of the historical remainder.
        self.clamped = bool(self.tail_steps) or any(
            x.op in MATRIX and call(x, "epilogue") for x in p.code
        )
        self.period = len(self.steps)
        require(self.period > 0, "missing loop")
        self.slices = baseline.bk // 16
        self.design = {tuple(x["id"]): x for x in pipe["phases"]["coreloop"]}
        self.windows = {tuple(w["id"]): w for w in pipe["macro_bound"]["windows"]}
        self.lookup = {}
        self.groups = []
        self.by_step = defaultdict(list)
        self.by_remainder = defaultdict(list)
        self.meta = {}
        self.roles = {}

        # A and B are independent logical steps already present in Design.
        def key(x):
            return (
                call(x, "step"),
                role(x),
                call(x, "read_k16") or call(x, "compute_k16") or x.line,
            )

        for (line, tag, location), seq in groupby(p.code, key):
            ids = tuple(x.id for x in seq)
            name = f"{tag}@{ids[0]}"
            group = Group(name, ids, False)
            self.groups.append(group)
            self.lookup[name] = group
            remainder = call(p.code[ids[0]], "remainder")
            steps = self.tail_steps if remainder else self.steps
            step = steps.index(line) if line else None
            if line:
                (self.by_remainder if remainder else self.by_step)[step].append(group)
            x = p.code[ids[0]]
            phase = (
                "remainder"
                if remainder
                else "coreloop"
                if line
                else next((n for n in ("prologue", "epilogue") if call(x, n)), "setup")
            )
            meta = dict(step=step, call=line, location=location, tag=tag, phase=phase, ids=ids)
            self.meta[name] = meta
            self.roles.update({i: name for i in ids})
        self._resolve()

    def check_read(self, x, tag, tile, sub, frag, j):
        c = self.constants
        start = c[f"v_frag{frag}"] + (24 if tag == "read_B" else 0)
        require(
            x.op == DS
            and set(x.writes) == {f"v{k}" for k in range(start + 4 * j, start + 4 * j + 4)},
            "read width or destination",
        )
        require(
            int(x.text.split("offset:")[1])
            == (tile % self.base.slots) * self.slot_bytes + (j // 2) * 256,
            "wrong LDS slot",
        )
        addr = c["v_read_" + tag[-1].lower()] + 2 * sub + j % 2
        require(set(x.reads) == {"exec", f"v{addr}"}, "wrong sub-K offset")

    def check_acc(self, x, frag, j):
        v = self.constants[f"v_frag{frag}"]
        dest = self.constants["v_acc"] + 8 * j

        def vgpr(r):
            return {f"v{k}" for k in range(r, r + 8)}

        require(
            set(x.writes) == vgpr(dest)
            and set(x.reads)
            == vgpr(dest) | vgpr(v + j // 3 * 8) | vgpr(v + 24 + j % 3 * 8) | {"exec"},
            "WMMA operand map",
        )

    def _resolve(self):
        p = self.p
        pipe = self.base.pipe
        slot_bytes = self.base.cand["lds"] // self.base.slots
        constants = {k: int(v) for k, v in re.findall(r"\.set\s+(v_\w+),\s*(\d+)", p.source)}
        self.constants = constants
        self.slot_bytes = slot_bytes
        self.extra = []
        for index, groups in (*self.by_step.items(), *self.by_remainder.items()):
            q = index
            prefix = 0
            for group in groups:
                info = self.meta[group.name]
                tag = info["tag"]
                code = [p.code[i] for i in group.ids]
                node = None
                if tag.startswith("read_"):
                    require(len(code) == 6, "not a full operand read")
                    options = [key for key in self.design if key[0] == tag]
                    start = min(int(r[1:]) for r in code[0].writes)
                    options = [
                        node
                        for node in options
                        if start
                        == constants["v_frag" + str(((q + node[1]) * self.slices + node[2]) % 2)]
                        + (24 if tag == "read_B" else 0)
                    ]
                    require(len(options) == 1, "fragment ownership")
                    node = options[0]
                    slot = (q + node[1]) % self.base.slots
                    info.update(slot=slot, fragment=((q + node[1]) * self.slices + node[2]) % 2)
                    for j, x in enumerate(code):
                        self.check_read(x, tag, q + node[1], node[2], info["fragment"], j)
                elif tag == "acc":
                    offset = prefix
                    if len(code) < 9:
                        # Only accept a statically split first sub-K. Both
                        # contiguous output ranges must occur on every path.
                        require(
                            self.slices == 2 and (not prefix or prefix + len(code) == 9),
                            "incomplete WMMA group",
                        )
                        prefix = (prefix + len(code)) % 9
                        info["split_offset"] = offset
                    else:
                        require(len(code) == 9 and prefix == 0, "incomplete WMMA group")
                    frag = next(
                        (
                            i
                            for i in (0, 1)
                            if f"v{constants['v_frag' + str(i)] + 8 * (offset // 3)}"
                            in code[0].reads
                        ),
                        None,
                    )
                    require(frag is not None, "unresolved WMMA operands")
                    if "split_offset" in info:
                        require(frag == 0, "only the first fragment can be split")
                    sub = frag if self.slices == 2 else 0
                    require(frag == (q * self.slices + sub) % 2, "wrong K slice")
                    node = ("acc", 0, sub)
                    info["fragment"] = frag
                    for j, x in enumerate(code, offset):
                        self.check_acc(x, frag, j)
                elif tag.startswith(("write_", "load_")):
                    node = next(k for k in self.design if k[0] == tag)
                    info["copy"] = (index + node[1]) % pipe["copy_slots"]
                    if tag.startswith("write_"):
                        info["slot"] = (q + node[1]) % self.base.slots
                        require(
                            all(
                                int(x.text.split("offset:")[1]) // slot_bytes == info["slot"]
                                for x in code
                            ),
                            "write ownership",
                        )
                elif tag == "barrier":
                    prev = [
                        g
                        for g in groups
                        if g.ids[0] < group.ids[0] and self.meta[g.name]["tag"] == "barrier"
                    ]
                    node = ("release" if self.base.slots == 1 and not prev else "published", 1, 0)
                if node:
                    require(node in self.design, "operation absent in frozen graph")
                    info["node"] = node
            require(not prefix, "unfinished WMMA prefix")
            for a in groups:
                ma = self.meta[a.name]
                for b in groups:
                    mb = self.meta[b.name]
                    if "node" not in ma or "node" not in mb or a.ids[-1] >= b.ids[0]:
                        continue
                    if list(ma["node"]) in self.design[mb["node"]]["after"]:
                        self.extra.append(
                            Edge(
                                a.ids[-1],
                                b.ids[0],
                                "Semantic",
                                opkey(ma["node"]) + " -> " + opkey(mb["node"]),
                                origin="gemm",
                            )
                        )
        # Resolve exact wait sites, including merged waits and branch-specific VM counts.
        for g in self.groups:
            m = self.meta[g.name]
            if m["tag"] != "wait":
                continue
            x = p.code[g.ids[0]]
            if x.op == "s_waitcnt_depctr":
                m["purpose"] = "VALU operand release"
                continue
            if m["phase"] not in ("coreloop", "remainder"):
                m["purpose"] = {
                    "setup": "kernarg",
                    "prologue": "prefill",
                    "epilogue": "store drain" if x.op == "s_waitcnt_vscnt" else "last tile drain",
                }[m["phase"]]
                continue
            steps = self.by_step if m["phase"] == "coreloop" else self.by_remainder
            if "vmcnt" in x.text:
                consumer = next(
                    self.meta[g.name]["tag"]
                    for g in steps[m["step"]]
                    if g.ids[0] > x.id and self.meta[g.name]["tag"].startswith("write_")
                )
                m["purpose"] = "VM → " + (
                    "write_A+B" if "vmcnt(0)" in x.text and consumer == "write_A" else consumer
                )
            else:
                prior = [i for i in steps[m["step"]] if i.ids[0] < x.id]
                if not prior:
                    m["purpose"] = "fragment 0 ready" + (" + publish" if self.slices == 1 else "")
                elif self.base.slots == 1:
                    m["purpose"] = (
                        "publication"
                        if any(self.meta[i.name]["tag"] == "barrier" for i in prior)
                        else "fragment 1 ready + release"
                    )
                else:
                    m["purpose"] = "fragment 1 ready + publication"

        self._validate_cycle()

    def _validate_cycle(self):
        # All rotating slots must return to their initial phase at the back edge.
        slots = self.base.slots
        require(
            self.period % slots == 0
            and self.period % self.base.pipe["copy_slots"] == 0
            and self.period * self.slices % 2 == 0,
            "nonperiodic slots",
        )
        if self.clamped:
            require(len(self.tail_steps) in (0, self.period - 1), "wrong remainder length")
            self._validate_control()
        for groups in (*self.by_step.values(), *self.by_remainder.values()):
            keys = [self.meta[g.name].get("node") for g in groups]
            for side in "AB":
                node = ("read_" + side, 1, 0)
                require(
                    keys.count(node) == 1 and keys.index(("published", 1, 0)) < keys.index(node),
                    "read before publication",
                )
                deps = self.design[node]["after"]
                require(
                    ["published", 1, 0] in deps
                    and ["acc", 0 if self.slices == 2 else -1, 0] in deps,
                    "missing fragment release",
                )
            if slots == 1:
                require(
                    keys.index(("release", 1, 0)) < keys.index(("write_A", 1, 0)),
                    "single-slot overwrite",
                )

    def _validate_control(self):
        """Constrain the scalar recurrence even for T larger than replay cases."""
        depth = self.base.pipe["prefetch_tiles"]
        advances = []
        branches = []
        updates = []
        for x in self.p.code:
            info = self.meta[self.roles[x.id]]
            if info["phase"] == "setup" and not call(x, "coreloop"):
                continue
            if call(x, "advance_pos"):
                advances.append(x.text)
            elif "s19" in x.writes:
                updates.append(x.text)
            elif x.op.startswith(("s_cmp", "s_branch", "s_cbranch")):
                # Uneven BK16 waves own different pack counts and VM waits.
                if self.slices == 1 and any(
                    call(x, name)
                    for name in (
                        "prefetch_a",
                        "prefetch_b",
                        "publish_a",
                        "publish_b",
                        "wait_vmem_wave",
                    )
                ):
                    if x.op.startswith("s_cmp"):
                        require(x.text == "s_cmp_eq_u32 s11, 1", "wrong wave guard")
                    continue
                if info["phase"] == "epilogue" and x.op == "s_branch":
                    continue
                branches.append(x.text if x.op.startswith("s_cmp") else x.op)
            else:
                require(not {"s18", "s20"}.intersection(x.writes), "unexpected loop update")

        n = self.period + len(self.tail_steps)
        require(
            updates == ["s_mov_b32 s19, s18"] + ["s_sub_u32 s19, s19, 1"] * n,
            "wrong left recurrence",
        )
        expected = []
        for distance in [*range(1, depth), *([depth] * n)]:
            expected.extend(
                [
                    f"s_cmp_gt_u32 s19, {distance}",
                    "s_cselect_b32 s21, 1, 0",
                    "s_add_u32 s20, s20, s21",
                    "s_cmp_eq_u32 s20, s18",
                    "s_cselect_b32 s20, 0, s20",
                ]
            )
        require(advances == expected, "wrong staggered advance")
        if not self.tail_steps:
            # One T=1 guard, then one exit per step. Only the last test loops.
            require(
                branches == ["s_cmp_eq_u32 s19, 1", "s_cbranch_scc1"] * self.period
                + ["s_cmp_gt_u32 s19, 1", "s_cbranch_scc1"],
                "unexpected direct exit sequence",
            )
            return
        gate = f"s_cmp_gt_u32 s19, {self.period}"
        require(
            branches
            == [gate, "s_cbranch_scc0", gate, "s_cbranch_scc1"]
            + ["s_cmp_eq_u32 s19, 1", "s_cbranch_scc1"] * (self.period - 1),
            "unexpected period or remainder branch",
        )

