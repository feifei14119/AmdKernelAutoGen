"""Expand geometric ranges into legal problems and tiles for the cost model."""

import json
import re
from itertools import chain, product
from math import ceil, gcd
from pathlib import Path

from design_trace import NULL_TRACE
from gemm_types import (
    BYTES,
    FRAGMENT_VGPRS,
    OP,
    Problem,
    Tile,
    divup,
    instruction_family,
    instruction_mnk,
)

CATALOG = Path(__file__).with_name("search_space") / "default.json"
MODES = ("fixed", "peek-perf")
REPEAT_AXES = ("repeat_m", "repeat_n", "repeat_k")


def integers(values, minimum):
    return (
        isinstance(values, list) and bool(values) and all(type(v) is int and v >= minimum for v in values)
    )


MULTI_AXES = ("waves_per_tg", "lds_buffers", "vgpr_buffers", "tiles_per_round", "prefetch_tiles")


def packed_repeats(limit):
    """Complete outer products with dedicated accumulators and no reloads.

    For disjoint intervals on either side, every interval on the other
    side crosses the same cut. Otherwise all intervals on one side overlap.
    The opposite fragment used by the last entrant must fit there too.
    """
    m, n, _ = instruction_mnk("fp16")
    cell = m * n // 32
    operand = FRAGMENT_VGPRS["fp16"]
    return [
        [i, j]
        for i in range(1, limit // cell + 1)
        for j in range(1, limit // (cell * i) + 1)
        if i * j * cell + (min(i, j) + 1) * operand <= limit
    ]


def load_strategies(path=CATALOG, *, overrides=None, dtype="fp16"):
    rules = json.loads(path.read_text())
    if not isinstance(rules, dict) or not rules:
        raise ValueError("策略字典需要至少一个命名策略")
    for name, preset in rules.items():
        if not isinstance(preset, dict):
            raise ValueError(f"无效的策略 {name}")
        # Freeze the expanded axis, not a reference to the current machine.
        # The ISA encodes v0..v255. Smaller profile limits, alignment and
        # all address/copy costs are applied in physical admission.
        ranges = preset.get("ranges", [])
        if not isinstance(ranges, list):
            raise ValueError("ranges 须为非空列表")
        for entry in [preset, *ranges]:
            if isinstance(entry, dict) and entry.get("wave_repeat") == "packed-fp16":
                if preset.get("mode") != "peek-perf":
                    raise ValueError("packed-fp16 requires peek-perf")
                if dtype == "fp16":
                    entry["wave_repeat"] = packed_repeats(1 << 8)
                else:
                    entry.pop("wave_repeat")
        for rule in catalog_ranges(preset):
            validate_rule(name, rule)
        if overrides:
            # Explicit CLI axes replace only their namesakes, including range-local lists.
            preset.update(overrides)
            for entry in preset.get("ranges", []):
                for key in overrides:
                    entry.pop(key, None)
            for rule in catalog_ranges(preset):
                validate_rule(name, rule)
        if preset.get("mode") == "peek-perf":
            # Freeze defaults inherited by an external dictionary in the plan.
            for entry in preset.get("ranges", [preset]):
                entry.update(missing_peak_axes({**preset, **entry}))
    return rules


def catalog_ranges(preset):
    """Share preset defaults across correlated parameter ranges without multiplying them."""
    if "ranges" not in preset:
        yield preset
        return
    ranges = preset["ranges"]
    if not isinstance(ranges, list) or not ranges:
        raise ValueError("ranges 须为非空列表")
    defaults = {k: v for k, v in preset.items() if k != "ranges"}
    for entry in ranges:
        if not isinstance(entry, dict) or "mode" in entry or "ranges" in entry:
            raise ValueError("范围须是对象，mode 只能在预设中定义")
        yield {**defaults, **entry}


def validate_rule(name, rule):
    fields = {
        "stagger",
        "prefetch_tiles",
        "mode",
        "lds_buffers",
        "bk",
        "one_wg",
        "wave_grid",
        "wave_repeat",
        "vgpr_buffers",
        "tiles_per_round",
        "layouts",
        "paddings",
    }
    if "fragment_depths" in rule:
        choices = rule["fragment_depths"]
        if not isinstance(choices, list) or not choices:
            raise ValueError(f"{name}.fragment_depths 须为非空列表")
        for choice in choices:
            if choice in ("uniform", "late_A", "late_B"):
                continue
            if (
                not isinstance(choice, dict)
                or set(choice) != {"A", "B"}
                or any(not integers(axis, 1) or max(axis) > 4 for axis in choice.values())
            ):
                raise ValueError(f"{name}.fragment_depths 需指定每片 1..4 的深度")
    fields.add("fragment_depths")
    fields.update(("paths", "copy_slots", "read_lead", "write_lead"))
    paths = rule.get("paths", ["AB", "A", "B", ""])
    if not isinstance(paths, list) or not paths or any(x not in ("AB", "A", "B", "") for x in paths):
        raise ValueError(f"{name}.paths 只能包含 AB、A、B 或空字符串")
    for axis in ("copy_slots", "read_lead", "write_lead"):
        if axis in rule and not integers(rule[axis], int(axis == "read_lead")):
            raise ValueError(f"{name}.{axis} 的槽数或提前量错误")
    fields.update(("waves_per_tg", "instructions"))
    if not name or name == "all" or not isinstance(rule, dict) or rule.keys() - fields:
        raise ValueError(f"无效的策略名或字段 {name} {sorted(rule.keys() - fields)}")
    mode = rule.get("mode")
    if mode not in MODES or (
        type(rule.get("one_wg", False)) is not bool or (rule.get("one_wg") and mode != "fixed")
    ):
        raise ValueError(f"{name} 的 mode 或 one_wg 无效")
    if not integers(rule.get("lds_buffers"), 0) or not integers(rule.get("prefetch_tiles"), 0):
        raise ValueError(f"{name} 的 lds_buffers、prefetch_tiles 须为非负整数列表")
    layouts, paddings = rule.get("layouts", ["rcr"]), rule.get("paddings", [[0, 0, 0]])
    if (
        not isinstance(layouts, list)
        or not layouts
        or not all(isinstance(v, str) and re.fullmatch("[rc]{3}", v) for v in layouts)
    ):
        raise ValueError(f"{name}.layouts 须为三位 r/c 布局列表")
    if (
        not isinstance(paddings, list)
        or not paddings
        or not all(integers(v, 0) and len(v) == 3 for v in paddings)
    ):
        raise ValueError(f"{name}.paddings 须为 A/B/C 非负整数三元组列表")
    if "stagger" in rule and not integers(rule["stagger"], 0):
        raise ValueError(f"{name}.stagger 须为非负整数列表")
    if mode == "fixed" and "instructions" in rule:
        raise ValueError(f"{name} 的指令倍数仅用于 peek-perf")
    if "instructions" in rule:
        families = rule["instructions"]
        if not isinstance(families, dict) or not families or families.keys() - {"wmma", "fma"}:
            raise ValueError(f"{name}.instructions 只支持 wmma 和 fma")
        for family, axes in families.items():
            if not isinstance(axes, dict) or axes.keys() - set(REPEAT_AXES):
                raise ValueError(f"{name}.instructions.{family} 只支持 repeat_m、repeat_n、repeat_k")
            for axis in REPEAT_AXES:
                if not integers(axes.get(axis), 1):
                    raise ValueError(f"{name}.instructions.{family}.{axis} 须为正整数列表")
        for field in ("bk", "wave_repeat"):
            if field in rule:
                raise ValueError(f"{name}.{field} 不能与 instructions 同时指定")
    for field in ("bk", "vgpr_buffers", "tiles_per_round", "waves_per_tg"):
        if field in rule and not integers(rule[field], 1):
            raise ValueError(f"{name}.{field} 须为正整数列表")
    if any(n > 1024 // 32 for n in rule.get("waves_per_tg", [])):
        raise ValueError(f"{name}.waves_per_tg 超出 wave32 的 1024 线程上限")
    for field in ("wave_grid", "wave_repeat"):
        if field in rule:
            pairs = rule[field]
            if (
                not isinstance(pairs, list)
                or not pairs
                or not all(integers(v, 1) and len(v) == 2 for v in pairs)
            ):
                raise ValueError(f"{name}.{field} 须为正整数对列表")


def missing_peak_axes(rule):
    defaults = json.loads(CATALOG.read_text())["peek-perf"]
    result = {}
    if not ("waves_per_tg" in rule or "wave_grid" in rule):
        result["waves_per_tg"] = defaults["waves_per_tg"]
    if not ("instructions" in rule or "wave_repeat" in rule or "bk" in rule):
        result["instructions"] = defaults["instructions"]
    return result


def peak_axes(rule, dtype, filters):
    """Resolve the configured axes before constructing any buffer combinations."""
    rule = {**missing_peak_axes(rule), **rule}
    if "wave_grid" in rule:
        groups = [
            (m, n)
            for m, n in rule["wave_grid"]
            if "waves_per_tg" not in rule or m * n in rule["waves_per_tg"]
        ]
    else:
        groups = [(m, w // m) for w in rule["waves_per_tg"] for m in range(1, w + 1) if w % m == 0]
    groups = [
        (m, n)
        for m, n in groups
        if filters.get("waves_per_tg", m * n) == m * n
        and filters.get("waves_m", m) == m
        and filters.get("waves_n", n) == n
    ]
    family = instruction_family(dtype)
    families = rule.get("instructions") or json.loads(CATALOG.read_text())["peek-perf"]["instructions"]
    if family not in families:
        raise ValueError(f"{dtype} 需要配置 instructions.{family}")
    axes = families[family]
    if "wave_repeat" in rule:
        repeats = [tuple(pair) for pair in rule["wave_repeat"]]
    else:
        repeats = product(axes["repeat_m"], axes["repeat_n"])
    unit_m, unit_n, unit_k = instruction_mnk(dtype)
    repeats = [
        (m, n)
        for m, n in repeats
        if filters.get("wave_m", m * unit_m) == m * unit_m
        and filters.get("wave_n", n * unit_n) == n * unit_n
    ]
    if "bk" in rule:
        widths = rule["bk"]
    else:
        widths = [k * unit_k for k in axes["repeat_k"]]
    widths = [k for k in widths if filters.get("tile_k", k) == k]
    return tuple(list(dict.fromkeys(axis)) for axis in (groups, repeats, widths))


def geometry(rule, dtype, filters):
    matrix = dtype != "fp32"
    if rule["mode"] == "peek-perf":
        yield from product(*peak_axes(rule, dtype, filters))
        return
    if rule.get("one_wg"):
        groups = [(m, n) for m, n in product((1, 2, 4, 6, 8), repeat=2) if 4 <= m * n <= 32]
        repeats = list(product(range(1, 5), repeat=2))
    else:
        groups = [(1, 1), (2, 1), (1, 2), (2, 2), (4, 1), (1, 4), (4, 2), (2, 4)]
        repeats = [(1, 1), (2, 1), (1, 2), (2, 2), (4, 2), (2, 4), (4, 4)]
    ordinary = not rule.get("one_wg")
    if ordinary:
        # Include the 48x48 reference wave and its rectangular neighbors.
        repeats += [(2, 3), (3, 2), (3, 3), (3, 4), (4, 3)]
        if "waves_per_tg" in rule or any(key in filters for key in ("waves_m", "waves_n", "waves_per_tg")):
            groups = [
                (m, n)
                for m in range(1, 33)
                for n in range(1, 32 // m + 1)
                if filters.get("waves_m", m) == m
                and filters.get("waves_n", n) == n
                and filters.get("waves_per_tg", m * n) == m * n
            ]
    default_bk = (16, 32) if matrix else (8, 16)
    for gm, gn in rule.get("wave_grid", groups):
        if "waves_per_tg" in rule and gm * gn not in rule["waves_per_tg"]:
            continue
        # An exact request can extend the default geometry in either axis.
        # Explicit catalog lists stay authoritative.
        pairs = rule.get("wave_repeat", repeats)
        if ordinary and "wave_repeat" not in rule:
            forced = []
            for axis, waves, unit in (("m", gm, 16 if matrix else 4), ("n", gn, 16 if matrix else 8)):
                extent = filters.get("wave_" + axis, filters.get("tile_" + axis, 0) // waves)
                forced.append(extent // unit)
            if any(forced):
                pairs = list(dict.fromkeys((forced[0] or m, forced[1] or n) for m, n in repeats))
        for repeat, bk in product(pairs, rule.get("bk", default_bk)):
            yield (gm, gn), repeat, bk


PEAK_CORELOOPS = 20


def candidates(
    rule,
    problem,
    ks,
    profile,
    *,
    mnk=None,
    dtype="fp16",
    layout=None,
    padding=None,
    filters=None,
    trace=NULL_TRACE,
    strategy=None,
):
    if problem is not None:
        layout, padding = problem.layout, problem.padding
    layouts = rule.get("layouts", [layout or "rcr"])
    paddings = rule.get("paddings", [padding or (0, 0, 0)])
    for order, pads in product(dict.fromkeys(layouts), dict.fromkeys(map(tuple, paddings))):
        if (layout is None or order == layout) and (padding is None or pads == tuple(padding)):
            yield from tile_candidates(
                rule,
                problem,
                ks,
                profile,
                mnk,
                dtype,
                order,
                pads,
                filters or {},
                trace=trace,
                strategy=strategy,
            )
        else:
            trace.skip("layout_padding_filter", strategy=strategy, layout=order, padding=list(pads))


def pipeline_ranges(rule, profile, locked, probes):
    """Sparse neighbors of the built-in FP16 grid, frozen as ordinary ranges.

    Only the extra effort is bounded here. The original grid is preserved
    and physical admission always rechecks the actual tile and both operands.
    """
    if not probes:
        return rule
    ranges = [{}]
    m, n, k = instruction_mnk("fp16")
    elem = BYTES["fp16"]
    frag = FRAGMENT_VGPRS["fp16"]
    opcode = OP["fp16"]
    latency = profile.get("chase_cycles", {}).get(profile.get("cache_scenario", "dram").upper())
    line = profile.get("line_bytes")
    vgpr = profile.get("vgpr_limit")
    lds = profile.get("lds_per_block")
    if not all((latency, line, vgpr, lds)):
        # Scope reports missing calibrations. Never infer missing limits.
        return rule
    # One output cell, one opposite fragment and at least one copy pack
    # bound the largest possible ring, even for streamed allocations.
    free = vgpr - m * n // 32 - frag
    width = min(rule["bk"])
    unroll_seed = min(rule["tiles_per_round"])

    def overlap_seed(axis):
        # Smallest allocation allowing current/next overlap. Respect
        # explicit single-buffer and direct-only experiments as well.
        return min((s for s in rule[axis] if s > 1), default=max(rule[axis]))

    staged = overlap_seed("lds_buffers")
    seed = dict(
        bk=[width], tiles_per_round=[unroll_seed], stagger=[min(rule["stagger"])],
        vgpr_buffers=[overlap_seed("vgpr_buffers")],
        lds_buffers=[0] + ([staged] if staged else []),
        prefetch_tiles=[0] + ([staged - 1] if staged else []),
    )
    for waves in rule["waves_per_tg"]:
        period = profile.get("wmma_tg_cycles", {}).get(str(waves), {}).get(opcode)
        if not period:
            single = profile.get("math_wave_cycles", {}).get(opcode)
            simds = profile.get("simds_per_wgp")
            if not single or not simds:
                continue
            period = single * divup(waves, simds)
        # Optimistic one-cell timing only sets a search horizon. Large
        # repeats and bank pressure are charged by the normal shortlist.
        horizon = ceil(latency / period)
        steps = PEAK_CORELOOPS * unroll_seed
        slots = lds // (min(m, n) * width * elem)
        stride = line // gcd(line, width * elem)
        # Prefer whole-line moves. Skip existing catalog values without
        # spending a proposal, then visit offsets inside a line.
        offsets = chain(range(stride, steps, stride), (j for j in range(1, steps) if j % stride))
        stagger = (j for j in offsets if j not in rule["stagger"])

        def add(axis, value, **neighbors):
            if axis in locked or value in rule[axis]:
                return
            axes = {**seed, **neighbors, axis: [value]}
            ranges.append(dict(waves_per_tg=[waves], **{
                key: vals for key, vals in axes.items() if key not in locked
            }))

        for i in range(1, min(probes, horizon) + 1):
            bk = max(rule["bk"]) + i * k
            if bk // k <= horizon:
                add("bk", bk)
            unroll = max(rule["tiles_per_round"]) + i
            if unroll * width <= horizon * k:
                add("tiles_per_round", unroll)
            if offset := next(stagger, None):
                add("stagger", offset)
            banks = max(rule["vgpr_buffers"]) + i
            if banks <= min(free // frag, horizon + 1):
                add("vgpr_buffers", banks)
            count = max(rule["lds_buffers"]) + i
            if count <= min(slots, steps, horizon + 1):
                add("lds_buffers", count, prefetch_tiles=[count - 1])
            depth = max(rule["prefetch_tiles"]) + i
            if staged and depth <= min(steps - 1, free // 4 + max(staged - 1, 1), divup(horizon * k, width)):
                add("prefetch_tiles", depth, lds_buffers=[staged])
    return dict(rule, ranges=ranges) if len(ranges) > 1 else rule


def buffer_options(rule, filters):
    sizes = rule.get("tiles_per_round", [filters.get("tiles_per_round", 1)])
    for slots, panels, depth in product(rule["lds_buffers"], sizes, rule["prefetch_tiles"]):
        if (slots or not depth) and (depth or slots <= 1):
            yield slots, panels, depth


def tile_candidates(
    rule, problem, ks, profile, mnk, dtype, layout, padding, filters, trace=NULL_TRACE, strategy=None
):
    """Yield (problem, tile). Derived modes invert the tile on a 6 x 8 TG grid."""
    derived = rule["mode"] != "fixed"
    dtype = dtype if derived else problem.dtype
    context = dict(strategy=strategy, dtype=dtype)

    def skip(reason, **fields):
        row = dict(context)
        row.update(fields)
        trace.skip(reason, **row)

    expected = OP[dtype].split()[0]
    if filters.get("instruction", expected) != expected:
        skip("instruction_filter", requested=filters.get("instruction"), expected=expected)
        return
    elem = BYTES[dtype]
    unit_m, unit_n, unit_k = instruction_mnk(dtype)
    for (wm, wn), (rm, rn), tile_k in geometry(rule, dtype, filters):
        context.update(wave_grid=[wm, wn], wave_repeat=[rm, rn], bk=tile_k)
        if tile_k % unit_k or (tile_k * elem % 16):
            skip("tile_k_alignment")
            continue
        wave_m, wave_n = unit_m * rm, unit_n * rn
        bm, bn = wm * wave_m, wn * wave_n
        context.update(tile_m=bm, tile_n=bn, waves_per_tg=wm * wn, tile_k=tile_k)
        geometry_values = dict(
            tile_m=bm,
            tile_n=bn,
            tile_k=tile_k,
            waves_per_tg=wm * wn,
            waves_m=wm,
            waves_n=wn,
            wave_m=wave_m,
            wave_n=wave_n,
        )
        if any(filters.get(key, value) != value for key, value in geometry_values.items()):
            skip("geometry_filter", **geometry_values)
            continue
        for slots, panels, depth in buffer_options(rule, filters):
            k = PEAK_CORELOOPS * tile_k * panels if derived else problem.k
            context.update(lds_buffers=slots, tiles_per_round=panels, prefetch_tiles=depth, k=k)
            if ks and k not in ks:
                skip("k_filter", bk=tile_k, tiles_per_round=panels, k=k, allowed=list(ks))
                continue
            p = Problem(6 * bm, 8 * bn, k, dtype, layout, padding) if derived else problem
            context.update(m=p.m, n=p.n, k=k)
            if mnk and tuple(mnk) != (p.m, p.n, k):
                skip("mnk_filter", m=p.m, n=p.n, k=k, required=list(mnk))
                continue
            if derived and (max(p.m, p.n, k, *p.ld) > 2**31 - 1 or p.allocation_bytes > 2**63 - 1):
                skip("derived_overflow", m=p.m, n=p.n, k=k)
                continue
            steps = divup(k, tile_k)
            policy = dict(
                lds_buffers=slots,
                tiles_per_round=panels,
                prefetch_tiles=depth,
                data_path="lds" if slots else "direct",
            )
            if any(filters.get(key, value) != value for key, value in policy.items()):
                skip("policy_filter", **policy)
                continue
            if panels > steps or depth > max(1, steps - 1):
                skip("prefetch_span", tiles_per_round=panels, prefetch_tiles=depth, steps=steps)
                continue
            line = profile.get("line_bytes", 128)  # enumeration only, Scope blocks scoring without it
            stride = line // gcd(tile_k * elem, line)
            default_stagger = stride if k % tile_k == 0 and stride < steps else 0
            staggers = rule.get("stagger", [filters.get("stagger", default_stagger)])
            pads = (0,)
            orders = (False,) if derived or rule.get("one_wg") else (False, True)
            slices = tile_k // unit_k
            default_sets = 2 if derived else slices
            options = rule.get("vgpr_buffers", [filters.get("vgpr_buffers", default_sets)])
            for stagger, pad, m_fast, sets in product(staggers, pads, orders, options):
                context.update(stagger=stagger)
                if (
                    stagger >= steps
                    or (stagger and k % tile_k)
                    or filters.get("stagger", stagger) != stagger
                ):
                    skip("stagger_span", steps=steps)
                    continue
                context.update(lds_pad=pad, m_fast=m_fast, vgpr_buffers=sets)
                if filters.get("vgpr_buffers", sets) != sets:
                    skip("vgpr_buffers_filter", vgpr_buffers=sets, required=filters.get("vgpr_buffers"))
                    continue
                if m_fast and min(divup(p.m, bm), divup(p.n, bn)) == 1:
                    skip("m_fast", m_fast=m_fast, tile_m=bm, tile_n=bn)
                    continue
                yield (
                    p,
                    Tile(
                        wm,
                        wn,
                        rm,
                        rn,
                        tile_k,
                        bool(slots),
                        pad,
                        m_fast,
                        depth,
                        stagger,
                        slots,
                        panels,
                        sets,
                    ),
                )


def kernel_name(problem, tile, model, profile, pre_shuffle=None):
    groups = min(divup(model["grid"], profile["wgp"]), model["resident_blocks_per_wgp_est"])
    wm, wn = model["wave_mn"]
    return (
        f"gemm_{problem.dtype}_{groups}tg_{model['waves']}wv_"
        f"{wm}Mx{tile.waves_m}_{wn}Nx{tile.waves_n}_{tile.bk}K_{tile.lds_buffers}buff"
        + (f"_pack{pre_shuffle}{tile.bk}" if pre_shuffle else "")
    )
