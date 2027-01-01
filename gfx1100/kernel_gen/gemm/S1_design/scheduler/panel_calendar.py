"""Alternative service groups for complete, evenly packed panel transfers.

Split into equal groups of integral full-TG packs. Packs need not be K-contiguous.
The publication fence and physical storage lifetime still span the panel.
"""

from dataclasses import replace
from math import gcd
from operand_profile import stride_steps

POLICIES = {
    f"{mode}-{target}-v1": (mode, operations)
    for mode in ("whole-pack", "bounded-factor", "single-pack")
    for target, operations in (
        ("writes", ("ds_write",)),
        ("transfers", ("ds_write", "global_load")),
    )
}


def parts_for(mode, count, slices):
    if mode == "whole-pack":
        return gcd(count, slices)
    if mode == "bounded-factor":
        return next(i for i in range(min(count, slices), 0, -1) if count % i == 0)
    if mode == "single-pack":
        return count
    raise ValueError("unknown panel partition")


def expand(ir, group, slots, policy):
    if not isinstance(policy, str) or policy not in POLICIES:
        raise ValueError("unknown panel service decomposition")
    mode, eligible = POLICIES[policy]
    sizes = {}
    layout = ir.get("resources", {}).get("operand_layout", {})
    for step in ir["phases"]["coreloop"]:
        if step["op"] not in eligible:
            continue
        access = step["access"]
        if access["scope"] != "tg":
            continue
        payload = access["payload_B"]
        pack = 32 * ir["waves_per_tg"] * access["width_B"]
        slices, tail = divmod(access["k_elements"], ir["sub_k"])
        if tail or slices < 2 or payload <= 0 or payload % pack:
            continue
        count = payload // pack
        parts = parts_for(mode, count, slices)
        if parts > 1:
            period = 0
            if step["op"] == "global_load" and step.get("operand") in layout.get(
                "global_periods", {}
            ):
                period = layout["global_periods"][step["operand"]]
            sizes[tuple(step["id"])] = count * slots, parts, period
    unit = ir["tiles_per_round"]
    split = {}
    for x in group:
        if x.key not in sizes or x.op not in eligible:
            continue
        count, parts, period = sizes[x.key]
        extra = 2 * slots * stride_steps(period, 0, count // slots) if period else 0
        if x.count != count or x.span != count + extra:
            continue
        tag, q, sub = x.key
        split[tag, q % unit, sub] = [tag] + [f"{tag}#{i}" for i in range(1, parts)]
    if not split:
        return None

    def names(tag, q, sub):
        return split.get((tag, q % unit, sub), (tag,))

    result = []
    for x in group:
        after = {
            (part, q, sub): release
            for (tag, q, sub), release in x.after.items()
            for part in names(tag, q, sub)
        }
        parts = names(*x.key)
        if len(parts) == 1:
            result.append(replace(x, after=after))
            continue
        _, q, sub = x.key
        count = x.count // len(parts)
        period = sizes[x.key][2]
        base = {channel: work / len(parts) for channel, work in x.costs.items()}
        # Node.reuse holds the single-operation latency. The last pack in
        # each group must finish before any downstream wait can retire.
        for i, part in enumerate(parts):
            span = count
            delay = 0
            costs = base.copy()
            if period:
                lo = i * count // slots
                hi = lo + count // slots
                span += 2 * slots * stride_steps(period, lo, hi)
                delay = 2 * slots if lo and lo % period == 0 else 0
                costs["发射"] = span
            ready = max(
                span - 1 + x.reuse,
                span,
                *(v + delay for k, v in costs.items() if k != "发射"),
            )
            deps = after.copy()
            if i:
                deps[parts[i - 1], q, sub] = True
            result.append(
                replace(
                    x,
                    key=(part, q, sub),
                    count=count,
                    span=span,
                    request_delay=delay,
                    ready=ready,
                    costs=costs,
                    after=deps,
                )
            )
    return result
