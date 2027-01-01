"""Whole-use VGPR version splitting on straight-line, constant-EXEC paths."""

import re
from ..analysis import cfg, liveness
from ..bursts import _shared
from ..core import require
from ..frontend import parse
from ..isa import REG, registers, resource

COUNT = r"(?m)^(\s*\.amdhsa_next_free_vgpr\s+)(\d+)$"
META = r"(?m)^(\s*\.vgpr_count:\s+)(\d+)$"


def resize(source, old, new):
    if old == new:
        return source
    require(0 < old < new <= 256, "VGPR overflow")
    for pattern in (COUNT, META):
        require(
            [v for _, v in re.findall(pattern, source)] == [str(old)],
            "VGPR declaration mismatch",
        )
        source = re.sub(pattern, lambda m: m[1] + str(new), source)
    return source


def rewrite(text, lo, width, target):
    def sub(m):
        if m[1] != "v":
            return m[0]
        a = int(m[2] or m[4])
        b = int(m[3] or a)
        if b < lo or a >= lo + width:
            return m[0]
        require(
            lo <= a <= b < lo + width and not m[0].endswith((".l", ".h")),
            "partial operand",
        )
        d = target - lo
        return f"v[{a + d}:{b + d}]" if m[3] else f"v{a + d}"

    return REG.sub(sub, text)


def versions(p, loops):
    """Return definitions and all their users. No live-out or overlapping definitions."""
    active, cuts = _shared(loops)
    succ, blocks = cfg(p)
    live = liveness(p.code, succ)
    ends = sorted(cuts.union(blocks))
    for start in sorted(active):
        x = p.code[start]
        if resource(x) not in ("global:R", "ds:R"):
            continue
        stop = next(i for i in ends if i > start)
        # Adjacent definitions may feed one wider operand.
        group = set()
        for end in range(start, min(start + 16, stop)):
            y = p.code[end]
            if (
                resource(y) != resource(x)
                or not y.writes
                or group.intersection(y.writes)
            ):
                break
            group.update(y.writes)
            if any(not re.fullmatch("v[0-9]+", r) for r in group):
                break
            lo = min(int(r[1:]) for r in group)
            if group != {f"v{i}" for i in range(lo, lo + len(group))}:
                continue
            if any(group.intersection(z.reads) for z in p.code[start : end + 1]):
                continue
            touched = list(range(start, end + 1))
            consumed = set()
            for i in range(end + 1, stop):
                z = p.code[i]
                if (
                    group.intersection(z.writes)
                    or "exec" in registers(z.text)
                    or z.op.startswith(("s_setpc", "s_call", "s_swappc"))
                ):
                    break
                if group.intersection(z.reads):
                    if resource(z) not in ("matrix", "vector"):
                        break
                    try:
                        rewrite(z.text, lo, len(group), lo)
                    except ValueError:
                        break
                    touched.append(i)
                    consumed.update(group.intersection(z.reads))
                if consumed == group and all(
                    not group.intersection(live[j]) for j in succ[i]
                ):
                    yield lo, len(group), touched, end
                    break


def direct_versions(p):
    """Complete, unmasked direct VGPR lifetimes only, including implicit EXEC changes."""
    return not any(
        "exec" in registers(x.text) or "exec" in x.op or x.op.startswith((
            "v_movrel", "v_cmpx", "s_cbranch_join", "s_cbranch_g_fork",
            "s_cbranch_i_fork", "s_set_gpr_idx", "s_movrel", "v_readlane",
            "v_writelane", "s_call", "s_swappc",
        ))
        for x in p.code
    )


def candidates(p, loops, limit=6):
    if p.code[0].dep_mode != 2 or limit <= 0 or not direct_versions(p):
        return
    declarations = re.findall(COUNT, p.source)
    if len(declarations) != 1:
        return
    count = int(declarations[0][1])
    used = {
        int(r[1:])
        for x in p.code
        for r in registers(x.text)
        if re.fullmatch("v[0-9]+", r)
    }
    if not used or max(used) >= count:
        return
    # Reserve work-item VGPRs even when absent from explicit operands.
    used.update(range(3))
    ids = list(range(len(p.code)))
    emitted = 0
    for lo, width, sites, end in versions(p, loops):
        target = next(
            (
                a
                for a in range(3, 257 - width)
                if a % min(4, width) == 0 and used.isdisjoint(range(a, a + width))
            ),
            None,
        )
        if target is None:
            continue
        new = max(count, target + width)
        edits = {i: rewrite(p.code[i].text, lo, width, target) for i in sites}
        try:
            child = parse(resize(p.render(ids, edits, flat=True), count, new))
        except ValueError:
            continue
        require(
            child.labels == p.labels and child.boundaries == p.boundaries,
            "rename control drift",
        )
        require(
            [rewrite(z.text, target, width, lo) for z in child.code]
            == [z.text for z in p.code],
            "alpha equivalence",
        )
        yield (
            child,
            dict(
                lo=lo,
                width=width,
                target=target,
                sites=sites,
                end=end,
                before=count,
                after=new,
            ),
        )
        emitted += 1
        if emitted >= limit:
            return


def binary_fixes(original, order, change):
    if "batch" in change:
        fixes = {}
        for run in change["batch"]:
            for i in run["sites"]:
                j = order[i]
                fixes[j] = rewrite(fixes.get(j, original["pcs"][j]["asm"]),
                                   run["lo"], run["width"], run["target"])
        return fixes
    return {
        order[i]: rewrite(
            original["pcs"][order[i]]["asm"],
            change["lo"],
            change["width"],
            change["target"],
        )
        for i in change["sites"]
    }


def variants(p, loops, limit=6):
    """Split a version and move a guarding drain behind independent requests."""
    from ..depctr import DRAIN

    active, cuts = _shared(loops)
    cuts.update(cfg(p)[1])
    ids = list(range(len(p.code)))
    for j, (child, change) in enumerate(candidates(p, loops, limit)):
        first = change["sites"][0]
        moves = {}
        anchor = first - 1
        if anchor in active and first not in cuts and child.code[anchor].text == DRAIN:
            for dst in range(change["end"], first - 1, -1):
                if cuts.intersection(range(first, dst + 1)):
                    continue
                order = ids.copy()
                order.insert(dst, order.pop(anchor))
                try:
                    shifted = parse(child.render(order, flat=True))
                except ValueError:
                    continue
                require(
                    shifted.labels == child.labels
                    and [x.text for x in shifted.code]
                    == [child.code[i].text for i in order],
                    "shift drift",
                )
                child = shifted
                moves[str(anchor)] = dst
                break
        yield (
            "rename_" + str(j),
            child,
            dict(allocation=change, depctr=dict(moves=moves, limits={})),
        )


def repeated(p, loops):
    """Apply disjoint local splits together. Reuse one fresh range across blocks.

    Each repeated definition has the same original range, must have a complete
    local lifetime, and must reach its VALU consumers before leaving the block.
    Recheck the union: the prior consumer may still be reading the fresh range.
    """
    from ..depctr import DRAIN

    active, cuts = _shared(loops)
    cuts.update(cfg(p)[1])
    ids = list(range(len(p.code)))
    groups = {}
    for lo, width, sites, end in versions(p, loops):
        anchor = sites[0] - 1
        if (
            anchor in active
            and p.code[anchor].text == DRAIN
            and not cuts.intersection(range(anchor + 1, end + 1))
        ):
            groups.setdefault((lo, width), []).append((sites, end))
    if not any(len(g) > 1 for g in groups.values()):
        return
    seen = set()
    for _, change in candidates(p, loops):
        lo, width, target = change["lo"], change["width"], change["target"]
        group = groups.get((lo, width), [])
        if len(group) < 2 or (lo, width) in seen:
            continue
        seen.add((lo, width))
        if any(left[-1] >= right[0] for (left, _), (right, _) in zip(group, group[1:])):
            continue
        # Adjacent versions can still have outstanding VALU readers.
        # Also try alternating independent sets, including the wraparound.
        for phase, subset in enumerate((group, group[::2], group[1::2])):
            if len(subset) < 2:
                continue
            sites = [i for part, _ in subset for i in part]
            moves = {str(part[0] - 1): end for part, end in subset}
            edits = {i: rewrite(p.code[i].text, lo, width, target) for i in sites}
            order = ids.copy()
            for anchor, end in moves.items():
                order.insert(end, order.pop(int(anchor)))
            try:
                child = parse(
                    resize(
                        p.render(order, edits, flat=True),
                        change["before"],
                        change["after"],
                    )
                )
            except ValueError:
                continue
            require(
                child.labels == p.labels and child.boundaries == p.boundaries,
                "repeated control drift",
            )
            require(
                [rewrite(z.text, target, width, lo) for z in child.code]
                == [p.code[i].text for i in order],
                "repeated inverse mismatch",
            )
            record = dict(
                change, sites=sites, runs=[part for part, _ in subset], end=subset[0][1]
            )
            yield (
                f"rename_repeat_{lo}_{width}_{phase}",
                child,
                dict(allocation=record, depctr=dict(moves=moves, limits={})),
            )
