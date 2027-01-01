"""CFG and conservative register, completion and ordering constraints."""

import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from functools import lru_cache

from .core import Edge, require


def cfg(p):
    succ, blocks = {}, set(p.boundaries)
    for i, x in enumerate(p.code):
        out = [i + 1] if i + 1 < len(p.code) else []
        if x.op in ("s_endpgm", "s_setpc_b64", "s_branch"):
            out = []
        if x.op.startswith(("s_branch", "s_cbranch")):
            label = x.text.split()[-1]
            require(label in p.labels and p.labels[label] < len(p.code), "unresolved jump " + label)
            out.append(p.labels[label])
        if x.op.startswith(("s_branch", "s_cbranch", "s_endpgm", "s_setpc")):
            blocks.add(i + 1)
        succ[i] = sorted(set(out)) if len(out) > 1 else out
    return succ, sorted(blocks | {len(p.code)})


def liveness(code, succ):
    # Only cache dataflow facts, never a pass/fail decision. Snapshot the
    # actual CFG and operands, including synthetic and reordered programs.
    facts = tuple((tuple(x.reads), tuple(x.writes), tuple(succ[i])) for i, x in enumerate(code))
    if len(facts) > 4096:
        return [list(row) for row in _live.__wrapped__(facts)]
    return [list(row) for row in _live(facts)]


@lru_cache(maxsize=4)
def _live(facts):
    live = [set() for _ in facts]
    changed = True
    while changed:
        changed = False
        for i in reversed(range(len(facts))):
            reads, writes, targets = facts[i]
            out = set().union(*(live[j] for j in targets))
            before = (out - set(writes)) | set(reads)
            if before != live[i]:
                live[i] = before
                changed = True
    return tuple(tuple(sorted(s)) for s in live)


def regions(p):
    result, group = [], []
    for x in p.code:
        if x.id in p.boundaries or x.fixed:
            if len(group) > 1:
                result.append(group)
            group = []
        if not x.fixed:
            group.append(x.id)
    if len(group) > 1:
        result.append(group)
    return result


def wait_limits(x):
    if x.op == "s_waitcnt_vscnt":
        return {"vs": int(x.text.split(",")[-1], 0)}
    if x.op != "s_waitcnt":
        return {}
    if x.text.split()[-1] == "0":
        return {"vm": 0, "lgkm": 0, "exp": 0}
    return {c: int(n) for c, n in re.findall(r"(vm|lgkm|exp)cnt\((\d+)\)", x.text)}


def requests(code, succ):
    # May-outstanding sets. Partial waits retain every possible outstanding ID.
    pending = [set() for _ in code]
    # Unknown memory effects have no reliable destination list. Track each
    # counter separately until a full drain on every incoming path. This
    # prevents hoisting a request before a wait for e.g. an opaque FLAT load.
    opaque = [0] * len(code)
    unknown = [
        not x.counter and x.op.startswith((
            "global_", "ds_", "buffer_", "tbuffer_", "flat_", "image_",
            "scratch_", "s_load_", "s_buffer_", "s_sendmsg_rtn", "s_memtime",
            "s_memrealtime", "s_atc_probe", "s_dcache_",
        ))
        or bool(x.memory and re.search(r"\b(?:tfe|lds|gds)\b", x.text))
        for x in code
    ]
    work = list(reversed(range(len(code))))
    while work:
        i = work.pop()
        limits = wait_limits(code[i])
        out = {j for j in pending[i] if limits.get(code[j].counter) != 0}
        if code[i].counter:
            out.add(i)
        mask = int(limits.get("vm") != 0) | (int(limits.get("lgkm") != 0) << 1)
        remaining = 3 if unknown[i] else opaque[i] & mask
        for j in succ[i]:
            if not out <= pending[j] or remaining & ~opaque[j]:
                pending[j].update(out)
                opaque[j] |= remaining
                work.append(j)
    return {
        x.id: {
            "limits": wait_limits(x),
            "possible": sorted(pending[x.id]),
            **({"opaque": opaque[x.id]} if opaque[x.id] else {}),
        }
        for x in code
        if x.kind in ("wait", "barrier")
    }


def register_edges(code, succ):
    """Exact predecessor search per register, skipping unrelated instructions.

    A run ending at j can be scanned as an interval iff all its incoming steps
    after start[j] come solely from the preceding instruction. Fan-out does not
    change a backward walk. At joins and non-fallthrough edges visit every
    predecessor, keeping loop-carried and local paths separate.
    """
    pred = [[] for _ in code]
    for src, targets in succ.items():
        for dst in targets:
            pred[dst].append(src)
    start = list(range(len(code)))
    writes, reads = defaultdict(list), defaultdict(list)
    for i, x in enumerate(code):
        if pred[i] == [i - 1]:
            start[i] = start[i - 1]
        for reg in x.writes:
            writes[reg].append(i)
        for reg in x.reads:
            reads[reg].append(i)

    for x in code:
        srcs, dsts = set(x.reads), set(x.writes)
        for reg in srcs | dsts:
            defs = writes[reg]
            if not defs:
                continue
            uses = reads[reg]
            seen = set()
            stack = [(j, int(j >= x.id)) for j in pred[x.id]]
            while stack:
                j, back = stack.pop()
                if (j, back) in seen:
                    continue
                seen.add((j, back))
                first = start[j]
                upper = bisect_right(defs, j)
                writer = defs[upper - 1] if upper else -1
                if writer >= first:
                    if reg in srcs:
                        yield Edge(writer, x.id, "RAW", reg, back)
                    if reg in dsts:
                        yield Edge(writer, x.id, "WAW", reg, back)
                else:
                    stack.extend((k, back or int(k >= first)) for k in pred[first])
                if reg in dsts:
                    # Include a read-modify-write at the killing definition.
                    left = bisect_left(uses, max(writer, first))
                    for i in range(left, bisect_right(uses, j)):
                        yield Edge(uses[i], x.id, "WAR", reg, back)


def dependencies(p, extra=()):
    succ, blocks = cfg(p)
    edges = set(extra)
    for edge in extra:
        require(
            0 <= edge.src < len(p.code)
            and 0 <= edge.dst < len(p.code)
            and (edge.distance > 0 or edge.src < edge.dst),
            "invalid plugin edge",
        )
    edges.update(register_edges(p.code, succ))
    last = None
    for i, targets in succ.items():
        if len(targets) > 1 or targets and targets[0] != i + 1:
            for j in targets:
                edges.add(Edge(i, j, "Control", p.code[i].op, int(j <= i)))
    for x in p.code:
        if x.memory:
            if last is not None:
                edges.add(Edge(last, x.id, "Memory", "preserve request order"))
            last = x.id
    waits = requests(p.code, succ)
    for i, w in waits.items():
        for j in w["possible"]:
            if p.code[j].counter in w["limits"]:
                edges.add(Edge(j, i, "Async", p.code[j].counter, int(j >= i)))
    return {
        "blocks": blocks,
        "successors": succ,
        "live": liveness(p.code, succ),
        "regions": regions(p),
        "waits": waits,
        "edges": sorted(
            edges, key=lambda e: (e.dst, e.src, e.kind, e.reason, e.distance, e.origin)
        ),
    }
