"""Temporarily borrow dead memory-transfer tuples inside a proven lifetime.

A loan is not a speculative alias. Require a closed, straight-line generation,
check old and new producer identities on the entire CFG and separately prove
counter completion, memory source release and Mode 2 hazards in final order.
"""

from functools import lru_cache

from ..analysis import cfg, liveness, register_edges, wait_limits
from ..core import require
from ..depctr import validate
from ..isa import registers
from .streams import stream


def regs(run):
    return range(run["target"], run["target"] + run["width"])


def donors(p):
    """Only data registers in ordinary memory transfers, never their addresses."""
    candidate = set()
    other = set()
    writes = set()
    for x in p.code:
        if stream(x) and x.memory == "ds:W":
            candidate.update(registers(x.text.split(",")[1]))
            other.update(registers(x.text.split(",")[0]))
        elif stream(x):
            other.update(x.reads)
            writes.update(x.writes)
        else:
            other.update(registers(x.text))
    return {
        int(i[1:])
        for i in (candidate & writes) - other
        if i.startswith("v") and i[1:].isdigit() and int(i[1:]) >= 3
    }


class Pool:
    def __init__(self, p):
        self.eligible = donors(p)
        if self.eligible:
            self.live = liveness(p.code, cfg(p)[0])

    def free(self, p, first, last):
        if not self.eligible:
            return set()
        occupied = set(self.live[first])
        for x in p.code[first : last + 1]:
            occupied.update(x.reads + x.writes)
        return {v for v in self.eligible if f"v{v}" not in occupied}


@lru_cache(maxsize=4)
def _sources(code, edges):
    return tuple(
        e for e in register_edges(code, dict(enumerate(edges))) if e.kind == "RAW"
    )


def verify_versions(p, base, runs):
    """Every read must still see the same original definitions, back edges included."""
    succ, _ = cfg(p)
    require(cfg(base)[0] == succ, "loan CFG drift")
    back = {}
    for run in runs:
        for i in run["sites"]:
            for k, d in enumerate(regs(run)):
                back[i, f"v{d}"] = f"v{run['lo'] + k}"

    def reaching(code, inverse):
        result = set()
        edges = tuple(tuple(succ[i]) for i in range(len(code)))
        sources = _sources if len(code) <= 4096 else _sources.__wrapped__
        for e in sources(tuple(code), edges):
            src = inverse.get((e.src, e.reason), e.reason)
            dst = inverse.get((e.dst, e.reason), e.reason)
            require(src == dst, "loan stole unrelated producer")
            result.add((e.src, e.dst, e.distance, src))
        return result

    require(reaching(p.code, {}) == reaching(base.code, back), "loan RAW drift")


def verify_async(child, targets):
    """No borrowed register may be used or redefined while a load is pending.

    Walk from each return until a full wait or sufficient younger requests in
    its own FIFO prove completion. An indexed LDS store source remains live
    until LGKM drains or an instruction interlocked on VM_VSRC issues.
    GFX11 Programming Guide §§3.4.8, 5.3.1.1, 5.3.1.5, 5.4.1.
    """
    validate(child, mandatory=True)
    succ, _ = cfg(child)
    code = child.code
    mask = {f"v{i}" for i in targets}
    from .generations import vector

    memo = {}
    for x in code:
        counter = stream(x)
        if not counter:
            continue
        store = x.memory == "ds:W"
        affected = mask.intersection(x.reads if store else x.writes)
        if not affected:
            continue
        pending = [(j, 0) for j in succ[x.id]]
        seen = {}
        while pending:
            i, n = pending.pop()
            if seen.get(i, 1000) <= n:
                continue
            seen[i] = n
            y = code[i]
            if i not in memo:
                memo[i] = wait_limits(y), stream(y)
            limits, kind = memo[i]
            if limits.get(counter, 1000) <= n:
                continue
            if store:
                if vector(y) or kind == "vm":
                    continue
                require(
                    not affected.intersection(y.writes),
                    f"unreleased LDS source {x.id} to {i}",
                )
            else:
                require(
                    not affected.intersection(y.reads + y.writes),
                    "pending transfer return",
                )
                # Indexed LDS reads and writes share the ordered completion
                # stream (§5.3.1.5). stream() accepts neither SMEM, GDS,
                # FLAT nor non-indexed DS as younger evidence. Count only
                # after checking this instruction's own register accesses.
                if kind == counter and (
                    y.memory == x.memory
                    or (x.memory == "ds:R" and y.memory == "ds:W")
                ):
                    n = min(62, n + 1)  # 63 encodes no wait
            pending.extend((j, n) for j in succ[i])
