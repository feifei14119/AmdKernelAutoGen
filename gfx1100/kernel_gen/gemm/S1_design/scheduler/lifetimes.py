"""Exact periodic fragment and copy-slot intervals on a reference macro order."""

from .pools import decode
from collections import defaultdict
from gemm_types import FRAGMENT_VGPRS


def analyze(ir, limit):
    core = ir["phases"]["coreloop"]
    period = len(core)
    batch = ir["tiles_per_round"]
    slices = ir["block_mnk"][2] // ir["sub_k"]
    rm, rn = ir["wave_repeat_mn"]
    widths = ir["vgpr_thread_groups"][0]["vgpr_per_slot"]
    unit = FRAGMENT_VGPRS[ir["problem"]["dtype"]]
    defs, uses = {}, defaultdict(list)
    for pos, s in enumerate(core):
        _, q, sub = s["id"]
        side = s.get("operand")
        if s["op"] in ("global_load", "ds_write") and s["access_scope"] == "tg":
            key = ("copy", side, 0, q % batch)
            at = pos - (q // batch) * period
            if s["op"] == "ds_write":
                uses[key].append(at)
                continue
            if key in defs:
                raise ValueError("duplicate copy definition")
            defs[key] = (
                at,
                ir.get("rings", {}).get(side, {}).get("copy", ir["copy_slots"]),
                widths["Vcopy_" + side],
            )
        elif s["op"] in ("global_load", "ds_read"):
            index = q * slices + sub
            turns, slot = divmod(index, batch * slices)
            fragments = (
                [s["fragment"]] if "fragment" in s else range(rm if side == "A" else rn)
            )
            for j in fragments:
                key = ("fragment", side, j, slot)
                depth = (
                    ir["fragment_depths"][side][j]
                    if "fragment_depths" in ir
                    else ir["fragment_sets"]
                )
                if key in defs:
                    raise ValueError("duplicate fragment definition")
                defs[key] = (pos - turns * period, depth, unit)
        elif "acc_range" in s:
            turns, slot = divmod(q * slices + sub, batch * slices)
            cells = s.get("acc_indices", range(*s["acc_range"]))
            for side, indices in (
                ("A", {i // rn for i in cells}),
                ("B", {i % rn for i in cells}),
            ):
                for j in indices:
                    uses["fragment", side, j, slot].append(pos - turns * period)
    if not defs or defs.keys() != uses.keys():
        raise ValueError("incomplete periodic VGPR definitions")
    live = [widths["V_D"]] * period

    pools = decode(ir.get("fragment_pools", ()))
    intervals = []
    for key, (start, depth, width) in defs.items():
        kind, side, j, slot = key
        span = batch if kind == "copy" else batch * slices
        next_at, next_index = (
            pools[side].neighbor(slot, j, 1)
            if kind == "fragment" and side in pools
            else (slot + depth, j)
        )
        turns, next_slot = divmod(next_at, span)
        overwrite = defs[kind, side, next_index, next_slot][0] + turns * period
        first, last = min(uses[key]), max(uses[key])
        if not start < first <= last < overwrite:
            raise ValueError(
                f"periodic VGPR reuse conflict {key} {start, first, last, overwrite}"
            )
        rounds, rem = divmod(last - start + 1, period)
        for pos in range(period):
            live[pos] += width * (rounds + int((pos - start) % period < rem))
        intervals.append(
            dict(
                kind=kind,
                side=side,
                fragment=j,
                slot=slot,
                depth=depth,
                width=width,
                definition=start,
                first=first,
                last=last,
                overwrite=overwrite,
            )
        )
    resources = ir["resources"]
    capacity = resources["vgpr_slot_allocation"]
    if max(live) > capacity:
        raise ValueError("periodic live peak exceeds allocated data slots")
    free = limit - resources["vgpr_est"]
    tight = sum(x["width"] for x in intervals if x["overwrite"] == x["last"] + 1)
    total = sum(x["width"] for x in intervals)
    return dict(
        period=period,
        intervals=intervals,
        peak=max(live),
        live=live,
        headroom=free,
        spare_fragments=free // unit,
        immediate_reuse_fraction=tight / total,
        min_lead=min(x["first"] - x["definition"] for x in intervals),
        min_gap=min(x["overwrite"] - x["last"] for x in intervals),
        average_live=sum(live) / period,
    )


def priority(evidence):
    return (
        evidence["immediate_reuse_fraction"],
        -evidence["spare_fragments"],
        evidence["average_live"],
    )
