"""Relaxed transport bounds for a packed, complete FP16 RCR product.

This is a post-search diagnostic. It only returns rates and counts, never
proposals. The enumeration ignores the selected geometry and graph ordering.
"""

from functools import lru_cache
from itertools import product
from math import inf

from gemm_types import divup, FRAGMENT_VGPRS, instruction_mnk
from gemm_ops import OperationContext
from operand_profile import placement, store_period, GLOBAL_POLICY, global_bases


@lru_cache(128)
def envelopes(
    waves,
    limit,
    gap,
    first,
    direct,
    write_ready,
    read_cost,
    write_cost,
    *,
    pooled_read=None,
    continuous=False,
    compact=False,
    scalar=False,
):
    """Relax launch, barriers, shared memory capacity, banks and cache traffic.

    A side has at least one slot per live input fragment. A direct side
    can use the shallowest bank for its entire side in this relaxation.
    Extra banks for other fragments can only increase storage. A staged
    side pays for each physically reserved copy. In the shared relaxation
    a single staged side can reuse slots between distinct fragments.
    """
    im, inn, ik = instruction_mnk("fp16")
    width = FRAGMENT_VGPRS["fp16"]
    lanes = 32 * waves
    upper = limit // width
    best = {}
    checked = {}

    @lru_cache(None)
    def side(repeat, extent, slices):
        result = []
        # Every directly loaded fragment has its own address vector.
        for depth in range(1, upper + 1):
            registers = repeat * (width * depth + 1)
            if registers > limit:
                break
            result.append((False, registers, 0.0, direct / depth))
        chunks = slices * ik // 8
        staged = divup(extent * chunks, lanes)
        for copies in range(1, upper * 2 + 1):
            registers = (
                repeat * width
                + chunks
                + staged * (4 * copies)
                + (global_bases(extent, chunks, lanes) if scalar else staged)
                + (min(staged, store_period(chunks, lanes)) if compact else staged)
            )
            if registers > limit:
                break
            # One direct-to-copy request and one LDS write must finish
            # before a reused copy slot can receive another request.
            service = repeat * read_cost + extent * ik * 2 * write_cost
            result.append(
                (True, registers, service, (first + write_ready) / (copies * slices))
            )
        return result

    # Every output consumes dedicated accumulators. Each staged side
    # needs at least two address vectors per K instruction slice. Pure
    # direct values are independent of the number of slices.
    for wm in range(1, waves + 1):
        if waves % wm:
            continue
        wn = waves // wm
        for m, n in product(range(1, upper + 1), repeat=2):
            acc = m * n * im * inn // 32
            # With no reloads, two disjoint intervals force all opposite
            # intervals to span the cut. Only one side can shrink.
            minimum = m + n if pooled_read is None else min(m, n) + 1
            remaining = limit - acc - minimum * width
            if remaining < 0:
                continue
            for slices in range(1, max(1, remaining // (ik // 8)) + 1):
                left = side(m, m * im * wm, slices)
                right = side(n, n * inn * wn, slices)
                for (a, ra, sa, la), (b, rb, sb, lb) in product(left, right):
                    if slices > 1 and not a and not b:
                        continue
                    excess = acc + ra + rb - limit
                    reuse = 0.0
                    if excess > 0:
                        if pooled_read is None:
                            continue
                        # For a fixed deficit the largest eligible side
                        # minimizes count/(count-saved). Each read occupies
                        # one slot until ready, even when math is free.
                        count = max(m if a else 0, n if b else 0)
                        saved = divup(excess, width)
                        if saved >= count:
                            continue
                        # With only one shared slot, all math consumes
                        # its current owner. Switching to a new owner
                        # imposes at least a read latency between issues.
                        # No other instructions on the math lane can fill it.
                        if continuous and count - saved == 1 and pooled_read > gap:
                            continue
                        reuse = pooled_read * count / (count - saved)
                    path = ("A" if a else "") + ("B" if b else "")
                    pressure = max(sa + sb, la, lb, reuse) / (gap * m * n)
                    checked[path] = checked.get(path, 0) + 1
                    best[path] = min(best.get(path, inf), pressure)
    return {
        path: dict(pressure=value, relaxed_cases=checked[path])
        for path, value in best.items()
    }


def diagnose(ir, problem, hw, *, shared=False):
    layout = ir.get("resources", {}).get("operand_layout")
    if (
        not layout
        or (ir.get("fragment_pools") and not shared)
        or "rings" not in ir
        or problem.dtype != "fp16"
        or problem.layout != "rcr"
        or ir["lds_pad"]
        or hw["wave"] != 32
        or any(problem.padding)
        or any(
            extent % block
            for extent, block in zip(
                (problem.m, problem.n, problem.k), ir["block_mnk"], strict=True
            )
        )
        or any(
            step.get("access", {}).get("width_B") != 16
            for step in ir["phases"]["coreloop"]
            if step["op"] in ("global_load", "ds_read", "ds_write")
        )
        or placement(ir, hw) != layout
    ):
        return None
    if not all(k in hw.get("lds_completion_cycles", {}) for k in ("read16", "write16")):
        return None
    ctx = OperationContext(ir, problem, hw)
    if not all(
        k in ctx.lds_issue or hw.get("lds_stream_GBs", {}).get(k)
        for k in ("read16", "write16")
    ):
        return None

    def service(op, scope, amount):
        step = dict(
            op=op,
            access=dict(scope=scope, width_B=16, bank_factor=1, payload_B=amount),
            usage=dict(vgpr_write_max=8, vgpr_read_max=4),
        )
        return ctx.timing(step)

    read = service("ds_read", "wave", 32 * 8 * 4)
    write = service("ds_write", "tg", 16 * 32 * ir["waves_per_tg"])
    first = hw["chase_cycles"][hw.get("cache_scenario", "dram").upper()]
    # The lowerer emits one packed pair per lane for direct FP16.
    args = (
        ir["waves_per_tg"],
        hw["vgpr_limit"],
        layout["cycles"],
        first,
        first + 2 * ctx.slots - 1,
        write.latency,
        dict(read.services)["LDS"] * read.count,
        dict(write.services)["LDS"] * write.count / (16 * 32 * ir["waves_per_tg"]),
    )
    read_span = max(read.latency + read.count - 1, read.count) if shared else None
    from operand_profile import STORE_POLICY

    compact = hw.get("store_addressing") == STORE_POLICY
    scalar = hw.get("global_addressing") == GLOBAL_POLICY
    bounds = envelopes(*args, pooled_read=read_span, compact=compact, scalar=scalar)
    if not bounds:
        return None
    result = dict(
        paths=bounds,
        minimum=min(v["pressure"] for v in bounds.values()),
        waves=ir["waves_per_tg"],
        gap=layout["cycles"],
        register_limit=hw["vgpr_limit"],
        assumptions="one-staged-pool-packed-fp16-rcr-v1"
        if shared
        else "dedicated-packed-fp16-rcr-v1",
    )

    if shared:
        continuous = envelopes(
            *args,
            pooled_read=read_span,
            continuous=True,
            compact=compact,
            scalar=scalar,
        )
        if continuous:
            result["continuous_math"] = dict(
                minimum=min(v["pressure"] for v in continuous.values()),
                paths=continuous,
                min_read_span=read_span,
            )
            # A different question from nominal transport pressure: can
            # GL2 feed a saturated product even without local sharing?
            line = hw.get("line_bytes")
            if line and problem.k * 2 >= line and hw.get("gl2_read_GBs"):
                from .panel_floor import independent_floor

                cost = hw["wgp"] * hw["clock_MHz"] / (1000 * hw["gl2_read_GBs"])
                panel = independent_floor(
                    ir["waves_per_tg"],
                    hw["vgpr_limit"],
                    layout["cycles"],
                    first + 2 * ctx.slots - 1,
                    read_span,
                    line,
                    cost,
                    compact,
                    scalar,
                )
                if panel:
                    result["continuous_math"]["separate_both_gl2"] = panel
                    held = independent_floor(
                        ir["waves_per_tg"],
                        hw["vgpr_limit"],
                        layout["cycles"],
                        first + 2 * ctx.slots - 1 + layout["cycles"],
                        read_span + layout["cycles"],
                        line,
                        cost,
                        compact,
                        scalar,
                    )
                    if held:
                        result["continuous_math"]["full_group_gl2"] = held
    return result
