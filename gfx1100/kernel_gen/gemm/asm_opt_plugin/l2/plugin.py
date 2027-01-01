"""GEMM ISA adapter. Flat and structured ASM have identical instruction IDs."""

from collections import defaultdict
from copy import copy
from dataclasses import replace
from statistics import median

from asm_opt.core import read, Edge, Group, digest, require, sha
from asm_opt.group.proof import DS
from asm_opt.isa import resource
from asm_opt.micro.search import move

from asm_opt_plugin.baseline import Baseline
from asm_opt_plugin.diagnostics import trace_tiles
from asm_opt_plugin.evaluator import Evaluator
from asm_opt_plugin.mapping import mapping_for
from asm_opt_plugin.semantics import check, path, replay


def identity(p, x):
    return (
        (x.op, p.labels[x.text.split()[-1]])
        if x.op.startswith(("s_branch", "s_cbranch"))
        else x.text
    )


def reorder_kind(p, window, op, indices):
    """Project a permutation onto one opcode, preserving all other positions."""
    subset = [i for i in window if p.code[i].op == op]
    require(sorted(indices) == list(range(len(subset))), "invalid suborder")
    replacement = iter(subset[k] for k in indices)
    return move(window, [next(replacement) if p.code[i].op == op else i for i in window])


class Plugin:
    name = "gemm_l2"
    api_version = 1
    resources = tuple(
        "../" + name
        for name in (
            "baseline.py",
            "diagnostics.py",
            "mapping.py", "fragments.py", "../S3_asm/annotations.py", "../S3_asm/legacy.py", "../S3_asm/fragment.py", "../S3_asm/fragment_isa.py",
            "semantics.py",
            "evaluator.py",
            "host.cpp",
            "../common/preshuffle.inc",
        )
    )

    def identify(self, program, context):
        row = context["parent"]
        b = self.base = Baseline(context["plan"], row["symbol"])
        self.p = program
        require(
            b.cand["problem"] == row["problem"]
            and b.cand["semantic_sha256"] == row["semantic_sha256"]
            and b.cand["kernel_symbol"] == row["kernel_symbol"]
            and row["slots"] == b.slots
            and b.cand["launch_contract"] == row["launch_contract"]
            and digest(program.source.encode()) == row["source_sha256"],
            "ASM parent mismatch",
        )
        require(row["parent"] == "baseline" and row["source_sha256"] == sha(b.source)
                and row["co_sha256"] == sha(b.co), "unverified ASM baseline")
        m = self.m = mapping_for(program, b, read(b.source.with_suffix(".semantic.json")))
        ids = list(range(len(program.code)))
        self.ids = ids
        self.check(list(range(len(ids))), {})
        self.inverse = {v: i for i, v in enumerate(ids)}
        self.meta = {i: m.meta[m.roles[j]] for i, j in enumerate(ids)}

    def groups(self, p):
        return [
            Group(
                g.name,
                tuple(self.inverse[i] for i in g.ids),
                self.m.meta[g.name]["tag"] in ("acc", "read_A", "read_B"),
            )
            for g in self.m.groups
        ]

    def constraints(self, p):
        edges = [replace(e, src=self.inverse[e.src], dst=self.inverse[e.dst]) for e in self.m.extra]
        # Match the replay contract: the step advances after its last accumulator.
        if self.m.clamped:
            for groups in self.m.by_step.values():
                ids = [self.inverse[i] for g in groups for i in g.ids]
                for end in ids:
                    if p.code[end].op == "s_sub_u32" and p.code[end].fixed:
                        edges.extend(
                            Edge(i, end, "Semantic", "finish step before advance", origin="gemm")
                            for i in ids if i < end
                        )
        return edges

    def check(self, order, fixes):
        m = self.m
        original = [self.ids[i] for i in order]
        if fixes:
            m = copy(m)
            code = m.p.code.copy()
            for i, text in fixes.items():
                j = self.ids[i]
                code[j] = replace(code[j], text=text)
            m.p = replace(m.p, code=code)
        return digest(check(m, original))

    def evaluator(self, host, folder, device, parent=None):
        # Reuse the independently checked L1 launch contract for paired timing.
        m = copy(self.m)
        if parent:
            m.base = copy(m.base)
            m.base.co = parent
            m.base.gap = m.base.gap | dict(code_object_sha256=sha(parent))
        return Evaluator(m, host, folder, device)

    def operation_groups(self):
        """Describe data packets without prescribing cut points or ranking."""
        if hasattr(self.m,"packets"):
            return [dict(id=f"operation/{ids[0]}",instructions=sorted(self.inverse[i] for i in ids),
                         strength="soft",ordering="ordered") for ids in self.m.packets if len(ids)>1]
        return [dict(id=g.name,instructions=sorted(self.inverse[i] for i in g.ids),
                     strength="soft",ordering="ordered")
                for step in self.m.by_step.values() for g in step[1:]
                if len(g.ids)>1 and self.m.meta[g.name]["tag"]!="control"]

    def sync_scopes(self):
        """One static iteration per scope, excluding entry waits and all tail paths."""
        return [
            sorted(self.inverse[i] for g in groups[1:] for i in g.ids)
            for groups in self.m.by_step.values()
        ]

    def loops(self):
        """Take two consecutive identical full unrolls on each steady control path."""
        m = self.m
        if hasattr(m,"loops"):
            return m.loops
        if hasattr(m, "steady"):
            return [dict(name="low", period=m.period, positions=list(m.steady),
                         wmma_per_tile=m.wmma_per_tile)]
        entries = {g[0].ids[0] for g in m.by_step.values()}
        paths = []
        for high in range(2 if m.slices == 1 else 1):
            steps = []
            for x, _ in path(m, 4 * m.period + 12, high, self.ids):
                if x.id in entries:
                    steps.append([])
                if steps:
                    steps[-1].append(self.inverse[x.id])
                if len(steps) > 3 * m.period:
                    break
            period = steps[m.period : 2 * m.period]
            require(
                len(period) == m.period and period == steps[2 * m.period : 3 * m.period],
                "unstable unroll",
            )
            paths.append(
                dict(
                    name="high" if high else "low",
                    period=m.period,
                    positions=[i for step in period for i in step],
                )
            )
        return paths

    def domain(self, graph):
        allowed = {i for i, x in self.meta.items() if x["phase"] == "coreloop"}
        allowed -= {self.inverse[g[0].ids[0]] for g in self.m.by_step.values()}
        return dict(allowed=sorted(allowed), loops=self.loops(), sync_scopes=self.sync_scopes(),
                    operation_groups=self.operation_groups())


def diagnose(m, trace, order):
    """Validate the exact issued path. A split WMMA group is still one logical operation."""
    require(trace["unit"] == "ATT ticks", "unknown time unit")
    tiles = m.base.pipe["tiles"]
    paths = {}
    fragment = hasattr(m, "steady")
    if fragment:
        m.check(order)
        walk = list(m.walk(tiles, order))
        paths[tuple(i for _, i in walk)] = 0
    for high in range(0 if fragment else 2 if m.slices == 1 else 1):
        ids = tuple(x.id for x, _ in path(m, tiles, high, order))
        paths[ids] = high
    summaries = []
    samples = []
    for wave in trace["waves"]:
        events = wave["events"]
        first = next(
            i for i, e in enumerate(events) if m.meta[m.roles[e["id"]]]["phase"] == "prologue"
        )
        ids = tuple(e["id"] for e in events[first:])
        require(ids in paths, "unmatched dynamic ISA path")
        high = paths[ids]
        groups = defaultdict(list)
        intervals = defaultdict(list)
        next_reads = defaultdict(list)
        if fragment:
            tagged = ((e, k, None, None) for e, (k, _) in zip(events[first:], walk, strict=True))
        else:
            tagged = trace_tiles(m, events[first:], replay(m, tiles, high, order))
        for e, band, ref, node in tagged:
            i = e["id"]
            name = m.roles[i]
            x = m.meta[name]
            if 0 <= band < tiles:
                intervals[band].append(e)
                if node and m.p.code[i].op == DS and node[1] == 1:
                    next_reads[band].append(e["issue"])
            rows = groups[band]
            if not rows or rows[-1]["group"] != name:
                rows.append(
                    dict(
                        group=name,
                        tag=x.get("purpose", x["tag"]),
                        ref=ref,
                        start=e["issue"] - e["stall"],
                        end=e["issue"],
                        events=[],
                        ids=[],
                        stall=0,
                    )
                )
            row = rows[-1]
            row["end"] = max(row["end"], e["issue"] + max(1, e["duration"] - e["stall"]))
            row["stall"] += e["stall"]
            row["events"].append([i, e["issue"], e["stall"], e["duration"], e["text"]])
            row["ids"].append(i)
        anchors = [
            [e["issue"] for e in intervals[k] if resource(m.p.code[e["id"]]) == "matrix"] for k in range(tiles)
        ]
        require(all(len(a) == getattr(m, "wmma_per_tile", 9 * m.slices) for a in anchors), "wrong WMMA count")
        for k in range(4, tiles - 5):
            es = intervals[k]
            reads = next_reads[k]
            samples.append(
                dict(
                    wave=wave["wave"],
                    q=k,
                    interval=anchors[k + 1][0] - anchors[k][0],
                    entry_wait=es[0]["stall"],
                    **(dict(next_read_minus_last_wmma=min(reads) - anchors[k][-1]) if reads else {}),
                    lgkm=sum(e["stall"] for e in es if "lgkmcnt" in e["text"]),
                    vm=sum(e["stall"] for e in es if "vmcnt" in e["text"]),
                    matrix_stall=sum(e["stall"] for e in es if resource(m.p.code[e["id"]]) == "matrix"),
                )
            )
        summaries.append(
            dict(
                wave=wave["wave"],
                high_wave=high,
                prologue=groups[-1],
                epilogue=groups[tiles],
                tiles=[groups[i] for i in range(tiles)],
            )
        )
    require(samples, "no complete steady window")
    return dict(
        unit="ATT ticks",
        complete=len(summaries),
        waves=summaries,
        samples=samples,
        median={k: median(x[k] for x in samples) for k in samples[0] if k not in ("q", "wave")},
    )
