"""Cost Product controls on every core, materialize a bounded set of matched comparisons."""

from collections import Counter

from gemm_pipeline import lds_writeback
from gemm_types import divup


def _original_space(ir, hw, controls, distance):
    """Uncalibrated exchange and fetch penalties remain unknown, not zero."""
    res = ir["resources"]
    data = ir["phases"]["epilogue"][0]["access"]["payload_B"]
    direct = controls["output"]["direct_width_B"]
    input_bytes = res.get("input_lds_B", res["lds_bytes"])
    granule = hw["lds_granule"]
    base = divup(input_bytes, granule) * granule
    lanes = ir["waves_per_tg"] * 32
    routes = [dict(route="direct", width_B=direct, stores_per_wave=data//(lanes*direct),
                   additional_lds_B=0, transfer_B=0, lds_allocated_B=base)]
    rejected = {}
    for width in controls["output"]["lds_widths_B"]:
        try:
            wb = lds_writeback(ir, width)
        except ValueError as exc:
            rejected[str(width)] = str(exc)
            continue
        size = divup(max(input_bytes, wb["scratch_B"]), granule) * granule
        if size > min(hw["lds_per_block"], hw["lds_per_wgp"]):
            rejected[str(width)] = "LDS 容量不足"
            continue
        vectors = data // (lanes * width)
        routes.append(dict(route="lds", width_B=width, stores_per_wave=vectors,
                           ds_writes_per_wave=data//(lanes*4), ds_reads_per_wave=vectors,
                           additional_lds_B=size-base, transfer_B=2*data, lds_allocated_B=size,
                           resident_limit=hw["lds_per_wgp"]//size))
    distances = [distance] if distance is not None else [None, *controls["inst_prefetch_distance"]]
    return dict(outputs=routes, rejected_lds_widths=rejected, distances=distances,
                alternatives=len(routes)*len(distances))


def plan_n16(ir, hw, n_permutation, ring_slots):
    """Freeze a legal ring before resource accounting. Serial is a control."""
    from .writeback_cost import estimator
    rm, rn = ir["wave_repeat_mn"]
    total = rm * rn
    # Input panels are dead at the TG barrier. C owns the entire hardware budget.
    budget = min(hw["lds_per_block"], hw["lds_per_wgp"])
    budget -= budget % hw["lds_granule"]
    stride = lds_writeback(ir, 16, 1, "compact", n_permutation)["scratch_B"]
    limit = budget // stride
    estimate = estimator(dict(ir, writeback=dict(n_permutation=n_permutation)), hw)
    choices = []
    for capacity in range(1, min(total, limit) + 1):
        for slots in [0, *ring_slots]:
            if slots and (capacity % slots or capacity // slots == total):
                continue
            cycles = estimate(16, capacity, "compact", slots)["estimate"]
            choices.append(dict(capacity=capacity, slots=slots, cycles=cycles))
    eligible = [x for x in choices if x["slots"] or total == 1]
    if not eligible:
        raise ValueError("没有满足 LDS 容量的写回流水")
    best = min(eligible, key=lambda x: (x["cycles"], x["capacity"]))
    ir["writeback"] = lds_writeback(ir, 16, best["capacity"], "compact",
                                    n_permutation, best["slots"] or None, core_entry=True)
    return choices


def space(ir, hw, controls, distance, launch=None):
    """Enumerate legal physical stripes. Only geometry-level estimates are cached."""
    from scheduler.writeback_cost import estimator, separated
    if "layouts" not in controls["output"]:
        return _original_space(ir, hw, controls, distance)
    estimate = estimator(ir, hw)
    rm, rn = ir["wave_repeat_mn"]
    total = rm*rn
    waves = ir["waves_per_tg"]
    res = ir["resources"]
    granule = hw["lds_granule"]
    base = divup(res.get("input_lds_B", res["lds_bytes"]), granule)*granule
    budget = min(hw["lds_per_block"], hw["lds_per_wgp"])
    routes = []
    rejected = {}

    def add(width, group=0, layout="direct", size=base):
        cost = estimate(width, group, layout)
        stores = total*32//width
        item = dict(route="lds" if group else "direct", width_B=width, layout=layout,
                    fragments_per_pass=group, stores_per_wave=stores,
                    additional_lds_B=size-base, transfer_B=2048*total*waves if group else 0,
                    lds_allocated_B=size,
                    prediction={k:cost[k] for k in ("lower", "estimate", "upper", "certified")})
        if group:
            item.update(ds_writes_per_wave=8*total, ds_reads_per_wave=stores,
                        resident_limit=hw["lds_per_wgp"]//size,
                        granularity="single" if group == 1 else "whole" if group == total else "stripe",
                        passes=divup(total, group))
        if group and "store_ring_slots" in controls["output"]:
            # Compare schedules within this physical allocation.
            plans = []
            for slots in controls["output"]["store_ring_slots"]:
                if group % slots or group//slots == total:
                    continue
                batch = group//slots
                n = divup(total, batch)
                projected = estimate(width, group, layout, slots)
                plans.append(dict(slots=slots, batch=batch, stripes=n, tail=total-(n-1)*batch,
                                  fill=2, steady=n-2, drain=2, estimate=projected["estimate"]))
            if plans:
                item["store_pipelines"] = plans
                item["design_cycles"] = min(cost["estimate"], *(p["estimate"] for p in plans))
        if ring := ir.get("writeback", {}).get("pipeline"):
            item["selected_slots"] = ring["slots"]
            item["design_cycles"] = estimate(width, group, layout, ring["slots"])["estimate"]
        if launch is not None:
            phases = launch["phase_cycles"]
            prefix = phases["prologue"] + phases["coreloop"] + phases["drain"] - phases["overlap"]
            per_wgp = divup(ir["grid"], hw["wgp"])
            cap = min(res["resident_blocks_per_wgp_est"], item.get("resident_limit", float("inf")))
            item["kernel_cycles"] = max((prefix + item.get("design_cycles", cost["estimate"]))*max(1, per_wgp/cap),
                                        launch["volume_floor_cycles"])
        routes.append(item)

    if wb := ir.get("writeback"):
        if wb.get("n_permutation"):
            size = max(base, divup(wb["scratch_B"], granule)*granule)
            add(wb["width_B"], wb["fragments_per_pass"], wb["layout"], size)
            routes[0].update(ds_writes_per_wave=2*total, excluded=False, n_permutation=16)
            return dict(outputs=routes, rejected_lds_widths={}, distances=[distance], alternatives=1, excluded=0)
    add(controls["output"]["direct_width_B"])
    for width in controls["output"]["lds_widths_B"]:
        for layout in controls["output"]["layouts"]:
            key = f"{layout}/{width}"
            try:
                slot = lds_writeback(ir, width, 1, layout)["fragment_stride_B"]
            except ValueError as exc:
                rejected[key] = str(exc)
                continue
            for group in range(1, total+1):
                size = max(base, divup(slot*group*waves, granule)*granule)
                if size > budget:
                    rejected[key] = f"从 {group} 片段起超出 LDS 预算 {budget} B"
                    break
                add(width, group, layout, size)
    for route in routes:
        # Only comparable allocation states permit a local exclusion. Never
        # extrapolate a faster isolated exchange to a change of residency.
        route["excluded"] = separated(route["prediction"], (
            r["prediction"] for r in routes if r["lds_allocated_B"] == route["lds_allocated_B"]
        ))
    distances = [distance] if distance is not None else [None, *controls["inst_prefetch_distance"]]
    return dict(outputs=routes, rejected_lds_widths=rejected, distances=distances,
                alternatives=len(routes)*len(distances),
                excluded=sum(r["excluded"] for r in routes)*len(distances))


def handoff(bases, materialize):
    """One change per edge. Spread comparisons across tied cores without a cross product."""
    selected = list(bases)
    usage = Counter()
    panels = {}
    seen = {}
    axes = ("width_B", "layout", "fragments_per_pass")

    def key(route):
        return (route.get("kernel_cycles", route.get("design_cycles", route["prediction"]["estimate"])),
                route["prediction"]["estimate"], route["additional_lds_B"])

    def keep(base, route, parent=None, axis="output"):
        if route["route"] == "direct":
            return base
        identity = (base["id"], *(route[k] for k in axes))
        if identity not in seen:
            parent = parent or base
            child = materialize(parent, route, base.get("inst_prefetch_distance"))
            selected.append(child)
            panel = dict(axis=axis, parent=parent["id"])
            if axis in axes:
                panel["previous"] = parent["writeback"][axis]
            panels[child["id"]] = panel
            usage[base["id"]] += 1
            seen[identity] = child
        return seen[identity]

    anchors = []
    for base in bases:
        legal = [r for r in base["product_space"]["outputs"] if not r["excluded"]]
        keep(base, min(legal, key=key))
        variants = [r for r in legal if r["route"] == "lds"]
        for route in variants:
            # Maximize independent axis coverage, then prefer a low-cost
            # anchor. A short final stripe is allowed and costed explicitly.
            peers = {}
            for axis in axes:
                peers[axis] = [r for r in variants if r[axis] != route[axis]
                               and all(r[k] == route[k] for k in axes if k != axis)]
            diversity = sum(len({x["granularity"] if a == "fragments_per_pass" else x[a]
                                 for x in group} - {route.get("granularity")})
                            for a, group in peers.items())
            problem = base.get("problem", {})
            work = problem.get("m", 1)*problem.get("n", 1)*problem.get("k", 1)
            priority = (-diversity, key(route)[0]/work, base["rank"], key(route))
            anchors.append((priority, base, route, peers))
    if anchors:
        _, base, route, peers = min(anchors, key=lambda item: item[0])
        anchor = keep(base, route)
        for axis, group in peers.items():
            sampled = set()
            for option in sorted(group, key=key):
                level = option["granularity"] if axis == "fragments_per_pass" else option[axis]
                if level in sampled or level == route.get("granularity"):
                    continue
                sampled.add(level)
                keep(base, option, anchor, axis)

    # Vary fetch on both the original and reordered streams. Each has a
    # hardware-default counterpart with identical input/output and core.
    distances = sorted({d for r in bases for d in r["product_space"]["distances"]
                        if d is not None and d != r.get("inst_prefetch_distance")})
    routes = Counter()
    streams = Counter()
    for distance in distances:
        def priority(row):
            route = row.get("writeback", {}).get("kind", "direct")
            return (routes[route != "direct"], streams[route], usage[row["id"]], row["rank"])
        base = min((r for r in selected if "inst_prefetch_distance" not in r
                    and distance in r["product_space"]["distances"]), key=priority)
        output = base.get("writeback", {})
        child = materialize(base, output or None, distance)
        panels[child["id"]] = dict(axis="instruction_prefetch", parent=base["id"])
        routes[bool(output)] += 1
        streams[output.get("kind", "direct")] += 1
        usage[base["id"]] += 1
        selected.append(child)
    return selected[len(bases):], panels


def validate(plan, row, ir):
    """Check both estimated alternatives and the frozen one-factor parent identity."""
    from copy import deepcopy
    from gemm_pipeline import semantic_digest

    controls = plan.get("knowledge_manifest", {}).get("controls", {})
    if "rings" not in ir or "output" not in controls:
        return
    permutation = plan["constraints"].get("n_permutation")
    if permutation != ir.get("writeback", {}).get("n_permutation"):
        raise ValueError("N 置换与 Design 请求不一致")
    fixed = plan["constraints"].get("inst_prefetch_distance")
    if fixed is not None and fixed != ir.get("inst_prefetch_distance"):
        raise ValueError("取指距离与 Design 请求不一致")
    actual = space(ir, plan["profile"], controls, fixed, row["model"]["launch"])
    assessment = row["assessment"]
    if "layouts" in controls["output"]:
        launch = row["model"]["launch"]
        if any(key not in launch or assessment.get(key) != launch[key]
               for key in ("phase_cycles", "epilogue_interval", "kernel_interval")):
            raise ValueError("写回估计或整核预测区间与模型不一致")
        if assessment.get("best_kernel_cycles") != min(
            route["kernel_cycles"] for route in actual["outputs"] if not route["excluded"]
        ):
            raise ValueError("写回候选预测与冻结排名不符")
    if (assessment.get("product_space") != actual
            or assessment.get("writeback") != ir.get("writeback")
            or assessment.get("inst_prefetch_distance") != ir.get("inst_prefetch_distance")
            or ir.get("inst_prefetch_distance") not in actual["distances"]):
        raise ValueError("Product 可选机制与实际设计不符")
    evidence = plan["automatic"]["coverage"].get("product_controls", {}).get(row["symbol"])
    axis = None
    previous = {}
    base = dict(ir)
    if "inst_prefetch_distance" in ir and fixed is None:
        axis = "instruction_prefetch"
        del base["inst_prefetch_distance"]
    elif "writeback" in ir and not permutation:
        axis = (evidence or {}).get("axis")
        width = controls["output"]["direct_width_B"]
        if axis in ("layout", "width_B", "fragments_per_pass"):
            old = evidence.get("previous")
            if old is None or old == ir["writeback"][axis]:
                raise ValueError("Product 对照缺少变化轴")
            previous["previous"] = old
            fields = dict(ir["writeback"], **{axis: old})
            width = fields["width_B"]
            base["writeback"] = lds_writeback(ir, width, fields["fragments_per_pass"], fields["layout"])
        elif axis == "output":
            del base["writeback"]
        else:
            raise ValueError("缺少写回对照")
        base["phases"] = dict(ir["phases"], epilogue=deepcopy(ir["phases"]["epilogue"]))
        base["phases"]["epilogue"][0]["access"]["width_B"] = width
    if axis is None:
        if evidence or assessment.get("control_parent"):
            raise ValueError("基准不应附带 Product 对照父项")
        return
    parent = "s_" + semantic_digest(base)[:16]
    if plan["validation"]["policy"] != "extracted":
        parents = [r for r in plan["candidates"] if r["symbol"] == parent]
        if len(parents) != 1 or semantic_digest(parents[0]["frozen_ir"]) != semantic_digest(base):
            raise ValueError("Product 对照的父代语义发生变化")
    if evidence != dict(axis=axis, parent=parent, **previous) or assessment.get("control_parent") != parent:
        raise ValueError("Product 对照不满足单因素约束")
