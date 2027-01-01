"""Advance a full VA drain and overlap independent work with the refill."""

from dataclasses import replace
from ..analysis import cfg
from ..bursts import _shared
from ..core import require
from ..depctr import DRAIN, validate
from .streams import stream
from .depctr import register_payload


def transparent(a, b):
    return a.text == DRAIN and a.dep_mode == 2 and register_payload(b)


def boundaries(p, loops):
    from gpu_sim.isa import decode

    active, cuts = _shared(loops)
    cuts.update(cfg(p)[1])
    for i, x in enumerate(p.code):
        if x.op == "s_clause":
            cuts.update(range(i, i + 1 + decode(x.text).width))
    return active, cuts


def validate_order(p, order, loops, *, repair=False):
    """Moving drains is opt-in. Preserve the entire non-register skeleton."""
    code = p.code
    require(sorted(order) == list(range(len(code))), "bad refill permutation")
    active, cuts = boundaries(p, loops)
    require(
        [i for i in order if not register_payload(code[i])]
        == [i for i, x in enumerate(code) if not register_payload(x)],
        "changed refill skeleton",
    )
    segment = 0
    regions = []
    for i, x in enumerate(code):
        if i in cuts or i not in active:
            segment += 1
        regions.append(segment)
        if i not in active:
            segment += 1
    for i, j in enumerate(order):
        require(regions[i] == regions[j], "refill crossed path boundary")
        if i != j:
            x = code[j]
            require(
                register_payload(x) or x.text == DRAIN or stream(x) is not None,
                "opaque refill boundary",
            )
    from ..depctr import _analyse
    from ..frontend import parse

    validate(p, mandatory=True)
    trial = replace(p, code=[replace(code[j], id=i) for i, j in enumerate(order)])
    missing = _analyse(trial, None, repair=repair)
    if missing:
        # The newly exposed use may reach another loop exit or a tail.
        # End each displaced reader interval before leaving the edited block.
        # Never insert on, or modify, an external path to repair such a use.
        pos = {j: i for i, j in enumerate(order)}
        missing = set()
        for i, j in enumerate(order):
            if i < j and code[j].text == DRAIN:
                missing.add(1 + max(pos[k] for k in range(i, j)))
        # Drop a guard only if the complete CFG needs no new repairs.
        # Check the actual expanded output separately, with no virtual cuts.
        for i in sorted(missing):
            if not _analyse(trial, None, repair=True, extra_drains=missing - {i}):
                missing.remove(i)
    require(
        not missing.intersection(cuts) and missing <= active,
        "guard outside dynamic interval",
    )
    edits = {order[i]: DRAIN + "\n    " + trial.code[i].text for i in missing}
    child = parse(p.render(order, edits, flat=True))
    validate(child, mandatory=True)
    expected = [x.text for x in trial.code]
    for i in sorted(missing, reverse=True):
        expected.insert(i, DRAIN)
    require([x.text for x in child.code] == expected, "refill instruction drift")
    require(
        child.labels
        == {name: pc + sum(i < pc for i in missing) for name, pc in p.labels.items()},
        "refill label drift",
    )
    return child, sorted(missing)


def windows(domain, loops):
    code = domain.p.code
    active, cuts = boundaries(domain.p, loops)
    active.intersection_update(domain.allowed)
    for scope in domain.scopes:
        cuts.update((scope[0], scope[-1] + 1))
    for anchor in sorted(active):
        if code[anchor].text != DRAIN or anchor in cuts:
            continue
        lo = anchor
        while lo not in cuts and lo - 1 in active and register_payload(code[lo - 1]):
            lo -= 1
        hi = anchor + 1
        while hi not in cuts and hi in active and stream(code[hi]) is not None:
            hi += 1
        if lo == anchor or hi == anchor + 1:
            continue
        # Only the independent suffix can leave this drain. Keep the entire
        # request stream in order. A later overwrite may still need another
        # drain, checked independently over the full CFG before admission.
        reads = set().union(*(set(x.reads) for x in code[anchor + 1 : hi]))
        writes = set().union(*(set(x.writes) for x in code[anchor + 1 : hi]))
        for j in range(anchor - 1, lo - 1, -1):
            x = code[j]
            if writes.intersection(x.reads + x.writes) or reads.intersection(x.writes):
                lo = j + 1
                break
        if lo < anchor:
            yield lo, anchor, hi


def propose(domain, loops):
    """Vary issue phase and lead, including one-operation perturbations."""
    parts = list(windows(domain, loops))
    seen = set()
    for lead in (None, 1, 2, 4):
        for mode in ("ahead", "even", "behind"):
            order = domain.ids.copy()
            for lo, fence, hi in parts:
                if lead:
                    lo = max(lo, fence - lead)
                alu = list(range(lo, fence))
                req = list(range(fence + 1, hi))
                merged = [fence]
                at = 0
                for i, op in enumerate(alu):
                    take = (
                        len(req)
                        if mode == "ahead"
                        else (i + int(mode == "even")) * len(req) // len(alu)
                    )
                    merged.extend(req[at:take])
                    merged.append(op)
                    at = take
                merged.extend(req[at:])
                order[lo:hi] = merged
            if parts and tuple(order) not in seen:
                seen.add(tuple(order))
                yield "refill_" + mode + "_" + str(lead or "all"), order


def neighbors(domain, loops, parent, offset=0, limit=8):
    """Perturb single request positions of a proven early refill.

    Keep the request subsequence and register subsequence each in order.
    Always use the original identities, then re-derive the necessary guards.
    """
    choices = []
    for lo, fence, hi in windows(domain, loops):
        seq = parent[lo:hi]
        if sorted(seq) != list(range(lo, hi)) or seq.index(fence) == fence - lo:
            continue
        for j in range(lo + seq.index(fence) + 1, hi - 1):
            a, b = parent[j : j + 2]
            if (a > fence) != (b > fence):
                choices.append(j)
    for k in range(min(len(choices), limit)):
        j = choices[(offset + k) % len(choices)]
        new = parent.copy()
        new[j], new[j + 1] = new[j + 1], new[j]
        yield "refill_step", new


def compose(domain, loops, layouts, limit=16):
    """Combine a drain advance with disjoint register/request interleaving.

    An ordinary layout can change opaque sites and request order. Only take
    closed sub-permutations that leave the refill skeleton intact. All final
    permutations still need the regular full refill proof (including guards).
    """
    reserved = {i for lo, _, hi in windows(domain, loops) for i in range(lo, hi)}
    if not reserved or limit <= 0:
        return
    code = domain.p.code
    spans = []
    for ids, *_ in domain.regions:
        start = ids[0]
        for i in ids:
            if i in reserved or not (register_payload(code[i]) or stream(code[i])):
                if i - start > 1:
                    spans.append((start, i))
                start = i + 1
        if ids[-1] > start:
            spans.append((start, ids[-1] + 1))
    if not spans:
        return
    seen = set()
    for source, layout in layouts:
        if not domain.accepts(layout):
            continue
        edits = []
        for a, b in spans:
            seq = layout[a:b]
            orig = list(range(a, b))
            if seq == orig or sorted(seq) != orig:
                continue
            if [i for i in seq if not register_payload(code[i])] != [
                i for i in orig if not register_payload(code[i])
            ]:
                continue
            edits.append((a, b, seq))
        if not edits:
            continue
        for name, order in propose(domain, loops):
            for a, b, seq in edits:
                order[a:b] = seq
            key = tuple(order)
            if key not in seen:
                seen.add(key)
                yield f"refill_mix_{source}_{name}", order
                if len(seen) >= limit:
                    return
