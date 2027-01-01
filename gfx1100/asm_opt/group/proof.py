"""Narrow gfx1100 L1 proof for commuting ordinary LDS reads and matrix groups.

No VALU producer/consumer pair is reordered. No request crosses a wait or a
store. A DS read permutation needs a proven full drain on all paths.
"""

from ..analysis import wait_limits
from ..core import require
from ..isa import MATRIX
from ..reorder import versions

DS = "ds_load_b128"


def drain(program, graph, last, regs, counter="lgkm"):
    require(counter in ("vm", "lgkm"), "unknown drain counter")
    seen = set()
    active = set()
    stops = set()

    def visit(i):
        require(i not in active, "loop before guaranteed completion")
        if i in seen:
            return
        x = program.code[i]
        if wait_limits(x).get(counter) == 0:
            stops.add(i)
            return
        require(
            x.kind != "barrier" and counter not in wait_limits(x), "partial drain or publication"
        )
        require(not regs.intersection(x.reads + x.writes), f"{counter} destination touched before drain")
        require(
            x.op.startswith(
                (
                    "s_cmp_",
                    "s_cbranch_",
                    "s_sub_",
                    "s_branch",
                    "s_waitcnt",
                    "s_add",
                    "s_mov",
                    "s_lsh",
                    "s_mul",
                    "s_cselect",
                    "global_load_",
                    "ds_load_b",
                    "v_",
                )
            ),
            f"unproven instruction before drain {x.op}",
        )
        active.add(i)
        require(graph["successors"][i], "missing drain")
        for j in graph["successors"][i]:
            visit(j)
        active.remove(i)
        seen.add(i)

    for j in graph["successors"][last]:
        visit(j)
    require(stops, "no full drain")
    return sorted(stops)


def certify(program, graph, groups, order):
    if program.code[0].dep_mode == 2:
        from ..depctr import validate
        validate(program, order)

    code = program.code
    base = list(range(len(code)))
    require(sorted(order) == base, "not a permutation")
    pos = {i: j for j, i in enumerate(order)}
    for g in groups:
        a = pos[g.ids[0]]
        require(order[a : a + len(g.ids)] == list(g.ids), "split group " + g.name)
    # Reconstruct adjacent inversions independently of the proposer. Every
    # changed pair must commute. Fixed boundaries forbid crossing any other ISA.
    # Only the wave32 forms with the same eight-register operand ABI.
    # A change of matrix type has separate hazard rules.
    matrices = {x.op for x in code if x.kind == "wmma"}
    require(len(matrices) <= 1 and matrices <= MATRIX, "unsupported matrix family")
    opcodes = {DS} | matrices
    changed = [i for i in base if pos[i] != i]
    require(changed, "no change")
    for i in changed:
        require(code[i].op in opcodes and not code[i].fixed, "changed fixed instruction")
    for a in program.boundaries:
        require(set(order[:a]) == set(base[:a]), "crossed label")
    for i, x in enumerate(code):
        if x.op not in opcodes:
            require(
                pos[i] == i and all((j < i) == (pos[j] < i) for j in changed),
                "crossed fixed region",
            )
    require(
        [j for j in order if code[j].op in matrices] == [j for j in base if code[j].op in matrices],
        "matrix order changed",
    )
    for e in graph["edges"]:
        if e.distance or pos[e.src] < pos[e.dst]:
            continue
        require(
            e.kind == "Memory" and e.origin == "isa" and code[e.src].op == code[e.dst].op == DS,
            f"{e.kind} {e.src}->{e.dst}: {e.reason}",
        )
    require(versions(code, order) == versions(code, base), "data version drift")
    pairs = 0
    proofs = []
    for r in graph["regions"]:
        if not set(changed).intersection(r):
            continue
        require(set(order[r[0] : r[-1] + 1]) == set(r), "different control predicate")
        affected = set()
        for offset, i in enumerate(r):
            for j in r[offset + 1 :]:
                if pos[i] < pos[j]:
                    continue
                x, y = code[i], code[j]
                require(
                    x.op in opcodes and y.op in opcodes and DS in (x.op, y.op),
                    "unknown commutation",
                )
                require(
                    not (
                        set(x.writes).intersection(y.reads + y.writes)
                        or set(y.writes).intersection(x.reads + x.writes)
                    ),
                    "physical operand overlap",
                )
                affected.update(k for k in (i, j) if code[k].op == DS)
                pairs += 1
        if affected:
            regs = {reg for i in affected for reg in code[i].writes}
            require(len(regs) == 4 * len(affected), "DS tuple overlap")
            proofs.append(
                dict(reads=sorted(affected), full_wait=drain(program, graph, max(affected), regs))
            )
    require(proofs and pairs, "no certified local change")
    return dict(inversions=pairs, completion=proofs, rule="gfx1100-ordinary-ds-disjoint-wmma-v1")
