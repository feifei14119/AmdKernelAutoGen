"""Continuous periodic start windows. No issue permutation or discrete ISA slots."""

from graphlib import CycleError, TopologicalSorter
from heapq import heappop, heappush

EPS = 1e-8


def capacity(jobs):
    """Preemptible unit-capacity resource, jobs=(release, deadline, service)."""
    pending = []
    clock = 0.0
    for release, deadline, work in sorted(jobs) + [(float("inf"), 0.0, 0.0)]:
        while pending and clock < release:
            end, left = heappop(pending)
            used = min(left, release - clock)
            clock += used
            if clock > end + EPS:
                return False
            if left > used:
                heappush(pending, (end, left - used))
        clock = max(clock, release)
        if work:
            heappush(pending, (deadline, work))
    return True


class Period:
    """x[v] >= x[u] + lag - distance*II, 0 <= x <= II - span.

    Treating a stage as a job with a minimum span does not reserve its
    execution resource for its entire completion latency.
    """

    def __init__(self, spans, edges, demands, transfers=None, *, phases=None):
        if phases is not None:
            unit, indices = phases
            if len(indices) != len(spans) or set(indices) != set(range(unit)):
                raise ValueError("invalid issue phase mapping")
        self.phases = phases
        self.spans = spans
        parents = {i: [] for i in range(len(spans))}
        for u, v, lag, distance in edges:
            if distance < 0 or lag < 0:
                raise ValueError("无效周期依赖")
            if not distance:
                parents[v].append(u)
        try:
            rank = {
                v: i for i, v in enumerate(TopologicalSorter(parents).static_order())
            }
        except CycleError as exc:
            raise ValueError("同周期依赖成环") from exc
        self.edges = sorted(edges, key=lambda e: (rank[e[0]], e))
        self.demands = demands
        self.transfers = transfers or {}

    def limits(self, ii, *, windows=False, resources=False):
        # Max-plus relaxation. A violated upper limit or positive cycle
        # certifies infeasibility. Reverse relaxation gives latest starts.
        early = [0.0] * len(self.spans)
        late = [ii - s for s in self.spans]
        if self.phases is not None:
            unit, indices = self.phases
            step = ii / unit
            early = [step * phase for phase in indices]
            late = [step * (phase + 1) - span for phase, span in zip(indices, self.spans, strict=True)]
            if any(a > b + EPS for a, b in zip(early, late)):
                return None
        if min(late) < -EPS:
            return None
        for _ in self.spans:
            changed = False
            for u, v, lag, d in self.edges:
                t = early[u] + lag - d * ii
                if t > early[v] + EPS:
                    if t > late[v] + EPS:
                        return None
                    early[v] = t
                    changed = True
            if not changed:
                break
        else:
            return None
        if windows or resources:
            for _ in self.spans:
                changed = False
                for u, v, lag, d in reversed(self.edges):
                    t = late[v] - lag + d * ii
                    if t < late[u] - EPS:
                        late[u] = t
                        changed = True
                if not changed:
                    break
        if resources:
            for jobs in self.demands.values():
                if not capacity(
                    [(early[i], late[i] + self.spans[i], cost) for i, cost in jobs]
                ):
                    return None
            # Transfers can complete in a later period. Check both sides
            # of a period boundary, using the first mandatory consumer.
            for jobs in self.transfers.values():
                work = []
                for i, amount, consumers in jobs:
                    due = min(late[v] + d * ii for v, d, _ in consumers)
                    work.append((early[i], due, amount))
                    work.append((early[i] + ii, due + ii, amount))
                if not capacity(work):
                    return None
        return early, late

    def recurrence_bound(self):
        """Lift II by a violated path/cycle ratio, never by an empirical factor."""
        n = len(self.spans)
        ii = max(self.spans)
        for _ in range(n):
            start = [0.0] * n
            distance = [0] * n
            lag_sum = [0.0] * n
            parent = [None] * n
            bound = ii
            for _ in range(n):
                last = None
                for u, v, lag, d in self.edges:
                    when = start[u] + lag - d * ii
                    if when > start[v] + EPS:
                        start[v] = when
                        distance[v] = distance[u] + d
                        lag_sum[v] = lag_sum[u] + lag
                        parent[v] = (u, lag, d)
                        last = v
                        if when + self.spans[v] > ii + EPS:
                            bound = max(
                                bound, (lag_sum[v] + self.spans[v]) / (1 + distance[v])
                            )
                if last is None:
                    if bound == ii:
                        return ii
                    break
                # A predecessor cycle gives its exact latency per period.
                # Extract it early, before many passes near a tight ratio.
                seen = {}
                v = last
                total = delta = 0
                while v not in seen and parent[v]:
                    seen[v] = total, delta
                    v, lag, d = parent[v]
                    total += lag
                    delta += d
                if v in seen:
                    left, old = seen[v]
                    bound = max(bound, (total - left) / (delta - old))
                if bound > ii:
                    break
            if bound <= ii:
                break
            ii = bound
        return ii

    def minimum(self, floor=0.0, *, resources=False):
        if self.limits(floor, resources=resources):
            return floor
        lo, hi = floor, max(1.0, sum(self.spans) + sum(e[2] for e in self.edges))
        while not self.limits(hi, resources=resources):
            if hi > 1e15:
                raise ValueError("周期资源窗口无解")
            hi *= 2
        while hi - lo > max(1e-8, hi * 1e-12):
            mid = (hi + lo) / 2
            if self.limits(mid, resources=resources):
                hi = mid
            else:
                lo = mid
        return hi

    def solve(self, resource):
        recurrence = self.minimum(self.recurrence_bound())
        floor = max(recurrence, resource)
        ii = self.minimum(floor, resources=True)
        early, late = self.limits(ii, windows=True, resources=True)
        return recurrence, ii, early, late
