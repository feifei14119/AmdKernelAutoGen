"""Incremental front end to the same WGP event loop used by engine.simulate."""

from copy import copy, deepcopy
import json
from dataclasses import asdict, replace
from heapq import heapify

from .engine import _runtime, _run, _summary
from .isa import Inst, decode, parse
from .profile import check, load
from .placement import service as matrix_service


def _clone(r):
    """Share immutable values. Only open barriers can patch earlier event rows."""
    dest = copy(r)
    dest.m = copy(r.m)
    dest.m.accesses = r.m.accesses.copy()
    dest.m.caches = {k: v.copy() for k, v in r.m.caches.items()}
    for name in (
        "work",
        "ports",
        "last",
        "vector_deadline",
        "read_deadline",
        "matrix_end",
        "boundaries",
        "finish",
        "events",
        "stalls",
        "busy",
        "warnings",
    ):
        setattr(dest, name, getattr(r, name).copy())
    for name in ("fifo", "writes", "barrier", "windows", "in_flight"):
        mapping = getattr(r, name)
        dst = mapping.copy()
        for k, v in mapping.items():
            dst[k] = v.copy()
        setattr(dest, name, dst)
    for waiting in r.barrier.values():
        for _, _, idx in waiting:
            if idx >= 0:
                dest.events[idx] = r.events[idx].copy()
    dest.entries = [v.copy() for v in r.entries]
    dest.states = []
    for w in r.states:
        child = copy(w)
        child.sync = copy(w.sync)
        child.burst = copy(w.burst)
        child.ready = w.ready.copy()
        child.sampled = w.sampled.copy()
        child.read_until = w.read_until.copy()
        child.producer = w.producer.copy()
        # The engine replaces a counter's list on enqueue, never edits it in place.
        child.pending = w.pending.copy()
        child.retire_at = w.retire_at.copy()
        dest.states.append(child)
    return dest


class State:
    """A prefix of one static schedule, shared by the resident waves.

    Step commits events up to the first unknown instruction, not an artificial
    lockstep boundary. finish() drains a private copy. Profiles are read-only.
    """

    def __init__(
        self,
        profile=None,
        *,
        waves=4,
        groups=1,
        cache="GL2",
        active_wgps=1,
        pc=0,
        detail=True,
        mixed_compute=None,
        overlap=False,
        ordered_lds_dispatch=False,
        wave_offsets=None,
    ):
        self.profile = p = load() if profile is None else profile
        check(
            all(type(x) is int and x > 0 for x in (waves, groups, active_wgps))
            and waves <= 32
            and waves * groups <= p["simds_per_wgp"] * p["waves_per_simd"]
            and active_wgps <= p["wgp"],
            "invalid launch",
        )
        check(type(pc) is int and pc >= 0 and pc % 4 == 0, "bad starting PC")
        check(mixed_compute is None or type(mixed_compute) is bool, "invalid compute hint")
        self.waves, self.groups, self.cache = waves, groups, cache
        self.active_wgps, self.pc, self.detail = active_wgps, pc, detail
        self.overlap, self.ordered = overlap, ordered_lds_dispatch
        self._mixed = mixed_compute
        self._offsets = deepcopy(wave_offsets)
        self._r = _runtime(p, waves, groups, 1, cache, self._offsets)
        self.code = ()
        self._addr = {}

    def fork(self):
        child = copy(self)
        child._r = _clone(self._r)
        child._addr = self._addr.copy()
        return child

    @property
    def clock(self):
        return self._r.work[0][0]

    def _advance(self, r, iterations, streaming):
        _run(
            r,
            self.profile,
            self.code,
            self.waves,
            self.groups,
            iterations,
            self._addr,
            self.detail,
            self.active_wgps,
            self.overlap,
            self.ordered,
            False,
            streaming=streaming,
            mixed_compute=bool(self._mixed),
        )

    def step(self, inst, *, addresses=None, taken=False):
        if isinstance(inst, str):
            check(len(inst.splitlines()) == 1, "step takes one instruction")
            inst = decode(inst.strip(), self.pc, taken=taken)
        check(isinstance(inst, Inst), "expected an ISA instruction")
        if inst.pc != self.pc:
            inst = replace(inst, pc=self.pc)
        if inst.unit == "matrix":
            check(inst.op in self.profile["matrix"], "unmeasured matrix " + inst.op)
        if addresses is not None:
            self._addr[str(len(self.code))] = deepcopy(addresses)
        # The existing store transition depends on whether the program includes
        # compute. A search knows this up front. Open-ended clients can discover
        # it once and replay the prefix to avoid a stale store reservation.
        if inst.unit in ("vector", "matrix", "trans") and not self._mixed:
            check(self._mixed is None, "compute contradicts program hint")
            self._mixed = True
            if any(x.unit.endswith("_write") for x in self.code):
                self._r = _runtime(self.profile, self.waves, self.groups, 1, self.cache, self._offsets)
        first = len(self._r.events)
        self.code += (inst,)
        self.pc += inst.size
        self._advance(self._r, 1, True)
        if self.detail:
            return deepcopy(
                next(e for e in self._r.events[first:] if e["index"] == len(self.code) - 1)
            )
        return self.clock

    def query(self, inst, **kwargs):
        return self.fork().step(inst, **kwargs)

    def finish(self, *, iterations=1, steps=1):
        check(
            self.code
            and type(iterations) is int
            and (iterations == 1 or iterations >= 4)
            and type(steps) is int
            and steps > 0,
            "invalid simulation length",
        )
        r = _clone(self._r)
        if iterations == 1:
            r.work = [e for e in r.work if e[1] < len(self.code)]
            heapify(r.work)
        r.entries.extend([] for _ in range(iterations - 1))
        r.boundaries.extend([0] * (iterations - 1))
        self._advance(r, iterations, False)
        result = _summary(r, iterations, steps, self.overlap)
        result["events"] = deepcopy(r.events)
        return result

    def steady_state(self, iterations=12, steps=1):
        check(iterations >= 4, "need at least four iterations")
        return self.finish(iterations=iterations, steps=steps)

    def snapshot(self):
        r = self._r
        return dict(
            clock=self.clock,
            pc=self.pc,
            count=len(self.code),
            work=sorted(r.work),
            ports=dict(r.ports),
            waves=[asdict(replace(w, pending=dict(w.pending))) for w in r.states],
            fifo={k: list(v) for k, v in r.fifo.items()},
            barriers=[(k, list(v)) for k, v in r.barrier.items()],
            finish=r.finish.copy(),
            stalls=dict(r.stalls),
            warnings=sorted(r.warnings),
            cache_accesses=dict(r.m.accesses),
            cache_lines=[(k, list(v.items())) for k, v in sorted(r.m.caches.items())],
            serial=r.serial,
            last=dict(r.last),
            matrix_end=dict(r.matrix_end),
            write_slots={k: sorted(v) for k, v in r.writes.items()},
            vector_deadline=dict(r.vector_deadline),
            read_deadline=dict(r.read_deadline),
            in_flight={k: list(v) for k, v in r.in_flight.items()},
            entries=deepcopy(r.entries),
            boundaries=r.boundaries.copy(),
            busy=dict(r.busy),
        )

    def continuation_key(self):
        """Exact single-pass continuation within one configured search and identical ID set.

        All waves must have consumed every prefix instruction. The engine will
        never read the earlier PCs/addresses again. Never reuse across launches,
        distinct instruction multisets, detailed traces or repeated iterations.
        """
        if (
            self.detail
            or self.overlap
            or self._mixed is None
            or any(w.cursor != len(self.code) for w in self._r.states)
        ):
            return None
        return json.dumps(self.snapshot(), sort_keys=True, separators=(",", ":"), allow_nan=False)

    def lower_bound(self, remaining=()):
        """Certified lower bound on one-pass makespan, never a steady-state prune."""
        ops = [decode(x) if isinstance(x, str) else x for x in remaining]
        if (
            self._mixed is None
            and any(x.unit.endswith("_write") for x in self.code)
            and any(x.unit in ("matrix", "vector", "trans") for x in ops)
        ):
            # Once compute is discovered the store prefix will be replayed.
            # Its old finish times are not certified for this continuation.
            return 0
        r = self._r
        # One SIMD must execute all remaining matrix service for its own waves.
        # It cannot start earlier than the frontier or its existing reservation.
        # Remaining strings need not carry the effective mode. Use the least
        # service of either supported mode. Visibility latency alone is not a
        # safe floor when independent matrix chains can start more frequently.
        matrix = sum(
            min(self.profile["matrix"][x.op], matrix_service(self.profile, x, self.waves, 2, groups=self.groups))
            for x in ops if x.unit == "matrix"
        )
        bound = max(r.finish)
        width = self.profile["simds_per_wgp"]
        for simd in range(min(width, len(r.states))):
            n = len(range(simd, len(r.states), width))
            if matrix:
                bound = max(bound, max(self.clock, r.ports.get(f"vector{simd}", 0)) + n * matrix)
            if ops:
                bound = max(bound, max(self.clock, r.ports.get(f"issue{simd}", 0)) + n * len(ops))
        return bound

    def priority(self):
        """Heuristic only. A branch may still hide the return tail."""
        r = self._r
        return (max(r.finish), self.clock, sum(r.finish))


def create_state(profile=None, **options):
    return State(profile, **options)


def steady_state(code, profile=None, *, iterations=12, steps=1, **options):
    from .engine import simulate

    if isinstance(code, str):
        code = parse(code, branches=options.pop("branches", None))
    return simulate(
        load() if profile is None else profile, code, iterations=iterations, steps=steps, **options
    )
