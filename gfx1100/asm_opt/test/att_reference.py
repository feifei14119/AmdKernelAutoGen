"""Frozen ATT regression only. Never import into a search or selection path."""

from dataclasses import dataclass, field, replace

from ..analysis import wait_limits
from ..core import require
from ..group.proof import DS
from ..isa import FP16_WMMA as WM


@dataclass
class State:
    clock: int = 0
    matrix: int = 0
    queue: tuple = ()
    ready: dict = field(default_factory=dict)
    pending: dict = field(default_factory=dict)
    stalls: dict = field(default_factory=dict)
    unknown: set = field(default_factory=set)
    last_valu: bool = False

    def fork(self):
        return State(
            self.clock,
            self.matrix,
            self.queue,
            self.ready.copy(),
            self.pending.copy(),
            self.stalls.copy(),
            self.unknown.copy(),
            self.last_valu,
        )

    def signature(self):
        # Ignore absolute time and already retired work at the period boundary.
        return (
            max(0, self.matrix - self.clock),
            self.last_valu,
            tuple(v - self.clock for v in self.queue if v > self.clock),
            tuple(sorted((k, v - self.clock) for k, v in self.ready.items() if v > self.clock)),
            tuple(
                sorted(
                    (k, tuple(t - self.clock for t in ts if t > self.clock))
                    for k, ts in self.pending.items()
                    if ts and ts[-1] > self.clock
                )
            ),
        )

    def block(self, reason, until):
        if until > self.clock:
            self.stalls[reason] = self.stalls.get(reason, 0) + until - self.clock
            self.clock = until

    def issue(self, x, profile):
        """Advance one instruction, including dependencies crossing the loop back edge."""
        self.clock += 1
        if not profile.params:
            self.unknown.add("profile")
            return self.clock
        q = profile.q
        self.queue = tuple(t for t in self.queue if t > self.clock)
        if len(self.queue) >= q["capacity"]:
            self.block("queue", self.queue[0])
            self.queue = tuple(t for t in self.queue if t > self.clock)
        for counter, limit in wait_limits(x).items():
            outstanding = self.pending.get(counter, ())
            if len(outstanding) > limit:
                self.block(counter, outstanding[-1 - limit])
            self.pending[counter] = tuple(t for t in outstanding if t > self.clock)
        if x.op == WM:
            # Accumulator reuse constrains service, not dispatch. Sources still need data.
            for r in x.reads:
                if r not in x.writes:
                    self.block("operands", self.ready.get(r, 0))
            ingress = self.clock + q["ingress"]
            # wmma_issue shared-v3 compares ingress with the transition-adjusted
            # end of the last queue service, even across scalar instructions.
            ready = self.matrix + (q["valu_to_wmma"] if self.last_valu else 0)
            start = max(
                ready,
                ingress + (q["idle_wmma"] if ready < ingress else 0),
                max((self.ready.get(r, -100) for r in x.writes), default=-100)
                + q["accumulator_delay"],
            )
            done = self.matrix = start + profile.service
            self.last_valu = False
            self.queue += (done,)
        else:
            for r in x.reads:
                self.block("operands", self.ready.get(r, 0))
            done = self.clock
            if x.memory:
                self.unknown.add("mixed memory contention")
                pair = profile.params["mem"].get(x.op)
                if pair is None:
                    self.unknown.add(x.op)
                lat, spacing = pair or (0, 1)
                prior = tuple(t for t in self.pending.get(x.counter, ()) if t > self.clock)
                done = max(self.clock + lat, prior[-1] + spacing if prior else 0)
                self.pending[x.counter] = prior + (done,)
            elif x.kind == "barrier":
                self.unknown.add("barrier arrival skew")
            elif x.op.startswith(("s_branch", "s_cbranch")):
                self.unknown.add("branch path and fetch phase")
            elif x.kind == "v":
                done += profile.params["valu_lat_override"].get(x.op, 0)
                if x.op in q["valu_service"]:
                    done = self.matrix = (
                        max(self.matrix, self.clock + q["ingress"]) + q["valu_service"][x.op]
                    )
                    self.last_valu = True
                    self.queue += (done,)
                else:
                    self.unknown.add(x.op)
            elif x.fixed and x.kind not in ("wait", "s"):
                self.unknown.add(x.op)
        for r in x.writes:
            self.ready[r] = done
        return self.clock


def simulate(code, profile, period=1, warmup=2, limit=9, loop=True, positions=None):
    """A period is an ordered dynamic path, including any repeated static positions."""
    require(code and period > 0 and 0 <= warmup <= limit - 3, "invalid simulation bounds")
    positions = positions or [x.id for x in code]
    s = State()
    spans = []
    seen = {}
    cycle = None
    for i in range(limit if loop else 1):
        signature = s.signature()
        if i >= warmup:
            if signature in seen:
                cycle = seen[signature]
                break
            seen[signature] = i
        start = s.clock
        for j, x in enumerate(code):
            s.issue(x, profile)
            if x.op.startswith(("s_branch", "s_cbranch")) and profile.params:
                if (loop or j + 1 < len(code)) and positions[(j + 1) % len(code)] != positions[
                    j
                ] + 1:
                    s.clock += profile.q["branch_base"]
        spans.append(s.clock - start)
    samples = spans[cycle:] if cycle is not None else spans[warmup:] or spans
    ticks = sum(samples) / len(samples) / period
    return dict(
        coverage="partial" if profile.params else "unsupported",
        unit="projected ATT ticks" if profile.params else "instruction slots",
        converged=cycle is not None,
        period=period,
        interval=ticks if loop and profile.params else None,
        spans=spans,
        cycle=cycle,
        stalls=s.stalls,
        unknown=sorted(s.unknown),
        priority=ticks if profile.params else 0,
    )


def evaluate(p, domain, order, fixes, profile, cfg):
    paths = domain.get("loops", [])
    summaries = []
    for path in paths:
        code = [p.code[order[j]] for j in path["positions"]]
        if fixes:
            code = [replace(x, text=fixes[x.id]) if x.id in fixes else x for x in code]
        summaries.append(
            dict(
                name=path["name"],
                **simulate(
                    code,
                    profile,
                    path["period"],
                    cfg["warmup"],
                    cfg["max_periods"],
                    positions=path["positions"],
                ),
            )
        )
    # Diagnostic archive only. Matching opcode order cannot certify actual operands.
    refs = []
    for w in domain.get("references", []):
        seq = [order[i] for i in w["positions"]]
        pattern = "".join(
            "D" if p.code[i].op == DS else "M" if p.code[i].op == WM else "?" for i in seq
        )
        compatible = all(
            [i for i in seq if p.code[i].op == op]
            == [i for i in w["positions"] if p.code[i].op == op]
            for op in (WM, DS)
        )
        row = profile.lookup(pattern, w["threads"]) if compatible and "?" not in pattern else None
        refs.append(
            dict(
                pattern=pattern,
                threads=w["threads"],
                preserves_relative_order=compatible,
                same_operands=compatible,  # Legacy spelling, relative order only.
                usage="diagnostic_only",
                reference=row["iteration_interval"] if row else None,
            )
        )
    return dict(
        paths=summaries, windows=refs, priority=max((s["priority"] for s in summaries), default=0)
    )
