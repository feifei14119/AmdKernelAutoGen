"""Reduced wave32 scoreboard for search. No address inference or legality decisions."""

from bisect import bisect_right, insort
from math import isclose
from ..retirement import deadline
from ..dispatch import read_handoff, scalar_write_window
from ..placement import service as matrix_service
from dataclasses import dataclass
from functools import lru_cache
from statistics import median
from ..profile import check

COUNTERS = ("vmcnt", "lgkmcnt", "vscnt", "va_vdst")
EXEC_LO = 385
VA_CAPACITY = 31


def index(r):
    if r == "exec_lo":
        return EXEC_LO
    return 384 if r == "scc" else int(r[1:]) + (256 if r.startswith("s") else 0)


@dataclass(frozen=True, slots=True)
class Op:
    read: tuple
    write: tuple
    port: int
    service: float
    latency: float
    issue: float
    counter: int
    wait: tuple
    capacity: int
    transition: float
    dispatch: float
    dep_mode: int | None = None
    vmem: bool = False
    retire: float = 0
    fixed_pipe: str = ""
    handoff: float = 0
    sa_window: int = 0


class Model:
    """Uniform waves, shared LDS bandwidth, hot or explicitly selected cache."""

    def __init__(self, p, waves=4, cache="GL2", *, shared_dispatch=True,
                 allow_shared_simd_proxy=False):
        # Single-wave replay can project shared LDS demand and measured barrier
        # timing, but cannot reproduce arbitration between waves on one SIMD.
        limit = 32 if allow_shared_simd_proxy else 4
        check(
            type(waves) is int and 1 <= waves <= limit and str(waves) in p["barrier"]
            and cache in ("GL0", "GL1", "GL2", "MALL", "DRAM"),
            "unsupported fast launch",
        )
        self.shared_dispatch = shared_dispatch
        self.p = p
        self.waves = waves
        self.cache = cache
        self.compile = lru_cache(4096)(self._compile)

    def _compile(self, x):
        p = self.p
        a = p["assumptions"]
        u = x.unit
        issue = 1
        counter = -1
        if u.startswith("lds_"):
            key = u[4:] + str(x.width)
            base, shared = p["lds_service"][key]
            port, service, latency, counter = (
                1,
                max(base, self.waves * shared),
                p["completion"][key],
                1,
            )
        elif u in ("global_read", "global_write", "smem_read"):
            port, service, latency = 2, a["global_interval"], p["chase_cycles"][self.cache]
            if u == "global_read" and "read_chase_cycles" in p:
                latency = p["read_chase_cycles"][self.cache]
            counter = {"global_read": 0, "global_write": 2, "smem_read": 1}[u]
        elif u == "matrix":
            check(x.op in p["matrix"], "missing matrix")
            port, service, latency = 0, matrix_service(p, x, self.waves, x.dep_mode), p["matrix"][x.op]
        elif u in ("vector", "trans"):
            port, service, latency = (
                0,
                a[u + "_service"],
                a["trans_latency" if u == "trans" else "vgpr_latency"],
            )
        elif u == "scalar":
            port, service, latency = 3, a["scalar_service"], a["scalar_latency"]
        else:
            check(u in ("barrier", "wait", "nop", "branch", "clause", "sched"), "unsupported unit")
            if u == "barrier":
                issue = p["barrier"][str(self.waves)]
            if u == "branch" and x.taken:
                issue = a["backedge"]
            if u == "nop":
                issue = x.width
            port, service, latency = 3, 1, 1
        waits = tuple((COUNTERS.index(c), n) for c, n in x.wait if c != "expcnt")
        cap = a["memory_queue"][COUNTERS[counter]] if counter >= 0 else 0
        check(counter < 0 or cap > 0, "invalid counter capacity")
        shared = self.shared_dispatch and counter >= 0 and u != "smem_read"
        return Op(
            tuple(map(index, x.read)),
            tuple(map(index, x.write)),
            port,
            service,
            latency,
            issue,
            counter,
            waits,
            cap,
            p["transitions"]["memory"] if shared and not x.dep_mode else 0,
            (p["transitions"]["write"] if u.endswith("_write") and not x.dep_mode else 1) if shared else 0,
            x.dep_mode,
            counter >= 0 and u != "smem_read",
            a.get("va_retire", {}).get(u, 0),
            u if u in ("vector", "trans") else "",
            read_handoff(p, u, self.waves) if shared else 0,
            scalar_write_window(x),
        )


class State:
    __slots__ = ("launch", "sa_ready", "retire_at", "writers", "dep_mode", "clock", "ports", "ready", "pending", "tail", "stall", "compute")

    def __init__(self):
        self.launch = 0
        self.sa_ready = 0
        self.compute = False
        self.clock = self.tail = self.stall = 0
        self.ports = [0] * 4
        self.writers = {}
        self.retire_at = {}
        self.ready = [0] * (EXEC_LO + 1)
        self.dep_mode = 0
        self.pending = [[], [], [], []]

    def fork(self):
        c = object.__new__(State)
        c.clock, c.tail, c.stall = self.clock, self.tail, self.stall
        c.compute = self.compute
        c.sa_ready = self.sa_ready
        c.launch = self.launch
        c.dep_mode = self.dep_mode
        c.ports = self.ports.copy()
        c.writers = self.writers.copy()
        c.retire_at = self.retire_at.copy()
        c.ready = self.ready.copy()
        c.pending = [q.copy() for q in self.pending]
        return c

    def step(self, x, *, addresses=None):
        if addresses is not None:
            raise ValueError("fast path has no address model")
        if x.dep_mode is not None:
            self.dep_mode = x.dep_mode
        queued = self.launch and self.compute and self.dep_mode == 2 and x.port == 0 and not x.fixed_pipe
        t = self.clock if x.dispatch or queued else max(self.clock, self.ports[x.port])
        if self.dep_mode == 2 and (queued or (x.vmem and not x.handoff)):
            t = max(t, self.launch)
        if self.dep_mode == 2 and x.vmem and x.port == 2:
            t = max(t, self.sa_ready)
        va = self.pending[3]
        if x.vmem and self.dep_mode == 0 and va:
            t = max(t, va[-1])
        if x.port == 0 and len(va) >= VA_CAPACITY:
            t = max(t, va.pop(0))
        ready = self.ready
        if (x.port == 0 or x.vmem) and ready[EXEC_LO] > t:
            t = ready[EXEC_LO]
        for r in x.read:
            if ready[r] > t:
                t = ready[r]
        for r in x.write:
            if ready[r] > t and not (x.fixed_pipe and self.writers.get(r) == x.fixed_pipe):
                t = ready[r]
        for idx, n in x.wait:
            q = self.pending[idx]
            if len(q) > n:
                t = max(t, q[-n - 1])
        if x.counter >= 0:
            q = self.pending[x.counter]
            if len(q) >= x.capacity:
                t = max(t, q.pop(0))
            edge = t
            if self.dep_mode == 2 and x.handoff:
                edge = max(t, self.launch)
                self.launch = edge + 1
            elif x.vmem:
                self.launch = 0
            if x.dispatch:
                # A vector dispatch slot feeds asynchronous service. Issue does
                # not wait for the whole shared service interval.
                if self.dep_mode == 2 and x.handoff:
                    # Launch can overlap earlier compute. A train moves the
                    # deadline forward from its last launch, not its return.
                    self.ports[0] = max(self.ports[0], edge + x.handoff)
                elif self.dep_mode == 2:
                    self.ports[0] = max(t, self.ports[0]) + 1
                else:
                    t = max(t, self.ports[0])
                    self.ports[0] = t + x.dispatch + (x.transition if self.compute else 0)
                self.compute = False
            service = max(edge, t, self.ports[x.port])
            end = service + x.latency
            insort(q, end)
        else:
            if x.port == 0:
                self.compute = True
            service = max(t, self.ports[0]) if queued else t
            end = service + x.latency
        if x.port == 0:
            self.launch = service + 1 if self.dep_mode == 2 and not x.fixed_pipe else 0
            insort(va, deadline(self.retire_at, x.fixed_pipe or "matrix", max(end, service + x.retire)))
        if x.sa_window and self.dep_mode == 2:
            self.sa_ready = max(self.sa_ready, t + x.sa_window)
        self.stall += t - self.clock
        self.ports[x.port] = service + x.service
        for r in x.write:
            self.writers[r] = x.fixed_pipe
            ready[r] = end
        if end > self.tail:
            self.tail = end
        self.clock = t + x.issue
        return t

    def active(self, now):
        """Retired requests can still be present in bounded wait history."""
        return tuple(len(q) - bisect_right(q, now) for q in self.pending)

    def boundary(self):
        """Remaining service and outstanding requests relative to next issue."""
        return (*self.active(self.clock),
                *(max(0, t - self.clock) for t in self.ports),
                max(0, self.tail - self.clock),
                max(0, self.pending[-1][-1] - self.clock) if self.pending[-1] else 0)

    def preview(self, op):
        """Reserve one operation on a private branch of this scoreboard."""
        from .reservation import preview
        return preview(self, op)

    def priority(self):
        return self.clock, self.tail, self.stall


def stable(spans, period, boundaries):
    """Check recent issue spans and asynchronous carry without draining."""
    # A VA retirement every issue slot cannot fill the VA queue when the
    # retirement horizon stays below capacity. Track its horizon during
    # fill; still require stable occupancy when backpressure is possible.
    va = len(COUNTERS) - 1
    bounded = all(edge[-1] < VA_CAPACITY for edge in boundaries[-3:])
    return (max(abs(x - period) for x in spans[-3:]) <= 0.02 * period
            and all(isclose(a, b, abs_tol=1e-8)
                    for edge in boundaries[-3:-1]
                    for i, (a, b) in enumerate(zip(edge, boundaries[-1]))
                    if i != va or not bounded))


def steady(code, steps=1, iterations=5):
    """Carry requests, register deadlines and service clocks across the back edge."""
    check(code and steps > 0 and iterations >= 4, "invalid loop")
    s = State()
    spans, boundaries = [], []
    for _ in range(iterations):
        before = s.clock
        for x in code:
            s.step(x)
        spans.append((s.clock - before) / steps)
        boundaries.append(s.boundary())
    v = median(spans[-3:])
    return dict(
        period=v,
        spans=spans,
        converged=stable(spans, v, boundaries),
        stall_per_step=s.stall / iterations / steps,
        scope="heuristic",
    )


def resource_floor(code, steps=1):
    """Necessary cyclic port work *in this reduced model*, independent of order.

    Ignore dependencies, fills and queueing. In default mode charge one
    transition if both resources are present. Mode 2 read launches need
    issue slots but may be hidden by compute service. No per-read additive
    charge on the vector port is then justified.
    """
    check(code and type(steps) is int and steps > 0, "invalid loop")
    compute = sum(x.service for x in code if x.port == 0)
    # A standalone mode setter also affects subsequent unannotated ops.
    # With mixed modes, omit ambiguous launch work rather than overstate it.
    mode2 = any(x.dep_mode == 2 for x in code)
    dispatch = sum(x.dispatch for x in code if not (mode2 and x.handoff))
    transition = (
        min((x.transition for x in code if x.dispatch), default=0)
        if compute and not mode2 else 0
    )
    work = dict(
        vector_dispatch=compute + dispatch + transition,
        issue=sum(x.issue for x in code),
        lds=sum(x.service for x in code if x.port == 1),
        global_or_scalar_memory=sum(x.service for x in code if x.port == 2),
        scalar=sum(x.service for x in code if x.port == 3),
    )
    return dict(
        scope="reduced_model_only",
        vector=compute / steps,
        dispatch=dispatch / steps,
        minimum_transition=transition / steps,
        ports={k: v / steps for k, v in work.items()},
        period=max(work.values()) / steps,
    )
