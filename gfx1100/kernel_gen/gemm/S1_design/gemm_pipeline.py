"""Lower a frozen GEMM candidate to an indexed, logical instruction schedule."""

import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from design_artifacts import publish_files
from gemm_memory import memory_layout
from gemm_types import BYTES, FRAGMENT_VGPRS, OP, Problem, Tile, divup, instruction_mnk
from scheduler.fragments import allocation
from scheduler.program import validate_rotation


def vgpr_thread_groups(pipeline):
    """Group TG-local thread IDs with equal logical data widths (32-bit VGPRs per slot)."""
    dtype = pipeline["problem"]["dtype"]
    wm, wn = pipeline["wave_mn"]
    rm, rn = pipeline["wave_repeat_mn"]
    bm, bn, bk = pipeline["block_mnk"]
    threads = 32 * pipeline["waves_per_tg"]
    widths = {
        "V_D": wm * wn // 32,
        "Vfrag_A": rm * FRAGMENT_VGPRS[dtype],
        "Vfrag_B": rn * FRAGMENT_VGPRS[dtype],
    }
    boundaries = {0, threads}
    copies = {}
    if pipeline["copy_slots"]:
        pack_bytes = pipeline["copy_pack_bytes"]
        for name, rows in (("Vcopy_A", bm), ("Vcopy_B", bn)):
            packs = (
                divup(rows * bk * BYTES[dtype], pack_bytes)
                if name[-1] in pipeline["staged"]
                else 0
            )
            per_thread, extra_threads = divmod(packs, threads)
            copies[name] = (per_thread, extra_threads, pack_bytes // 4)
            boundaries.add(extra_threads)
    groups = []
    bounds = sorted(boundaries)
    for first, end in zip(bounds, bounds[1:]):
        slots = widths.copy()
        for name, (count, extra, pack_vgprs) in copies.items():
            slots[name] = (count + (first < extra)) * pack_vgprs
        groups.append({"thread_range": [first, end], "vgpr_per_slot": slots})
    return groups


def schedule_digest(pipeline):
    """Fingerprint the executable schedule and its resource/traffic annotations."""
    phases = pipeline["phases"]
    content = json.dumps(
        phases, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    )
    return hashlib.sha256(content.encode()).hexdigest()


def frozen_digest(ir):
    data = json.dumps(
        ir, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(data.encode()).hexdigest()


def semantic_digest(ir):
    """Freeze logical constraints separately from the reference linearization."""
    data = {
        k: ir[k]
        for k in (
            "problem",
            "block_mnk",
            "wave_grid_mn",
            "wave_repeat_mn",
            "m_fast",
            "stagger",
            "instruction",
            "sub_k",
            "tiles_per_round",
            "lds_layout",
            "lds_pad",
            "lds_slots",
            "fragment_sets",
            "copy_slots",
            "prefetch_tiles",
            "indexing",
        )
    }
    for key in ("lds_pair_axis", "inst_prefetch_distance", "pre_shuffle", "writeback"):
        if key in ir:
            data[key] = ir[key]
    data["structure"] = ir["schedule"]["structure"]
    data["phases"] = {}
    for phase, steps in ir["phases"].items():
        data["phases"][phase] = [
            dict(
                x,
                after=sorted(x["after"]),
                after_issue=sorted(x.get("after_issue", ())),
            )
            for x in sorted(steps, key=lambda x: x["id"])
        ]
    return frozen_digest(data)


def timing_templates(ir, problem, profile):
    """Per-step costs for a finite illustrative replay, outside the frozen IR and score."""
    from gemm_ops import OperationContext
    from scheduler.model import MATH, nodes

    ctx = OperationContext(ir, problem, profile)
    phases = {}
    for phase, steps in ir["phases"].items():
        costs = []
        for step in steps:
            node = nodes([step], ctx)[0]
            # finite() drains the store's bandwidth demand after its issue span.
            ready = max(node.ready, node.costs.get("显存写", 0.0))
            row = dict(
                count=node.count, span=node.span, ready_after=ready, services=node.costs
            )
            if node.op in MATH:
                row["acc_reuse"] = node.reuse
                if node.issue_end is not None:
                    row["source_issue_end"] = node.issue_end
            costs.append(row)
        phases[phase] = costs
    return dict(unit="sclk", role="illustrative", phases=phases)


def build_pipeline(plan, plan_digest, symbol=None):
    from contract import validate_plan

    validate_plan(plan)
    symbol = symbol or plan["design_order"][0]
    row = next((row for row in plan["candidates"] if row["symbol"] == symbol), None)
    if row is None:
        raise ValueError(f"plan 中没有候选 {symbol}")
    spec = row["problem"]
    problem = Problem(
        *(spec[k] for k in ("m", "n", "k", "dtype", "layout")), tuple(spec["padding"])
    )
    tile = Tile(**row["tile"])
    from contract import constraints
    from gemm_model import evaluate_pipeline
    from gemm_strategies import kernel_name

    if (
        row["model"]["timing_basis"] != "macro-bound-v2"
        or tile.pipeline != "auto"
        or row["kernel_symbol"]
        != kernel_name(problem, tile, row["model"], plan["profile"], row["frozen_ir"].get("pre_shuffle"))
        + "_auto_"
        + symbol[2:]
        or symbol != "s_" + row["semantic_sha256"][:16]
    ):
        raise ValueError("需要自动排程的冻结候选及其原始符号")
    from copy import deepcopy

    from scheduler.verifier import verify

    pipeline = deepcopy(row["frozen_ir"])
    requested = plan.get("constraints", {})
    for key in ("lds_pair_axis", "inst_prefetch_distance", "pre_shuffle", "writeback"):
        if row.get("implementation", {}).get(key) != pipeline.get(key):
            raise ValueError("实现选项与冻结 IR 不一致")
    if (
        ("inst_prefetch_distance" in requested
         and requested["inst_prefetch_distance"] != pipeline.get("inst_prefetch_distance"))
        or ("pre_shuffle" in pipeline and requested.get("pre_shuffle") is not True)
        or ("lds_pair_axis" in pipeline and not requested.get("wave_pair_lds"))
    ):
        raise ValueError("实现选项与 Design 请求不一致")
    if "pre_shuffle" in pipeline:
        base = dict(pipeline)
        packed = base.pop("pre_shuffle")
        parent = "s_" + semantic_digest(base)[:16]
        evidence = row.get("assessment", {})
        pairs = plan["automatic"]["coverage"].get("pre_shuffle", {})
        if (
            evidence.get("matched_symbol") != parent
            or evidence.get("pre_shuffle") != packed
            or pairs.get(parent, {}).get(packed) != symbol
        ):
            raise ValueError("预排布与原布局对照不符")
    if (
        frozen_digest(pipeline) != row["ir_sha256"]
        or pipeline["problem"] != spec
        or pipeline["block_mnk"] != row["model"]["block_mnk"]
        or pipeline["wave_grid_mn"] != [tile.waves_m, tile.waves_n]
        or pipeline["wave_repeat_mn"] != [tile.repeat_m, tile.repeat_n]
        or pipeline["block_mnk"][2] != tile.bk
        or pipeline["lds_slots"] != tile.lds_buffers
        or pipeline["fragment_sets"] != tile.vgpr_buffers
        or pipeline["stagger"] != tile.stagger
        or pipeline["prefetch_tiles"] != tile.prefetch
        or pipeline["tiles_per_round"] != tile.panels_per_batch
        or pipeline["m_fast"] != tile.m_fast
        or pipeline["grid"] != row["model"]["grid"]
        or pipeline["waves_per_tg"] * 32 != row["model"]["threads"]
        or pipeline["resources"]["lds_bytes"] != row["model"]["lds_bytes"]
    ):
        raise ValueError("冻结 IR 摘要或几何与候选不一致")
    verify(pipeline)
    if (
        semantic_digest(pipeline) != row["semantic_sha256"]
        or schedule_digest(pipeline) != row["schedule_sha256"]
        or pipeline["pipeline"] != "auto"
        or pipeline["allocation_policy"]
        != ("streamed" if pipeline.get("fragment_pools") else "dedicated")
        or pipeline["vgpr_thread_groups"] != vgpr_thread_groups(pipeline)
        or pipeline["lds_pad"] != tile.lds_pad
        or bool(pipeline["lds_slots"]) != tile.lds
    ):
        raise ValueError("冻结 IR 语义、资源或步骤不一致")
    analyze_resources(pipeline, plan["profile"])
    if frozen_digest(pipeline) != row["ir_sha256"]:
        raise ValueError("冻结资源与流水不一致")
    model = evaluate_pipeline(pipeline, plan["profile"])
    steady = plan["objective"] == "steady"
    core = model["coreloop"]
    if (
        frozen_digest(model) != frozen_digest(row["model"])
        or row["score_Tops"] != (core["rate_Tops"] if steady else model["model_Tops"])
        or row["score_us"] != (core["us"] if steady else model["model_us"])
        or constraints(model, problem, pipeline.get("pre_shuffle"), pipeline.get("writeback")) != row["launch_contract"]
    ):
        raise ValueError("宏观上界或启动约束与冻结的候选不一致")
    for field, ordered in (("joint_service", False), ("conservative_service", True)):
        witness = row.get("assessment", {}).get(field)
        if witness and witness.get("status") == "constructed":
            from scheduler.service_schedule import replay

            replay(
                pipeline,
                problem,
                plan["profile"],
                core["cycles"],
                witness,
                conservative=ordered,
            )
    from scheduler.locality import replay_cases, check_evidence, check_product_evidence, needs_cases
    check_evidence(plan["profile"], row)
    check_product_evidence(plan, row, pipeline, problem)
    assessment = row.get("assessment", {})
    required = ()
    if "rings" in pipeline and needs_cases(plan["profile"], assessment):
        required = plan["profile"].get("locality_cases", ())
    replay_cases(pipeline, problem, plan["profile"], core["cycles"], assessment, required)
    pipeline.update(
        semantic_sha256=row["semantic_sha256"],
        macro_bound=core["bound"],
        model_timing=timing_templates(pipeline, problem, plan["profile"]),
        order_role="reference_only",
        launch_contract=row["launch_contract"],
    )
    # Clock domains behind the cycle counts: sclk (GFX) for issue/latency, mclk (MEM) for DRAM service.
    profile = plan.get("profile")
    if profile:
        pipeline["clocks"] = {
            "gfx_MHz": profile["clock_MHz"],
            "mem_MHz": profile["mem_clock_MHz"],
            "dram_read_mem_cycles": core.get("dram_chip", {}).get("mem_cycles", 0.0),
        }
    pipeline.update(
        symbol=symbol,
        kernel_symbol=row["kernel_symbol"],
        strategies=row["strategies"],
        plan_sha256=plan_digest,
    )
    return pipeline


def lower_pipeline(problem, config, sets, *, graph, order):
    """Compile one search combination, before assigning it a score or a plan ID."""
    p = {**asdict(problem), "ld": problem.ld}
    wave_m, wave_n = config.wave_mn(problem.dtype)
    bm, bn, bk = wave_m * config.waves_m, wave_n * config.waves_n, config.bk
    gm, gn = divup(problem.m, bm), divup(problem.n, bn)
    waves = config.waves_m * config.waves_n
    batch = config.panels_per_batch
    depth, slots = config.prefetch, config.lds_buffers or 0
    sub_k = instruction_mnk(problem.dtype)[2]
    slices = bk // sub_k
    tiles = divup(p["k"], bk)
    rounds = divup(tiles, batch)
    copies = graph.spec.copies
    rings = {
        r[0]: dict(lds=r[1], copy=r[2], load=r[3], write=r[4])
        for r in getattr(graph.spec, "rings", ())
    }
    phases = {name: [] for name in ("prologue", "coreloop", "epilogue")}
    phase = phases["prologue"]
    skipped_fill = set()
    math_op = "fma" if sub_k == 1 else "wmma"

    # References use the same (operation, relative TileK, sub-K index) coordinate
    # system in every phase. Only existing TileKs execute, including at the tail.
    def select_phase(name):
        nonlocal phase
        phase = phases[name]
        return phase

    def emit(event, op, src=(), dst=(), after=(), **fields):
        if phase is phases["prologue"]:
            _, q, sub = event
            if q < 0 or q >= tiles:
                return
            indices = dict(
                copy=q % max(1, copies),
                lds=q % max(1, slots),
                frag=(q * slices + sub) % sets,
            )
            if fields.get("operand") in rings:
                ring = rings[fields["operand"]]
                indices.update(lds=q % ring["lds"], copy=q % ring["copy"])
            if "fragment" in fields:
                depth = graph.spec.fragment_depths["AB".index(fields["operand"])][
                    fields["fragment"]
                ]
                indices["frag"] = (q * slices + sub) % depth
            src = [name.format(**indices) for name in src]
            dst = [name.format(**indices) for name in dst]
            after = [
                ref
                for ref in after
                if 0 <= ref[1] < tiles and tuple(ref) not in skipped_fill
            ]
            if op in ("wait_lds", "barrier") and not after:
                # No prior readers/writers own these slots on first use.
                skipped_fill.add(tuple(event))
                return
            if "after_issue" in fields:
                fields["after_issue"] = [
                    ref for ref in fields["after_issue"] if ref in after
                ]
        phase.append(
            dict(
                id=event,
                op=op,
                src=list(src),
                dst=list(dst),
                after=list(after),
                **fields,
            )
        )

    graph.emit(order, math_op, select_phase, emit, tiles)
    pipeline = {
        "pipeline_version": 1,
        "problem": p,
        "block_mnk": [bm, bn, bk],
        "wave_mn": [wave_m, wave_n],
        "wave_grid_mn": [config.waves_m, config.waves_n],
        "grid_mn": [gm, gn],
        "m_fast": config.m_fast,
        "lds_pad": config.lds_pad,
        "wave_repeat_mn": [config.repeat_m, config.repeat_n],
        "instruction": OP[problem.dtype],
        "tiles": tiles,
        "rounds": rounds,
        "tiles_per_round": batch,
        "sub_k": sub_k,
        "prefetch_tiles": depth,
        "copy_slots": copies,
        "lds_slots": slots,
        "fragment_sets": sets,
        "stagger": config.stagger,
        "grid": gm * gn,
        "waves_per_tg": waves,
        "indexing": {
            "id": "[operation, offset from round's first logical TileK, sub-K index]",
            "round": "prologue = 0, coreloop = 0 .. rounds-1, epilogue = rounds-1",
            "q": "round * tiles_per_round + offset. Omit events and references outside [0, tiles).",
            "k": "((q + tg_id * stagger) % tiles) * TileK. Mask M/N/K edges and zero-fill A/B.",
            "subK": "The half-open K range [sub * sub_k, (sub + 1) * sub_k) within the TileK.",
            "slots": "copy = q % copy_slots, lds = q % lds_slots, frag = (q * (TileK/sub_k) + sub) % fragment_sets",
            "acc": "The first acc reads zero. Each later acc consumes the previous sub-K result.",
            "wait": "after identifies required producers. max_outstanding=0 drains the counter. Otherwise derive waitcnt from ISA transactions.",
        },
        "phases": phases,
    }
    pipeline["pipeline"] = config.pipeline
    pipeline.update(
        staged=graph.spec.staged,
        allocation_policy="dedicated",
        lds_layout="xor16" if slots else "none",
        copy_pack_bytes=16,
        schedule=dict(structure=asdict(graph.spec), order=list(order)),
    )
    if graph.spec.fragment_depths:
        pipeline["fragment_depths"] = {
            x: list(row) for x, row in zip("AB", graph.spec.fragment_depths)
        }
        pipeline["indexing"]["slots"] = (
            "copy = q % copy_slots, lds = q % lds_slots, "
            "slot = frag = (q * (TileK/sub_k) + sub) % fragment_depths[operand][fragment]"
        )
    else:
        pipeline["schedule"]["structure"].pop("fragment_depths", None)
    if getattr(graph.spec, "cells", ()):
        pipeline["rings"] = rings
        pipeline["indexing"]["slots"] = (
            "Per operand q % rings[side].copy or .lds; per fragment (q*slices+sub) % fragment_depths[side][index]"
        )
    if getattr(graph.spec, "pools", ()):
        pipeline["fragment_pools"] = graph.spec.pools
        pipeline["allocation_policy"] = "streamed"
        pipeline["indexing"]["slots"] += (
            "; pooled side slot = (linear_subK * num_fragments + rank(fragment)) % pool_size"
        )
    pipeline["vgpr_thread_groups"] = vgpr_thread_groups(pipeline)
    return pipeline


def resource_usage(model, profile):
    """Estimate occupancy for one launch, balancing TGs across WGPs and waves across SIMDs."""
    grid, wgps = model["grid"], profile["wgp"]
    assigned = [grid // wgps, divup(grid, wgps)]
    capacity = model["resident_blocks_per_wgp_est"]
    resident = [min(count, capacity) for count in assigned]
    waves, simds = model["waves"], profile["simds_per_wgp"]
    return {
        "vgpr_remaining_per_lane": max(0, profile["vgpr_limit"] - model["vgpr_est"]),
        "lds_remaining_per_tg_B": profile["lds_per_block"] - model["lds_allocated_B"]
        if "lds_per_block" in profile
        else None,
        "assigned_tgs_per_wgp": assigned,
        "resident_tgs_per_wgp": resident,
        "resident_waves_per_simd": [
            resident[0] * waves // simds,
            divup(resident[1] * waves, simds),
        ],
        "tg_rounds_per_wgp": [divup(count, capacity) for count in assigned],
    }


class ResourceLimit(ValueError):
    """An implementation cannot launch within the selected hardware budget."""

    def __init__(self, resource, needed, limit):
        super().__init__(f"{resource} 需要 {needed}，上限 {limit}")
        self.resource, self.needed, self.limit = resource, needed, limit


def lds_allocation(bm, bn, bk, pad, slots, elem, profile):
    raw = slots * (bm + bn) * (bk + pad) * elem
    if not raw:
        return 0, 0
    granule = profile["lds_granule"]
    return raw, divup(raw, granule) * granule


LDS_WIDTHS = (4, 8, 16)


def _single_fragment(ir, width_B):
    """Recycle input slots only after TG release. Each wave owns one FP32 fragment."""
    if type(width_B) is not int or width_B not in LDS_WIDTHS:
        raise ValueError("LDS 写回只支持 4、8、16 字节")
    p = ir["problem"]
    rm, rn = ir["wave_repeat_mn"]
    j = width_B // 4
    if (p["dtype"] != "fp16" or p["layout"] != "rcr" or "rings" not in ir
            or p["ld"][2] % j or list(ir["wave_mn"]) != [16*rm, 16*rn]
            or any(p[x] % tile for x, tile in zip("mnk", ir["block_mnk"]))):
        raise ValueError(f"LDS b{width_B*8} 写回需要完整 FP16 RCR Product，ldc 为 {j} 的倍数")
    stride = 16 * 16 * 4
    return dict(kind=f"lds_store_b{width_B*8}", fragment_mn=[16, 16], wave_stride_B=stride,
                scratch_B=ir["waves_per_tg"] * stride, passes=rm * rn, width_B=width_B,
                alignment_B=width_B,
                stages=["release_input_lds", "scatter_fp32", f"gather_fp32x{j}", f"store_fp32x{j}"],
                scatter_index="lane + 32 * e, e=0..7",
                gather_index=("4 * (lane + 32 * half), half=0..1" if j == 4
                              else f"{j} * (lane + 32 * group), group=0..{8//j-1}"))


LDS_LAYOUTS = ("compact", "padded", "xor")


def lds_writeback(ir, width_B=16, fragments_per_pass=1, layout="compact", n_permutation=None, slots=None, *, core_entry=False):
    """A wave reuses a stripe of complete WMMA fragments, including short tails."""
    wb = _single_fragment(ir, width_B)
    if n_permutation is not None:
        if type(n_permutation) is not int or n_permutation != 16 or width_B != 16 or layout != "compact":
            raise ValueError("N16 转置写回要求 compact B128")
        wb.update(n_permutation=16, scatter_index="16*(lane%16) + 8*(lane//16) + 4*e, e=0..1",
                  stages=["release_input_lds", "scatter_fp32x4", "gather_fp32x4", "store_fp32x4"])
    if core_entry:
        if n_permutation != 16:
            raise ValueError("N16 entry requires transposed WMMA")
        wb.update(b_permute_at="global_copy" if "B" in ir["rings"] else "fragment",
                  core_entry_vdst=0)
    total = wb["passes"]
    if (type(fragments_per_pass) is not int or not 1 <= fragments_per_pass <= total
            or layout not in LDS_LAYOUTS):
        raise ValueError("LDS 转排片段数或布局无效")
    row = 80 if layout == "padded" else 64
    stride = row * 16
    wave = stride * fragments_per_pass
    wb.update(layout=layout, fragments_per_pass=fragments_per_pass, row_stride_B=row,
              fragment_stride_B=stride, wave_stride_B=wave, scratch_B=wave*ir["waves_per_tg"],
              passes=divup(total, fragments_per_pass), tail_fragments=total % fragments_per_pass,
              physical_column="col ^ ((row & 1) << 3)" if layout == "xor" else "col")
    if slots is not None:
        from scheduler.writeback_cost import pipeline_steps
        if not n_permutation or type(slots) is not int:
            raise ValueError("expected N16 ring")
        events = []
        for tick, stage, stripe, offset, cells in pipeline_steps(total, fragments_per_pass, slots):
            # Join the previous tick once. Single-slot overwrite also needs R -> W.
            events.append(dict(tick=tick, stage=stage, stripe=stripe, offset=offset,
                               first=cells.start, count=len(cells),
                               wait=bool(events and (events[-1]["tick"] != tick or stage == "W"))))
        batch = fragments_per_pass // slots
        wb["pipeline"] = dict(slots=slots, batch=batch, stripes=divup(total, batch),
                              tail=(total-1)%batch+1, events=events)
    return wb


def replay_writeback(ir, wb):
    """Recover both the original single-fragment ABI and the striped ABI."""
    if "layout" not in wb:
        return _single_fragment(ir, wb.get("width_B"))
    return lds_writeback(ir, wb.get("width_B"), wb.get("fragments_per_pass"), wb["layout"], wb.get("n_permutation"),
                         wb.get("pipeline", {}).get("slots"), core_entry="core_entry_vdst" in wb)


def analyze_resources(ir, profile):
    """Scan producer/last-consumer deltas over fill, steady state and drain.

    Split compute groups keep each fragment until its final consumer. LDS
    operands have one read per sub-K; the last read releases that side's tile.
    V_D is updated in place. Group 0 has the largest A and B pack counts.
    """
    last_reads = validate_rotation(ir)
    memory = memory_layout(ir, profile)
    ir["lds_bank_degree"] = memory["bank_degree"]
    widths = ir["vgpr_thread_groups"][0]["vgpr_per_slot"]
    bm, bn, bk = ir["block_mnk"]
    waves, batch, tiles = ir["waves_per_tg"], ir["tiles_per_round"], ir["tiles"]
    elem, pad = BYTES[ir["problem"]["dtype"]], ir["lds_pad"]
    side_bytes = {"A": bm * (bk + pad) * elem, "B": bn * (bk + pad) * elem}
    sides = ir["staged"]
    raw, allocated = lds_allocation(
        bm if "A" in sides else 0,
        bn if "B" in sides else 0,
        bk,
        pad,
        ir["lds_slots"],
        elem,
        profile,
    )
    if "rings" in ir:
        raw = sum(side_bytes[x] * r["lds"] for x, r in ir["rings"].items())
        allocated = divup(raw, profile["lds_granule"]) * profile["lds_granule"]
    input_bytes = raw
    if "writeback" in ir:
        if ir["writeback"] != replay_writeback(ir, ir["writeback"]):
            raise ValueError("LDS 写回几何或同步与输出布局不符")
        raw = max(raw, ir["writeback"]["scratch_B"])
        allocated = divup(raw, profile["lds_granule"]) * profile["lds_granule"]
    for steps in ir["phases"].values():
        for step in steps:
            _, q, sub = step["id"]
            op = step["op"]
            reads = sum(
                widths[arg.split("[")[0]] for arg in step["src"] if arg.startswith("V")
            )
            writes = sum(
                widths[arg.split("[")[0]] for arg in step["dst"] if arg.startswith("V")
            )
            if "fragment" in step:
                writes = FRAGMENT_VGPRS[ir["problem"]["dtype"]]
            if op in ("ds_read", "ds_write", "global_load"):
                side, scope = step["operand"], step["access_scope"]
                if side not in ("A", "B") or scope not in ("wave", "tg"):
                    raise ValueError(f"无效的访存操作数或范围 {side}/{scope}")
                axis = "AB".index(side)
                fragment = scope == "wave"
                k_extent = ir["sub_k"] if fragment else bk
                if fragment:
                    payload = (
                        writes * 4 * profile["wave"]
                        if ir["sub_k"] == 16
                        else ir["wave_mn"][axis] * elem
                    )
                else:
                    payload = (bm, bn)[axis] * bk * elem
                step["access"] = dict(
                    operand=side, scope=scope, k_elements=k_extent, payload_B=payload
                )
                if op == "global_load":
                    width = memory["global_widths"][axis]
                elif op == "ds_read":
                    width = memory["read_width"]
                    step["access"]["bank_factor"] = step.get(
                        "bank_factor", memory["read_factor"]
                    )
                else:
                    width = memory["write_width"]
                    step["access"]["bank_factor"] = step.get(
                        "bank_factor", memory["write_factors"][axis]
                    )
                step["access"]["width_B"] = step.get("width_B", width)
            elif op == "global_store":
                step["access"] = dict(
                    operand="C",
                    scope="tg",
                    width_B=ir.get("writeback", {}).get("width_B", step.get("width_B", 4)),
                    payload_B=bm * bn * 4,
                )
            lds_delta = 0
            if op == "ds_write":
                lds_delta = side_bytes[side]
            elif op == "ds_read":
                retire = (side, q % batch, sub, step.get("fragment")) in last_reads
                if retire:
                    lds_delta = -side_bytes[side]
            delta = writes - reads
            if "acc_range" in step:
                # Fragment banks remain allocated until the last WMMA group reads them.
                begin, end = step["acc_range"]
                rm, rn = ir["wave_repeat_mn"]
                registers = FRAGMENT_VGPRS[ir["problem"]["dtype"]]
                writes = (end - begin) * (widths["V_D"] // (rm * rn))
                a_count = (end - 1) // rn - begin // rn + 1
                reads = writes + registers * (a_count + min(rn, end - begin))
                if "acc_indices" in step:
                    cells = step["acc_indices"]
                    reads = writes + registers * (
                        len({k // rn for k in cells}) + len({k % rn for k in cells})
                    )
                delta = (
                    -(widths["Vfrag_A"] + widths["Vfrag_B"])
                    if step["retire_fragments"]
                    else 0
                )
            if "release" in step:
                delta = -len(step["release"]) * registers
            step["usage"] = {
                "vgpr_read_max": reads,
                "vgpr_write_max": writes,
                "vgpr_live_delta_max": delta,
                "lds_live_delta_B": lds_delta,
            }

    live = lds_live = peak = lds_peak = 0

    def scan(steps, base):
        nonlocal live, lds_live, peak, lds_peak
        for step in steps:
            if base + step["id"][1] >= tiles:
                continue
            use = step["usage"]
            live += use["vgpr_live_delta_max"]
            lds_live += use["lds_live_delta_B"]
            peak = max(peak, live)
            lds_peak = max(lds_peak, lds_live)
            if min(live, lds_live) < 0:
                raise ValueError("流水读取了尚未分配的数据槽")

    phases = ir["phases"]
    scan(phases["prologue"], 0)
    core = phases["coreloop"]
    # A full interior round has zero net delta. Only the final lookahead
    # rounds can have different deltas, regardless of K or the slot rotation.
    lookahead = max(step["id"][1] for step in core)
    full = max(0, (tiles - 1 - lookahead) // batch + 1)
    if full:
        initial = live, lds_live
        scan(core, 0)
        if initial != (live, lds_live):
            raise ValueError("完整 coreloop 未归还流水槽")
    for r in range(full, ir["rounds"]):
        scan(core, r * batch)
    if "writeback" in ir:
        if lds_live or lds_peak > input_bytes:
            raise ValueError("写回前输入 LDS 未正确释放")
        lds_peak = max(lds_peak, ir["writeback"]["scratch_B"])
    scan(phases["epilogue"], (ir["rounds"] - 1) * batch)
    if live or lds_live or lds_peak > raw:
        raise ValueError("流水结束时资源未释放或 LDS 活跃量越界")

    temp = 20 if ir["lds_slots"] else 16
    address = 0
    if ir["copy_slots"]:
        address = 2 * ((widths["Vcopy_A"] + widths["Vcopy_B"]) // 4)
    reserved = (
        widths["V_D"]
        + ir["copy_slots"] * (widths.get("Vcopy_A", 0) + widths.get("Vcopy_B", 0))
        + ir["fragment_sets"] * (widths["Vfrag_A"] + widths["Vfrag_B"])
    )
    if "fragment_depths" in ir:
        depths = [ir["fragment_depths"][x] for x in "AB"]
        reserved, address, total = allocation(
            ir["problem"]["dtype"], depths, sides, ir["copy_slots"]
        )
        temp = total - reserved - address
    if ir.get("rings"):
        reserved = (
            widths["V_D"]
            + (
                sum(sum(row) for row in depths)
                - sum(
                    len(order) - size for _, size, order in ir.get("fragment_pools", ())
                )
            )
            * FRAGMENT_VGPRS[ir["problem"]["dtype"]]
            + sum(widths["Vcopy_" + x] * r["copy"] for x, r in ir["rings"].items())
        )
        address = 2 * sum(widths["Vcopy_" + x] // 4 for x in sides)
        # Uncalibrated Product layouts reserve one LDS read address per
        # K pack or one direct pointer per fragment, then align V_D.
        from operand_profile import uncalibrated_addresses
        temp = uncalibrated_addresses(bk, sides, ir["wave_repeat_mn"])
    from operand_profile import placement

    layout = placement(ir, profile, reserved)
    if layout:
        # Persistent addresses occupy gaps between aligned operand vectors.
        # Scratch temporaries live before fill or after the fragment drain.
        address = layout["addresses"]
        temp = max(0, layout["holes"] - address)
    if peak > reserved:
        raise ValueError("流水活跃 VGPR 超过指定物理槽")
    vgpr = reserved + temp + address
    if vgpr > profile["vgpr_limit"]:
        raise ResourceLimit("VGPR", vgpr, profile["vgpr_limit"])
    if allocated and allocated > profile["lds_per_block"]:
        raise ResourceLimit("LDS", allocated, profile["lds_per_block"])
    granule = profile["vgpr_granule_wave32"]
    rounded = divup(vgpr, granule) * granule
    slots = min(profile["vgpr_per_simd"] // rounded, profile["waves_per_simd"])
    resident = slots * profile["simds_per_wgp"] // waves
    if allocated:
        resident = min(resident, profile["lds_per_wgp"] // allocated)
    if not resident:
        raise ResourceLimit("resident_tgs", 1, resident)
    resources = dict(
        vgpr_est=vgpr,
        vgpr_rounded=rounded,
        vgpr_data_peak=peak,
        vgpr_temp_reserve=temp,
        vgpr_address_reserve=address,
        lds_bytes=raw,
        lds_allocated_B=allocated,
        lds_live_peak_B=lds_peak,
        resident_blocks_per_wgp_est=resident,
    )
    if "writeback" in ir:
        resources["input_lds_B"] = input_bytes
        resources["output_lds_B"] = ir["writeback"]["scratch_B"]
    if layout:
        resources["operand_layout"] = layout
    resources["vgpr_slot_allocation"] = reserved
    resources.update(
        resource_usage(dict(resources, waves=waves, grid=ir["grid"]), profile)
    )
    ir["resources"] = resources
    return resources


def render_web(pipeline_text):
    pipeline = json.loads(pipeline_text)
    if (
        pipeline.get("pipeline") != "auto"
        or not pipeline.get("macro_bound")
        or "launch_contract" not in pipeline
    ):
        raise ValueError("需要当前设计导出的自动排程流水")
    template = (
        Path(__file__).with_name("pipeline_view.html").read_text(encoding="utf-8")
    )
    timing = Path(__file__).with_name("pipeline_timing.js").read_text(encoding="utf-8")
    template = template.replace("/* PIPELINE_TIMING */", timing)
    return template.replace(
        "<!--PIPELINE_JSON-->", pipeline_text.replace("<", r"\u003c")
    )


def serialize(pipeline):
    # Keep each instruction and its dependency list on one line in the frozen program.
    metadata = {key: value for key, value in pipeline.items() if key != "phases"}
    header = json.dumps(metadata, ensure_ascii=False, indent=2).removesuffix("\n}")
    groups = []
    for phase, steps in pipeline["phases"].items():
        lines = ["      " + json.dumps(step, ensure_ascii=False) for step in steps]
        groups.append(f'    "{phase}": [\n' + ",\n".join(lines) + "\n    ]")
    return header + ',\n  "phases": {\n' + ",\n".join(groups) + "\n  }\n}\n"


def main():
    parser = argparse.ArgumentParser(
        description="从冻结 plan 生成流水，或从流水 JSON 生成离线 WebUI"
    )
    cmd = parser.add_subparsers(dest="command", required=True)
    build = cmd.add_parser("build")
    build.add_argument("plan", type=Path)
    build.add_argument("output", type=Path)
    build.add_argument("--symbol", help="候选 ID，默认 design_order[0]")
    view = cmd.add_parser("web")
    view.add_argument("pipeline", type=Path)
    view.add_argument("output", type=Path)
    args = parser.parse_args()
    source = args.plan if args.command == "build" else args.pipeline
    if args.output.resolve() == source.resolve():
        parser.error("输入和输出路径必须不同")
    data = source.read_bytes()
    parsed = json.loads(data)
    if args.command == "build":
        output = serialize(
            build_pipeline(parsed, hashlib.sha256(data).hexdigest(), args.symbol)
        )
    else:
        if parsed.get("pipeline_version") != 1:
            parser.error("需要 pipeline v1 JSON")
        output = render_web(data.decode())
    publish_files({args.output: output})


if __name__ == "__main__":
    main()
