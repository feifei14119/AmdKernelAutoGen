"""Joint local VGPR version splitting and batched VA releases in Mode 2."""

import re
from collections import defaultdict
from functools import lru_cache

from ..analysis import cfg
from ..bursts import _shared
from ..core import require
from ..depctr import DRAIN, validate
from ..frontend import parse
from ..isa import registers, resource
from ..reorder import versions as bindings
from . import allocation
from .streams import stream


@lru_cache(maxsize=16384)
def vector(x):
    return resource(x) in ("matrix", "vector") and all(
        r == "exec" or r.startswith("v") and r[1:].isdigit() for r in x.reads + x.writes
    )


def scalar(x):
    # Keep all scalar op order, including implicit condition writes. Only ordinary
    # VGPR-only computations can move around a scalar comparison here.
    return resource(x) == "scalar" or (
        x.writes == ("scc",)
        and re.fullmatch(r"s_cmp_(?:eq|lg|le|lt|ge|gt)_[ui]32 s[0-9]+, s[0-9]+", x.text)
    )


def ranges(p, loops, allowed, scopes, *, include_fences=False, include_partial=False):
    """Partition at branches, dynamic cuts, clauses, opaque ops and plugin scopes."""
    from gpu_sim.isa import decode

    active, cuts = _shared(loops)
    if allowed is not None:
        active.intersection_update(allowed)
    cuts.update(cfg(p)[1])
    if scopes:
        active.intersection_update(i for scope in scopes for i in scope)
        for scope in scopes:
            if not scope:
                continue
            cuts.update((scope[0], scope[-1] + 1))
    for i, x in enumerate(p.code):
        if x.op == "s_clause":
            active.difference_update(range(i, i + 1 + decode(x.text).width))
    segments = []
    first = None
    for i, x in enumerate(p.code):
        ok = i in active and (
            x.text == DRAIN
            or (include_partial and x.op == "s_waitcnt_depctr")
            or stream(x) is not None
            or vector(x)
            or scalar(x)
            or (include_fences and x.op in ("s_waitcnt", "s_barrier"))
        )
        if first is not None and (not ok or i in cuts):
            segments.append(range(first, i))
            first = None
        if ok and first is None:
            first = i
    if first is not None:
        segments.append(range(first, len(p.code)))
    return active, segments


def split(p, loops, active, segments, scopes, *, pool=None, prefer_bank=False):
    """Linear scan of fresh slots or certified transfer gaps. Only complete local uses."""
    declarations = re.findall(allocation.COUNT, p.source)
    if len(declarations) != 1:
        return []
    # The liveness proof assumes unmasked definitions and no indirect register access.
    if not allocation.direct_versions(p):
        return []
    count = int(declarations[0][1])
    used = {
        int(r[1:])
        for x in p.code
        for r in registers(x.text)
        if re.fullmatch(r"v[0-9]+", r)
    }
    if not used or max(used) >= count:
        return []
    used.update(range(3))
    free = set(range(256)) - used
    if not free and not pool:
        return []
    # Consider definitions which replace a physical source in the movable run.
    candidates = set()
    for seg in segments:
        reads = set()
        for i in seg:
            x = p.code[i]
            if vector(x):
                reads.update(x.reads)
            elif x.memory and reads.intersection(x.writes):
                candidates.add(i)
    if not candidates:
        return []
    assigned = []
    reserved = {}
    defs = set()
    for lo, w, sites, end in allocation.versions(p, loops):
        first = sites[0]
        if (
            first not in candidates
            or not defs.isdisjoint(range(first, end + 1))
            or not active.issuperset(range(first, sites[-1] + 1))
            or scopes
            and not any(
                set(scope).issuperset(range(first, sites[-1] + 1)) for scope in scopes
            )
            or any(stream(p.code[i]) is None for i in range(first, end + 1))
        ):
            continue
        alignment = min(w, 4)
        available = pool.free(p, first, sites[-1]) if pool else free
        starts = [
            k
            for k in sorted(available)
            if (prefer_bank or k % alignment == lo % alignment)
            and all(
                i in available and reserved.get(i, -1) < first for i in range(k, k + w)
            )
        ]
        if not starts:
            continue
        # On gfx1100, ordinary vector tuples use contiguous VGPRs. Their
        # bank residue is a throughput preference. Keep the original bank
        # whenever possible, with a separate opt-in alternative for holes.
        target = min(starts, key=lambda k: (k % alignment != lo % alignment, k))
        reserved.update(dict.fromkeys(range(target, target + w), sites[-1]))
        defs.update(range(first, end + 1))
        assigned.append({"lo": lo, "width": w, "target": target, "sites": sites})
    return assigned


def recolor(p, runs):
    if not runs:
        return p, None
    count = int(re.findall(allocation.COUNT, p.source)[0][1])
    high = max([count] + [a["target"] + a["width"] for a in runs])
    edits = {}
    for item in runs:
        for i in item["sites"]:
            edits[i] = allocation.rewrite(
                edits.get(i, p.code[i].text), item["lo"], item["width"], item["target"]
            )
    ids = list(range(len(p.code)))
    text = allocation.resize(p.render(ids, edits, flat=True), count, high)
    child = parse(text)
    require(
        p.labels == child.labels and p.boundaries == child.boundaries,
        "allocation changed CFG",
    )
    # Invert each edit at its exact sites, including multiple sources in a wide use.
    inverse = [x.text for x in child.code]
    for item in reversed(runs):
        for i in item["sites"]:
            inverse[i] = allocation.rewrite(
                inverse[i], item["target"], item["width"], item["lo"]
            )
    require(inverse == [x.text for x in p.code], "generation inverse mismatch")
    return child, {"before": count, "after": high, "batch": runs}


def windows(code, seg):
    """Find legal cut intervals along a fixed vector stream for each guarded packet."""
    alu = [i for i in seg if vector(code[i])]
    if (
        not alu
        or not any(code[i].text == DRAIN for i in seg)
        or not any(code[i].memory for i in seg)
    ):
        return None
    bounds = defaultdict(list)
    defs = defaultdict(list)
    for j, i in enumerate(alu):
        for reg in code[i].reads + code[i].writes:
            bounds[reg].append((i, j))
        for reg in code[i].writes:
            defs[reg].append((i, j))
    packets = []
    for i in seg:
        x = code[i]
        if vector(x):
            continue
        if not packets or x.text == DRAIN:
            packets.append([0, len(alu), []])
        packet = packets[-1]
        packet[2].append(i)
        for regs, index in ((x.writes, bounds), (x.reads, defs)):
            for r in regs:
                for v, j in index.get(r, ()):
                    if v < i:
                        packet[0] = max(packet[0], j + 1)
                    else:
                        packet[1] = min(packet[1], j)
        if packet[0] > packet[1]:
            return None
    return alu, packets


def merge(alu, packets, width, *, prefix=False, defer=False):
    """Group release deadlines; retain the earliest ready prefetch prefix."""
    out = []
    at = 0
    for start in range(0, len(packets), width):
        batch = packets[start : start + width]
        cap = min(r[1] for r in batch)
        cut = max(r[0] for r in batch)
        for lo, hi, items in batch:
            pos = max(at, cut if lo and cut <= cap else lo)
            if (
                prefix
                and not at
                and not pos
                and hi
                and (not defer or start or items != packets[0][2])
            ):
                pos = 1
            if pos > hi:
                return None
            out.extend(alu[at:pos])
            out.extend(items)
            at = pos
    out.extend(alu[at:])
    return out


def replay(p, segments, order, extra, *, arithmetic=False, bridge=False, partial=False):
    """Check the actual streams, register identities and all-path drain proof."""
    code = p.code
    if arithmetic:
        from .frontier import verify_arithmetic, predecessors
        verify_arithmetic(code, order, bridge=bridge, partial=partial)
    touched = set()
    for seg in segments:
        seq = order[seg.start : seg.stop]
        if seq == list(seg):
            continue
        if arithmetic:
            positions = {j:i for i,j in enumerate(seq)}
            require(all(positions[j] < positions[i] for i, pred in predecessors(code, seg).items() for j in pred),
                    "arithmetic packet dependence")
        touched.update(seg)
        require(sorted(seq) == list(seg), "crossed release segment")
        for v in ((False,) if arithmetic else (False, True)):
            require(
                [i for i in seg if vector(code[i]) == v]
                == [i for i in seq if vector(code[i]) == v],
                "stream drift",
            )
        require(
            bindings(code, seg) == bindings(code, seq),
            "changed register reaching definition",
        )
    require(
        all(i == j or i in touched for i, j in enumerate(order)),
        "moved inactive operation",
    )
    pos = {j: i for i, j in enumerate(order)}
    require(all(e.distance or pos[e.src] < pos[e.dst] for e in extra), "plugin edge")
    child = parse(p.render(order, flat=True))
    require(
        child.labels == p.labels
        and child.boundaries == p.boundaries
        and [x.text for x in child.code] == [code[i].text for i in order],
        "merged program drift",
    )
    validate(child, mandatory=True)
    return child


def placement(code, alu, packets, key, borrow):
    """Try late return and shared release cuts without changing either stream."""
    if key == "tail":
        last = packets[-1]
        if last[1] == len(alu) and code[last[2][0]].text == DRAIN:
            packets = packets[:-1] + [[len(alu), len(alu), last[2]]]
    if key in ("cohort", "late"):
        cut = max(lo for lo, _, _ in packets) if key == "cohort" else len(alu)
        packets = [
            [cut if code[items[0]].text == DRAIN and hi >= cut else lo, hi, items]
            for lo, hi, items in packets
        ]
    # Interleave a VALU after the store prefix, not before, so its VM_VSRC
    # interlock releases pending sources. Recheck on every CFG path.
    defer = borrow and any(code[i].memory.endswith(":W") for i in packets[0][2])
    width = {"full": len(code), "tail": 1, "cohort": 2, "late": 3}.get(key, key)
    return merge(alu, packets, width, prefix=key not in ("cohort", "late"), defer=defer)


def variants(
    p, loops, *, allowed=None, scopes=(), extra=(), limit=6, borrow=False, grouped=False
):
    """Borrow only dead transfer tuples, or request matched grouped controls.

    With neither option selected the established fresh/unchanged stream is
    unchanged. Grouped controls expose the new placement choices independently.
    """
    if not p.code or p.code[0].dep_mode != 2 or limit <= 0:
        return
    loops = tuple(loops)
    extra = tuple(extra)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    require(
        all(
            0 <= e.src < len(p.code) and 0 <= e.dst < len(p.code) and e.distance >= 0
            for e in extra
        ),
        "invalid plugin edge",
    )
    validate(p, mandatory=True)
    active, segments = ranges(p, loops, allowed, scopes)
    from . import loan

    pool = loan.Pool(p) if borrow else None
    if pool and not pool.eligible:
        return
    chosen = split(p, loops, active, segments, scopes, pool=pool)
    if borrow and not chosen:
        return
    seen = set()
    for runs in [chosen] if borrow else [chosen, []] if chosen else [[]]:
        try:
            base, change = recolor(p, runs)
            if borrow:
                loan.verify_versions(p, base, runs)
        except ValueError:
            continue
        choices = [(seg, w) for seg in segments if (w := windows(base.code, seg))]
        if not choices:
            continue
        standard = ("full", 2, 1)
        extended = ("cohort", "late", "tail")
        strategies = (
            extended + standard if borrow else extended if grouped else standard
        )
        for key in strategies:
            order = list(range(len(p.code)))
            for seg, (alu, packets) in choices:
                row = placement(base.code, alu, packets, key, borrow)
                if row:
                    order[seg.start : seg.stop] = row
            signature = (bool(change), tuple(order))
            if signature in seen or all(i == j for i, j in enumerate(order)):
                continue
            seen.add(signature)
            try:
                child = replay(base, segments, order, extra)
                if borrow:
                    loan.verify_async(child, {i for r in runs for i in loan.regs(r)})
            except ValueError:
                continue
            record = {"depctr": {"moves": {}, "limits": {}, "merged_order": order}}
            if change:
                record["allocation"] = change
            record["depctr"]["merge_width"] = key
            tag = f"rename_generations_{int(bool(change))}_{key}"
            if borrow:
                tag = f"rename_generations_loan_{key}"
                record["loan"] = True
            yield tag, child, record
            limit -= 1
            if limit == 0:
                return
