"""Legacy proposal fixtures for archive compatibility tests only."""

from collections import defaultdict

from asm_opt.analysis import wait_limits
from asm_opt.core import require
from asm_opt.group.proof import DS
from asm_opt.isa import FP16_WMMA as WM
from asm_opt.micro.proof import ADDRESS, PREFETCH, SCALAR
from asm_opt.micro.scheduling import windows
from asm_opt.micro.search import move

from asm_opt_plugin.l2.plugin import reorder_kind


def legacy_config(cfg):
    return cfg | dict(
        chunks=[6, 4, 3, 2, 1], priority=["split_4_036"], cover_all=["split_6"], search_mode=None
    )


class Historical:
    def __init__(self, ctx):
        self.ctx = ctx

    def __getattr__(self, name):
        return getattr(self.ctx, name)

    def latency_moves(self, graph, allowed):
        """Explicit same-block proposals outside the steady-state beam."""
        code = self.p.code
        init = [i for i, m in self.meta.items() if m["tag"] == "zero"]
        if init:
            z, end = init[0], init[-1] + 1
            start = z
            while (
                start
                and code[start - 1].op in ADDRESS
                and self.meta[start - 1]["phase"] == "prologue"
            ):
                start -= 1
            stop = end
            while (
                stop < len(code)
                and code[stop].op in PREFETCH
                and self.meta[stop]["phase"] == "prologue"
            ):
                stop += 1
            if (
                init == list(range(z, end))
                and stop > end
                and code[stop - 1].op == "global_load_b128"
                and not any(start < k < stop for k in graph["blocks"])
            ):
                allowed.update(range(start, stop))
                for family, a in (("prefetch_zero", z), ("prefetch_init", start)):
                    yield family, [move(range(a, stop), [*range(end, stop), *range(a, end)])]

        # A homogeneous pair of VM waits and LDS publications before
        # compute. Issue a prefix of the independent accumulator work early.
        spans = []
        spec = (
            ["s_waitcnt"]
            + ["ds_store_b128"] * 3
            + ["s_lshl_b32", "s_add_u32", "s_addc_u32"]
            + ["global_load_b128"] * 3
            + ["s_waitcnt"]
            + ["ds_store_b128"] * 3
            + [WM] * 9
        )
        for a, b in zip(graph["blocks"], graph["blocks"][1:]):
            for i in range(a, b - len(spec) + 1):
                if code[i].op != "s_waitcnt":
                    continue
                w = list(range(i, i + len(spec)))
                if (
                    set(w) <= allowed
                    and [code[j].op for j in w] == spec
                    and all(set(wait_limits(code[i + j])) == {"vm"} for j in (0, 10))
                ):
                    spans.append(w)
        if spans:
            for n in (1, 3, 6, 9):
                yield "vm_overlap", [move(w, w[14 : 14 + n] + w[:14] + w[14 + n :]) for w in spans]

    def domain(self, graph):
        p = self.p
        allowed = {i for i, x in self.meta.items() if x["phase"] == "coreloop"}
        entries = {self.inverse[g[0].ids[0]] for g in self.m.by_step.values()}
        allowed -= entries
        sets = {k: defaultdict(list) for k in ("regions", "fill", "wait")}
        vm = []

        def record(k, ids):
            if len(ids) > 1 and set(ids) <= allowed:
                key = tuple((p.code[i].op, self.meta[i].get("node")) for i in ids)
                sets[k][key].append(ids)

        for a, b in zip(graph["blocks"], graph["blocks"][1:]):
            start = a
            for i in range(a, b):
                x = p.code[i]
                if i not in allowed:
                    start = i + 1
                    continue
                if x.op not in (DS, WM):
                    record("regions", list(range(start, i)))
                    if (
                        x.op == "s_waitcnt"
                        and wait_limits(x) == {"lgkm": 0}
                        and i > start
                        and p.code[i - 1].op == WM
                    ):
                        record("wait", list(range(start, i + 1)))
                    start = i + 1
                if x.op in SCALAR:
                    j = i
                    while j > a and p.code[j - 1].op in (
                        WM,
                        DS,
                        "ds_store_b128",
                        "global_load_b128",
                    ):
                        j -= 1
                    record("fill", list(range(j, i + 1)))
                if wait_limits(x) == {"vm": 0}:
                    j = i - 1
                    while j >= a and p.code[j].op == "ds_store_b128":
                        j -= 1
                    if a <= j < i - 1 and j in allowed and wait_limits(p.code[j]).get("vm", 0) > 0:
                        vm.append([j, i])
            record("regions", list(range(start, b)))
        # Isomorphic regions share an action template, with independent ISA checks.
        d = {k: list(v.values()) for k, v in sets.items()}
        d.update(vm=vm, allowed=sorted(allowed))
        extra = []
        # A loads may issue while the independent B scalar address is formed.
        address = []
        for a, b in zip(graph["blocks"], graph["blocks"][1:]):
            for i in range(a + 2, b - 2):
                if (
                    list(x.op for x in p.code[i - 2 : i + 3])
                    == ["s_add_u32", "s_addc_u32"] + ["global_load_b128"] * 3
                    and set(range(i - 2, i + 3)) <= allowed
                    and self.meta[i]["tag"] == "load_A"
                ):
                    address.append(list(range(i - 2, i + 3)))
        if address:
            for offset in (1, 2, 3):
                extra.append(
                    (
                        "address",
                        [move(w, w[2 : 2 + offset] + w[:2] + w[2 + offset :]) for w in address],
                    )
                )
        for ws in d["regions"]:
            r = ws[0]
            reads = [i for i in r if p.code[i].op == DS]
            math = [i for i in r if p.code[i].op == WM]
            if len(math) == 9:
                for indices in (
                    [0, 3, 6, 1, 4, 7, 2, 5, 8],
                    [0, 4, 8, 1, 5, 6, 2, 3, 7],
                    [0, 1, 2, 5, 4, 3, 6, 7, 8],
                ):
                    extra.append(
                        (
                            "output_order",
                            [reorder_kind(p, w, WM, indices) for w in ws],
                        )
                    )
            if len(reads) == 12:
                actions = []
                for w in ws:
                    loads = [i for i in w if p.code[i].op == DS]
                    step = self.meta[loads[0]]["step"]
                    node = self.meta[loads[0]]["node"]
                    next_step = (step + node[1]) % self.m.period
                    # One consumer may straddle the transfer branch.
                    # Include the suffix, but exclude duplicate tail arms.
                    uses = [
                        i
                        for g in self.m.by_step[next_step]
                        if self.m.meta[g.name].get("node") == ("acc", 0, node[2])
                        for i in g.ids
                    ][:9]
                    require(len(uses) == 9, "incomplete first-use consumer")

                    def first(i):
                        return next(
                            j
                            for j, t in enumerate(uses)
                            if set(p.code[i].writes) & set(self.m.p.code[t].reads)
                        )

                    actions.append(
                        reorder_kind(
                            p, w, DS, sorted(range(len(loads)), key=lambda j: first(loads[j]))
                        )
                    )
                extra.append(("first_use", actions))
        d["mixed"] = windows(p, graph, allowed)
        d["loops"] = self.loops()
        # A probe reference needs identical register order, offsets and address layout.
        # Only the matching physical slot is comparable to the probe. No extrapolation.
        d["references"] = []
        if self.base.slots == 4 and self.base.cand["threads"] == 128:
            for ws in d["regions"]:
                for w in ws:
                    if len(w) != 21:
                        continue
                    reads = [
                        f"ds_load_b128 v[{80 + 4 * i}:{83 + 4 * i}], v{(15 if i < 6 else 19) + i % 2} offset:{12288 + 256 * (i % 6 // 2)}"
                        for i in range(12)
                    ]
                    math = []
                    for i in range(9):
                        a, b, c = 128 + 8 * (i // 3), 152 + 8 * (i % 3), 176 + 8 * i
                        math.append(
                            f"{WM} v[{c}:{c + 7}], v[{a}:{a + 7}], v[{b}:{b + 7}], v[{c}:{c + 7}]"
                        )
                    if [p.code[i].text for i in w] == reads + math:
                        d["references"].append(dict(positions=w, threads=128))
        extra.extend(self.latency_moves(graph, allowed))
        d["sync_scopes"] = self.sync_scopes()
        d["allowed"] = sorted(allowed)
        d["extra"] = extra
        return d
