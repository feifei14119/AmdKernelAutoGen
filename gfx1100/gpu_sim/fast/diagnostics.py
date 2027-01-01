"""Optional causal replay of the reduced scoreboard. No schedule selection."""

from bisect import insort
from statistics import median
from . import State, COUNTERS, EXEC_LO, resource_floor, stable
from ..profile import check


def explain(code, steps=1, iterations=5):
    """Return binding issue constraints and their dynamic owners, including backedges.

    A tie has several causes but a single stall. These are local issue delays,
    not a sum of independently recoverable cycles. Queue ownership follows
    the reduced model's completion order, never a safety proof.
    """
    check(
        code and iterations >= 4 and type(steps) is int and steps > 0, "invalid replay"
    )
    state = State()
    writers, ports = {}, {}
    sa_owner = launch_owner = None
    queues = [[] for _ in COUNTERS]
    events, spans, boundaries = [], [], []
    source_tail, exposure = {}, []
    for iteration in range(iterations):
        start = state.clock
        for i, x in enumerate(code):
            before = state.clock
            port = 0 if x.dispatch else x.port
            prior = state.ports[port]
            mode = state.dep_mode if x.dep_mode is None else x.dep_mode
            # Mode 2 memory can launch before the vector port is free.
            constraints = [] if mode == 2 and x.dispatch else [(prior, "port", ports.get(port))]
            if mode == 2 and state.launch:
                if x.port == 0 and state.compute and not x.fixed_pipe:
                    constraints.clear()
                if (x.vmem and not x.handoff) or (x.port == 0 and state.compute and not x.fixed_pipe):
                    constraints.append((state.launch, "launch", launch_owner))
            if x.port == 0 or x.vmem:
                constraints.append((state.ready[EXEC_LO], "register", writers.get(EXEC_LO)))
            for r in set(x.read + x.write):
                if r not in x.read and x.fixed_pipe and state.writers.get(r) == x.fixed_pipe:
                    continue
                constraints.append((state.ready[r], "register", writers.get(r)))
            if mode == 2 and x.vmem and x.port == 2:
                constraints.append((state.sa_ready, "SA_SDST", sa_owner))
            va = queues[3]
            if x.vmem and mode == 0 and va:
                constraints.append((va[-1][0], "auto VA_VDST", va[-1][1]))
            if x.port == 0 and len(va) >= 31:
                end, owner = va.pop(0)
                constraints.append((end, "VA_VDST capacity", owner))
            for idx, n in x.wait:
                q = queues[idx]
                if len(q) > n:
                    end, owner = q[-1 - n]
                    constraints.append((end, COUNTERS[idx], owner))
            if x.counter >= 0:
                q = queues[x.counter]
                if len(q) >= x.capacity:
                    end, owner = q.pop(0)
                    constraints.append((end, "capacity", owner))
            available = state.ports[x.port]
            if mode == 2 and x.handoff:
                available = max(available, state.launch)
            issue = state.step(x)
            current = (iteration, i)
            if x.port == 0 or x.handoff:
                launch_owner = current
            if mode == 2 and x.sa_window and state.sa_ready == issue + x.sa_window:
                sa_owner = current
            if x.vmem and state.dep_mode == 2 and iteration == iterations - 1:
                for reg in x.write:
                    until, owner = source_tail.get(reg, (0, None))
                    if until > issue:
                        exposure.append(dict(index=i, register=reg, cycles=until-issue,
                                             reader=owner[1], lag=iteration-owner[0]))
            if issue > before and iteration == iterations - 1:
                causes = [
                    dict(kind=k, producer=o[1], lag=iteration - o[0])
                    for t, k, o in constraints
                    if t == issue and o
                ]
                check(causes, "missing scoreboard cause")
                events.append(
                    dict(
                        index=i,
                        issue=issue - start,
                        stall=issue - before,
                        causes=causes,
                    )
                )
            ports[x.port] = current
            # A read hidden under an earlier compute reservation does not
            # become the new owner of that reservation.
            if state.ports[port] > prior:
                ports[port] = current
            if x.port == 0:
                insort(va, (state.retire_at[x.fixed_pipe or "matrix"], current))
                for reg in x.read:
                    source_tail[reg] = max(source_tail.get(reg, (0, current)),
                                           (state.retire_at[x.fixed_pipe or "matrix"], current))
            writers.update(dict.fromkeys(x.write, current))
            if x.counter >= 0:
                deadline = max(available, issue) + x.latency
                insort(q, (deadline, current))
        spans.append((state.clock - start) / steps)
        boundaries.append(state.boundary())
    period = median(spans[-3:])
    return dict(
        scope="reduced_issue_constraints",
        war_exposure=exposure,
        period=period,
        spans=spans,
        converged=stable(spans, period, boundaries),
        floor=resource_floor(code, steps),
        events=events,
    )
