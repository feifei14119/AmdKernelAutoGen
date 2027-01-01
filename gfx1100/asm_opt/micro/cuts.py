"""Synchronized prefix moves over homologous traffic windows.

These are proposals. Domain admission is followed by independent ISA and
operator replay. No candidate ever exchanges instructions between regions.
"""

from collections import defaultdict
from itertools import groupby
from ..core import digest, require
from ..isa import resource
from .sync import FENCES
from .feedback import absolute_priority


def widths(size, threshold, focus=()):
    """Bisect uncovered intervals. Refine around real observations first."""
    require(size > 0 and threshold >= 3, "bad sweep bounds")
    points = []
    for w in focus:
        radius = max(1, size // threshold)
        for delta in (1, radius, max(1, radius // 2)):
            for x in (w - delta, w + delta):
                if 0 < x <= size and x not in points:
                    points.append(x)
    pending = [(1, size)]
    coarse = []
    while pending and len(coarse) < threshold:
        a, b = pending.pop(0)
        mid = (a + b) // 2
        coarse.append(mid)
        if mid > a:
            pending.append((a, mid - 1))
        if mid < b:
            pending.append((mid + 1, b))
    return list(dict.fromkeys(points + coarse + [1, size]))


def templates(domain):
    """Match the opcode stream and internal RAW topology, ignoring allocation."""
    code = domain.p.code
    pred = defaultdict(set)
    for e in domain.graph["edges"]:
        if e.kind == "RAW" and not e.distance:
            pred[e.dst].add(e.src)
    kinds = [resource(x) for x in code]
    cohorts = defaultdict(list)
    for ids, *_ in domain.regions:
        previous = {}
        for kind, run in groupby(ids, key=kinds.__getitem__):
            packet = list(run)
            if not kind or code[packet[0]].memory:
                continue
            start = packet[0]
            left = previous.get(kind, ids[0])
            previous[kind] = packet[-1] + 1
            traffic = [
                j for j in range(left, start) if code[j].memory or code[j].op in FENCES
            ]
            if not traffic:
                continue
            # Include address producers preceding the first request. Use a
            # backward slice, never infer dependencies from operand spelling.
            chain = set()
            stack = [j for j in traffic if code[j].memory]
            while stack:
                for j in pred[stack.pop()]:
                    if (
                        left <= j < start
                        and j not in chain
                        and kinds[j] in ("scalar", "vector")
                    ):
                        chain.add(j)
                        stack.append(j)
            for at in traffic:
                fence = code[at].op in FENCES
                inside = not fence and at > left and kinds[at - 1] == kinds[at]
                first = at == traffic[0]
                options = ["plain"]
                address = sorted(chain)
                if address and not inside:
                    options += ["before", "after"]
                for mode in options:
                    lo = min(at, address[0]) if mode != "plain" else at
                    # Moving a packet and a complete producer chain to the
                    # same gap can have two different issue orders.
                    tail = packet[-1] + 1
                    sig = tuple(
                        (code[j].op, tuple(sorted(k - j for k in pred[j] if lo <= k)))
                        for j in range(lo, tail)
                    )
                    anchor = code[at].text if fence else kinds[at]
                    key = (
                        kind,
                        mode,
                        anchor,
                        start - lo,
                        at - lo,
                        sig,
                        tuple(j - lo for j in address) if mode != "plain" else (),
                    )
                    cohorts[key].append((lo, at, start, tail, first, inside))
    for key, spans in cohorts.items():
        kind, mode, anchor, _, _, _, rel = key
        lo, at, start, tail, first, inside = spans[0]
        yield dict(
            group=digest(key)[:20],
            kind=kind,
            mode=mode,
            site=anchor,
            size=tail - start,
            copies=len(spans),
            starts=[s[2] for s in spans],
            offsets=[s[1] for s in spans],
            chain=list(rel),
            fence=code[at].op in FENCES,
            inside=inside,
            first=first,
            spans=spans,
        )


def move(domain, t, w):
    order = domain.ids.copy()
    for lo, at, start, tail, *_ in t["spans"]:
        prefix = list(range(start, start + w))
        address = [lo + i for i in t["chain"]]
        rest = [i for i in range(lo, start) if i not in address]
        split = sum(j < at for j in rest)
        block = address + prefix if t["mode"] == "before" else prefix + address
        order[lo : start + w] = rest[:split] + block + rest[split:]
    return order


def sweep(domain, history, threshold, limit, trace):
    """Bound attempts as well as scoring. Keep rejection and truncation distinct."""
    best = {}
    for row in sorted(history, key=absolute_priority):
        action = row.get("action", {})
        if "cut_group" in action:
            best.setdefault(action["cut_group"], action["width"])
    work = []
    for t in templates(domain):
        key = t["group"]
        focus = [best[key]] if key in best else []
        steps = widths(t["size"], threshold, focus)
        info = {k: v for k, v in t.items() if k != "spans"}
        info.update(widths=steps, attempts=[])
        trace.append(info)
        # Prefer joint motion at transition boundaries. The alternative
        # orders, interior anchors and singletons remain available.
        rank = (
            not focus,
            t["inside"],
            t["copies"] == 1,
            t["size"] == 1,
            not t["fence"],
            t["mode"] == "plain",
            not t["first"],
            -t["copies"],
        )
        work.append((rank, t, info))
    work.sort(key=lambda x: x[0])
    attempts = 0
    for ix in range(max((len(i["widths"]) for _, _, i in work), default=0)):
        for _, t, info in work:
            if attempts >= limit:
                return
            if ix >= len(info["widths"]):
                continue
            w = info["widths"][ix]
            attempts += 1
            order = move(domain, t, w)
            entry = dict(width=w, status="dependency")
            info["attempts"].append(entry)
            if not domain.accepts(order):
                continue
            entry["status"] = "eligible"
            action = dict(
                mechanism="cut",
                cut_group=t["group"],
                width=w,
                size=t["size"],
                copies=t["copies"],
                site=t["site"],
                kind=t["kind"],
                mode=t["mode"],
                inside=t["inside"],
                fence=t["fence"],
                first=t["first"],
            )
            yield "cut_" + t["kind"], order, action, entry
