"""Independent proposals for contiguous issue and explicitly marked VMEM clauses.

The former changes order and still requires normal certification. The latter
changes length, never order. Keep a control without hints for every experiment.
"""

from bisect import bisect_left

from gpu_sim.isa import check_load, decode

from .core import digest, require
from .frontend import parse
from .isa import resource
from .micro.scheduling import predecessors, windows


def _shared(loops):
    """Static positions and fallthrough edges intact on every supplied path."""
    seen, cuts = set(), set()
    for loop in loops:
        ids = list(loop["positions"])
        seen.update(ids)
        for j, i in enumerate(ids):
            if j == 0 or ids[j-1] != i-1:
                cuts.add(i)
            if j+1 == len(ids) or ids[j+1] != i+1:
                cuts.add(i+1)
    return seen, cuts


def remap_loops(loops, proof):
    """Positions are dynamic source IDs, including repeated traversals."""
    seen, cuts = _shared(loops)
    starts = []
    end = 0
    if "guards" in proof:
        starts = proof["guards"]
        require(starts == sorted(set(starts)) and set(starts) <= seen, "invalid guard sites")
    for row in proof.get("clauses", []):
        i, n = row["start"], row["count"]
        require(type(i) is int and type(n) is int and i >= end and 2 <= n <= 63,
                "invalid clause interval")
        end = i+n
        require(i in seen and not cuts.intersection(range(i+1, end)), "partial dynamic clause")
        starts.append(i)
    result = []
    for loop in loops:
        positions = []
        for i in loop["positions"]:
            k = bisect_left(starts, i)
            if k < len(starts) and starts[k] == i:
                positions.append(i+k)
                k += 1
            positions.append(i+k)
        result.append(dict(loop, positions=positions))
    return result


def _clauses(p, seen, cuts, cap):
    rows = []
    reads, writes = set(), set()
    n = 0
    for x in p.code:
        i = x.id
        if n and (i in cuts or n == cap):
            n = 0
        if i not in seen or resource(x) != "global:R":
            n = 0
            continue
        if not n:
            reads.clear()
            writes.clear()
        try:
            check_load(decode(x.text), reads, writes)
        except ValueError:
            n = 0
            continue
        n += 1
        if n == 2:
            rows.append(dict(start=i-1, count=2))
        elif n > 2:
            rows[-1]["count"] = n
    return rows


def _tokens(p):
    return [p.code[i].text if type(i) is int else i for i in p.lines
            if type(i) is not int or p.code[i].op != "s_clause"]


def variants(program, loops):
    """Insert only validated gfx11 S_CLAUSE hints. Input must be flat."""
    p = program
    if any(x.op == "s_clause" for x in p.code):
        return
    require(not any(x.stack for x in p.code), "expand assembly before clause insertion")
    seen, cuts = _shared(loops)
    cuts.update(p.boundaries)
    emitted = set()
    for cap in (63, 8, 4, 2):
        rows = _clauses(p, seen, cuts, cap)
        if not rows or digest(rows) in emitted:
            continue
        emitted.add(digest(rows))
        fixes = {r["start"]: f"s_clause {r['count']-1}\n    "+p.code[r["start"]].text for r in rows}
        source = p.render(list(range(len(p.code))), fixes, flat=True)
        q = parse(source)
        require(_tokens(p) == _tokens(q), "clause insertion changed source tokens")
        require([(x.id-j, decode(x.text).width)
                 for j, x in enumerate(y for y in q.code if y.op == "s_clause")]
                == [(r["start"], r["count"]) for r in rows], "clause proof mismatch")
        proof = dict(clauses=rows, original=digest(p.source), result=digest(source),
                     arbitration="uncalibrated")
        remap_loops(loops, proof)
        yield f"vmem_clause_{cap}", source, proof


def permutations(program, graph, allowed, loops):
    """Greedy topological bursts. No crossing memory, matrix, sync or path order.

    The caller must certify the result including plugin-specific constraints.
    """
    p = program
    seen, cuts = _shared(loops)
    blocks = sorted(set(graph["blocks"]) | cuts)
    eligible = set(allowed) & seen
    groups = windows(p, dict(graph, blocks=blocks), eligible, generic=True)
    base = list(range(len(p.code)))
    emitted = {tuple(base)}
    for preference in ("global:R", "ds:R", "matrix", "vector"):
        order = base.copy()
        for ws in groups:
            w = ws[0]
            kinds = [resource(p.code[i]) for i in w]
            if kinds.count(preference) < 2 or len(set(kinds)) < 2:
                continue
            need = predecessors(p, graph, ws)
            done = 0
            left = list(range(len(w)))
            for pos in w:
                ready = [j for j in left if not need[j] & ~done]
                require(ready, "cyclic burst window")
                j = next((j for j in ready if kinds[j] == preference), ready[0])
                done |= 1 << j
                order[pos] = w[j]
                left.remove(j)
        if tuple(order) not in emitted:
            emitted.add(tuple(order))
            yield "burst_" + preference.replace(":", "_"), order


def expanded_order(order, clauses):
    result = list(order)
    for j, row in enumerate(clauses):
        result.insert(row["start"] + j, -1 - j)
    return result


def check_hints(original, candidate, clauses, *, drains=False, lgkm=False, vmcnt=False, ladder=None, partial_va=False):
    """Verify identity by original instruction ID and relocated branch target."""
    require(original["metadata"] == candidate["metadata"], "metadata changed")
    rows = candidate["pcs"]
    old = original["pcs"]
    require(sorted(r["id"] for r in rows) == list(range(-len(clauses), len(old))),
            "clause instruction coverage")
    if partial_va:
        require(not (drains or lgkm or vmcnt) and ladder is None, "ambiguous partial wait")
    if ladder is not None:
        require(not (drains or lgkm or vmcnt) and len(ladder) == len(clauses), "bad ladder guards")
    for j, c in enumerate(clauses):
        r = rows[c["start"] + j]
        if ladder is not None:
            word = int(ladder[j], 16)
            require(r["id"] == -1-j and r["encoding"].upper() == ladder[j]
                    and (word & ~0xFC00 == 0xBF8903F7 or word & ~0x3F0 == 0xBF89FC07)
                    and word != 0xBF89FFF7,
                    "unexpected inserted ladder wait")
            continue
        if partial_va:
            require(r["id"] == -1-j and r["encoding"].upper() == "BF881F9F",
                    "unexpected inserted partial VA wait")
            continue
        if drains or lgkm or vmcnt:
            require(sum((drains, lgkm, vmcnt)) == 1, "ambiguous inserted wait")
            expected = "BF89FC07" if lgkm else "BF8903F7" if vmcnt else "BF880F9F"
            require(r["id"] == -1-j and r["encoding"].upper() == expected,
                    "unexpected inserted drain encoding")
            continue
        op, imm = r["asm"].split()
        require(r["id"] == -1-j and op == "s_clause" and int(imm, 0) == c["count"]-1,
                "unexpected clause encoding")

    def target(code):
        result = {}
        pcs = {r["pc"]: j for j, r in enumerate(code)}
        for r in code:
            if r["asm"].startswith(("s_branch", "s_cbranch")):
                offset = int(r["encoding"][-4:], 16)
                if offset >= 32768:
                    offset -= 65536
                pc = r["pc"] + 4 * (offset + 1)
                require(pc in pcs, "branch outside kernel")
                result[r["id"]] = pcs[pc]
        return result

    targets = target(old)
    relocated = target(rows)
    for r in rows:
        i = r["id"]
        if i < 0:
            continue
        if i in targets:
            dst = targets[i]
            require(r["encoding"][:-4] == old[i]["encoding"][:-4] and
                    relocated.get(i) == dst + sum(c["start"] < dst for c in clauses),
                    "branch relocation mismatch")
        else:
            require(r["encoding"] == old[i]["encoding"], "clause changed instruction")


def stronger_waits(p, loops):
    """A smaller vmcnt cannot expose pending data. Never loosen an existing wait."""
    import re

    active, _ = _shared(loops)
    pattern = re.compile(r"s_waitcnt vmcnt\(([0-9]+)\)(?: lgkmcnt\([0-9]+\))?")
    for family, divisor in (("vm_partial", 2), ("vm_drain", None)):
        fixes = {}
        for i in sorted(active):
            x = p.code[i]
            match = pattern.fullmatch(x.text)
            if not match or not (0 < int(match[1]) < 63):
                continue
            n = int(match[1]) // divisor if divisor else 0
            if divisor and not n:
                continue
            fixes[i] = x.text.replace(f"vmcnt({match[1]})", f"vmcnt({n})")
        if fixes:
            source = p.render(list(range(len(p.code))), fixes, flat=True)
            child = parse(source)
            require(child.labels == p.labels and
                    [x.text for x in child.code] == [fixes.get(x.id, x.text) for x in p.code],
                    "wait control drift")
            yield family, child, dict(stronger_waits={str(k): v for k, v in fixes.items()})


def wait_neighbors(program, loops):
    """Tighten one existing plain counter at a time. No new memory exposure."""
    import re
    active, _ = _shared(loops)
    for i in sorted(active):
        x = program.code[i]
        match = re.fullmatch(r"s_waitcnt (vm|lgkm)cnt\(([0-9]+)\)", x.text)
        if not match:
            continue
        kind, value = match.groups()
        n = int(value)
        if not 0 < n < 63:
            continue
        for target in sorted({0, n - 1}, reverse=True):
            text = f"s_waitcnt {kind}cnt({target})"
            source = program.render(list(range(len(program.code))), {i: text}, flat=True)
            child = parse(source)
            require(child.labels == program.labels and
                    [y.text for y in child.code] == [text if y.id == i else y.text for y in program.code],
                    "counter retiming drift")
            yield f"tighten_{kind}_{i}_{target}", child, dict(stronger_waits={str(i): text})
