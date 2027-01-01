"""Generate physical structures without enumerating named software pipelines."""

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from heapq import heappush, heapreplace
from itertools import product
from math import ceil

from gemm_strategies import candidates, catalog_ranges
from gemm_types import BYTES, FRAGMENT_VGPRS, OP, divup, instruction_mnk
from scheduler import coverage, fragments
from scheduler.graph import Structure
from scheduler.program import recycles_current_write


@dataclass(frozen=True)
class Budget:
    structures: int = 24
    evaluations: int = 1000
    iterations: int = 12
    patience: int = 4
    beam: int = 4
    efficiency: float = 0.95
    sweep: bool = False
    near: float = 0.01


def axes(rule, slots, depth, sets, slices, filters):
    d = max(1, depth)

    def options(name, values):
        return [i for i in values if filters.get(name, i) == i and i in rule.get(name, values)]

    leads = options("read_lead", range(1, min(slices, sets) + 1))
    paths = options("paths", ("AB", "A", "B") if slots else ("",))
    for side in "AB":
        if "path_" + side.lower() in filters:
            paths = [x for x in paths if (side in x) == (filters["path_" + side.lower()] == "lds")]
    for w in options("write_lead", range(1, min(d, max(1, slots - 1)) + 1) if slots else (0,)):
        sizes = list(range(max(1, d - w), d - w + 2)) if slots else [0]
        # Explicit larger rings are allowed too.
        if slots:
            sizes = rule.get("copy_slots", [filters["copy_slots"]] if "copy_slots" in filters else sizes)
            sizes = [c for c in sizes if c >= max(1, d - w)]
        for path, c, r in product(paths, options("copy_slots", sizes), leads):
            yield Structure(path, c, w, r)


def product_overhead(p, t, staged, hw, *, translated=False, scalar=False):
    """Adjust the baseline reservation of two address vectors per pack.

    Use the ordinary count to retain parents where a pool alone can
    relieve the deficit. Use the translated count for physical admission.
    """
    if not staged:
        return t.repeat_m + t.repeat_n
    layout = hw.get("operand_layout")
    if (layout and p.dtype == "fp16" and p.layout == "rcr" and not t.lds_pad
            and t.waves_m * t.waves_n == layout["waves"]
            and OP[p.dtype].split()[0] == layout["isa"]):
        from operand_profile import STORE_POLICY, store_period, GLOBAL_POLICY, global_bases

        threads = t.waves_m * t.waves_n * 32
        chunks = t.bk // 8
        total = 0
        for x, count, waves in zip("AB", (t.repeat_m, t.repeat_n), (t.waves_m, t.waves_n)):
            if x not in staged:
                total += count
                continue
            total += chunks
            if translated and hw.get("store_addressing") == STORE_POLICY:
                packs = divup(count * 16 * waves * chunks, threads)
                total -= max(0, packs - store_period(chunks, threads))
            if scalar and hw.get("global_addressing") == GLOBAL_POLICY:
                rows = count * 16 * waves
                total -= divup(rows * chunks, threads) - global_bases(rows, chunks, threads)
        return total
    from operand_profile import uncalibrated_addresses
    return uncalibrated_addresses(t.bk, staged, (t.repeat_m, t.repeat_n))


def product_limit(entry, hw, scalar_entries=None):
    """Prune only required storage. The lowered IR remains authoritative."""
    _, p, t, spec, one = entry
    wm, wn = t.wave_mn(p.dtype)
    vgpr = wm * wn // 32 + FRAGMENT_VGPRS[p.dtype] * sum(map(sum, spec.fragment_depths))
    vgpr -= FRAGMENT_VGPRS[p.dtype] * sum(len(order)-size for _,size,order in getattr(spec,"pools",()))
    lds = 0
    rows = {"A": wm * t.waves_m, "B": wn * t.waves_n}
    threads = 32 * t.waves_m * t.waves_n
    # Count only compulsory addresses. Scratch registers can alias data
    # outside the core. The complete lowering rechecks any alignment holes.
    staged = {ring[0] for ring in spec.rings}
    overhead = product_overhead(p, t, staged, hw, translated=True)
    vgpr += overhead
    for side, slots, copies, _, _ in spec.rings:
        row_bytes = rows[side] * BYTES[p.dtype]
        lds += row_bytes * (t.bk + t.lds_pad) * slots
        vgpr += divup(row_bytes * t.bk, 16 * threads) * (4 * copies + 2)
    if vgpr > hw["vgpr_limit"]:
        saving = overhead - product_overhead(p, t, staged, hw, translated=True, scalar=True)
        if vgpr - saving > hw["vgpr_limit"]:
            return "VGPR", vgpr - saving, hw["vgpr_limit"]
        if scalar_entries is not None:
            scalar_entries.add(entry)
    allocated = divup(lds, hw["lds_granule"]) * hw["lds_granule"] if lds else 0
    if allocated > hw["lds_per_block"]:
        return "LDS", allocated, hw["lds_per_block"]
    if one and lds != hw["lds_per_block"]:
        return "one_wg", lds, hw["lds_per_block"]
    return None


def balanced_parents(sources, key, limit):
    """Mix sources within each coverage stratum before mixing strata."""
    from itertools import islice, zip_longest

    streams = {}
    for i, parents in enumerate(sources):
        for parent in parents:
            k = key(parent)
            if k not in streams:
                streams[k] = [[] for _ in sources]
            streams[k][i].append(parent)

    def interleave(queues):
        for layer in zip_longest(*queues):
            yield from (e for e in layer if e is not None)

    return islice(interleave([interleave(streams[k]) for k in sorted(streams)]), limit)


def shortlist(
    rules,
    problem,
    hw,
    budget,
    trace,
    scope=None,
    coverage_axes=(),
    portfolio=False,
    synthesis_seeds=None,
    interior=False,
    rescue=None,
    materialize_seeds=False,
    balance_memory=False,
    **query,
):
    """Bound memory by keeping top estimates per path/slot family. The heuristic
    here only allocates search effort. It is never used for the final scores."""
    filters = query.get("filters") or {}
    counts, reasons, examples = Counter(), Counter(), {}
    groups = coverage.targets(rules, coverage_axes, query.get("dtype", "fp16"), filters)
    buckets, speculative = {}, {}
    range_seeds = {}
    reuse_seeds = {}
    refill_seeds = {}
    independent = {}
    compact_only = {}
    stream_seeds = {}
    stream_grid = {}
    paired = {}
    rebased = {}
    check_only = scope and scope.check_only
    goal = query.pop("objective", None)
    limit = (
        budget.evaluations
        if budget.sweep
        else min(budget.evaluations, max(budget.structures, len(groups)) * (1 + budget.beam))
    )
    if synthesis_seeds is not None:
        # Complete the current doubling tier even when only a prefix will
        # receive exact evaluations. Increasing a budget cannot change it.
        width = max(1, len(groups))
        limit = width * (1 << ((limit - 1) // width).bit_length())
    # A broad sweep only needs a prefix per coverage stratum. Avoid
    # multiplying every physical-family heap by the total sweep budget.
    # A subsequent single-wave sweep always restores the full prefix.
    heap_limit = divup(limit, len(groups)) if balance_memory and groups else limit
    serial = 0

    def reject(key, value, cap):
        reasons[key] += 1
        examples.setdefault(key, dict(needed=value, limit=cap))

    for name, preset in rules.items():
        for index, rule in enumerate(catalog_ranges(preset)):
            trace.emit(
                "search_space", "effective_range", strategy=name, rule=rule, coverage_axes=coverage_axes
            )

            @lru_cache(None)
            def variants(slots, depth, sets, slices):
                return tuple(axes(rule, slots, depth, sets, slices, filters))

            for p, t in candidates(rule, problem, profile=hw, trace=trace, strategy=name, **query):
                counts["geometries_with_buffers"] += 1
                group_key = coverage.key(coverage_axes, t)
                group = groups[group_key]
                group["geometries"] += 1
                wm, wn = t.wave_mn(p.dtype)
                bm, bn = wm * t.waves_m, wn * t.waves_n
                grid = divup(p.m, bm) * divup(p.n, bn)
                waves = t.waves_m * t.waves_n
                threads = waves * 32
                slots, sets, d = t.lds_buffers, t.vgpr_buffers, t.prefetch
                elem = BYTES[p.dtype]
                slices = t.bk // instruction_mnk(p.dtype)[2]
                specs = variants(slots, d, sets, slices)
                if "fragment_depths" in rule:
                    specs = fragments.variants(specs, rule, p, t)
                group["structures"] += len(specs)
                if threads > 1024 or grid * threads >= 2**32:
                    reject(
                        "threads" if threads > 1024 else "work_items",
                        threads if threads > 1024 else grid * threads,
                        1024 if threads > 1024 else 2**32 - 1,
                    )
                    continue
                if problem and materialize_seeds and (
                    p.dtype != "fp16" or p.layout != "rcr" or t.lds_pad or p.m % bm
                    or p.n % bn or p.k % t.bk or any(ld % 8 for ld in p.ld[:2])
                    or d > p.k // t.bk
                ):
                    reject("product_full_tiles", [bm, bn, t.bk], [p.m, p.n, p.k])
                    continue
                if check_only and not materialize_seeds and synthesis_seeds is not None and p.dtype == "fp16":
                    # A derived wave-local read may have different vector widths
                    # from the unpartitioned operand in its parent.
                    for path in sorted({s.staged for s in specs}):
                        scope.admit(p, t, path, packed=True)
                if scope:
                    allowed = scope.filter(p, t, specs, packed=materialize_seeds)
                    if len(allowed) != len(specs):
                        n = len(specs) - len(allowed)
                        group["profile_missing"] += n
                        counts["structures"] += n
                        reasons["profile_missing"] += n
                        examples["profile_missing"] = dict(detail="probe_requests")
                    specs = allowed
                if check_only or not specs:
                    continue
                regs = FRAGMENT_VGPRS[p.dtype] * (t.repeat_m + t.repeat_n)
                base = wm * wn // 32 + sets * regs + (20 if slots else 16)
                # A uniform bank allocation can fail although a legal per-fragment
                # assignment exists. Keep such parents OUT of the ordinary pool.
                # Even a mixed assignment must hold one of each fragment and at
                # least one bank at the requested maximum depth.
                can_split = (
                    synthesis_seeds is not None and p.dtype == "fp16"
                )
                min_data = wm * wn // 32 + regs + (sets - 1) * FRAGMENT_VGPRS[p.dtype]
                # Both sides cannot stream through fewer slots simultaneously.
                # Two disjoint lifetime intervals on one side force every
                # opposite interval to overlap the cut between them.
                lower = min_data
                if rescue is not None:
                    lower -= (max(t.repeat_m, t.repeat_n) - 1) * FRAGMENT_VGPRS[p.dtype]
                if (
                    not specs[0].fragment_depths
                    and base > hw["vgpr_limit"]
                    and (not can_split or lower > hw["vgpr_limit"])
                ):
                    reject("VGPR_geometry", base, hw["vgpr_limit"])
                    continue
                ab = (bm * t.bk * elem, bn * t.bk * elem)
                packs = tuple(divup(x, 16 * threads) for x in ab)
                gap = hw.get("wmma_tg_cycles", {}).get(str(waves), {}).get(OP[p.dtype].split()[0]) or hw[
                    "math_wave_cycles"
                ][OP[p.dtype].split()[0]] * divup(waves, hw["simds_per_wgp"])
                compute = t.repeat_m * t.repeat_n * slices * gap
                active = min(grid, hw["wgp"])
                useful = p.m * p.n / grid * min(p.k, t.bk) * active
                bw = hw["gl2_read_GBs"] * 1000 / hw["clock_MHz"]
                load = sum(ab) * hw["wgp"] / bw
                refill_base = wm * wn // 32 + sets * regs
                reuse = t.repeat_m * t.repeat_n / (t.repeat_m + t.repeat_n)
                full = bm * bn / (bm + bn)
                overhead, translated, savings = {}, {}, {}
                for spec in specs:
                    counts["structures"] += 1
                    sides = spec.staged
                    payload = (ab[0] if "A" in sides else 0) + (ab[1] if "B" in sides else 0)
                    lds = divup(payload * slots, hw["lds_granule"]) * hw["lds_granule"] if payload else 0
                    over_lds = lds > hw["lds_per_block"]
                    if over_lds:
                        reject("LDS", lds, hw["lds_per_block"])
                        if not can_split or 2 * payload > hw["lds_per_block"]:
                            continue
                    moves = (packs[0] if "A" in sides else 0) + (packs[1] if "B" in sides else 0)
                    vgpr = base + moves * (4 * spec.copies + 2)
                    if spec.fragment_depths:
                        _, _, vgpr = fragments.allocation(p.dtype, spec.fragment_depths, sides, spec.copies)
                    speculative_only = over_lds or vgpr > hw["vgpr_limit"]
                    if speculative_only:
                        if not over_lds:
                            reject("VGPR", vgpr, hw["vgpr_limit"])
                        if not can_split:
                            continue
                    # One staged stream may need as little as one slot.
                    # Isolate these parents from the ordinary ranking.
                    salvage = speculative_only and min_data + 4 * moves > hw["vgpr_limit"]
                    if salvage and (rescue is None or not sides or lower + 4 * moves > hw["vgpr_limit"]):
                        continue
                    if rule.get("one_wg") and (
                        grid != hw["wgp"]
                        or p.m % bm
                        or p.n % bn
                        or p.k % t.bk
                        or payload * slots != hw.get("lds_per_block")
                    ):
                        if not speculative_only:
                            reject("one_wg", payload * slots, hw.get("lds_per_block"))
                        continue
                    sync = (1 + (slots == 1)) * hw["barrier_cycles"][str(waves)] if sides and waves > 1 else 0
                    issue = max(compute, 2 * moves + ceil(regs / 4) * slices, sync)
                    # Favor latency coverage, without counting speculative overlap as a proof.
                    latency = hw["chase_cycles"][hw.get("cache_scenario", "dram").upper()]
                    penalty = max(0, latency - (d - 0.5) * issue) if slots else latency / max(1, sets)
                    if len(sides) == 1:
                        penalty += latency * slices / sets
                    if sets == 1 and "LDS" in hw["chase_cycles"]:
                        penalty += hw["chase_cycles"]["LDS"] * slices
                    estimate = useful / (
                        max(issue, load) + penalty + (spec.copies <= d - spec.write_lead) * issue * 0.1
                    )
                    if problem and goal != "steady":
                        estimate *= grid / (active * divup(grid, active))
                    # Prefer shorter unrolls when estimates tie. Preserve all physical
                    # axes as tie breakers to distribute trials across different shapes.
                    serial += 1
                    record = (
                        (estimate, -t.panels_per_batch, -spec.read_lead, -vgpr, -serial),
                        name,
                        p,
                        t,
                        spec,
                        rule.get("one_wg", False),
                    )
                    if rescue is not None and can_split and sides and not over_lds and not spec.fragment_depths:
                        # Consider staged sides held at depth one, then fold
                        # nonoverlapping consumers onto successive owners.
                        for x, count in zip("AB", (t.repeat_m, t.repeat_n)):
                            if x not in sides or count < 2:
                                continue
                            if sides not in overhead:
                                overhead[sides] = product_overhead(p, t, sides, hw)
                                translated[sides] = product_overhead(p, t, sides, hw, translated=True)
                            storage = refill_base + moves * (4 * spec.copies + 2) + overhead[sides]
                            storage -= (sets - 1) * count * FRAGMENT_VGPRS[p.dtype]
                            deficit = storage - hw["vgpr_limit"]
                            if deficit <= 0:
                                continue
                            maximum = (count - 1) * FRAGMENT_VGPRS[p.dtype]
                            if deficit > maximum:
                                # Only address sharing can bring this parent into reach.
                                if sides not in savings:
                                    savings[sides] = overhead[sides] - product_overhead(
                                        p, t, sides, hw, translated=True, scalar=True
                                    )
                                adjusted = deficit - savings[sides]
                                if adjusted <= maximum:
                                    key = (
                                        group_key, sides, x, t.bk, sets, slots, spec.copies, spec.read_lead,
                                        recycles_current_write(spec.copies, d, spec.write_lead),
                                    )
                                    score = (full, reuse, -adjusted, record[0])
                                    if key not in rebased or score > rebased[key][0]:
                                        rebased[key] = (score, record)
                                continue
                            # Lead distance changes which depth reductions can be
                            # proposed. Actual ring size also changes rotation,
                            # even among paths with one publication fence.
                            identity = (group_key, sides, x, t.bk, sets, slots, spec.copies, spec.read_lead)
                            # An efficient wave tile may waste panel bandwidth
                            # when the TG is elongated along one dimension.
                            tie = (-deficit, d > spec.write_lead, record[0])
                            for frontier, quality in (
                                (stream_seeds, (reuse, full, *tie)),
                                (stream_grid, (full, reuse, *tie)),
                            ):
                                if identity not in frontier or quality > frontier[identity][0]:
                                    frontier[identity] = quality, record
                                other = (
                                    frontier is stream_grid, identity,
                                    recycles_current_write(spec.copies, d, spec.write_lead),
                                )
                                if other not in paired or quality > paired[other][0]:
                                    paired[other] = quality, record
                    if salvage:
                        continue
                    if speculative_only:
                        counts["speculative_parents"] += 1
                    else:
                        group["eligible_before_budget"] += 1
                    # Correlated ranges can differ only by a parameter the
                    # latency estimate cannot see (e.g. a TG start offset).
                    # Keep one feasible parent per range for the exact model.
                    if portfolio and synthesis_seeds is not None and "ranges" in preset:
                        k = (group_key, name, index)
                        if not speculative_only and (k not in range_seeds or record[0] > range_seeds[k][0]):
                            range_seeds[k] = record
                    family = (sides, slots)
                    if spec.fragment_depths:
                        family += (
                            sets,
                            min(map(min, spec.fragment_depths)) != sets,
                            t.repeat_m == t.repeat_n,
                        )
                    bucket = (group_key, family) if portfolio else group_key
                    if synthesis_seeds is not None:
                        # One representative per physical family before spending
                        # the rest on close neighbors of the same high estimate.
                        family += (t.bk, sets, t.panels_per_batch, t.repeat_m == t.repeat_n)
                        # Keep a second frontier for arithmetic reuse. The
                        # latency heuristic alone can exclude the best aspect
                        # ratio at every depth. These parents only seed children.
                        if can_split and spec.read_lead == min(sets, slices):
                            packed = wm * wn // 32 + sets * regs + t.repeat_m + t.repeat_n
                            overflow = speculative_only if sides else packed > hw["vgpr_limit"]
                            identity = (group_key, sides, slots, t.bk, sets, overflow)
                            score = (reuse, record[0])
                            if identity not in reuse_seeds or reuse_seeds[identity][0] < score:
                                reuse_seeds[identity] = (score, record)
                        if can_split and not over_lds and spec.read_lead == 1:
                            # Separate storage headroom from the uniform latency
                            # heuristic. Additional copy slots improve the reuse
                            # interval until they no longer hide more latency.
                            if sides not in overhead:
                                overhead[sides] = product_overhead(p, t, sides, hw)
                                translated[sides] = product_overhead(p, t, sides, hw, translated=True)
                            storage = refill_base + moves * (4 * spec.copies + 2) + translated[sides]
                            if storage <= hw["vgpr_limit"]:
                                stages = max(0, d - spec.write_lead) if sides else sets / slices
                                overlap = min(1.0, stages * compute / latency) if latency else 1.0
                                window = compute * (spec.copies if sides else stages)
                                quality = (
                                    reuse, full, overlap, min(1.0, window / (latency + compute)),
                                    -storage, -lds, record[0],
                                )
                                identity = (group_key, sides, t.bk, sets)
                                if identity not in refill_seeds or refill_seeds[identity][0] < quality:
                                    refill_seeds[identity] = (quality, record)
                        # For split paths, a side reading directly may need
                        # several generations in flight while an LDS reader
                        # can reuse one bank. Do not reject the parent just
                        # because a uniform allocation exceeds capacity.
                        if (interior and can_split and not over_lds and len(sides) == 1
                                and sets > 1 and spec.read_lead == min(slices, sets - 1)
                                and not spec.fragment_depths):
                            if sides not in overhead:
                                overhead[sides] = product_overhead(p, t, sides, hw)
                                translated[sides] = product_overhead(p, t, sides, hw, translated=True)
                            ns = t.repeat_m if sides == "A" else t.repeat_n
                            relief = (sets - 1) * ns * FRAGMENT_VGPRS[p.dtype]
                            uncompressed = refill_base - relief + moves * (4 * spec.copies + 2) + overhead[sides]
                            storage = uncompressed - overhead[sides] + translated[sides]
                            compact = uncompressed > hw["vgpr_limit"]
                            if storage <= hw["vgpr_limit"]:
                                # Compare optimistic rotation times in TileK
                                # units. These estimates never replace scoring.
                                reuse_window = min(spec.copies, sets / slices) * compute
                                lookahead = min(d - spec.write_lead, (sets - 1) / slices) * compute
                                # Wave-local reuse and TG sharing need not select the same aspect ratio.
                                for axis, quality in enumerate((
                                    (reuse_window, lookahead, full, reuse, -storage, -lds, record[0]),
                                    (reuse_window, lookahead, reuse, full, -storage, -lds, record[0]),
                                )):
                                    # The same capped overlap can denote either
                                    # a free bank or a write-before-refill edge.
                                    identity = (
                                        group_key, sides, t.bk, sets, spec.copies, slots == 1, axis,
                                        recycles_current_write(spec.copies, d, spec.write_lead),
                                    )
                                    target = compact_only if compact and rescue is not None else independent
                                    if identity not in target or target[identity][0] < quality:
                                        target[identity] = (quality, record)
                    pool = speculative if speculative_only else buckets
                    heap = pool.setdefault(bucket, {}).setdefault(family, [])
                    if len(heap) < heap_limit:
                        heappush(heap, record)
                    elif record[0] > heap[0][0]:
                        heapreplace(heap, record)
    if scope:
        scope.search_groups = coverage.summarize(groups, check_only) if coverage_axes else []
    if budget.evaluations < len(buckets):
        raise ValueError(
            f"--evaluations={budget.evaluations} 不足以覆盖 {len(buckets)} 个可评估分组 "
            f"{list(coverage_axes)} {list(buckets)}，请增加预算或缩小范围"
        )
    if synthesis_seeds is not None:
        def ranked(frontier):
            return list(dict.fromkeys(record[1:] for _, record in sorted(frontier.values(), reverse=True)))

        if rescue is not None:
            rescued = ranked(stream_seeds)
            counts["streamed_frontier"] = len(rescued)
            known = set(rescued)
            grid = [parent for parent in ranked(stream_grid) if parent not in known]
            counts["streamed_grid_frontier"] = len(grid)
            for axis, parents in (("wave", rescued), ("tg", grid)):
                rescue[axis] = tuple(balanced_parents(
                    (parents,), lambda e: coverage.key(coverage_axes, e[2]), limit
                ))
            known.update(grid)
            alternatives = [e for e in ranked(paired) if e not in known]
            counts["streamed_alternative_frontier"] = len(alternatives)
            rescue["alternative"] = tuple(balanced_parents(
                (alternatives,), lambda e: coverage.key(coverage_axes, e[2]), limit
            ))
            extra_parents = ranked(rebased)
            counts["streamed_rebased_frontier"] = len(extra_parents)
            rescue["rebased"] = tuple(balanced_parents(
                (extra_parents,), lambda e: coverage.key(coverage_axes, e[2]), limit
            ))
            special = ranked(compact_only)
            counts["address_frontier"] = len(special)
            rescue["compact"] = tuple(balanced_parents(
                (special,), lambda e: coverage.key(coverage_axes, e[2]), limit
            ))
        overflow = list(coverage.grouped_pool(speculative, max(limit, len(speculative)), portfolio))
        counts["speculative_shortlisted"] = len(overflow)
        extra = ranked(reuse_seeds)
        counts["reuse_frontier"] = len(extra)
        refill = ranked(refill_seeds)
        counts["refill_frontier"] = len(refill)
        split = ranked(independent)
        counts["independent_frontier"] = len(split)
        counts["recycle_frontier"] = sum(
            recycles_current_write(spec.copies, t.prefetch, spec.write_lead)
            for _, _, t, spec, _ in split
        )
        synthesis_seeds.extend(balanced_parents(
            (overflow, extra, refill, split), lambda parent: coverage.key(coverage_axes, parent[2]), limit
        ))
    serial -= counts["speculative_parents"]
    if synthesis_seeds is not None:
        chosen = list(coverage.grouped_pool(buckets, max(limit, len(buckets)), portfolio))
    else:
        chosen = list(coverage.round_robin(buckets, max(limit, len(buckets))))
    if range_seeds and len(chosen) > len(buckets):
        # Retain mandatory path/slot representatives first. Optional range
        # witnesses compete within the same budget, round-robin by stratum.
        prefix = len(buckets)
        witnesses = balanced_parents(
            ([r[1:] for r in range_seeds.values()],),
            lambda e: coverage.key(coverage_axes, e[2]), len(chosen),
        )
        chosen = list(dict.fromkeys([*chosen[:prefix], *witnesses, *chosen[prefix:]]))[:len(chosen)]
    for item in chosen:
        groups[coverage.key(coverage_axes, item[2])]["pool"] += 1
    counts["rejected_before_path_expansion"] = sum(
        reasons[k] for k in ("threads", "work_items", "VGPR_geometry")
    )
    counts["pruned_with_geometry"] = sum(g["structures"] for g in groups.values()) - counts["structures"]
    counts["rejected_after_path_expansion"] = counts["structures"] - serial
    counts["structures"] += counts["pruned_with_geometry"]
    counts["eligible_before_budget"] = serial
    counts["pool"] = len(chosen)
    for reason, number in reasons.items():
        trace.emit("pipeline_resources", reason, count=number, **examples[reason])
    return chosen, counts, reasons, examples, groups
