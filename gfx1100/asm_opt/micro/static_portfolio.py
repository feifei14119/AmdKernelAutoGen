"""Static candidate composition shared by the online and offline workflows."""
from dataclasses import replace
from gpu_sim.engine import simulate
from gpu_sim.fast import Model
from .scoped import shortlist as search, unscored
from ..analysis import dependencies
from ..bursts import permutations, remap_loops, stronger_waits, variants
from ..core import digest, require
from ..frontend import parse
from ..reorder import edit
from .proof import certify


def shortlist(
    p, graph, allowed, seed, profile, cache, scopes, loops, limits, to_stream, waves, active_wgps, groups=(), wait_level=1
):
    def evaluate(row):
        perm, _ = edit(len(p.code), row["actions"], "L2", [])
        # Branches and loop positions stay fixed. This cheap view is for
        # prediction only. Admission rechecks the rendered program separately.
        trial = replace(p, code=[p.code[j] for j in perm])
        details = [
            simulate(
                profile,
                to_stream(trial, loop),
                steps=loop["period"],
                waves=waves,
                cache=cache,
                active_wgps=active_wgps,
                iterations=8,
            )
            for loop in loops
        ]
        return max(x["period"] for x in details), all(x["converged"] for x in details)

    return search(
        p,
        graph,
        allowed,
        seed,
        Model(profile, waves=waves, cache=cache, allow_shared_simd_proxy=True),
        scopes,
        loops,
        limits,
        evaluate,
        groups=groups,
        wait_level=wait_level,
    )


def portfolio(p, graph, allowed, loops, ranked, fallback):
    # Preserve tiny-budget controls from the original shortlist.
    if ranked is not None:
        rows, stats = ranked
        for j, row in enumerate(rows[1:]):
            if j == 2:
                yield from grouped(p, graph, allowed, loops)
            yield row["family"], row["actions"], dict(
                counts=stats,
                fast=row["fast"],
                steady=row["steady"],
                converged=row["converged"],
                scope="proposal_only",
            )
        if len(rows) <= 3:
            yield from grouped(p, graph, allowed, loops)
        return
    yield from grouped(p, graph, allowed, loops)
    for family, actions in fallback():
        yield family, actions, None


def grouped(p, graph, allowed, loops):
    for family, order in permutations(p, graph, allowed, loops):
        yield family, [
            dict(op="schedule_region", region=list(range(len(order))), order=order)
        ], None


def extend(p, parents, record, seen, rejected, budget, context, proposals, prove, readback, stage):
    ids = list(range(len(p.code)))
    for parent, program, order in parents:
        ctx = context(order)
        loops = ctx.loops()
        graph = dependencies(program, ctx.constraints(program))
        scopes = ctx.sync_scopes()
        accepted = 0
        controls = [(parent, program, order)]
        waits = list(stronger_waits(program, loops)) if budget >= 6 else []
        reserve = min(5 + len(waits), budget // 2) if budget >= 6 else budget // 3
        for family, actions, estimate in proposals(
            program, graph, ctx.allowed, scopes, loops, ctx.operation_groups()
        ):
            if accepted >= budget - reserve:
                break
            try:
                perm, fixes = edit(len(ids), actions, "L2", [])
                require(not fixes, "wait edits disabled")
                new = [order[j] for j in perm]
                require(digest(new) not in seen, "duplicate")
                proof = certify(
                    program, graph, perm, fixes, ctx.allowed, wait_level=1, scopes=scopes
                )
                proof["paths"] = digest(prove(new))
                source = program.render(perm)
                child = readback(p, source, new)
            except ValueError as e:
                rejected.append(dict(stage=stage, family=family, parent=parent, reason=str(e)))
                continue
            key = record(
                stage, parent, family, source, new, proof, child, loops, proposal=estimate
            )
            if family.startswith("burst_") or len(controls) == 1:
                controls.append((key, child, new))
            accepted += 1

        for family, child, proof in waits:
            proof["control"] = parent
            record(stage, parent, family, child.source, order, proof, child, loops)
            accepted += 1

        # Changing instruction count requires its own proof and PC reconstruction.
        # Keep the exact unhinted control for every tagged candidate.
        for key, control, sequence in controls:
            if accepted >= budget:
                break
            for family, source, proof in variants(control, loops):
                if accepted >= budget:
                    break
                proof["control"] = key
                record(
                    stage,
                    parent,
                    family,
                    source,
                    sequence,
                    proof,
                    parse(source),
                    remap_loops(loops, proof),
                )
                accepted += 1
