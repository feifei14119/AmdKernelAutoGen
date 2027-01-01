"""CPU-only portfolio search over periodic graphs, with bounded feedback."""

import gzip
import json
from dataclasses import asdict
from itertools import islice

from contract import constraints
import knowledge_review
from . import lifetimes, product_options
from gemm_costs import references
from gemm_model import evaluate_pipeline
from gemm_pipeline import (
    ResourceLimit,
    analyze_resources,
    frozen_digest,
    lower_pipeline,
    lds_writeback,
    schedule_digest,
    semantic_digest,
)
from gemm_strategies import kernel_name
from gemm_types import BYTES, divup
from scheduler import coverage as strata
from scheduler.graph import Advisor, Graph
from scheduler.scenarios import classify, probe_gaps, profiles, steady_ranks
from scheduler.selection import representatives as select_representatives
from scheduler.space import shortlist
from scheduler.verifier import verify


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def explore(chosen, budget, evaluate, advisor, group_key=None, transfer=False):
    """Evaluate each seed once. Spend feedback budget only on admitted structures."""
    n = len(chosen) if budget.sweep else min(budget.structures, len(chosen))
    uncovered = {group_key(item) for item in chosen} if group_key else set()
    # Round-robin pool order guarantees one initial seed per nonempty group.
    n = max(n, len(uncovered))
    pending = chosen[n:]
    wave = [(item, None) for item in chosen[:n]]
    stale, best = 0, 0.0
    for turn in range(budget.iterations + 1):
        results = []
        for item, parent in wave:
            r = evaluate(item, turn, parent)
            if r:
                results.append((item, r))
                if group_key:
                    uncovered.discard(group_key(item))
        if turn == 0 and uncovered:
            # A rejected seed must not starve its group when neighbors or patience run out.
            keep = []
            for item in pending:
                k = group_key(item)
                if k not in uncovered:
                    keep.append(item)
                elif r := evaluate(item, turn, None):
                    results.append((item, r))
                    uncovered.remove(k)
            pending = keep
        if not pending:
            return "pool_exhausted"
        if turn == budget.iterations:
            return "iterations"
        now = max((r["rates"]["nominal"] for _, r in results), default=0.0)
        stale = stale + 1 if now <= best else 0
        best = max(best, now)
        if stale >= budget.patience:
            return "patience"
        wave = []
        for item, r in sorted(results, key=lambda pair: -pair[1]["rates"]["nominal"]):
            _, p, t, spec, _ = item
            b = r["bound"]
            if not transfer and r["objective"] == "steady" and b["efficiency"] >= budget.efficiency:
                continue
            # Same geometry, alternatives in the original constrained catalog.
            options = [
                o
                for o in pending
                if o[1] == p
                and o[2].wave_mn(p.dtype) == t.wave_mn(p.dtype)
                and (o[2].bk, o[2].waves_m, o[2].waves_n) == (t.bk, t.waves_m, t.waves_n)
            ]
            hints = ()
            if advisor:
                allowed = tuple(x[3] for x in options if x[2] == t)
                hints = tuple(x for x in islice(advisor.propose(spec, allowed), budget.beam) if x in allowed)

            def priority(other):
                _, _, tile, variant, _ = other
                if b["vmem_margin"] < 1e-5 or any(
                    n[0].startswith("load_") for n in b.get("critical_path", {}).get("nodes", [])
                ):
                    gain = (tile.prefetch > t.prefetch) + (variant.copies > spec.copies)
                    if spec.staged != "AB":
                        gain += tile.vgpr_buffers > t.vgpr_buffers
                else:
                    gain = (tile.vgpr_buffers > t.vgpr_buffers) + (tile.lds_buffers > t.lds_buffers)
                    gain += variant.read_lead > spec.read_lead
                return (tile == t and variant in hints, gain, variant.staged == spec.staged)

            for x in sorted(options, key=priority, reverse=True)[: budget.beam]:
                pending.remove(x)
                wave.append((x, r["id"]))
            if len(wave) >= budget.beam**2:
                break
        if not wave:
            return "efficiency_or_neighbors_exhausted"


def pair_lds(ir, hw, mapping=None):
    """Try the most widely shared even fragment axis, retaining a legal fallback."""
    if not ir.get("rings"):
        return "no_lds"
    if ir["waves_per_tg"] % 2:
        return "odd_waves"
    if "operand_layout" not in ir["resources"]:
        return "no_operand_layout"
    if mapping is None:
        mapping = knowledge_review.prepare()["controls"]["wave_pair_lds"]
    axes = ["AB".index(s) for s in knowledge_review.pair_axes(ir, mapping)]
    if not axes:
        return "no_even_axis"
    axis = max(axes, key=lambda i: ir["wave_grid_mn"][1 - i])
    ir["lds_pair_axis"] = "AB"[axis]
    try:
        analyze_resources(ir, hw)
    except ResourceLimit as exc:
        del ir["lds_pair_axis"]
        analyze_resources(ir, hw)
        return exc.resource
    return ir["lds_pair_axis"]


def search(
    rules,
    problem,
    hw,
    count,
    *,
    budget,
    scenarios,
    trace,
    describe,
    advisor: Advisor | None = None,
    objective=None,
    diverse=False,
    representatives=None,
    group_winners=False,
    portfolio=False,
    products_only=False,
    materialize_seeds=False,
    wave_range=None,
    knowledge_controls=None,
    pre_shuffle=False,
    wave_pair_lds=False,
    n_permutation=None,
    inst_prefetch_distance=None,
    synthesize=0,
    synthesis_space=None,
    coverage_axes=None,
    **query,
):
    if knowledge_controls is None:
        knowledge_controls = knowledge_review.prepare()["controls"]
    objective = objective or "steady"
    query.setdefault("ks", ())
    steady = objective == "steady"
    if not steady and (objective != "kernel" or problem is None):
        raise ValueError("整核目标要求固定 MNK")
    hw = dict(hw, cache_scenario=hw.get("cache_scenario", "dram"))
    coverage_axes = strata.resolve_axes(rules, coverage_axes, group_winners)
    if synthesize and not budget.sweep:
        # A successful ordinary seed must not trigger a stop before its
        # independently budgeted children are evaluated.
        from dataclasses import replace

        budget = replace(budget, sweep=True)
    if synthesize and synthesis_space is None:
        from .synthesis import load_space
        synthesis_space = load_space()

    def group_key(item):
        return strata.key(coverage_axes, item[2])

    def portfolio_key(item):
        _, _, t, s, _ = item
        key = (group_key(item), s.staged, t.lds_buffers)
        return (
            key
            + (t.vgpr_buffers, min(map(min, s.fragment_depths)) < t.vgpr_buffers, t.repeat_m == t.repeat_n)
            if s.fragment_depths
            else key
        )

    def pool(rules, query, evaluated=()):
        synthesis_seeds = [] if synthesize else None
        rescue = {} if synthesize and "streamed" in synthesis_space.get("allocations", ()) else None
        chosen, coverage, rejected, examples, groups = shortlist(
            rules,
            problem,
            hw,
            budget,
            trace,
            objective=objective,
            coverage_axes=coverage_axes,
            portfolio=portfolio,
            synthesis_seeds=synthesis_seeds,
            rescue=rescue,
            materialize_seeds=materialize_seeds,
            balance_memory=bool(wave_range),
            interior=bool(synthesize and "interior" in synthesis_space["leads"]),
            **query,
        )
        if synthesize and not (query.get("scope") and query["scope"].check_only):
            from .space import product_limit
            from .synthesis import extend

            scalar_entries = set()

            def admit(entry):
                _, p, t, spec, _ = entry
                scope = query.get("scope")
                if scope and not scope.admit(p, t, spec.staged, packed=True):
                    groups[group_key(entry)]["profile_missing"] += 1
                    coverage["rejected_after_path_expansion"] += 1
                    rejected["profile_missing"] += 1
                    examples["profile_missing"] = dict(detail="probe_requests")
                    return False
                if limit := product_limit(entry, hw, scalar_entries):
                    reason, value, cap = limit
                    coverage["rejected_after_path_expansion"] += 1
                    rejected[reason] += 1
                    examples.setdefault(reason, dict(needed=value, limit=cap))
                    return False
                return True

            chosen = extend(
                chosen,
                budget,
                synthesize,
                groups,
                group_key,
                coverage,
                synthesis_space,
                family=portfolio_key if portfolio else None,
                speculative=synthesis_seeds,
                rescue=rescue,
                profile=hw,
                admit=admit,
                scalar_entries=scalar_entries,
                evaluated=evaluated,
            )
        return chosen, coverage, rejected, examples, groups

    chosen, coverage, rejected, examples, groups = pool(rules, query)
    if query.get("scope") and query["scope"].check_only:
        return
    envs = dict(profiles(hw, scenarios)) if chosen else {}
    rows, frozen, stops = [], {}, []

    controls = {}

    def evaluate(item, turn, parent, packed=None, *, output=None, distance=inst_prefetch_distance):
        group = groups[group_key(item)]
        group["attempts"] += 1
        name, p, t, spec, one = item
        uniform = materialize_seeds and not getattr(spec, "cells", ())
        if uniform:
            from .synthesis import uniform_product

            try:
                spec = uniform_product(t, spec)
            except ValueError as exc:
                reason = "unsupported_seed"
                rejected[reason] += 1
                examples.setdefault(reason, str(exc))
                stops.append(dict(problem=asdict(p), tile=asdict(t), structure=asdict(spec),
                                  iteration=turn, parent=parent, rejection=str(exc)))
                trace.emit("pipeline_constraints", reason, tile=t, error=str(exc))
                return None
        graph = Graph(p, t, spec)
        order = graph.reference()
        report = dict(
            problem=asdict(p), tile=asdict(t), structure=asdict(spec), iteration=turn, parent=parent
        )
        report["graph"] = {key: sorted(deps) for key, deps in graph.deps.items()}
        stops.append(report)

        ir = lower_pipeline(p, t, t.vgpr_buffers, graph=graph, order=order)
        if packed:
            ir["pre_shuffle"] = report["pre_shuffle"] = packed
        try:
            if problem and materialize_seeds:
                lead = max(map(max, ir["schedule"]["structure"]["leads"]))
                if ir["tiles"] < max(ir["prefetch_tiles"], divup(lead, t.bk // ir["sub_k"])):
                    raise ValueError("Product 初始填充超出实际 K")
            if n_permutation:
                report["writeback_choices"] = product_options.plan_n16(
                    ir, hw, n_permutation, knowledge_controls["output"]["store_ring_slots"])
            elif output:
                ir["writeback"] = lds_writeback(ir, output["width_B"], output["fragments_per_pass"],
                                                 output["layout"])
            analyze_resources(ir, hw)
            if wave_pair_lds:
                report["wave_pair_lds"] = pair_lds(ir, hw, knowledge_controls["wave_pair_lds"])
            if distance is not None:
                ir["inst_prefetch_distance"] = distance
            resources = ir["resources"]
            if one and resources["resident_blocks_per_wgp_est"] != 1:
                raise ResourceLimit("one_wg", resources["resident_blocks_per_wgp_est"], 1)
            traversal = None
            if synthesize and problem is None and "rings" in ir:
                from dataclasses import replace
                from .traversal import scan

                orders = synthesis_space.get("grid_orders", ["N"])
                if packed:
                    orders = ["M" if t.m_fast else "N"]
                fast, traversal = scan(ir, p, hw, orders)
                if fast != t.m_fast:
                    t = replace(t, m_fast=fast)
                    ir["m_fast"] = fast
                    report["tile"] = asdict(t)
            checked = verify(ir)
            lifetime = lifetimes.analyze(ir, hw["vgpr_limit"])
        except ValueError as exc:
            report["rejection"] = str(exc)
            reason = exc.resource if isinstance(exc, ResourceLimit) else "invalid_schedule"
            rejected[reason] += 1
            examples.setdefault(reason, str(exc))
            trace.emit("pipeline_constraints", reason, tile=t, order=order, error=str(exc))
            return None
        identity = frozen_digest(ir)
        semantic = semantic_digest(ir)
        cid = "s_" + semantic[:16]
        if cid in frozen:
            coverage["duplicate_structures"] += 1
            return None
        costs = {}
        for label, profile in envs.items():
            score = evaluate_pipeline(ir, profile)
            loop = score["coreloop"]
            costs[label] = dict(
                cycles=loop["cycles"],
                vmem_margin=loop["bound"]["vmem_margin"],
                resource=loop["bound"]["resource"],
                recurrence=loop["bound"]["recurrence"],
                core_us=loop["us"],
                rate=loop["rate_Tops"] if steady else score["model_Tops"],
            )
            if label == "nominal":
                model = score
        m = model
        loop = m["coreloop"]
        bound = loop["bound"]
        report.update(
            id=cid,
            bottleneck=loop["bottleneck"],
            cycles=bound["cycles"],
            vmem_margin=bound["vmem_margin"],
            efficiency=bound["efficiency"],
        )
        work = loop["ir_work"]
        row = dict(
            id=cid,
            strategy=name,
            problem=ir["problem"],
            tile=asdict(t),
            family=(spec.staged or "direct") + f"/{t.lds_buffers}lds/{t.waves_m}x{t.waves_n}/{m['wave_mn']}",
            structure=asdict(spec),
            reference_order=order,
            semantic_sha256=semantic,
            objective=objective,
            checked_tiles=checked,
            rates={k: v["rate"] for k, v in costs.items()},
            scenarios=costs,
            ranks={},
            reasons=[],
            lifetime=lifetime,
            vgpr=m["vgpr_est"],
            lds_B=m["lds_bytes"],
            waves=m["waves"],
            bound={k: v for k, v in bound.items() if k not in ("edges", "windows")},
            barriers_per_tile=work["barriers"] / t.panels_per_batch,
            math_issue_fraction=loop["compute"]["cycles"] / loop["cycles"],
            active_workgroups=m["resident_blocks_per_wgp_est"],
            bottleneck=loop["bottleneck"],
            schedule_sha256=schedule_digest(ir),
        )
        row["device_cycles"] = m["device_us"] * hw["clock_MHz"]
        if wave_range:
            measured = hw.get("wmma_tg_cycles", {}).get(str(m["waves"]), {})
            row["compute_basis"] = (
                "operand_layout" if "operand_layout" in resources
                else "tg_period" if ir["instruction"].split()[0] in measured
                else "wave_scaled"
            )
        if packed:
            row.update(pre_shuffle=packed, matched_symbol=parent)
        elif pre_shuffle or "rings" in ir:
            controls[cid] = (name, p, t, item[3], one)
        if wave_pair_lds:
            row["wave_pair_lds"] = report["wave_pair_lds"]
        if distance is not None:
            row["inst_prefetch_distance"] = distance
        if "rings" in ir:
            row["product_space"] = product_options.space(ir, hw, knowledge_controls, inst_prefetch_distance, m["launch"])
            if "kernel_interval" in m["launch"]:
                row["best_kernel_cycles"] = min(r["kernel_cycles"] for r in row["product_space"]["outputs"]
                                                if not r["excluded"])
            if "writeback" in ir:
                row["writeback"] = ir["writeback"]
            if "kernel_interval" in m["launch"]:
                for key in ("kernel_interval", "epilogue_interval", "phase_cycles"):
                    row[key] = m["launch"][key]
            if output or distance != inst_prefetch_distance:
                row["control_parent"] = parent
                report["control_parent"] = parent
        if traversal:
            row["traversal"] = traversal
        if "rings" in ir:
            from scheduler.selection import rotation_period
            row["rotation_tiles"] = rotation_period(ir)
        if bound.get("math_fraction", 0) >= 1 - 1e-10:
            from scheduler.service_schedule import schedule
            row["joint_service"] = schedule(ir, p, hw, loop["cycles"])
            row["conservative_service"] = schedule(ir, p, hw, loop["cycles"], conservative=True)
            from scheduler.locality import needs_cases
            if needs_cases(hw, row):
                from scheduler.locality import CASES, assess, common_calendar
                for case in CASES:
                    row[case] = assess(ir, p, hw, loop["cycles"], case)
                row["common_calendar"] = common_calendar(ir, p, hw, loop["cycles"], row)
                from scheduler.control_envelope import audit
                row["control_calendar"] = audit(ir, p, hw, loop["cycles"], row)
                if hw.get("nominal_control") and row["control_calendar"].get(
                    "counter_calendar", {}).get("status") != "constructed":
                    from scheduler.control_envelope import construct_control
                    row["nominal_control"] = construct_control(ir, p, hw, loop["cycles"], nominal=True)
                if hw.get("service_stress") and row["control_calendar"].get(
                    "counter_calendar", {}).get("status") == "constructed":
                    from scheduler.service_stress import audit as stress_check
                    row["service_stress"] = stress_check(ir, p, hw, loop["cycles"])
            from scheduler.reuse_bound import diagnose
            if diagnostic := diagnose(ir, p, hw):
                row["reuse_window"] = diagnostic
        if uniform:
            row["uniform_seed"] = True
            report["uniform_seed"] = True
        impl = describe(p, t, m)
        for key in ("lds_pair_axis", "inst_prefetch_distance", "pre_shuffle", "writeback"):
            if key in ir:
                impl[key] = ir[key]
        impl["slots"] = f"fragment = (q × {graph.slices} + sub) % {graph.sets}" + (
            f"，{spec.staged} 的 copy = q % {spec.copies}，LDS = q % {t.lds_buffers}" if spec.staged else ""
        )
        if spec.fragment_depths:
            impl["slots"] = ir["indexing"]["slots"]
        impl["lds_offsets_B"] = {
            x: (0 if x == spec.staged[0] else m["block_mnk"][0] * t.bk * BYTES[p.dtype]) for x in spec.staged
        }
        impl["pipeline"] = "保持依赖、地址、槽和同步。可重排的参考顺序为 " + " ".join(order)
        impl["paths"] = {x: "lds" if x in spec.staged else "direct" for x in "AB"}
        impl["copy"] = "仅 LDS 侧由 TG 轮转搬运 16 B 包。直读侧按 wave 的 sub-K 片段搬运。"
        impl["panels"] = [
            f"{side} 的 {rows} 行/列 × {t.bk} 个 K 元素"
            for side, rows in zip("AB", m["block_mnk"])
            if side in spec.staged
        ]
        if spec.staged:
            pack = (
                f"每包 {16 // BYTES[p.dtype]} 个元素，行列号 r XOR "
                f"((pack × {max(1, 8 // (t.bk * BYTES[p.dtype] // 16))}) mod gcd(8,面板行列数))。"
            )
            impl["lds"] = f"{spec.staged} 按字母顺序紧排，每侧按 pack 分组，槽距 {m['stage_bytes']} B，{pack}"
        else:
            impl["lds"] = "无 LDS"
        if "rings" in ir:
            rings = ir["rings"]
            impl["rings"] = rings
            impl["lds_stride_B"] = m["lds_stride_B"]
            impl["fragment_depths"] = ir["fragment_depths"]
            if "fragment_pools" in ir:
                impl["fragment_pools"] = ir["fragment_pools"]
            impl["fragment_leads"] = {x: list(row) for x, row in zip("AB", spec.leads)}
            offset = 0
            descriptions = []
            for x in spec.staged:
                stride = m["lds_stride_B"][x]
                count = rings[x]["lds"]
                impl["lds_offsets_B"][x] = offset
                descriptions.append(f"{x} 起点 {offset} B，{count} 槽，槽距 {stride} B")
                offset += stride * count
            if offset != resources.get("input_lds_B", m["lds_bytes"]):
                raise ValueError("分侧 LDS 地址范围与资源分配不符")
            if descriptions:
                impl["lds"] = "各侧连续分配，" + "，".join(descriptions) + "，" + pack
        if "writeback" in ir:
            width = ir["writeback"]["width_B"]
            output = ir["writeback"]
            impl["lds"] = ("输入：" + impl["lds"] + f"。释放后每 wave 用 {output['layout']} 布局，"
                           f"物理容量 {output['fragments_per_pass']} 个 FP32 片段，"
                           f"按行转排，每 lane 读取 {width//4} 列后写回。C 基址按 {width} B 对齐。")
        entry = dict(
            symbol=cid,
            kernel_symbol=kernel_name(p, t, m, hw, packed) + "_auto_" + cid[2:],
            schedule_sha256=row["schedule_sha256"],
            ir_sha256=identity,
            semantic_sha256=semantic,
            strategies=[name],
            score_us=loop["us"] if steady else m["model_us"],
            score_Tops=row["rates"]["nominal"],
            problem=ir["problem"],
            tile=asdict(t),
            model=m,
            model_reference=references(p, hw),
            implementation=impl,
            frozen_ir=ir,
            launch_contract=constraints(m, p, packed, ir.get("writeback")),
        )
        if "service_contract" in hw:
            from .locality import evidence_digest

            entry["service_sha256"] = evidence_digest(identity, row)
        frozen[cid] = gzip.compress(encode(entry) + b"\n", compresslevel=2, mtime=0)
        group["legal"] += 1
        rows.append(row)
        return row

    stop = explore(
        chosen,
        budget,
        evaluate,
        advisor,
        portfolio_key if portfolio else group_key if coverage_axes else None,
        transfer=hw.get("transfer_objective", False),
    )
    if stop == "pool_exhausted" and len(stops) < coverage["eligible_before_budget"]:
        stop = "evaluation_budget" if len(stops) == budget.evaluations else "shortlist_exhausted"
    if not rows:
        raise ValueError(f"无合格自动流水，检查结构、预取和搜索范围 {dict(rejected)} {examples}")
    if wave_range and len(groups) > 1:
        # A range gets one broad sweep. Recreate the single-stratum parent
        # prefix only for the leading throughput cohort. The choice depends
        # exclusively on this run, before shuffling or accessing GPU results.
        from .selection import calibration_leaders

        leading = calibration_leaders(rows)
        broad = set(chosen)
        passes = []
        for waves, basis in sorted(leading.items()):
            focused = strata.restrict_waves(rules, waves)
            more, stats, denied, details, strata_groups = pool(focused, query, broad)
            extras = [item for item in more if item not in broad]
            passes.append(dict(waves=waves, basis=basis, pool=len(more), additional=len(extras)))
            # Counts describe all enumerated combinations including overlap.
            # Charge identical admissions only once to the exact evaluator.
            rejected.update(denied)
            for reason, sample in details.items():
                examples.setdefault(reason, sample)
            for key, extra in strata_groups.items():
                for field, n in extra.items():
                    if isinstance(n, int):
                        groups[key][field] = groups[key].get(field, 0) + n
            for key, value in stats.items():
                if key != "parent_tier":
                    coverage[key] += value
            for item in extras:
                evaluate(item, 1, None)
        coverage["wave_search"] = dict(broad_pool=len(chosen), refinements=passes)
        stop = "wave_frontier_exhausted"

    def rank(*, forecast=False):
        # Preserve steady leaders. Within a cohort compare finite-K cost per
        # useful operation, then periodic transfer and allocation pressure.
        # A scalar top-k must be in descending score order. Portfolio and
        # representative searches use the same numeric cohorts as classify().
        priorities = steady_ranks(rows) if portfolio or representatives or group_winners else {
            r["id"]: (-r["rates"]["nominal"], r["bound"].get("transfer_pressure", 0))
            for r in rows
        }
        def design_cycles(row):
            if not row.get("kernel_interval"):
                # Keep all fixed-kernel comparisons in cycles, including
                # backends without a software-pipelined store forecast.
                return row["device_cycles"]
            wb = row.get("writeback", {})
            for route in row["product_space"]["outputs"]:
                if all(route[k] == wb.get(k, default) for k, default in
                       (("layout", "direct"), ("width_B", 4), ("fragments_per_pass", 0))):
                    return route["kernel_cycles"]
            raise ValueError("缺少当前写回布局的设计周期")

        rows.sort(
            key=lambda r: (
                (r.get("best_kernel_cycles", r["device_cycles"]) if forecast and not steady
                 else design_cycles(r) if not steady
                 else priorities[r["id"]][0]),
                # Never replace a peak core representative with a longer K
                # simply because the fixed cost is better amortized there.
                0 if forecast else design_cycles(r) / (
                    r["problem"]["m"]*r["problem"]["n"]*r["problem"]["k"]),
                priorities[r["id"]][1],
                "control_parent" in r,
                r.get("conservative_service", {}).get("status") != "constructed",
                r.get("joint_service", {}).get("status") != "constructed",
                r.get("rotation_tiles", 0) >= r["problem"]["k"] / r["tile"]["bk"],
                lifetimes.priority(r["lifetime"]),
                r["vgpr"],
                r["lds_B"],
                r["barriers_per_tile"],
                r["id"],
            )
        )
        for i, row in enumerate(rows, 1):
            row["rank"] = i
            if portfolio:
                row["ranks"]["nominal"] = priorities[row["id"]][0]

    rank(forecast=portfolio)
    peak_queue = portfolio and steady
    if portfolio:
        from .selection import portfolio_representatives

        if peak_queue:
            # A subgroup winner is not necessarily a global co-winner.
            # Keep the full scored archive, limit only the expensive handoff.
            leaders = [r for r in rows if r["ranks"]["nominal"] == 1]
            if products_only:
                leaders = [r for r in leaders if r["structure"].get("cells")]
                if not leaders:
                    raise ValueError("no synthesized product at the global peak")
            portfolio_rows = portfolio_representatives(leaders, exploration=bool(synthesize))
            if count != "all":
                portfolio_rows = portfolio_rows[:int(count)]
        else:
            portfolio_rows = portfolio_representatives(rows, exploration=bool(synthesize))
            if rows[0] not in portfolio_rows:
                portfolio_rows.insert(0, rows[0])
            if count != "all":
                portfolio_rows = portfolio_rows[:int(count)]
        if pre_shuffle:
            # Match the leading representative of each load path. Keep the
            # original portfolio intact; packing is a separate physical ABI.
            from .selection import layout_controls

            pairs = {}
            for base in layout_controls(portfolio_rows):
                cid = base["id"]
                pairs[cid] = {}
                item = controls[cid]
                group = groups[group_key(item)]
                for packed in sorted(knowledge_controls["pre_shuffle"], key=lambda x: (len(x), x)):
                    for counter in (coverage, group):
                        for field in ("pool", "structures", "eligible_before_budget"):
                            counter[field] += 1
                    matched = evaluate(item, 2, cid, packed)
                    if matched is None:
                        raise ValueError(f"预排布对照生成失败 {cid}/{packed}")
                    if matched["structure"].get("cells") and not matched.get("uniform_seed"):
                        group["derived_pool"] += 1
                        coverage["derived_pool"] += 1
                        coverage["derived"] += 1
                        if matched["structure"].get("pools"):
                            coverage["streamed_pool"] += 1
                            coverage["streamed_proposals"] += 1
                    matched["reasons"].append(f"{cid} 的 {packed} 预排布对照")
                    pairs[cid][packed] = matched["id"]
                    portfolio_rows.append(matched)
            coverage["pre_shuffle"] = pairs
            rank()
            portfolio_rows.sort(key=lambda r: r["rank"])
        core_rows = [r for r in portfolio_rows if "product_space" in r and "pre_shuffle" not in r
                     and (not peak_queue or r["ranks"]["nominal"] == 1)]

        def materialize(base, output, distance):
            item = controls[base["id"]]
            group = groups[group_key(item)]
            for counter in (coverage, group):
                for field in ("pool", "structures", "eligible_before_budget"):
                    counter[field] += 1
            child = evaluate(item, 3, base["id"], output=output, distance=distance)
            if child is None:
                raise ValueError(f"Product 对照重建失败 {base['id']}")
            child["reasons"].append(f"{base['id']} 的单因素对照")
            child["rank"] = base["rank"]
            return child

        if core_rows and not n_permutation:
            extra, panels = product_options.handoff(core_rows, materialize)
            coverage["product_controls"] = panels
            pairs = sum(r["product_space"]["alternatives"] for r in core_rows)
            excluded = sum(r["product_space"]["excluded"] for r in core_rows)
            coverage["control_budget"] = dict(
                cores=len(core_rows), combinations=pairs, excluded=excluded,
                materialized=len(core_rows)+len(extra),
                uncovered=pairs-excluded-len(core_rows)-len(extra),
                policy="per-core best and matched single-axis comparisons",
            )
            portfolio_rows.extend(extra)
            rank()
            portfolio_rows.sort(key=lambda r: r["rank"])
    coverage["axes"] = coverage_axes
    coverage["groups"] = strata.summarize(groups) if coverage_axes else []
    if scope := query.get("scope"):
        scope.search_groups = coverage["groups"]
    best = classify(rows, budget.near)
    missing = probe_gaps(rows, hw)
    by_buffers, by_k, by_family, counts = {}, {}, {}, {}
    winners = []
    for rank, r in enumerate(rows, 1):
        r["rank"] = rank
        counts[r["strategy"]] = counts.get(r["strategy"], 0) + 1
        t = r["tile"]
        entry = dict(
            symbol=r["id"],
            problem=r["problem"],
            coreloop_k=t["bk"] * t["panels_per_batch"],
            rate_Tops=r["rates"]["nominal"],
            rank=rank,
        )
        key = tuple(r["waves"] if a == "waves_per_tg" else t[a] for a in coverage_axes)
        if groups[key]["best"] is None:
            groups[key]["best"] = entry
            winners.append(r)
        by_buffers.setdefault(t["lds_buffers"], entry)
        by_k.setdefault(r["problem"]["k"], entry)
        by_family.setdefault(r["family"], entry)
    ordered = rows
    if diverse:
        ordered = sorted(rows, key=lambda r: "structure" not in r["reasons"])
    selected = ordered[: len(rows) if count == "all" else int(count)]
    if portfolio:
        selected = portfolio_rows
        if products_only:
            selected=[r for r in selected if r["structure"].get("cells")]
            if not selected:
                raise ValueError("no eligible synthesized representatives")
    if representatives:
        selected = select_representatives(rows, representatives)
    if group_winners:
        selected = winners
        for row in selected:
            row["reasons"].append("覆盖组内名义第一")
    if peak_queue:
        if any(r["ranks"]["nominal"] != 1 for r in selected):
            raise ValueError("peak portfolio contains a non-leading pipeline")
        coverage["peak_only"] = True
    ids = {r["id"] for r in selected}
    for r in rows:
        trace.emit(
            "performance",
            "selected" if r["id"] in ids else "not_selected",
            candidate=r["id"],
            problem=r["problem"],
            tile=r["tile"],
            rank=r["rank"],
            rate_Tops=r["rates"]["nominal"],
            objective=objective,
            cycles=r["scenarios"]["nominal"]["cycles"],
        )
    coverage.update(
        attempts=len(stops),
        shortlisted=len(stops),
        legal=len(rows),
        not_shortlisted_including_duplicates=coverage["eligible_before_budget"] - len(stops),
    )
    if synthesize:
        evidence = []
        for wave, path in sorted({(r["waves"], r["structure"]["staged"]) for r in rows}):
            same = [r for r in rows if r["waves"] == wave and r["structure"]["staged"] == path]
            products = [r for r in same if r["structure"].get("cells") and not r.get("uniform_seed")
                        and "control_parent" not in r]
            specs = [r["structure"] for r in products]
            evidence.append(
                dict(
                    waves=wave,
                    path=path,
                    total=len(same),
                    derived=len(products),
                    tile_k=sorted({r["tile"]["bk"] for r in products}),
                    asymmetric=sum(len({r[1:] for r in s["rings"]}) > 1 for s in specs),
                    unequal_leads=sum(len(set(sum(s["leads"], ()))) > 1 for s in specs),
                    streamed=sum(bool(s.get("pools")) for s in specs),
                    rotating=sum(bool(s["phases"]) for s in specs),
                    best=products[0]["id"] if products else None,
                )
            )
        coverage["streamed_legal"] = sum(row["streamed"] for row in evidence)
        coverage["synthesis_paths"] = evidence
        coverage["derived_legal"] = sum(row["derived"] for row in evidence)
    if wave_pair_lds or inst_prefetch_distance is not None or "product_controls" in coverage:
        from collections import Counter

        coverage["product_options"] = {
            label: dict(
                wave_pair_lds=dict(Counter(r["wave_pair_lds"] for r in pool if "wave_pair_lds" in r)),
                inst_prefetch=sum("inst_prefetch_distance" in r for r in pool),
                distances=dict(Counter(str(r.get("inst_prefetch_distance", "default")) for r in pool)),
                outputs=dict(Counter(r.get("writeback", {}).get("kind", "direct_b32") for r in pool)),
                analyzed_pairs=sum(r["product_space"]["alternatives"] for r in pool
                                   if "product_space" in r and "control_parent" not in r),
            )
            for label, pool in (("scored", rows), ("selected", selected))
        }
    limits = asdict(budget)
    if wave_range or pre_shuffle or "product_controls" in coverage:
        extra = len(coverage.get("product_controls", {}))
        panels = sum(map(len, coverage.get("pre_shuffle", {}).values()))
        sweeps = 1 + len(coverage.get("wave_search", {}).get("refinements", ()))
        limits.update(
            evaluations=sweeps * budget.evaluations + panels + extra,
            product_controls=extra,
            per_sweep=budget.evaluations,
            sweeps=sweeps,
            layout_controls=panels,
        )
    info = dict(
        version=2,
        algorithm="macro-bound-v2",
        stop=stop,
        budget=limits,
        scenarios=scenarios,
        best_rates=best,
        coverage=dict(coverage),
        structures=stops,
        missing_probes=missing,
    )
    summary = dict(
        automatic=info,
        validation_order=[r["id"] for r in selected]
        if representatives or group_winners or portfolio
        else [selected[0]["id"]],
        validation=dict(
            policy="portfolio"
            if portfolio
            else "group_winners"
            if group_winners
            else "nominal_representatives"
            if representatives
            else "first",
            requested=len(selected) if group_winners or portfolio else representatives or 1,
            nominal_ties=sum(r["ranks"]["nominal"] == 1 for r in rows),
        ),
        objective=objective,
        diverse=diverse,
        ranking=("按主循环名义吞吐分组，同分比较整核单位工作周期" if steady else "按固定问题整核预测吞吐降序")
        + ("，同吞吐优先搬运压力较低的结构" if steady and hw.get("transfer_objective") else "")
        + "，再按稳态寄存器复用压力和可用片段余量排序",
        search_size=len(rows),
        strategy_dictionary=rules,
        strategy_counts=counts,
        rejected_counts=dict(rejected),
        rejection_examples=examples,
        best_by_buffers=by_buffers,
        best_by_k=by_k,
        best_by_pipeline=by_family,
    )
    return [unpack(frozen[r["id"]], r) for r in selected], summary, rows, frozen


def unpack(payload, row):
    item = json.loads(gzip.decompress(payload))
    item.update(
        model_rank=row["rank"], selection_reason="、".join(row["reasons"]) or "名义性能排序", assessment=row
    )
    return item
