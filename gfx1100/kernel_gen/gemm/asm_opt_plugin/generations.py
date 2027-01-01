"""Bind generation proposals to the operator's certified parent and step IDs."""

from dataclasses import replace

from asm_opt.core import Edge, digest, require
from asm_opt.depctr import DRAIN, validate
from asm_opt.micro import allocation, depctr
from asm_opt.micro.generations import vector

# Only a guard emitted by guarded_edges may be discharged by the all-path
# Mode 2 proof. A second semantic edge on the same pair remains mandatory.
RELEASE_GUARD = "Mode 2 release guard"


class WaitGuard(Edge):
    """Plugin-generated conservative fence edge. A plain Edge stays mandatory."""

    __slots__ = ()


def fifo_constraints(parent, extra):
    """Re-prove only identified fence guards on this certified parent."""
    from asm_opt.micro import bridge

    waits = bridge.wait_view(parent, fifo=True)
    for edge in extra:
        if (
            type(edge) is WaitGuard
            and edge.origin == "gemm"
            and edge.kind == "Semantic"
            and not edge.distance
            and edge.src < edge.dst
            and bridge.fence(parent.code[edge.src])
            and vector(parent.code[edge.dst])
            and not bridge.blocked(parent, waits, edge.src, edge.dst)
        ):
            continue
        yield edge


def release_pair(x, y):
    return (x.text == DRAIN and x.dep_mode == 2 and vector(y)) or (
        y.text == DRAIN and y.dep_mode == 2 and vector(x)
    )


def constraints(parent, order, edges):
    """Translate original ID edges to positions in the certified permutation."""
    from .anchors import DrainGuard

    require(sorted(order) == list(range(len(parent.code))), "invalid generation parent")
    inverse = {j: i for i, j in enumerate(order)}
    for edge in edges:
        i, j = inverse[edge.src], inverse[edge.dst]
        if (
            edge.origin == "gemm"
            and edge.kind == "Semantic"
            and type(edge) is DrainGuard
            and edge.reason == RELEASE_GUARD
            and not edge.distance
            and release_pair(parent.code[i], parent.code[j])
        ):
            continue
        yield replace(edge, src=i, dst=j)


def replay(parent, child, change, extra, allowed, scopes, *, loops=None):
    """Recheck the operator skeleton in parent coordinates, including alpha edits.

    Caller already certified the parent and rebuilt a fresh generic proof.
    Neither a cached score nor a serialized permission can authorize a crossing.
    """
    ids = list(range(len(parent.code)))
    require("merged_order" in change["depctr"], "missing generation merge")
    merged, fixes = depctr.binary_order(ids, change)
    require(len(child.code) == len(ids) and not fixes, "unexpected wait edits")
    if "allocation" in change:
        a = change["allocation"]
        require(
            "batch" in a and all(set(run["sites"]) <= allowed for run in a["batch"]),
            "inactive generation",
        )
        fixes = allocation.binary_fixes(
            {"pcs": [{"asm": x.text} for x in parent.code]}, ids, a
        )
    require(
        [x.text for x in child.code]
        == [fixes.get(i, parent.code[i].text) for i in merged],
        "generation ISA drift",
    )
    require(
        parent.labels == child.labels and parent.boundaries == child.boundaries,
        "generation CFG drift",
    )
    moved = {i for i, j in enumerate(merged) if i != j}
    require(moved <= allowed, "generation escaped core")
    for scope in scopes:
        require({merged[i] for i in scope} == set(scope), "generation escaped step")
        moved.difference_update(scope)
    require(not moved, "generation outside step")
    pos = {j: i for i, j in enumerate(merged)}
    if change["depctr"].get("fifo"):
        require(change["depctr"].get("bridge") and change["depctr"].get("arithmetic"),
                "FIFO proof requires a stationary bridge")
        extra = tuple(fifo_constraints(parent, extra))
    require(
        all(e.distance or pos[e.src] < pos[e.dst] for e in extra),
        "generation violated operator edge",
    )
    # Both request order and scalar control are preserved. Changing either
    # would require an independent address or memory-order proof.
    arithmetic = change["depctr"].get("arithmetic", False)
    spanning = change["depctr"].get("bridge", False)
    runs = change.get("allocation", {}).get("batch", ())
    rotated = False
    if runs:
        from asm_opt.micro import loan, rotation

        if rotation.borrowed(parent, runs):
            if spanning:
                require(arithmetic, "rotation requires arithmetic replay")
                rotated = True
            else:
                require(change.get("loan") and rotation.targets(runs) <= loan.donors(parent),
                        "reused operand outside bridge")
    if arithmetic:
        from asm_opt.micro.frontier import verify_arithmetic

        if spanning:
            from asm_opt.micro.bridge import check
            fifo = change["depctr"].get("fifo", False)
            check(parent, merged, fifo=fifo)
            if fifo or rotated:
                from asm_opt.micro import generations

                require(loops is not None, "missing bridge paths")
                _, segments = generations.ranges(
                    parent, loops, allowed, scopes, include_fences=True
                )
                source = parent
                if runs:
                    if rotated:
                        source, record = rotation.prove(parent, loops, segments, runs)
                        loan.verify_async(child, rotation.targets(runs))
                    else:
                        source, record = generations.recolor(parent, runs)
                    require(record == change["allocation"], "bridge rename drift")
                    check(source, merged, fifo=fifo)
                expected = generations.replay(
                    source, segments, merged, extra, arithmetic=True, bridge=True
                )
                require(expected.source == child.source, "bridge replay drift")
        verify_arithmetic(parent.code, merged, bridge=spanning)
    for value in ((False,) if arithmetic else (False, True)):
        require(
            [i for i in ids if vector(parent.code[i]) == value]
            == [i for i in merged if vector(parent.code[i]) == value],
            "generation stream drift",
        )
    validate(child, mandatory=True)
    return digest([merged, fixes, child.source])


def reindex_after_waits(parent, order, proof, allowed, scopes, edges):
    """Lift a previously certified permutation across guard insertions only.

    A guard belongs to the same step as its successor. No new endpoint is
    substituted for an old edge. The inserted waits are immobile in bridge.
    """
    from asm_opt.bursts import expanded_order

    guards = proof.get("guards", [])
    ids = list(range(len(order)))
    require(
        len({"vmcnt", "lgkm", "ladder"}.intersection(proof)) == 1
        and not {"layer", "allocation", "depctr", "clauses"}.intersection(proof)
        and sorted(order) == ids
        and sorted(set(guards)) == guards
        and set(guards) <= set(allowed).intersection(ids)
        and len(order) + len(guards) == len(parent.code),
        "invalid wait coordinate change",
    )
    positions = expanded_order(ids, [dict(start=i) for i in guards])
    index = {j: i for i, j in enumerate(positions) if j >= 0}
    require(
        all(parent.code[index[i] - 1].op == "s_waitcnt" for i in guards),
        "missing inserted wait",
    )
    owners = [i if i >= 0 else guards[-i - 1] for i in positions]

    def lift(group):
        group = set(group)
        require({order[i] for i in group} == group, "permutation left step")
        return {i for i, j in enumerate(owners) if j in group}

    inverse = {j: index[i] for i, j in enumerate(order)}
    lifted = (replace(e, src=inverse[e.src], dst=inverse[e.dst]) for e in edges)
    return (
        lift(allowed),
        [sorted(lift(s)) for s in scopes],
        tuple(constraints(parent, list(range(len(parent.code))), lifted)),
    )
