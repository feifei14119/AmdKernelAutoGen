"""Joint closure of actual release sets and first-use-aware packet cuts.

No launch model or operator vocabulary. Dispatch opportunities count in
independent vector operations. They are never evidence of retirement.
"""

from collections import defaultdict, deque

from ..analysis import cfg
from ..core import require
from ..depctr import DRAIN, mask, validate
from ..isa import registers, resource
from . import allocation, loan
from . import generations as g


def predecessors(code, ids):
    """Register RAW/WAW/WAR cover. No redefinition can bypass its readers."""
    reads = defaultdict(set)
    last = {}
    parents = {}
    for i in ids:
        x = code[i]
        pred = {last[r] for r in x.reads + x.writes if r in last}
        for r in x.writes:
            pred.update(reads[r])
            reads[r].clear()
            last[r] = i
        for r in x.reads:
            reads[r].add(i)
        parents[i] = pred
    return parents


def sortable(code):
    # Preserve positional delay hints and avoid creating a new matrix D -> A/B
    # adjacency, including on a CFG edge. Guide §4.6.9.1.
    destinations = set()
    sources = set()
    for x in code:
        if x.op == "s_delay_alu":
            return False
        if resource(x) == "matrix":
            operands = x.text.split(",")
            if len(operands) != 4:
                return False
            destinations.update(x.writes)
            for arg in operands[1:3]:
                sources.update(registers(arg))
        elif x.kind == "wmma":
            return False
    return destinations.isdisjoint(sources)


def verify_arithmetic(code, order, *, bridge=False, partial=False):
    """Operator replay invokes this on the parent, before any renaming."""
    from .witness import ONE
    before = [i for i, x in enumerate(code) if g.vector(x)]
    after = [i for i in order if g.vector(code[i])]
    if before == after:
        return
    require(sorted(after) == before and sortable(code), "unsupported arithmetic stream")
    pos = {j: i for i, j in enumerate(order)}
    section = []
    anchor = 0
    for i, x in enumerate(code):
        if (
            not g.vector(x)
            and x.text != DRAIN
            and not (partial and x.text == ONE)
            and not g.scalar(x)
            and not (bridge and x.op in ("s_barrier","s_waitcnt"))
            and g.stream(x) is None
        ):
            anchor = i
        section.append(anchor)
    require(
        all(section[pos[i]] == section[i] for i in before), "arithmetic crossed anchor"
    )
    require(
        all(
            pos[j] < pos[i]
            for i, prev in predecessors(code, before).items()
            for j in prev
        ),
        "arithmetic dependence",
    )


def future_accesses(p, *, protected=frozenset()):
    """Conflicts before a full drain on any path, including back edges.

    Optional proposed entry releases affect candidate bounds only. A final
    proof must validate the actual code, without any virtual protections.
    """
    succ, _ = cfg(p)
    pred = defaultdict(list)
    for i, js in succ.items():
        for j in js:
            pred[j].append(i)
    need = [0] * len(p.code)
    work = deque()
    for i, x in enumerate(p.code):
        if i in protected:
            continue
        if x.memory:
            need[i] = mask(x.text)
            if not x.memory.endswith(":W"):
                need[i] |= mask(x.text.split(",")[0]) << 256
        elif x.op.startswith(
            (
                "s_sendmsg_rtn",
                "flat_",
                "global_",
                "buffer_",
                "image_",
                "ds_",
                "scratch_",
                "tbuffer_",
                "exp",
            )
        ):
            need[i] = (1 << 512) - 1
        if need[i]:
            work.append(i)
    while work:
        i = work.pop()
        for j in pred[i]:
            if j not in protected and p.code[j].text != DRAIN and need[i] & ~need[j]:
                need[j] |= need[i]
                work.append(j)
    out = [0] * len(p.code)
    for j, targets in succ.items():
        for t in targets:
            out[j] |= need[t]
    return out


def first_use(code, loops):
    """Nearest subsequent reader before overwrite, in vector work, per path."""
    horizon = sum(len(loop["positions"]) for loop in loops) + 1
    first = {}
    for loop in loops:
        following = {}
        work = 0
        for i in reversed(loop["positions"]):
            x = code[i]
            if g.vector(x):
                work -= 1
            if x.memory and x.writes:
                lag = min(following.get(r, horizon) - work for r in x.writes)
                first[i] = min(lag, first.get(i, horizon))
            for r in x.writes:
                following.pop(r, None)
            for r in x.reads:
                following[r] = work
    return first


def window(code, seg, future, uses, extra, sort):
    alu = [i for i in seg if g.vector(code[i])]
    if not alu or not any(code[i].memory for i in seg):
        return None
    parents = predecessors(code, seg)
    for i in seg:
        parents[i].update(j for j in extra.get(i, ()) if j in seg)
    packets = []
    needs = {}
    rank = 0
    for i in seg:
        if g.vector(code[i]):
            rank += 1
            continue
        if not packets or code[i].text == DRAIN:
            packets.append([])
        packets[-1].append(i)
        if i in uses:
            needs[i] = uses[i] + rank
    by = {i: k for k, packet in enumerate(packets) for i in packet}
    due = {i: by.get(i, len(packets)) for i in seg}
    # An apparently local final wait can protect a later iteration, even when
    # the packet following it does not itself overwrite the retired source.
    release = set()
    if code[packets[-1][0]].text == DRAIN:
        for i in alu:
            x = code[i]
            if (mask(x.text.split(",")[0]) | (mask(x.text) << 256)) & future[
                seg.stop - 1
            ]:
                due[i] = len(packets) - 1
                release.add(i)
    for i in reversed(seg):
        for j in parents[i]:
            due[j] = min(due[j], due[i])
    if sort:
        alu = sorted(alu, key=due.get)
    loc = {i: j for j, i in enumerate(alu)}
    cuts = [[0, len(alu), packet] for packet in packets]
    if release:
        cuts[-1][0] = max(loc[i] + 1 for i in release)
    for i in seg:
        for j in parents[i]:
            if i in loc and j in by:
                cuts[by[j]][1] = min(cuts[by[j]][1], loc[i])
            if i in by and j in loc:
                cuts[by[i]][0] = max(cuts[by[i]][0], loc[j] + 1)
    if any(a > b for a, b, _ in cuts):
        return None
    weights = [min((needs[i] for i in x if i in needs), default=None) for x in packets]
    return alu, cuts, weights


def batches(alu, cuts, weights, groups):
    """Minimize delay relative to available first-use slack at fixed cut budget.

    A zero-cost ready prefix may launch before all arithmetic. Each later
    contiguous group uses its earliest jointly legal cut. Prefix maxima enforce
    nondecreasing cuts between adjacent groups.
    """
    n = len(cuts)
    if n > 128:
        return None
    earliest = []
    lo = 0
    for a, b, _ in cuts:
        lo = max(lo, a)
        if lo > b:
            return None
        earliest.append(lo)
    # A fixed group's earliest joint cut depends only on its final packet.
    # Build all suffix costs in quadratic rather than cubic time.
    penalties = []
    for end, lo in enumerate(earliest):
        row = [0.0] * (end + 1)
        total = 0.0
        for j in range(end, -1, -1):
            if weights[j] is not None:
                total += (lo - earliest[j]) / (1 + max(0, weights[j] - lo))
            row[j] = total
        penalties.append(row)
    dp = {0: (0, [])}
    for iteration in range(groups + 1):
        nxt = dp.copy()
        for start, (val, prev) in dp.items():
            hi = len(alu)
            for end in range(start, n):
                hi = min(hi, cuts[end][1])
                lo = earliest[end]
                if lo > hi or not iteration and lo:
                    break
                cost = penalties[end][start]
                if end + 1 not in nxt or val + cost < nxt[end + 1][0]:
                    nxt[end + 1] = (val + cost, prev + [lo] * (end - start + 1))
        dp = nxt
    if n not in dp:
        return None
    return g.merge(alu, [[q, q, c[2]] for q, c in zip(dp[n][1], cuts, strict=True)], 1)


def arrange(code, layout, key):
    alu, cuts, weights = layout
    if key == "joint":
        return g.placement(code, alu, cuts, "cohort", False)
    if key == "halves":
        step = (len(alu) + 1) // 2
        return g.merge(
            alu,
            [[min(hi, (lo + step - 1) // step * step), hi, v] for lo, hi, v in cuts],
            1,
        )
    return batches(alu, cuts, weights, key)


def variants(p, loops, *, allowed=None, scopes=(), extra=(), limit=12):
    if not p.code or p.code[0].dep_mode != 2 or limit <= 0:
        return
    validate(p, mandatory=True)
    loops = tuple(loops)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    extra = tuple(extra)
    requires = defaultdict(set)
    for edge in extra:
        require(
            0 <= edge.src < len(p.code)
            and 0 <= edge.dst < len(p.code)
            and edge.distance >= 0,
            "invalid plugin edge",
        )
        if not edge.distance:
            requires[edge.dst].add(edge.src)
    active, segs = g.ranges(p, loops, allowed, scopes)
    sort = sortable(p.code) and allocation.direct_versions(p)
    pool = loan.Pool(p)
    plans = []
    for mode in ("base", "fresh", "loan"):
        runs = (
            g.split(
                p, loops, active, segs, scopes, pool=pool if mode == "loan" else None
            )
            if mode != "base"
            else []
        )
        if mode != "base" and not runs:
            continue
        try:
            base, change = g.recolor(p, runs)
            if mode == "loan":
                loan.verify_versions(p, base, runs)
        except ValueError:
            continue
        future = future_accesses(base)
        uses = first_use(base.code, loops)
        prior = None
        for variable in [False, True] if sort else [False]:
            regions = [
                (s, w)
                for s in segs
                if (w := window(base.code, s, future, uses, requires, variable))
            ]
            if regions and regions != prior:
                plans.append((base, change, mode, variable, regions))
            prior = regions
    seen = set()
    for key in (2, "joint", "halves", 3, 1):
        for base, change, mode, variable, regions in plans:
            order = list(range(len(p.code)))
            for seg, w in regions:
                row = arrange(base.code, w, key)
                if row:
                    order[seg.start : seg.stop] = row
            sig = (mode, tuple(order))
            if sig in seen or all(i == j for i, j in enumerate(order)):
                continue
            seen.add(sig)
            try:
                child = g.replay(base, segs, order, extra, arithmetic=variable)
                if variable:
                    verify_arithmetic(p.code, order)
                if mode == "loan":
                    loan.verify_async(
                        child, {i for r in change["batch"] for i in loan.regs(r)}
                    )
            except ValueError:
                continue
            policy = f"frontier_{mode}_{int(variable)}_{key}"
            proof = {
                "depctr": {
                    "moves": {},
                    "limits": {},
                    "merged_order": order,
                    "merge_width": policy,
                    "arithmetic": variable,
                }
            }
            if change:
                proof["allocation"] = change
            if mode == "loan":
                proof["loan"] = True
            yield policy, child, proof
            limit -= 1
            if not limit:
                return
