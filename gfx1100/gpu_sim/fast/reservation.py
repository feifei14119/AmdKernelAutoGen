"""Advisory issue reservations. All timing comes from the fast scoreboard."""

from dataclasses import dataclass
from statistics import median

from . import COUNTERS, State, resource_floor, stable
from ..profile import check


@dataclass(frozen=True, slots=True)
class Reservation:
    state: State
    issue: float
    service: float
    completion: float
    stall: float
    ports: tuple
    occupancy: tuple
    pressure: float


def preview(parent, op):
    child = parent.fork()
    issue = child.step(op)
    service = child.ports[op.port] - op.service
    active = child.active(issue)
    return Reservation(
        child, issue, service, service + op.latency, issue - parent.clock,
        tuple(child.ports), active,
        active[op.counter] / op.capacity if op.counter >= 0 else 0,
    )


def replay(code, steps=1, iterations=5, *, model=None):
    """Replay without draining between cycles. Require stable async boundaries.

    A small window can miss a longer limit cycle. Convergence is advisory;
    neither divergence nor proxy coverage is evidence to reject a schedule.
    """
    check(type(iterations) is int and iterations >= 4, "invalid iterations")
    code = tuple(code)
    floor = resource_floor(code, steps)
    state = State()
    spans, boundaries, peaks = [], [], []
    for _ in range(iterations):
        start = state.clock
        peak = [0] * len(COUNTERS)
        for op in code:
            issue = state.step(op)
            for i, n in enumerate(state.active(issue)):
                peak[i] = max(peak[i], n)
        spans.append((state.clock - start) / steps)
        peaks.append(dict(zip(COUNTERS, peak)))
        boundaries.append(state.boundary())
    period = median(spans[-3:])
    limits = ["single_wave_projection"]
    if any(x.port == 1 for x in code):
        limits.append("unknown_lds_addresses")
    if any(x.port == 2 for x in code):
        limits.append("assumed_cache")
    if model is None:
        limits.append("unknown_residency")
    elif model.waves > model.p["simds_per_wgp"]:
        limits.append("shared_simd_proxy")
    return dict(
        scope="heuristic", period=period, spans=spans,
        converged=stable(spans, period, boundaries),
        boundaries=[dict(inflight=dict(zip(COUNTERS, b)),
                         port_debt=list(b[len(COUNTERS):-2]), completion_debt=b[-2],
                         retirement_debt=b[-1])
                    for b in boundaries],
        peak_occupancy=peaks, floor=floor,
        limitations=limits, waves=model.waves if model else None,
        cache=model.cache if model else None,
    )
