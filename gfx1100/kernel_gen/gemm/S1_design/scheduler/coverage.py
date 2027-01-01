"""Partition the search before applying any heuristic or evaluation budget."""

from itertools import product

from gemm_strategies import catalog_ranges, geometry


def resolve_axes(rules, requested=None, group_winners=False):
    axes = list(requested or ())
    if len(set(axes)) != len(axes) or set(axes) - {"waves_per_tg", "lds_buffers"}:
        raise ValueError("--coverage 含重复或未知字段")
    wave_search = any(
        r["mode"] == "peek-perf" or "waves_per_tg" in r or "wave_grid" in r
        for preset in rules.values()
        for r in catalog_ranges(preset)
    )
    if (wave_search or (group_winners and not axes)) and "waves_per_tg" not in axes:
        axes.insert(0, "waves_per_tg")
    return axes


def key(axes, tile):
    return tuple(tile.waves_m * tile.waves_n if axis == "waves_per_tg" else tile.lds_buffers for axis in axes)


def targets(rules, axes, dtype, filters):
    """Include empty requested groups, without crossing independent ranges."""
    groups = {}
    for preset in rules.values():
        for rule in catalog_ranges(preset):
            values = dict(rule)
            if "waves_per_tg" in axes and "waves_per_tg" not in rule:
                grids = rule.get("wave_grid")
                if grids is None:
                    grids = (grid for grid, _, _ in geometry(rule, dtype, filters))
                values["waves_per_tg"] = sorted({m * n for m, n in grids})
            for k in product(*(values[a] for a in axes)):
                groups[k] = dict(
                    axes=dict(zip(axes, k)),
                    geometries=0,
                    structures=0,
                    profile_missing=0,
                    eligible_before_budget=0,
                    pool=0,
                    attempts=0,
                    legal=0,
                    best=None,
                )
    return groups


def round_robin(buckets, limit):
    """Retain the best member of each path/slot family first, within each group."""

    def ordered(families):
        reps = sorted((max(heap) for heap in families.values()), reverse=True)
        items = sorted((item for heap in families.values() for item in heap), reverse=True)
        seen = set()
        for item in reps + items:
            identity = item[2:5]
            if identity not in seen:
                seen.add(identity)
                yield item[1:]

    queues = [ordered(families) for families in buckets.values()]
    while queues:
        active = []
        for queue in queues:
            item = next(queue, None)
            if item is not None:
                yield item
                limit -= 1
                if not limit:
                    return
                active.append(queue)
        queues = active


def summarize(groups, check_only=False):
    for g in groups.values():
        g["resource_rejected"] = g["structures"] - g["profile_missing"] - g["eligible_before_budget"]
        g["not_attempted_including_duplicates"] = g["eligible_before_budget"] - g["attempts"]
        if g["legal"]:
            status = "scored"
        elif not g["structures"]:
            status = "no_match"
        elif g["structures"] == g["profile_missing"]:
            status = "profile_missing"
        elif check_only:
            status = "profile_checked"
            g["resource_rejected"] = None
        elif not g["eligible_before_budget"]:
            status = "resource_rejected"
        elif g["attempts"]:
            status = "no_legal_in_pool"
        else:
            status = "budget"
        g["status"] = status
    return list(groups.values())


def description(group):
    axes = ", ".join(f"{k}={v}" for k, v in group["axes"].items())
    best = group["best"]
    winner = f"{best['symbol']} ({best['rate_Tops']:.3f})" if best else "—"
    return axes, winner


def table(groups, unit):
    if not groups:
        return []
    lines = [
        "### 搜索分组覆盖",
        "",
        f"|分组|结构数|缺参|资源淘汰|通过初筛|入池|尝试|合法|状态|组内最佳 ({unit})|",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for g in groups:
        axes, winner = description(g)
        counts = [
            g[k]
            for k in (
                "structures",
                "profile_missing",
                "resource_rejected",
                "eligible_before_budget",
                "pool",
                "attempts",
                "legal",
            )
        ]
        if g["status"] == "profile_checked":
            counts[2:] = [None] * 5
        values = "|".join("—" if n is None else f"{n:,}" for n in counts)
        lines.append(f"|{axes}|{values}|{g['status']}|{winner}|")
    return lines + [
        "",
        "初筛按组合计数，含重叠范围。组内最佳只比较本次合法评分，组间可能使用不同 M/N/K。",
        "",
    ]


def fair_prefix(queues, used, count):
    """Give each next slot to the least represented nonempty stratum."""
    from heapq import heappop, heappush

    heap = []
    for key, entries in queues.items():
        heappush(heap, (used.get(key, 0), key, iter(entries)))
    while heap and count > 0:
        prior, key, entries = heappop(heap)
        candidate = next(entries, None)
        if candidate is not None:
            yield candidate
            count -= 1
            heappush(heap, (prior + 1, key, entries))


def grouped_pool(pool, limit, portfolio):
    """Guarantee one parent per family, then balance coverage strata."""
    from itertools import islice

    parts = {}
    for key, families in pool.items():
        parts.setdefault(key[0] if portfolio else key, {})[key] = families
    queues = {k: round_robin(v, limit) for k, v in parts.items()}
    required = {k: len(v) for k, v in parts.items()}
    for k, count in required.items():
        yield from islice(queues[k], count)
    yield from fair_prefix(queues, required, limit - sum(required.values()))


def restrict_waves(rules, waves):
    """Project independent ranges without introducing any missing combinations."""
    out = {}
    for name, preset in rules.items():
        ranges = []
        for rule in catalog_ranges(preset):
            if waves not in rule.get("waves_per_tg", [waves]):
                continue
            entry = dict(rule, waves_per_tg=[waves])
            entry.pop("mode")
            ranges.append(entry)
        if ranges:
            out[name] = dict(mode=preset["mode"], ranges=ranges)
    return out
