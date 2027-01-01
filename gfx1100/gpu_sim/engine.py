"""Earliest-event WGP projection. No lookup of application runtimes."""

from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from heapq import heappop, heappush
from math import ceil
from statistics import median

from .retirement import deadline
from .dispatch import read_handoff, scalar_write_window
from .bounds import bank_factor
from .memory import Hierarchy
from .traffic_model import share_cost, bandwidth
from .profile import check
from .placement import service as matrix_service
from .isa import check_clauses


@dataclass
class LDSBurst:
    """Wave-local ingress pressure, distinct from WGP data service and completion."""

    origin: float = 0
    reads: int = 0
    stores: int = 0
    publish: float = 0
    hot_reads: int = 0

    def reset(self):
        self.reads = self.stores = self.hot_reads = 0

    def reserve(self, p, waves, edge, matrix_end, store):
        # Independent b128 sweeps constrain a read → optional compute → store burst.
        # Count two co-resident wave slots at most per CU in this experiment.
        if not store:
            if self.stores or not self.reads:
                self.reset()
                self.origin = edge
            self.reads += 1
            return 0
        if not self.reads:
            return 0
        if not self.stores:
            self.publish = (
                matrix_end + p["assumptions"]["publish_delay"] if matrix_end > self.origin else 0
            )
        self.stores += 1
        cu = min(2, waves)
        cfg = p["assumptions"]["mixed_lds"]
        if self.stores * cu <= cfg["write_slots"] or self.reads + self.stores < cfg["min_requests"]:
            return 0

        def spacing(op):
            return p["pair_service"][op] if cu == 2 else p["lds_service"][op][0]

        reads = self.origin + (cfg["handoff_slots"] + self.reads) * spacing("read16")
        return max(reads, self.publish) + self.stores * spacing("write16")


@dataclass
class LDSSync:
    """Absolute deadlines, not additive charges. No LGKM retirement at a barrier."""

    admission: float = 0
    fence: float = 0
    dispatch: float = 0
    wake: float = 0
    partial: bool = False
    awake: bool = False
    store_return: float = 0
    store_dispatch: float = 0
    after_barrier: bool = False
    transition: float = 0
    reused: bool = False

    def request(self, issue, start, service, done, store, sync):
        # Hypothesis: a read-only queue can overlap two sync intervals with
        # return, but an outstanding write leaves only one interval available.
        if store:
            self.store_return = max(self.store_return, done)
        overlap = sync if self.store_return > issue else 2 * sync
        self.admission = max(self.admission, start + service, done + 1 - overlap)

    def wait(self, active, threshold, sync, restart):
        # Entries are (retirement, is_tracked_lds). SMEM shares the counter.
        # Simultaneous returns form one edge, irrespective of insertion order.
        if not any(t == threshold and tracked for t, tracked in active):
            return
        if self.awake:
            self.reused = True
        else:
            partial = any(t > threshold and tracked for t, tracked in active)
            self.partial = partial
            self.wake = threshold + 1 + sync + (restart if partial else 0)

    def arrive(self, latency):
        if self.admission:
            self.fence = max(self.fence, self.admission + latency)
        # A full drain can share one restart with an adjacent burst.
        # A partial wake constrains the counter path, not the rendezvous.
        self.awake = bool(self.wake) and not self.partial
        if self.partial:
            self.fence = max(self.fence, self.wake + latency)
        self.partial = False
        self.dispatch = 0
        self.admission = self.wake = 0
        self.after_barrier = True


@dataclass
class Wave:
    dep_mode: int = 0
    auto_ready: float = 0
    sa_ready: float = 0
    scalar_resume: float = 0
    retire_at: dict = field(default_factory=dict)
    ready: dict = field(default_factory=dict)
    producer: dict = field(default_factory=dict)
    sampled: dict = field(default_factory=dict)
    read_until: dict = field(default_factory=dict)
    pending: dict = field(default_factory=lambda: defaultdict(list))
    cursor: int = 0
    barrier: int = 0
    earliest: float = 0
    blocked: str = "entry"
    lds: float = 0
    lds_dispatch: float = 0
    sync: LDSSync = field(default_factory=LDSSync)
    narrow_tail: float = 0
    write_run: int = 0
    write_edge: float = 0
    burst: LDSBurst = field(default_factory=LDSBurst)


class _Runtime:
    """Mutable event state. Code, configuration and the hardware profile live outside it."""


def simulate(
    p,
    code,
    *,
    waves=4,
    groups=1,
    iterations=12,
    steps=1,
    cache="GL2",
    addresses=None,
    detail=False,
    active_wgps=1,
    overlap=False,
    ordered_lds_dispatch=False,
    split_sensitivity=False,
    dispatch_experiment=None,
    wave_offsets=None,
):
    """Simulate resident TG(s) on one WGP. Operand reads occur on service start."""
    check(
        code
        and all(type(x) is int and x > 0 for x in (waves, groups, steps, iterations))
        and waves <= 32
        and iterations >= 4,
        "invalid experiment",
    )
    check(type(active_wgps) is int and 1 <= active_wgps <= p["wgp"], "bad WGP count")
    total = waves * groups
    check(total <= p["simds_per_wgp"] * p["waves_per_simd"], "too many resident waves")
    addr = addresses or {}
    check(set(addr) <= set(map(str, range(len(code)))), "unknown address instruction")
    r = _runtime(p, waves, groups, iterations, cache, wave_offsets)
    if dispatch_experiment in ("credit", "paired", "calendar", "tiered"):
        from .read_queue import ReadQueue, Port

        check(waves == 4 and groups == 1 and not split_sensitivity
              and all(x.unit != "lds_write" for x in code), "invalid read queue experiment")
        r.read_queue = [ReadQueue() for _ in r.states]
        r.tiered = dispatch_experiment == "tiered"
        r.paired = dispatch_experiment in ("paired","calendar")
        r.previous_read = [False] * total
        r.lds_port = Port() if dispatch_experiment == "calendar" or r.tiered else None
        r.warnings.add("experimental LDS " + dispatch_experiment + "; diagnostic only")
    elif dispatch_experiment is not None:
        from .dispatch import ReadIngress
        check(dispatch_experiment in ("coupled", "pressure") and waves==4 and groups==1
              and not split_sensitivity, "invalid LDS dispatch experiment")
        r.dispatch = [ReadIngress(capacity=128 if dispatch_experiment=="pressure" else float("inf"))
                      for _ in r.states]
        r.warnings.add("experimental read ingress "+dispatch_experiment+"; diagnostic only")
    _run(r, p, code, waves, groups, iterations, addr, detail, active_wgps, overlap,
         ordered_lds_dispatch, split_sensitivity, streaming=False)
    return _summary(r, iterations, steps, overlap)


def _runtime(p, waves, groups, iterations, cache, wave_offsets=None):
    total = waves * groups
    r = _Runtime()
    r.read_queue = None
    r.dispatch = None
    r.m = Hierarchy(p, cache)
    r.states = [Wave() for _ in range(total)]
    offsets = [0] * total if wave_offsets is None else wave_offsets
    check(isinstance(offsets, (list, tuple)) and len(offsets) == total
          and all(type(t) is int and t >= 0 for t in offsets), "invalid wave offsets")
    r.work = sorted((offset, 0, w, w) for w, offset in enumerate(offsets))
    for state, offset in zip(r.states, offsets):
        state.earliest = offset
    r.serial = total
    r.ports = defaultdict(float)
    r.fifo = defaultdict(list)
    r.last = {}
    r.vector_deadline = defaultdict(float)
    r.read_deadline = defaultdict(float)
    r.matrix_end = defaultdict(float)
    r.barrier = defaultdict(list)
    r.writes = defaultdict(set)
    r.entries = [[] for _ in range(iterations)]
    r.boundaries = [0] * iterations
    r.finish = [0] * total
    r.events = []
    r.stalls = Counter()
    r.busy = Counter()
    r.windows = defaultdict(list)
    r.in_flight = defaultdict(list)
    r.warnings = set()
    return r


def _run(runtime, p, code, waves, groups, iterations, addr, detail, active_wgps, overlap,
         ordered_lds_dispatch, split_sensitivity, *, streaming, mixed_compute=None):
    a = p["assumptions"]
    tail_cfg = a.get("lds_tail")
    joint = bool(tail_cfg and groups == 1 and waves == 4)
    if mixed_compute is None:
        mixed_compute = any(x.unit in ("matrix", "vector", "trans") for x in code)
    m = runtime.m
    states = runtime.states
    cache = m.level
    total = len(states)
    work = runtime.work
    serial = runtime.serial
    ports = runtime.ports
    fifo = runtime.fifo
    last = runtime.last
    vector_deadline = runtime.vector_deadline
    read_deadline = runtime.read_deadline
    matrix_end = runtime.matrix_end
    barrier = runtime.barrier
    writes = runtime.writes
    entries = runtime.entries
    boundaries = runtime.boundaries
    finish = runtime.finish
    events = runtime.events
    stalls = runtime.stalls
    busy = runtime.busy
    windows = runtime.windows
    in_flight = runtime.in_flight
    warnings = runtime.warnings
    # Use explicit provenance, never parse human-readable warnings downstream.
    runtime.diagnostics = tuple(k for k, on in (
        ("operating_point", p.get("operating_point")),
        ("split_sensitivity", split_sensitivity),
        ("ordered_lds_dispatch", ordered_lds_dispatch),
        ("dispatch_experiment", runtime.dispatch is not None or runtime.read_queue is not None),
    ) if on)
    if not streaming:
        if check_clauses(code):
            warnings.add("s_clause: issue and PC only, wave arbitration and cache effects uncalibrated")
        if any(x.unit == "trans" and not x.op.startswith(("v_exp_f32", "v_rcp_f32")) for x in code):
            warnings.add("special function extrapolated from FP32 exp/rcp")
        if any(x.unit == "lds_write" for x in code) and any(x.unit == "matrix" for x in code):
            warnings.add("matrix publication and LDS ingress are hypotheses")
        if joint and any(x.unit == "barrier" for x in code) and any(
            x.unit.startswith("lds") for x in code
        ):
            warnings.add("LDS admission and counter wake at barriers are hypotheses")
        if groups > 1:
            warnings.add("multiple groups: contention assumes concurrent residence and uniform sharing")

    check(type(split_sensitivity) is bool, "invalid split sensitivity option")
    if split_sensitivity:
        from .audit.split import SplitExperiment

        experiments = [SplitExperiment(waves, groups) for _ in runtime.states]
        warnings.add("experimental split sensitivity only; not validated for schedule selection")

    def enqueue(t, w):
        nonlocal serial
        heappush(work, (t, states[w].cursor, serial, w))
        serial += 1

    def advance(s, w, t, cause):
        s.cursor += 1
        s.earliest = t
        s.blocked = cause
        if streaming or s.cursor < iterations * len(code):
            enqueue(t, w)

    while work:
        # An earlier wave may already need the next (not yet selected)
        # instruction. Never let later events pass this unknown frontier.
        if streaming and work[0][1] == len(code):
            break
        t, _, _, w = heappop(work)
        s = states[w]
        it, j = divmod(s.cursor, len(code))
        x = code[j]
        u = x.unit
        simd = w % p["simds_per_wgp"]
        tg = w // waves
        front = f"issue{simd}"
        vec = f"vector{simd}"
        vector = u in ("matrix", "vector", "trans")
        mem = u.startswith(("global", "lds", "smem"))
        gates = {"wave": t, "issue arbitration": ports[front]}
        if "exec_lo" in x.write:
            warnings.add("EXEC mask value unknown: model full-wave resource demand")
        if (vector or mem and not u.startswith("smem")) and "exec_lo" in s.ready:
            gates["RAW exec_lo"] = s.ready["exec_lo"]
        if x.dep_mode is not None:
            s.dep_mode = x.dep_mode
        if s.dep_mode == 2:
            if u.startswith("global"):
                gates["SA_SDST"] = s.sa_ready
            if u == "scalar":
                gates["fixed launch"] = s.scalar_resume
        if vector and len(s.pending.get("va_vdst", ())) >= 31:
            gates["VA_VDST capacity"] = min(c for c, _ in s.pending["va_vdst"])
        if runtime.read_queue and not runtime.tiered and u == "lds_read":
            gates["LDS read credits"] = runtime.read_queue[w].admit(t)
        if vector:
            fifo[simd] = [v for v in fifo[simd] if v > t]
            if len(fifo[simd]) >= a["queue"]:
                gates["queue full"] = min(fifo[simd])
        if mem:
            pool = "vmcnt" if u == "global_read" else "vscnt" if u == "global_write" else "lgkmcnt"
            pending = [c for c, _ in s.pending[pool] if c > t]
            if len(pending) >= a["memory_queue"][pool]:
                gates[pool + " full"] = min(pending)
        # Sensitivity only: test a shared dispatch path without waiting for data.
        if ordered_lds_dispatch and u.startswith("global"):
            gates["prior LDS dispatch"] = s.lds_dispatch
        if u in ("scalar", "branch") or mem:
            for r in x.read:
                gates["RAW " + r] = s.ready.get(r, 0)
        for r in x.write:
            gates["WAR " + r] = s.sampled.get(r, 0)
        if u == "barrier":
            if not s.sync.partial:
                gates["LDS sync tail"] = s.sync.wake
            gates["LDS ingress"] = s.sync.dispatch
        # Independent dispatch can continue, including new LDS requests.
        # The shared LDS port still orders service. A full LGKM drain also
        # waits for restart, even if the counter itself has already retired.
        if u == "wait" and s.sync.fence > t:
            for name, count in x.wait:
                if name == "lgkmcnt":
                    active = [tracked for c, tracked in s.pending[name] if c > t]
                    if count == 0 or (len(active) > count and any(active)):
                        gates["LDS fence"] = s.sync.fence
        reason = max(gates, key=gates.get)
        if gates[reason] > t:
            s.blocked = reason
            enqueue(gates[reason], w)
            continue
        if j == 0:
            entries[it].append(t)
        issue = t
        if runtime.read_queue and u != "lds_read":
            runtime.read_queue[w].half = False
        ports[front] = (
            t
            + ceil(x.size / a["frontend_bytes"])
            + int((x.pc % a["fetch_line"]) + x.size > a["fetch_line"])
        )
        available = {"issue": t}
        return_port = None
        chip_cost = 0
        shared_cost = 0
        hot_load = False
        if u == "wait":
            # A drain must include the tail of enqueued LDS stores even when
            # shared service alone would let this wave proceed earlier.
            if (
                ("lgkmcnt", 0) in x.wait
                and tail_cfg
                and waves <= 2
                and s.write_run * waves > a["mixed_lds"]["write_slots"]
            ):
                spacing = (
                    p["pair_service"]["write16"] if waves > 1 else p["lds_service"]["write16"][0]
                )
                available["LDS write drain"] = (
                    s.write_edge
                    + (s.write_run - 1) * spacing
                    + p["completion"]["write16"]
                    + tail_cfg["drain"]
                )
            # Admit the instruction once. Only this wave waits for the selected
            # completions. Other waves may use the issue port in the meantime.
            for name, remain in x.wait:
                active = sorted(v for v in s.pending[name] if v[0] > t)
                if len(active) > remain:
                    available[name] = active[-remain - 1][0]
                    if joint and name == "lgkmcnt":
                        s.sync.wait(
                            active, available[name], tail_cfg["sync"], p["transitions"]["write"]
                        )
        for r in x.read:
            available["RAW " + r] = s.ready.get(r, 0)
        for r in x.write:
            # Fixed-latency VALU writes preserve program order without waiting
            # for the previous write to retire. Keep cross-pipe WAW conservative.
            if u not in ("vector", "trans") or s.producer.get(r) != u:
                available["WAW " + r] = s.ready.get(r, 0)
        service = latency = 1
        resource = front
        counter = None
        if vector or (mem and u != "lds_write") or u in ("barrier", "wait"):
            s.write_run = 0
        if (
            (vector and (s.burst.stores or u != "matrix"))
            or u in ("global_write", "smem_read")
            or u == "barrier"
            or (u == "wait" and ("lgkmcnt", 0) in x.wait)
        ):
            s.burst.reset()
        if runtime.dispatch:
            gate = runtime.dispatch[w].transition(u)
            if gate:
                available["read ingress hypothesis"] = gate
        if split_sensitivity:
            delay = experiments[w].before(u)
            if delay:
                available["LDS split"] = ports[vec] + delay
        if vector:
            resource = vec
            available["SIMD compute"] = ports[vec]
            if s.sync.store_dispatch:
                available["LDS store ingress"] = s.sync.store_dispatch
                s.sync.store_dispatch = 0
            s.sync.after_barrier = False
            s.sync.transition = 0
            # Dispatch has changed ports. The shared LDS fence survives.
            s.sync.dispatch = 0
            if u == "vector":
                available["hot read to vector"] = vector_deadline[simd]
            if u == "matrix":
                check(x.op in p["matrix"], "unmeasured matrix " + x.op)
                service = matrix_service(p, x, waves, s.dep_mode, groups=groups, warnings=warnings)
                latency = p["matrix"][x.op]
                if last.get(simd) in ("vector", "trans"):
                    available["vector transition"] = ports[vec] + p["transitions"]["vector"]
                n = 4 if "iu4" in x.op else 8 if "iu8" in x.op else 16
                for r in x.read[:n]:
                    if s.ready.get(r, 0) > t:
                        warnings.add("matrix input dependent: check wait/hazard legality")
            else:
                service = a["trans_service"] if u == "trans" else a.get("vector_service", 1)
                if x.op.startswith("v_fma_f32"):
                    service = p["fma_spread"]
                if (
                    x.op.startswith("v_fma_f32")
                    and len(x.read) == 3
                    and all(r.startswith("v") for r in x.read)
                    and len({int(r[1:]) % 4 for r in x.read if r.startswith("v")}) == 1
                ):
                    service *= p["fma_bank"]
                latency = max(
                    a.get("trans_latency", a["vgpr_latency"])
                    if u == "trans"
                    else a["vgpr_latency"],
                    service,
                )
            last[simd] = u
        elif mem:
            store = u.endswith("write")
            lane = addr.get(str(j))
            if isinstance(lane, dict):
                lane = lane.get(str(w))
            if lane is None and u != "smem_read":
                warnings.add("unspecified lanes: assume contiguous access")
            if u.startswith("lds"):
                resource = "LDS"
                key = ("write" if store else "read") + str(x.width)
                perwave, shared = p["lds_service"][key]
                if total % 4 == 2:
                    shared = ((total - 2) * shared + p["pair_service"][key]) / total
                conflict = bank_factor(p, lane, x.width, store) if lane is not None else 1
                if split_sensitivity:
                    experiments[w].memory(u, x.width, conflict)
                service = shared * conflict
                latency = p["completion"][key] + (conflict - 1) * shared
                if runtime.read_queue and not store and runtime.paired:
                    check(conflict == 1, "unsupported read queue bank conflict")
                    queue = runtime.read_queue[w]
                    if not queue.half:
                        available["LDS pair grant"] = queue.next_pair
                available["wave LDS"] = s.lds
                counter = "lgkmcnt"
            elif u.startswith("global"):
                level, lines = m.request(lane, x.width, simd, t, store=store)
                # Only the short, hot b128 gap is covered by the pressure panel.
                if u == "global_read" and s.burst.reads:
                    s.burst.hot_reads += 1
                    if (
                        not tail_cfg
                        or level != "GL0"
                        or x.width != 16
                        or s.burst.hot_reads > tail_cfg["hot_reads"]
                    ):
                        s.burst.reset()
                resource = "VMEM"
                counter = "vscnt" if store else "vmcnt"
                service = max(1, lines * a["global_interval"] / 4)
                latency = (p["chase_cycles"] if store else m.read_cycles)[level]
                cfg_store = p.get("traffic", {}).get("write")
                contiguous = lines == x.width // 4 and (
                    lane is None or all(v == lane[0] + i * x.width for i, v in enumerate(lane))
                )
                if cfg_store and cache != "auto" and contiguous:
                    shared_cost = lines * cfg_store["mixed"].get(level, 0) * active_wgps / p["wgp"]
                hot = a.get("hot_read")
                if (
                    hot
                    and not store
                    and cache == "GL0"
                    and x.width in (4, 8, 16)
                    and contiguous
                    and groups == 1
                    and waves in (1, 2, 4)
                ):
                    # Distinct issue and return resources. A later request may be
                    # in flight while an older vector is still returning to the SIMD.
                    hot_load = True
                    resource = f"VMEM issue{simd}"
                    service = 1
                    latency = hot["base"]
                    return_port = f"VMEM return{simd}"
                    transfer = max(hot["minimum"], lines * hot["spacing"])
                elif (
                    not store
                    and cache in p.get("traffic", {}).get("read", {})
                    and (cache != "GL0" or "share" in p["traffic"])
                    and x.width in (4, 8, 16)
                    and contiguous
                ):
                    cfg = p["traffic"]["read"][level]
                    resource = f"VMEM issue{simd}"
                    service = 1
                    latency = cfg["base"]
                    return_port = f"VMEM line return{simd}"
                    transfer = lines * cfg["spacing"]
                    chip_cost = lines * share_cost(p, level, active_wgps)
                    warnings.add("working-set scenario, cache hit level unverified")
                elif store and cfg_store and cache != "auto" and x.width in (4, 8, 16):
                    if not contiguous or x.width == 8:
                        from .stream_bounds import calibration
                        # Price touched lines including partially covered lines.
                        # Drained bursts include the loop branch in the intercept.
                        fit = calibration()
                        cfg_store = dict(cfg_store, base=fit["base"]-a["backedge"],
                                         spacing=fit["spacing"])
                        warnings.add("store stream extrapolation from explicit line coverage")
                    resource = f"VMEM issue{simd}"
                    latency = cfg_store["base"]
                    service = 1
                    return_port = f"VMEM store{simd}"
                    transfer = lines * cfg_store["spacing"]
                    rate = (
                        bandwidth(p, level, active_wgps, True)
                        if level in ("MALL", "DRAM")
                        else cfg_store["local"] * active_wgps / p["wgp"]
                    )
                    chip_cost = lines * rate
                    warnings.add("store completion models vscnt, not visibility to other agents")
                elif store:
                    warnings.add("store outside measured address scope")
                elif not store:
                    warnings.add("VMEM read uses chase proxy outside calibrated hot return scope")
            else:
                resource = "SMEM"
                counter = "lgkmcnt"
                latency = p["chase_cycles"]["GL1"]
                warnings.add("scalar cache latency approximated by GL1")
            available[resource] = ports[resource]
            if runtime.read_queue and (runtime.paired or runtime.tiered) and u == "lds_read":
                del available[resource]
            if u != "smem_read":
                # VA_VDST gates memory launch, not acceptance by the issue queue.
                # Reserve the SIMD once, independently of the per-wave interlock.
                if s.dep_mode == 0:
                    # Default-mode burst costs already include the implicit drain.
                    available["auto VA_VDST"] = s.auto_ready
                available["dispatch behind matrix"] = ports[vec] if not s.dep_mode else ports["launch" + vec]
            if not s.dep_mode and u == "lds_write" and simd in matrix_end:
                available["publish"] = matrix_end[simd] + a["publish_delay"]
            # Reserve the observed vector-to-memory burst cost once per SIMD burst.
            if u != "smem_read":
                edge = max(t, available["dispatch behind matrix"])
                if s.dep_mode == 2:
                    ports["launch" + vec] = edge + 1
                    if s.scalar_resume > t:
                        s.scalar_resume += 1
                elif hot_load and last.get(simd) == "vector" and "vector_to_read" in hot:
                    available["vector to hot read"] = read_deadline[simd]
                elif last.get(simd) in ("matrix", "vector", "trans"):
                    hidden = s.sync.transition if resource == "LDS" else 0
                    ports[vec] = max(t, ports[vec]) + max(0, p["transitions"]["memory"] - hidden)
                handoff = read_handoff(p, u, total) if s.dep_mode == 2 else 0
                if handoff:
                    warnings.add("Mode 2 read-to-compute handoff is a launch overlap hypothesis")
                    # Independent read dispatch overlaps long compute service.
                    # Neither its queue nor the data return clock is advanced
                    # by the reverse transition to arithmetic.
                    ports[vec] = max(ports[vec], edge + handoff)
                else:
                    ports[vec] = max(t, ports[vec]) + (
                        p["transitions"]["write"] if store and mixed_compute and not s.dep_mode else 1
                    )
                if runtime.dispatch and u == "lds_read":
                    check(conflict == 1, "unmodelled LDS conflict in dispatch experiment")
                    runtime.dispatch[w].reserve(edge if s.dep_mode else ports[vec] - 1, x.width)
                if resource == "LDS":
                    if (
                        joint and s.sync.after_barrier and store
                        and x.width == 16 and conflict == 1
                    ):
                        s.sync.store_dispatch = (
                            max(edge, s.sync.store_dispatch) + p["pair_service"]["write16"]
                        )
                    if (
                        x.width == 16
                        and conflict == 1
                        and waves in (1, 2, 4)
                        and groups == 1
                        and "mixed_lds" in a
                    ):
                        if store and not s.burst.reads:
                            if not s.write_run:
                                s.write_edge = edge
                            s.write_run += 1
                        until = s.burst.reserve(p, waves, edge, 0 if s.dep_mode else matrix_end.get(simd, 0), store)
                        if until > ports[vec]:
                            busy["LDS ingress extension"] += until - ports[vec]
                            ports[vec] = until
                    else:
                        s.burst.reset()
                        s.write_run = 0
                last[simd] = "memory"
        elif u == "scalar":
            resource = f"scalar{simd}"
            available["scalar port"] = ports[resource]
            service = a["scalar_service"]
            latency = a["scalar_latency"]
        elif u == "branch" and x.taken:
            latency = 1 + a["backedge"]
        elif u == "nop":
            latency = x.width
        if runtime.read_queue and runtime.tiered:
            if u == "lds_read":
                from .read_queue import RETURN_HANDOFF
                check(conflict == 1, "unsupported read queue bank conflict")
                perwave = p["pair_service"][key]
                # One transition at the head. Later reads use the local grant,
                # without charging the independent SIMD reservation twice.
                if runtime.previous_read[w]:
                    available["dispatch behind matrix"] = s.lds
                elif not s.dep_mode and matrix_end.get(simd, 0) == edge and edge > issue:
                    available["dispatch behind matrix"] = edge + RETURN_HANDOFF
                available["read order"] = ports[f"LDS share {simd}"]
                available[resource] = runtime.lds_port.grant(issue, max(available.values()), service)
            runtime.previous_read[w] = u == "lds_read"
        if runtime.read_queue and runtime.paired and u == "lds_read":
            if runtime.lds_port:
                available["read order"] = ports[f"LDS share {simd}"]
                available[resource] = runtime.lds_port.grant(issue, max(available.values()), service)
            else:
                available[resource] = ports[f"LDS share {simd}"]
        why = max(available, key=available.get)
        start = available[why]
        if u == "scalar" and s.dep_mode == 2:
            s.sa_ready = max(s.sa_ready, start + scalar_write_window(x))
        if u == "vector" and "vector_to_read" in a.get("hot_read", {}):
            read_deadline[simd] = start + a["hot_read"]["vector_to_read"]
        if hot_load and "read_to_vector" in hot:
            vector_deadline[simd] = start + hot["read_to_vector"]
            ports[vec] = max(ports[vec], start + service)
        if u == "wait" and start > issue:
            stalls[why] += start - issue
        if resource != front:
            ports[resource] = start + service
        if u == "matrix":
            matrix_end[simd] = ports[vec]
        if resource == "LDS":
            # The wave can enqueue its next request while the shared port is busy.
            # Charging spacing again from service start leaves fictitious idle holes.
            s.lds = max(available["dispatch behind matrix"], issue, s.lds) + perwave
            s.lds_dispatch = start
            if runtime.read_queue and u == "lds_read":
                ports[f"LDS share {simd}"] = start + service
                if not runtime.tiered:
                    runtime.read_queue[w].reserve(start, service, waves // 2 if runtime.lds_port else waves)

        done = start + latency
        if shared_cost and return_port:
            # Direction-specific limits and bidirectional fabric run concurrently.
            fabric = "shared fabric " + level
            # A drained load followed by a store does not consume two directions.
            # Service may start out of issue order, so retire only by issue time.
            other = (level, not store)
            in_flight[other] = [(a, b) for a, b in in_flight[other] if b > issue]
            if any(a < done and b > start for a, b in in_flight[other]):
                ports[fabric] = max(start, ports[fabric]) + shared_cost
                busy[fabric] += shared_cost
                done = max(done, ports[fabric] - transfer)
        if chip_cost:
            # One fluid bandwidth reservation per request, concurrent with latency.
            key = ("chip write " if store else "chip ") + level
            ports[key] = max(ports[key], start) + chip_cost
            busy[key] += chip_cost
            done = max(done, ports[key] - transfer)
        if return_port is not None:
            done = max(done, ports[return_port]) + transfer
            ports[return_port] = done
            busy[return_port] += transfer
        if x.write and x.write[0].startswith("v"):
            slot = max(ceil(done), max((s.ready.get(r, -1) + 1 for r in x.write), default=0))
            while slot in writes[simd]:
                slot += 1
            writes[simd].add(slot)
            done = slot
        if shared_cost and return_port:
            direction = (level, store)
            in_flight[direction] = [(a, b) for a, b in in_flight[direction] if b > issue]
            in_flight[direction].append((start, done))
        tracked = joint and resource == "LDS" and conflict == 1 and x.width in (4, 8, 16)
        # Keep the existing b128 full-drain model outside the four-wave panel.
        if tail_cfg and groups == 1 and waves in (1, 2):
            if resource == "LDS" and conflict == 1 and x.width == 16:
                s.narrow_tail = done + 1 + tail_cfg["sync"]
                s.sync.wake = 0
            elif u == "wait" and ("lgkmcnt", 0) in x.wait:
                s.sync.wake = s.narrow_tail
            elif mem or vector or u == "barrier":
                s.narrow_tail = s.sync.wake = 0
        if tracked:
            s.sync.dispatch = min(start + service, issue + perwave)
            s.sync.request(issue, start, service, done, store, tail_cfg["sync"])
        if (u == "branch" and x.taken) or u.startswith(("global", "smem")):
            s.sync.awake = s.sync.reused = False
        if joint and u == "scalar" and s.sync.wake > issue:
            # SALU occupies the same assumed scalar restart path.
            s.sync.wake += service
        if u == "barrier":
            # An already awake scalar path can overlap the port switch
            # with rendezvous even when vector work has finished. Keep the
            # port service and operand readiness constraints unchanged.
            if s.sync.reused:
                s.sync.transition = p["barrier"][str(waves)]
                s.sync.reused = False
            s.sync.arrive(p["barrier"][str(waves)])
        if vector:
            ports["launch" + vec] = start + 1
            if s.dep_mode == 2 and u in ("vector", "trans") and total <= p["simds_per_wgp"]:
                s.scalar_resume = start + 1
            retire = deadline(s.retire_at, u, max(done, start + a.get("va_retire", {}).get(u, latency)))
            # Isolated-wave calibration. Shared dispatch includes the
            # default interlock in its measured multi-wave burst costs.
            s.auto_ready = max(s.auto_ready, retire if waves == groups == 1 else done)
            s.pending["va_vdst"] = [
                (c, False) for c, _ in s.pending.get("va_vdst", ()) if c > issue
            ] + [(retire, False)]
        if counter:
            s.pending[counter] = [v for v in s.pending[counter] if v[0] > issue]
            s.pending[counter].append((done, tracked))
        if vector:
            fifo[simd].append(done)
        for r in x.read:
            s.sampled[r] = max(start, s.sampled.get(r, 0))
            if vector and r.startswith("v"):
                s.read_until[r] = max(retire, s.read_until.get(r, 0))
        for r in x.write:
            s.ready[r] = done
            s.producer[r] = u
        finish[w] = max(finish[w], done)
        boundaries[it] = max(boundaries[it], finish[w])
        if overlap:
            if u.startswith(("global", "lds")):
                windows[w].append(("vmem" if u.startswith("global") else "lds", start, done))
            elif u == "matrix":
                windows[w].append(("matrix", start, start + service))
        busy[resource] += service
        stalls[s.blocked] += issue - s.earliest
        if detail:
            events.append(
                dict(
                    iteration=it,
                    wave=w,
                    simd=simd,
                    index=j,
                    pc=x.pc,
                    text=x.text,
                    resource=resource,
                    issue=issue,
                    start=start,
                    done=done,
                    retirement=retire if vector else None,
                    retirement_pipe=u if vector else None,
                    # Exposure estimate, never an automatic stall or a safety proof.
                    war_exposure={r: s.read_until[r] - issue for r in x.write
                                  if s.read_until.get(r, 0) > issue}
                    if mem and s.dep_mode == 2 else {},
                    reserved_until=ports[front] if resource == front else start + service,
                    wait_sclk=issue - s.earliest,
                    queue=len(fifo[simd]),
                    issue_reason=s.blocked,
                    service_reason=why,
                )
            )
            if u in ("wait", "barrier"):
                events[-1]["pending_at_issue"] = {
                    k: sum(c > issue for c, _ in v) for k, v in s.pending.items()
                }
                events[-1]["pending_at_start"] = {
                    k: sum(c > start for c, _ in v) for k, v in s.pending.items()
                }
        if u == "barrier":
            key = (tg, s.barrier)
            s.barrier += 1
            barrier[key].append((w, t, len(events) - 1))
            if len(barrier[key]) == waves:
                release = t + p["barrier"][str(waves)]
                fence = max(states[i].sync.fence for i, _, _ in barrier[key])
                for peer, arrived, idx in barrier.pop(key):
                    states[peer].sync.fence = fence
                    if detail:
                        events[idx]["done"] = release
                        events[idx]["lds_fence_until"] = max(fence, release)
                    stalls["barrier"] += release - arrived
                    finish[peer] = max(finish[peer], release)
                    boundaries[it] = max(boundaries[it], release)
                    advance(states[peer], peer, release, "barrier release")
        else:
            advance(s, w, done if u in ("branch", "nop", "wait") else issue + 1, u)
    runtime.serial = serial


def _summary(r, iterations, steps, overlap):
    total = len(r.states)
    m = r.m
    barrier = r.barrier
    entries = r.entries
    boundaries = r.boundaries
    finish = r.finish
    events = r.events
    stalls = r.stalls
    busy = r.busy
    windows = r.windows
    warnings = r.warnings
    check(not barrier and all(len(row) == total for row in entries), "barrier deadlock")
    periods = [(b - a) / steps for a, b in zip(boundaries, boundaries[1:])]
    tail = periods[len(periods) // 2 :] or [boundaries[0] / steps]
    value = median(tail)
    point = m.p.get("operating_point")
    timing = {}
    if point:
        scale = 1000 / point["gfx_mhz"]
        timing = dict(operating_point=deepcopy(point), estimated_period_ns=value * scale,
                      estimated_elapsed_ns=max(finish) * scale)
        warnings.add("operating point sensitivity only; physical time and cache routes assumed")
    converged = iterations > 1 and max(tail) - min(tail) <= 0.02 * value
    return dict(
        unit="sclk/step",
        status="diagnostic_only" if r.diagnostics else "experimental",
        diagnostics=list(r.diagnostics),
        advisory_rank=converged and not r.diagnostics,
        promotion=False,
        coverage="partial" if warnings or r.diagnostics else "modeled",

        **timing,
        period=value,
        periods=periods,
        first_sclk=boundaries[0],
        converged=converged,
        **({"overlap": joint_windows(windows)} if overlap else {}),
        elapsed_sclk=max(finish),
        average_sclk=max(finish) / (steps * iterations),
        busy=dict(busy),
        stalls=dict(stalls),
        cache_accesses=dict(m.accesses),
        warnings=sorted(warnings),
        events=events,
    )


def joint_windows(windows):
    """Exclusive sets of concurrent operations within each wave. Never double-count a burst."""
    totals = Counter()
    for intervals in windows.values():
        changes = defaultdict(Counter)
        for name, start, end in intervals:
            changes[start][name] += 1
            changes[end][name] -= 1
        active = Counter()
        last = 0
        for t, delta in sorted(changes.items()):
            label = "+".join(sorted(name for name, v in active.items() if v > 0))
            if label and t > last:
                totals[label] += t - last
            active.update(delta)
            last = t
    return dict(
        unit="wave-sclk", exclusive=dict(totals), scope="all iterations including fill/drain"
    )
