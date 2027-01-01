"""Order-independent GEMM bounds. Times are GFX cycles under a frozen profile."""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from math import fsum

from gemm_ops import OperationContext, round_work, pointer_issue
from algorithm_input import gemm
from gemm_types import divup

from scheduler.constraints import Period

BASIS = "macro-bound-v2"
MATH = ("wmma", "fma")


def canonical(ref):
    name, q, sub = ref
    return ("acc" if name.startswith("acc_") else name, q, sub)


def phase_labels(ir):
    """The issuing TileK may differ from the target tile of a load."""
    steps = ir["phases"]["coreloop"]
    tag, origin, k = steps[0]["id"]
    unit = ir["tiles_per_round"]
    phase = -1
    labels = {}
    for step in steps:
        key = canonical(step["id"])
        if key[0] == tag and key[2] == k:
            phase += 1
            if key[1] != origin + phase:
                raise ValueError("ambiguous product phase marker")
        labels[key] = (phase, step.get("operand"))
    if phase + 1 != unit:
        raise ValueError("incomplete product phase markers")
    return labels


@dataclass
class Node:
    key: tuple
    op: str
    count: int
    after: dict
    span: float
    ready: float
    reuse: float
    costs: dict
    issue_end: float | None = None
    request_delay: int = 0  # cycles before first request within a split group

    def lag(self, child, release):
        if self.op in MATH and child in MATH:
            return self.reuse
        if release:
            return self.span if self.issue_end is None else self.issue_end
        return self.ready


def nodes(steps, ctx):
    """Merge template cuts. A group's aggregate footprint has no ISA order."""
    groups = defaultdict(list)
    for step in steps:
        groups[canonical(step["id"])].append(step)
    result = []
    for key, parts in groups.items():
        op = parts[0]["op"]
        t = ctx.timing(parts[0])
        count = sum(x["count"] for x in parts) if op in MATH else t.count
        deps = {}
        for part in parts:
            for ref in part["after"]:
                dep = canonical(ref)
                release = ref in part.get("after_issue", ())
                deps[dep] = deps.get(dep, True) and release
                # A publication/release protects every reader of the old slot.
                if op == "wait_lds" and dep[0].startswith("read_") and key[0] != "operands" and not key[0].startswith("ready"):
                    for k in range(dep[2]):
                        deps[dep[0], dep[1], k] = False
        span = count * t.issue_gap
        ready = max(span, (count - 1) * t.issue_gap + t.latency) if count else 0.0
        costs = {k: count * service for k, service in t.services}
        if op in ("global_load", "ds_read", "ds_write"):
            ready = max(ready, *costs.values())
        if count:
            # One issue slot per instruction. The sustained WMMA initiation
            # interval occupies the math unit, not every shared issue slot.
            costs["发射"] = count * ctx.slots if op in MATH else count
            if op in MATH:
                costs["计算"] = span
            if op == "barrier":
                costs["同步"] = span
        if op == "global_load":
            span += pointer_issue(ctx.ir, parts[0], t, ctx.slots)
            costs["发射"] = span
            ready = max(ready, span - t.issue_gap + t.latency)
        # An optimistic WAR edge ends after the last source issue, not at
        # the end of the math reservation. RAW and resource costs stay intact.
        issue_end = None
        if op in MATH and count and ctx.profile.get("war_release") == "last_issue":
            issue_end = min(span, (count - 1) * t.issue_gap + ctx.slots)
        result.append(Node(key, op, count, deps, span, ready, t.latency, costs,issue_end))
    return result


def totals(group):
    costs = defaultdict(list)
    for node in group:
        for k, v in node.costs.items():
            costs[k].append(v)
    return Counter({k: fsum(v) for k, v in sorted(costs.items())})


def witness(solver, group, recurrence, resource):
    """Follow tight predecessors at RecMII until an origin or a cycle."""
    # Just below the optimum an overlong path reaches the next origin,
    # or a positive cycle continues relaxing after |V|-1 passes.
    probe = recurrence - 1e-6
    early = [0.0] * len(group)
    pred = {}
    end = 0
    for _ in group:
        for u, v, lag, d in solver.edges:
            at = early[u] + lag - d * probe
            if at > early[v]:
                early[v] = at
                pred[v] = u, lag, d
                end = v
        anchor = max(range(len(group)), key=lambda i: early[i] + group[i].span)
        anchored = early[anchor] + group[anchor].span > probe
        if anchored:
            end = anchor
            break
    path, seen = [], {}
    i = end
    while i in pred and i not in seen:
        seen[i] = len(path)
        j, lag, d = pred[i]
        path.append((j, i, lag, d))
        i = j
    if i in seen:
        path = path[seen[i] :]
        span, periods = 0, 0
    elif anchored:
        span, periods = group[end].span, 1
    else:
        raise ValueError("缺少关键路径前驱")
    length = span + sum(e[2] for e in path)
    distance = periods + sum(e[3] for e in path)
    if distance and abs(length / distance - recurrence) < max(1e-5, recurrence * 1e-10):
        return dict(
            nodes=[group[i].key] + [group[v].key for _, v, _, _ in reversed(path)],
            latency=length,
            distance=distance,
            boundary=bool(periods),
            deficit_at_resource=max(0.0, length - distance * resource),
        )
    raise ValueError("未找到可复核的关键依赖链")


def periodic(group, unit, repeats, *, phases=None):
    ordered = sorted(group, key=lambda x: x.key)
    index = {(name, q % unit, s): (i, q) for i, x in enumerate(ordered) for name, q, s in [x.key]}
    if len(index) != len(group):
        raise ValueError("重复的周期坐标")
    edges, jobs, outgoing = [], defaultdict(list), defaultdict(list)
    for v, node in enumerate(ordered):
        for (tag, q, sub), release in sorted(node.after.items()):
            u, offset = index[tag, q % unit, sub]
            lag = ordered[u].lag(node.op, release)
            distance = (offset - q) // unit
            edges.append((u, v, lag, distance))
            outgoing[u].append((v, distance, lag))
        for k in ("发射", "计算", "同步"):
            if node.costs.get(k):
                jobs[k].append((v, node.costs[k]))
    services = totals(group)
    resource = max(services.values())
    transfers = defaultdict(list)
    for i, x in enumerate(ordered):
        for k, amount in x.costs.items():
            if k not in jobs and amount and outgoing[i]:
                transfers[k].append((i, amount, outgoing[i]))
    windows_by_phase = None if phases is None else (unit, [phases[x.key] for x in ordered])
    solver = Period([x.span for x in ordered], edges, jobs, transfers, phases=windows_by_phase)
    if phases is not None:
        # Only the transfer pressure counterfactual fixes the TileK cadence.
        # The ordinary free-origin recurrence witness would not certify it.
        return dict(cycles=solver.minimum(resource, resources=True) * repeats)
    rec, ii, early, late = solver.solve(resource)
    path = witness(solver, ordered, rec, resource)
    critical = []
    windows = []
    for i, x in enumerate(ordered):
        margin = max(0.0, late[i] - early[i])
        deadline = min((late[v] + d * ii for v, d, _ in outgoing[i]), default=ii)
        win = dict(
            id=x.key,
            op=x.op,
            count=x.count,
            earliest=early[i],
            latest=max(early[i], late[i]),
            span=x.span,
            ready_after=x.ready,
            slack=margin,
            deadline=deadline,
        )
        if x.op in ("global_load", "ds_read", "ds_write"):
            win.update(window=deadline - early[i], margin=deadline - early[i] - x.ready)
        if margin < 1e-6:
            critical.append(x.key)
        windows.append(win)
    arcs = [
        dict(
            source=ordered[u].key,
            target=ordered[v].key,
            lag=lag,
            distance=d,
            tight=abs(early[v] - early[u] - lag + d * ii) < 1e-6,
        )
        for u, v, lag, d in sorted(edges)
    ]
    vmem = min(w["margin"] for w in windows if w["op"] == "global_load")
    return dict(
        resource=resource * repeats,
        recurrence=rec * repeats,
        cycles=ii * repeats,
        efficiency=resource / ii,
        period_tiles=unit,
        period_cycles=ii,
        repeats=repeats,
        window_gap=max(0.0, ii - max(rec, resource)) * repeats,
        structural_gap=(ii - resource) * repeats,
        vmem_margin=max(0.0, vmem),
        services={k: v * repeats for k, v in services.items()},
        critical=critical,
        critical_path=path,
        edges=arcs,
        windows=windows,
    )


def transfer_metrics(group, unit, repeats, bound, *, phases=None):
    """Counterfactual II with free math, keeping reuse, waits and shared channels.

    This measures pressure even when all transfer work fits behind compute.
    It is not an attribution of hardware stall cycles.
    """
    reduced = [
        replace(x, span=0.0, ready=0.0, reuse=0.0, costs={}, issue_end=None) if x.op in MATH else x
        for x in group
    ]
    supply = periodic(reduced, unit, repeats, phases=phases)["cycles"]
    math = bound["services"]["计算"]
    return dict(
        transfer_cycles=supply,
        transfer_pressure=supply / math,
        math_fraction=math / bound["cycles"],
        uncovered_cycles=max(0.0, bound["cycles"] - math),
    )


def service_end(start, jobs):
    """Earliest completion of mandatory work on one shared channel.

    All jobs released at or after t must fit after t. This is a lower bound
    even with arbitrary preemption and a different order for each channel.
    """
    suffix = 0.0
    for at, demand in sorted(jobs, reverse=True):
        suffix += demand
        start = max(start, at + suffix)
    return start


def repeated(group, batch):
    """Compress only exact translated copies, including costs and dependencies."""
    stride, tail = divmod(len(group), batch)
    if tail:
        return False
    # Traversal order within a copy is only a topological reference.
    for shift in range(1, batch):
        copy = {x.key: x for x in group[shift * stride : (shift + 1) * stride]}
        for x in group[:stride]:
            tag, q, sub = x.key
            key = (tag, q + shift, sub)
            after = {(a, b + shift, c): flag for (a, b, c), flag in x.after.items()}
            if replace(x, key=key, after=after) != copy.get(key):
                return False
    return True


def finite(ir, ctx, core, unit, *, ordered=False):
    """Critical path and resource volumes of actual K, including partial periods.

    Only producer times cross the boundary. Skip repeated *identical* relative
    frontiers, preserving the actual tail. No ordering edge between independent jobs.
    """
    tiles, hw = ir["tiles"], ctx.profile
    fill = nodes(ir["phases"]["prologue"], ctx)
    store = nodes(ir["phases"]["epilogue"], ctx)[0]
    revised = hw.get("bound_revision", 2) == 3
    costs = totals(fill)
    times = {}
    loaded = sum(x.op == "global_load" for x in fill)
    clock = 0.0

    def advance(group, base, floor):
        end = floor
        load_issue = floor
        math_jobs = []
        for x in group:
            tag, q, sub = x.key
            if base + q >= tiles:
                continue
            if ordered:
                start = load_issue if x.op == "global_load" else end
            else:
                start = floor
            transfers = defaultdict(list) if revised and len(x.after) > 1 else None
            for (name, offset, k), release in x.after.items():
                j = base + offset
                if not 0 <= j < tiles:
                    continue
                source = times.get((name, j, k))
                if source is None:
                    # The fill can omit empty release fences on unused slots.
                    if name.startswith(("copy_free", "release", "published")):
                        continue
                    raise ValueError(f"缺少有限 K 前驱 {(name, j, k)}")
                at, producer = source
                start = max(start, at + producer.lag(x.op, release))
                # Only direct prerequisites that must complete before x.
                # A register-release edge requires issue, not service completion.
                if (
                    transfers is not None
                    and not release
                    and producer.op in ("global_load", "ds_read", "ds_write")
                ):
                    for channel, demand in producer.costs.items():
                        if channel != "发射" and demand:
                            transfers[channel].append((at, demand))
            if transfers:
                for jobs in transfers.values():
                    if len(jobs) > 1:
                        start = service_end(start, jobs)
            if x.op in MATH and base + q == sub == 0:
                start = max(start, fill[0].ready)
            if x.op in MATH:
                math_jobs.append((start, x.span))
            times[tag, base + q, sub] = start, x
            if ordered and x.op == "global_load":
                load_issue = start + x.span
            span = max(x.span, x.costs.get("LDS", 0)) if ordered else x.span
            end = max(end, start + span)
        # No subset of math work released after time t can finish before
        # t plus its total demand. No fixed order within or across groups.
        return service_end(end, math_jobs)

    clock = advance(fill, 0, 0.0)
    prologue = clock

    # Completion of each entire macro group before the next one is a
    # constructible conservative reference, not a measured worst-case bound.
    def drained(group):
        return fsum(max(x.span, x.ready, *x.costs.values()) for x in group)
    full = max(0, (tiles - 1 - max(x.key[1] for x in core)) // unit + 1)
    serial = dict(prologue=drained(fill), coreloop=full*drained(core), drain=0.0)
    work = totals(core)
    for k, v in work.items():
        costs[k] += v * full
    loaded += full * sum(x.op == "global_load" for x in core)
    # Include only intra-period demands. Memory service may cross boundaries.
    floor = max(work[k] for k in ("计算", "同步", "发射"))
    first = min(0, min(q for x in core for _, q, _ in x.after))
    seen = {}
    r = skipped = 0
    while r < full:
        base = r * unit
        if full > 12:
            times = {k: v for k, v in times.items() if k[1] >= base + first}
            state = tuple(
                sorted((tag, q - base, sub, round(at - clock, 7)) for (tag, q, sub), (at, _) in times.items())
            )
            if state in seen:
                prev, time = seen[state]
                n = (full - r) // (r - prev)
                if n:
                    skipped = n * (r - prev)
                    delta = n * (clock - time)
                    times = {
                        (tag, q + skipped * unit, sub): (at + delta, x)
                        for (tag, q, sub), (at, x) in times.items()
                    }
                    clock += delta
                    r += skipped
                    continue
            elif len(seen) < 128:
                seen[state] = r, clock
        clock = max(clock + floor, advance(core, base, clock))
        r += 1
    core_end = clock
    for r in range(full, divup(tiles, unit)):
        part = [x for x in core if x.key[1] + r * unit < tiles]
        serial["drain"] += drained(part)
        costs.update(totals(part))
        loaded += sum(x.op == "global_load" for x in part)
        clock = advance(part, r * unit, clock)
    clock = advance([store], (ir["rounds"] - 1) * ir["tiles_per_round"], clock)
    # Strip the original issue span before adding a measured-width store model.
    before_store = clock - store.span
    if ordered:
        return prologue, core_end-prologue, before_store-core_end
    projection = {}
    if hw.get("kernel_model") == "phase-interval-v1" and "rings" in ir:
        from scheduler.writeback_cost import selected

        epilogue = selected(ir, hw)
        # Compute and local macros follow the reference order. Loads
        # remain asynchronous until consumed, with LDS service shared.
        fill_ref, core_ref, tail_ref = finite(ir, ctx, core, unit, ordered=True)
        reference = max(before_store, fill_ref + core_ref + tail_ref)
        clock = reference + epilogue["estimate"]
        projection["epilogue_interval"] = epilogue
        projection["phase_cycles"] = dict(prologue=fill_ref, coreloop=core_ref,
                                           drain=reference-fill_ref-core_ref, epilogue=epilogue["estimate"],
                                           overlap=0.0)
    else:
        clock += max(0.0, store.costs["显存写"] - store.span)
    costs.update(store.costs)
    costs["显存读写"] = costs["显存读"] + costs["显存写"]
    tg = max(clock, *costs.values())
    grid, active = ir["grid"], min(ir["grid"], hw["wgp"])
    per_wgp = divup(grid, active)
    cap = ir["resources"]["resident_blocks_per_wgp_est"]
    # A busiest WGP has at least one TG chain, aggregate work and a
    # residency-time lower bound. Cohorts need not run in strict lockstep.
    volume = {}
    for k, v in costs.items():
        if k in ("发射", "计算", "同步"):
            v *= ir["waves_per_tg"] / (ctx.slots * hw["simds_per_wgp"])
        volume[k] = v * per_wgp
    def project(chain):
        span = max(chain, *costs.values())
        return max(span, span * per_wgp / cap, *volume.values())

    device = project(clock) / hw["clock_MHz"]
    if projection:
        # Core timing is an analytical lower bound, not a measured high bound.
        # Even a certified store interval cannot certify the entire launch.
        interval = dict(lower=project(before_store + epilogue["lower"]), estimate=project(clock))
        serial_chain = max(reference, fsum(serial.values())) + epilogue["upper"]
        interval["upper"] = max(project(serial_chain), serial_chain*per_wgp)
        projection["drained_reference_cycles"] = dict(serial, epilogue=epilogue["upper"], tgs_per_wgp=per_wgp)
        projection["volume_floor_cycles"] = max(*costs.values(), *volume.values())
        projection["kernel_interval"] = dict(interval, certified=False, unit="sclk",
                                             scope="device_excluding_dispatch")
    us = max(device, hw["dispatch_us"])
    ops = gemm.useful_ops(ctx.problem.m, ctx.problem.n, ctx.problem.k)
    return dict(
        **projection,
        tile_count=tiles,
        full_rounds=full * unit // ir["tiles_per_round"],
        skipped_rounds=skipped * unit // ir["tiles_per_round"],
        global_load_steps=loaded,
        tg_cycles=tg,
        chain_cycles=clock,
        services=dict(costs),
        issue_cycles=costs["发射"],
        resident_capacity=cap,
        cohorts=divup(per_wgp, cap),
        useful_ops=ops,
        device_us=device,
        model_us=us,
        rate_Tops=ops / us / 1e6,
        cache=hw.get("cache_scenario", "dram"),
    )


def analyze(ir, p, hw, model):
    ctx = OperationContext(ir, p, hw)
    work = round_work(ir, ctx)
    batch = ir["tiles_per_round"]
    repeats = batch
    unit = batch // repeats
    steps = ir["phases"]["coreloop"]
    revision = hw.get("bound_revision", 2)
    if revision not in (2, 3):
        raise ValueError("未知的上界模型修订号")
    if revision == 3 and batch > 1:
        group = nodes(steps, ctx)
        if repeated(group, batch):
            group = group[: len(group) // batch]
        else:
            # Distinct TileK costs require the whole period, including true
            # offsets for partial tails. Never extrapolate the first copy.
            unit, repeats = batch, 1
    else:
        group = nodes(steps[: len(steps) // repeats], ctx)
    bound = periodic(group, unit, repeats)
    if hw.get("transfer_objective"):
        phases = None
        if unit > 1 and "rings" in ir and hw.get("transfer_phase_policy"):
            if hw["transfer_phase_policy"] != "equal-tile-issue-v1":
                raise ValueError("unknown transfer phase policy")
            phases = {k: v[0] for k, v in phase_labels(ir).items()}
        bound.update(transfer_metrics(group, unit, repeats, bound, phases=phases))
    model["launch"] = finite(ir, ctx, group, unit)
    total, clock = bound["cycles"], hw["clock_MHz"]
    active = min(hw["wgp"], ir["grid"])
    ck = batch * ir["block_mnk"][2]
    ops = gemm.useful_ops(p.m, p.n, 1) / ir["grid"] * min(p.k, ck) * active
    bound["upper_Tops"] = ops * clock / total / 1e6
    levels = ctx.levels
    memory = levels["显存读"]
    memory["mem_cycles"] = memory["ns"] * hw["mem_clock_MHz"] / 1000
    services = bound["services"]
    limit = max(services, key=services.get)
    bottleneck = (
        "窗口容量" if bound["window_gap"] > 1e-6 else "循环依赖" if bound["structural_gap"] > 1e-6 else limit
    )
    # The reference order never defines overlap or lookahead.
    work.update(copy_lead_tiles=ir["prefetch_tiles"], overlap_loads=bool(ir["prefetch_tiles"]))
    return dict(
        ir_work=work,
        bound=bound,
        coreloop_k=ck,
        active_tgs=active,
        operand_vgpr_sets=ir["fragment_sets"],
        compute=dict(
            instructions=work["instructions"], cycles=services["计算"], ns=services["计算"] * 1000 / clock
        ),
        lds_wave=levels["ds_read"],
        lds_write_tg=levels["ds_write"],
        gl1_tg=levels["L1 读"],
        gl2_chip=levels["L2 读"],
        dram_chip=memory,
        service_cycles=services,
        service_limit=limit,
        sync_cycles=work["sync_cycles"],
        cycles=total,
        us=total / clock,
        rate_Tops=bound["upper_Tops"],
        dram_read_GBs=memory["bytes"] * clock / (total * 1000),
        steady_feed_covered=bound["structural_gap"] < 1e-6,
        bottleneck=bottleneck,
    )
