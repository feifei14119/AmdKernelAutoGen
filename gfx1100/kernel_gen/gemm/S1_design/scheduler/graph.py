"""Periodic dependence graph. Nodes are issue decisions, edges are mandatory
intra-period order. Loop-carried ownership is lowered to indexed IR edges.
"""

from dataclasses import dataclass
from graphlib import TopologicalSorter
from typing import Iterable, Protocol

from gemm_types import instruction_mnk

from scheduler.fragments import direct_dag, issue_direct
from scheduler.program import TileProgram, ref


@dataclass(frozen=True)
class Structure:
    staged: str  # LDS operands, "", "A", "B", "AB"
    copies: int
    write_lead: int
    read_lead: int = 1  # number of sub-Ks read in the preceding period
    fragment_depths: tuple = ()


class Advisor(Protocol):
    """Optional local suggestion interface. No provider is loaded by Design."""

    def propose(
        self, structure: Structure, alternatives: tuple[Structure, ...]
    ) -> Iterable[Structure]: ...


class Graph:
    def __init__(self, p, tile, structure):
        self.t, self.spec = tile, structure
        self.slices = s = tile.bk // instruction_mnk(p.dtype)[2]
        self.outputs = tile.repeat_m * tile.repeat_n
        self.depth = d = max(1, tile.prefetch)
        self.sets = sets = tile.vgpr_buffers
        h, sides, w = structure.read_lead, structure.staged, structure.write_lead
        if not (1 <= h <= min(s, sets)) or sides not in ("", "A", "B", "AB"):
            raise ValueError("片段预读或路径无效")
        if sides:
            if not (
                1 <= w <= min(d, max(1, tile.lds_buffers - 1))
                and structure.copies >= max(1, d - w)
                and tile.lds_buffers
            ):
                raise ValueError("copy/LDS 轮换距离无效")
        elif tile.lds_buffers or structure.copies or tile.prefetch:
            raise ValueError("直读不可分配 LDS/copy 或预取整块")
        if getattr(structure, "cells", ()):
            from .synthesis import issue

            self.depth = max(d, (sets + s - 1) // s)
            self.deps = {}

            def add(event, op, src=(), dst=(), after=(), **kw):
                self.deps[str(event)] = frozenset(
                    str(x) for x in after if str(x) in self.deps
                )

            program = TileProgram(tile, sets, s, structure.copies, "wmma", add)
            for q in range(tile.panels_per_batch):
                issue(program, q, structure)
            return
        if structure.fragment_depths and not sides:
            self.depth = max(1, (sets - 2) // s + 1)
            self.deps = direct_dag(structure.fragment_depths, s)
            return
        deps = {}
        # One aggregate per sub-K. RAW chains are per output. No ISA cuts.
        for i in range(s):
            deps[f"O{i}"] = {f"R{i}"} if i >= h else set()
            deps[f"C{i}"] = {f"O{i}"}
            if i:
                deps[f"C{i}"].add(f"C{i - 1}")
        for i in range(h, s + h):
            deps[f"R{i}"] = set()
            if i >= sets:
                deps[f"R{i}"].add(f"C{i - sets}")
            if i > h:
                deps[f"R{i}"].add(f"R{i - 1}")
            if i >= s and sides:
                deps[f"R{i}"].add("P")
        if sides:
            last_reads = {f"R{s - 1}"} if s > h else set()
            deps["P"] = last_reads.copy()
            if tile.lds_buffers == 1:
                deps["F"] = last_reads
                if not tile.prefetch:
                    deps["F"].add(f"C{s - 1}")
            for side in sides:
                load, write = "L" + side, "W" + side
                deps[load] = {write} if structure.copies == d - w else set()
                if not tile.prefetch:
                    deps[load].add(f"C{s - 1}")
                deps[write] = {load} if d == w else set()
                if tile.lds_buffers == 1:
                    deps[write].add("F")
                if w == 1:
                    deps["P"].add(write)
        self.deps = {key: frozenset(value) for key, value in deps.items()}

    def legal(self, order):
        if getattr(self.spec, "cells", ()):
            return tuple(order) == tuple(self.deps)
        seen = set()
        for key in order:
            if key not in self.deps or key in seen or not self.deps[key] <= seen:
                return False
            seen.add(key)
        return len(seen) == len(self.deps)

    def reference(self):
        if getattr(self.spec, "cells", ()):
            return tuple(self.deps)
        graph = TopologicalSorter({k: sorted(v) for k, v in self.deps.items()})
        order = tuple(graph.static_order())
        # One LDS slot may still have two independent register fragments.
        # Keep the next read and the final MAC in a common block after
        # publication if possible. This is a tie-break, never a new DAG edge.
        if self.t.lds_buffers == 1 and self.spec.staged == "AB" and self.sets >= 2:
            last, prefetch = f"C{self.slices - 1}", f"R{self.slices}"
            if order.index(last) < order.index(prefetch):
                alternate = list(order)
                alternate.remove(last)
                alternate.insert(alternate.index(prefetch) + 1, last)
                if self.legal(alternate):
                    return tuple(alternate)
        return order

    def program(self, order):
        if not self.legal(order):
            raise ValueError("调度违反操作图")
        if getattr(self.spec, "cells", ()):
            from .synthesis import issue

            return lambda b, q: issue(b, q, self.spec)
        sides = self.spec.staged
        if self.spec.fragment_depths and not sides:
            return lambda b, q: issue_direct(b, q, order, self.spec.fragment_depths)
        direct = [x for x in "AB" if x not in sides]

        def issue(b, q):
            w = q + self.spec.write_lead
            release = b.visible(q)
            for token in order:
                kind, arg = token[0], token[1:]
                if kind == "L":
                    if not self.t.prefetch:
                        free = ref("copy_free_" + arg, q + 1)
                        b.emit(
                            free,
                            "wait_lds",
                            after=[
                                ref("write_" + arg, q + 1 - self.spec.copies),
                                ref("acc", q, self.slices - 1),
                            ],
                        )
                        b.load_side(arg, q + 1, free)
                    else:
                        b.load_side(arg, q + self.depth)
                elif kind == "W":
                    b.write(arg, w, release)
                elif kind in ("P", "F"):
                    deps = [
                        ref("read_" + x, q, j)
                        for x in sides
                        for j in range(self.slices)
                    ]
                    if kind == "F":
                        release = b.fence("release", q + 1, deps)
                    else:
                        b.fence(
                            "published",
                            q + 1,
                            [ref("write_" + x, q + 1) for x in sides] + deps,
                        )
                elif kind == "R":
                    ahead, sub = divmod(int(arg), self.slices)
                    k = q + ahead
                    prev, old = divmod(k * self.slices + sub - self.sets, self.slices)
                    prior = ref("acc", prev, old)
                    for x, indices in (("A", "waveM,subK"), ("B", "subK,waveN")):
                        staged = x in sides
                        src = (
                            f"LDS_{x}[{{lds}}][{indices}]"
                            if staged
                            else f"{x}[{indices}]"
                        )
                        b.emit(
                            ref("read_" + x, k, sub),
                            "ds_read" if staged else "global_load",
                            [src],
                            [f"Vfrag_{x}[{{frag}}]"],
                            ([b.visible(k)] if staged else []) + [prior],
                            after_issue=[prior],
                            operand=x,
                            access_scope="wave",
                        )
                elif kind == "O":
                    sub = int(arg)
                    deps = [ref("read_" + x, q, sub) for x in sides]
                    if direct:
                        tag = ref("direct_wait" if sides else "operands", q, sub)
                        b.emit(
                            tag,
                            "wait_vmem",
                            after=[ref("read_" + x, q, sub) for x in direct],
                        )
                        deps.append(tag)
                    if sides:
                        b.emit(ref("operands", q, sub), "wait_lds", after=deps)
                elif kind == "C":
                    b.compute(q, int(arg), 0, self.outputs)

        return issue

    def emit(self, order, math_op, phase, emit, tiles):
        program = self.program(order)
        b = TileProgram(self.t, self.sets, self.slices, self.spec.copies, math_op, emit)
        phase("prologue")
        emit(ref("zero", 0), "clear", dst=["V_D"])
        for q in range(-self.depth, 0):
            program(b, q)
        core = phase("coreloop")
        for q in range(self.t.panels_per_batch):
            program(b, q)
        phase("epilogue")
        last = (tiles - 1) % self.t.panels_per_batch
        after = [
            x["id"]
            for x in core
            if x["op"] == math_op and x["id"][1:] == [last, self.slices - 1]
        ]
        emit(ref("store", last), "global_store", ["V_D"], ["C[tgM,tgN]"], after)
