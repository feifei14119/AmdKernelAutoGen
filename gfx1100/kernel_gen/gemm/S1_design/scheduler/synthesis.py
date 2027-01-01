"""Derive fragment lifetimes from the bipartite product, never from ISA patterns."""

from .pools import boundary, decode
import json
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from itertools import islice
from math import prod
from pathlib import Path

from gemm_types import instruction_mnk

from .coverage import fair_prefix
from .graph import Structure
from .program import ref, recycles_current_write


@dataclass(frozen=True)
class Product(Structure):
    cells: tuple = ()
    leads: tuple = ()
    rings: tuple = ()
    phases: tuple = ()


@dataclass(frozen=True)
class PooledProduct(Product):
    pools: tuple = ()


def uniform_product(tile, seed):
    """Materialize the unpartitioned GEMM in the same IR as its split variants.

    A seed describes storage and lookahead, not an existing instruction stream.
    This runs before graph construction, verification, costing or identity assignment.
    """
    m, n = tile.repeat_m, tile.repeat_n
    depths = seed.fragment_depths or (
        (tile.vgpr_buffers,) * m,
        (tile.vgpr_buffers,) * n,
    )
    leads = tuple(tuple(min(d, seed.read_lead) for d in row) for row in depths)
    rings = tuple(
        (side, tile.lds_buffers, seed.copies, tile.prefetch, seed.write_lead)
        for side in seed.staged
    )
    return Product(
        seed.staged,
        seed.copies,
        seed.write_lead,
        seed.read_lead,
        depths,
        (tuple(range(m * n)),),
        leads,
        rings,
    )


def partition(m, n, width, axis):
    """Choose a vertex, consume its remaining edges, then reconsider both sides."""
    todo = set(range(m * n))
    result = []
    while todo:
        vertices = {}
        for cell in sorted(todo):
            for side, i in enumerate(divmod(cell, n)):
                vertices.setdefault((side, i), []).append(cell)
        pivot = min(vertices, key=lambda k: (len(vertices[k]), k[0] != axis, k[1]))
        group = tuple(vertices[pivot][:width])
        todo.difference_update(group)
        result.append(group)
        axis = 1 - pivot[0]
    return tuple(result)


def operands(cells, n):
    return sorted({(x, j) for cell in cells for x, j in zip("AB", divmod(cell, n))})


DEFAULT_SPACE = Path(__file__).resolve().parents[1] / "search_space" / "synthesis.json"


def load_space(path=DEFAULT_SPACE):
    options = json.loads(Path(path).read_text())
    if isinstance(options, dict):
        options.setdefault("allocations", ["dedicated"])
        options.setdefault("phases", ["repeat"])
        options.setdefault("grid_orders", ["N"])
    choices = {
        "allocations": ("dedicated", "streamed"),
        "phases": ("repeat", "rotate"),
        "grid_orders": ("M", "N"),
        "pivots": ("A", "B"),
        "orders": ("release", "stripe", "diagonal"),
        "depths": ("seed", "alternate", "front", "minimal"),
        "leads": ("seed", "earliest", "stagger", "boundary", "interior", "last_use"),
        "rings": ("seed", "compact", "near"),
        "widths": ("full",),
    }
    if not isinstance(options, dict) or set(options) != choices.keys():
        raise ValueError(f"合成配置必须包含 {list(choices)}")
    for k, values in options.items():
        if (
            not isinstance(values, list)
            or not values
            or any(
                v not in choices[k] and not (k == "widths" and type(v) is int and v > 0)
                for v in values
            )
            or len(set(values)) != len(values)
        ):
            raise ValueError(f"非法或重复的合成轴 {k}")
    return options


@lru_cache(4096)
def grouping(m, n, width, axis, policy):
    if policy == "release":
        return partition(m, n, width, axis)
    major, minor = (m, n) if not axis else (n, m)
    groups = []
    for i in range(major):
        row = []
        for j in range(minor):
            a = (i + j) % major if policy == "diagonal" else i
            row.append(j * n + a if axis else a * n + j)
        groups.extend(tuple(row[k : k + width]) for k in range(0, minor, width))
    return tuple(groups)


def diagonal(*axes):
    """A bijective mixed-radix traversal. Short prefixes vary every nontrivial axis."""
    for k in range(prod(map(len, axes))):
        carry = k
        indices = []
        for values in axes:
            carry, digit = divmod(carry, len(values))
            indices.append(digit)
        shift = 0
        result = []
        for values, i in zip(axes, indices):
            result.append(values[(i + shift) % len(values)])
            shift += i
        yield tuple(result)


@lru_cache(8192)
def reuse_windows(layouts, banks, slices):
    """Sorted full-group gaps from final use to next use of the same slot.

    Count independent products, including any intervening K slices. A layout
    lasts a whole panel, whereas a fragment bank rotates every K slice.
    This only breaks proposal ties; the graph still decides feasibility.
    """
    m, n = map(len, banks)
    starts, ends = [], []
    for cells in layouts:
        first, last = {}, {}
        at = 0
        for group in cells:
            for cell in group:
                for key in enumerate(divmod(cell, n)):
                    first.setdefault(key, at)
                    last[key] = at + len(group)
            at += len(group)
        starts.append(first)
        ends.append(last)
    gaps = []
    for phase, last in enumerate(ends):
        for (axis, j), end in last.items():
            depth = banks[axis][j]
            advance, extra = divmod(depth, slices)
            for step, count in ((advance, slices - extra), (advance + 1, extra)):
                if count:
                    first = starts[(phase + step) % len(layouts)][axis, j]
                    gaps.extend([depth * m * n + first - end] * count)
    return tuple(sorted(gaps))


def final_use(spec, n):
    """Advance direct requests only when the last use leaves a later group."""
    from dataclasses import replace

    tail = {k for layout in (spec.cells, *spec.phases) for k in operands(layout[-1], n)}
    leads = tuple(
        tuple(
            d
            if x not in spec.staged and d > 1 and h == d - 1 and (x, j) not in tail
            else h
            for j, (h, d) in enumerate(zip(row, bank))
        )
        for x, row, bank in zip("AB", spec.leads, spec.fragment_depths)
    )
    return replace(spec, leads=leads)


def proposals(item, space=None):
    space = space or load_space()
    for name, p, t, s, one in base_proposals(item, space):
        if "last_use" in space["leads"]:
            advanced = final_use(s, t.repeat_n)
            if (
                advanced != s
                and min(
                    t.bk // instruction_mnk(p.dtype)[2], max(map(max, advanced.leads))
                )
                == s.read_lead
            ):
                yield name, p, t, advanced, one
        yield name, p, t, s, one


def base_proposals(item, space):
    name, p, t, s, one = item
    if p.dtype != "fp16":
        return
    m, n, d = t.repeat_m, t.repeat_n, t.vgpr_buffers
    depths = s.fragment_depths or ((d,) * m, (d,) * n)
    slices = t.bk // instruction_mnk(p.dtype)[2]
    shapes = tuple(
        dict.fromkeys(
            grouping(m, n, max(m, n) if w == "full" else w, "AB".index(x), policy)
            for x, w, policy in diagonal(
                space["pivots"], space["widths"], space["orders"]
            )
        )
    )

    if (
        "interior" in space["leads"]
        and "seed" in space["rings"]
        and "minimal" in space["depths"]
        and "seed" in space["depths"]
        and d > 1
        and not s.fragment_depths
        and len(s.staged) == 1
        and s.read_lead == min(slices, d - 1)
        and "repeat" in space.get("phases", ["repeat"])
    ):
        from dataclasses import replace

        # Keep a free generation between issuing the next direct read
        # and the consumption that frees its slot. Refill the staged side
        # close to consumption. Try small release groups first.
        banks = tuple(
            (1 if x in s.staged else d,) * len(row) for x, row in zip("AB", depths)
        )
        leads = tuple(
            (1 if x in s.staged else d - 1,) * len(row) for x, row in zip("AB", depths)
        )
        base = uniform_product(t, replace(s, fragment_depths=banks))
        interior = []
        for shape in sorted(
            shapes,
            key=lambda row: (-max(map(len, row)), reuse_windows((row,), banks, slices)),
            reverse=True,
        ):
            spec = replace(base, cells=shape, leads=leads)
            options = (
                tuple(boundary_variants(spec, n))
                if "boundary" in space["leads"]
                else ()
            )
            interior.append(tuple(reversed(options)) + (spec,))
        from itertools import zip_longest

        for layer in zip_longest(*interior):
            for spec in layer:
                if spec:
                    yield name, p, t, spec, one
    if set(space["leads"]) - {"last_use"} == {"interior"}:
        return

    def side_options(x, row):
        seen = set()
        for mode, advance, storage in diagonal(
            space["depths"],
            [v for v in space["leads"] if v not in ("boundary", "interior", "last_use")]
            or ["seed"],
            space["rings"] if x in s.staged else ("seed",),
        ):
            bank = tuple(
                v
                if mode == "seed"
                or mode == "alternate"
                and j % 2
                or mode == "front"
                and j == 0
                else 1
                for j, v in enumerate(row)
            )
            ring = ()
            if x in s.staged:
                load, write = t.prefetch, s.write_lead
                if storage == "near" and load:
                    load = write
                slots = (
                    t.lds_buffers
                    if one or storage == "seed" or t.lds_buffers == 1
                    else write + 1
                )
                copies = s.copies if storage == "seed" else max(1, load - write)
                ring = (x, slots, copies, load, write)
                lead = (
                    min(min(bank), slices)
                    if advance == "earliest"
                    else min(min(bank), s.read_lead)
                )
                leads = (lead,) * len(row)
            else:
                leads = tuple(
                    v
                    if advance == "earliest" or advance == "stagger" and j % 2
                    else min(s.read_lead, v)
                    for j, v in enumerate(bank)
                )
            key = bank, leads, ring
            if key not in seen:
                seen.add(key)
                yield key

    sides = [tuple(side_options(x, row)) for x, row in zip("AB", depths)]
    # Keep a compact side opposite a full ring early in the traversal.
    # Enumerate all legal pairs before crossing them with the partitions.
    pairs = []
    for a, b in diagonal(*sides):
        banks = (a[0], b[0])
        leads = (a[1], b[1])
        rings = tuple(r for r in (a[2], b[2]) if r)
        # Scalar catalog values denote physical maxima across the two sides.
        if max(map(max, banks)) != d:
            continue
        if rings and (
            max(r[1] for r in rings) != t.lds_buffers
            or max(r[2] for r in rings) != s.copies
            or max(r[3] for r in rings) != t.prefetch
        ):
            continue
        if min(slices, max(map(max, leads))) != s.read_lead:
            continue
        pairs.append((banks, leads, rings))
    if not pairs:
        return
    # Alternate between symmetric and asymmetric resources, shallow and deep
    # lookahead. Keep each category internally in deterministic axis order.
    categories = {}
    for pair in pairs:
        banks, leads, rings = pair
        category = (
            len({r[1:] for r in rings}) > 1,
            min(map(min, banks)) < d,
            max(map(max, leads)),
            min(map(min, leads)),
        )
        categories.setdefault(category, []).append(pair)
    # Preserve a mixed advance even when many depth variants share the
    # same uniform lookahead.
    for kind in (lambda k: k[2] != k[3], lambda k: k[0]):
        first = next((k for k in categories if kind(k)), None)
        if first is not None:
            categories = {first: categories[first], **categories}
    from itertools import zip_longest

    pairs = [p for row in zip_longest(*categories.values()) for p in row if p]
    modes = (
        space.get("phases", ["repeat"])
        if t.panels_per_batch > 1 and len(shapes) > 1
        else ["repeat"]
    )
    for i, (banks, leads, rings), mode in diagonal(range(len(shapes)), pairs, modes):
        cells = shapes[i]
        phases = (
            tuple(shapes[(i + j) % len(shapes)] for j in range(1, t.panels_per_batch))
            if mode == "rotate"
            else ()
        )
        spec = Product(
            s.staged,
            s.copies,
            s.write_lead,
            s.read_lead,
            banks,
            cells,
            leads,
            rings,
            phases,
        )
        if set(space["leads"]) - {"boundary", "interior"}:
            yield name, p, t, spec, one
        if "boundary" in space["leads"] and s.staged:
            for delayed in boundary_variants(spec, n):
                yield name, p, t, delayed, one


def boundary_variants(spec, n):
    """Move late-released staged inputs to the consuming slice.

    Only delay vertices that are never used in the first group. Their
    first use must allow useful work before the new operand is needed.
    Every phase uses the same choice of local vs prefetched operands.
    """
    from dataclasses import replace

    layouts = (spec.cells, *spec.phases)
    first = {v for phase in layouts for v in operands(phase[0], n)}
    # Publishing the next tile drains *all* current readers. A local read
    # in the last slice cannot precede an earlier publication.
    allowed = {
        x for x, row in zip("AB", spec.leads) if x in spec.staged and max(row) == 1
    }
    delayed = set()
    for offset in range(1, max(map(len, layouts))):
        before = len(delayed)
        for phase in layouts:
            if offset >= len(phase):
                continue
            delayed.update(
                v
                for v in operands(phase[-offset], n)
                if v[0] in allowed and v not in first
            )
        if len(delayed) == before:
            continue
        leads = tuple(
            tuple(0 if (x, j) in delayed else h for j, h in enumerate(row))
            for x, row in zip("AB", spec.leads)
        )
        yield replace(spec, leads=leads)


def allocation_period(p, t, spec):
    """TileK period of a proposed allocation before schedule lowering."""
    from .program import bank_period

    return bank_period(
        t.panels_per_batch,
        t.bk // instruction_mnk(p.dtype)[2],
        ((slots, copies) for _, slots, copies, _, _ in spec.rings),
        spec.fragment_depths,
        getattr(spec, "pools", ()),
    )


def extend(
    items,
    budget,
    per_seed,
    groups,
    key,
    coverage,
    space=None,
    *,
    family=None,
    speculative=(),
    rescue=None,
    profile=None,
    admit=None,
    scalar_entries=None,
    evaluated=(),
):
    """Reserve real evaluation slots for children without evicting coverage seeds.

    Speculative parents failed a uniform resource check. Only their children
    may be evaluated. The normal resource and lifetime checks still apply.
    """
    from itertools import zip_longest

    if scalar_entries is None:
        scalar_entries = set()
    if not per_seed:
        return items

    def interleave(queues):
        for layer in zip_longest(*queues):
            for entry in layer:
                if entry is not None:
                    yield entry

    # The shortlist is already stratified. Keep the first parent in every
    # required stratum, including every mechanism in portfolio mode.
    required, optional = {}, []
    for item in items:
        k = (family or key)(item)
        if k in required:
            optional.append(item)
        else:
            required[k] = item

    # First proposal of every parent before its second. Deduplicate equivalent
    # products even when their original catalogs or seed policies differ.
    # Enumerate complete prefixes. A later parent must not displace an
    # earlier identity merely because its proposal ordinal is smaller.
    from .pools import options

    config = space or load_space()
    allocations = config.get("allocations", ["dedicated"])

    def tiered():
        strata = {}
        sources = {"seed": items, "speculative": speculative, **(rescue or {})}
        for source, parents in sources.items():
            for parent in parents:
                group = key(parent)
                if group not in strata:
                    strata[group] = {axis: [] for axis in sources}
                strata[group][source].append(parent)
        for queues in strata.values():
            for i, layer in enumerate(zip_longest(*queues.values())):
                for source, parent in zip(queues, layer):
                    if parent is None:
                        continue
                    stream = (
                        proposals(parent) if space is None else proposals(parent, space)
                    )
                    for ordinal, entry in enumerate(islice(stream, per_seed)):
                        level = 1 << i.bit_length()
                        if (
                            source in ("seed", "speculative", "compact")
                            and "dedicated" in allocations
                        ):
                            yield level, ordinal, source, entry
                        if "streamed" in allocations:
                            name, p, t, s, one = entry
                            for pool in options(s, t.repeat_n):
                                yield level, ordinal, source, (name, p, t, pool, one)

    seen, layers, reachable = set(), {}, set()
    grid_entries = set()
    alternatives = set()
    compact_entries = set()
    for level, ordinal, source, entry in tiered():
        identity = entry[1:4]
        if identity in seen:
            continue
        seen.add(identity)
        k = key(entry)
        groups[k]["structures"] += 1
        coverage["structures"] += 1
        if admit and not admit(entry):
            coverage["derived_rejected"] += 1
            continue
        groups[k]["eligible_before_budget"] += 1
        coverage["eligible_before_budget"] += 1
        mechanism = family(entry) if family else (entry[3].staged, entry[2].lds_buffers)
        t, s = entry[2:4]
        asymmetric = len({r[1:] for r in s.rings}) > 1
        staggered = len(set(sum(s.leads, ()))) > 1
        variant = (t.bk, asymmetric, staggered, bool(s.phases), t.panels_per_batch)
        if source == "compact" and not getattr(s, "pools", ()):
            compact_entries.add(entry)
        if source == "alternative":
            alternatives.add(entry)
        if source == "tg":
            grid_entries.add(entry)
        reachable.add(k)
        layers.setdefault(level, []).append((ordinal, k, mechanism, variant, entry))

    # A group may be viable only through mixed-depth products.
    missing = reachable - {key(i) for i in items}
    if len(required) + len(missing) > budget.evaluations:
        raise ValueError(
            f"--evaluations={budget.evaluations} 不足以覆盖原始及仅派生可达分组"
        )

    def diversify(stream):
        # Front-load each physical distinction once. Then preserve the
        # stratified stream so small variants cannot monopolize the budget.
        seen = set()
        rest = []
        streamed = []
        grid = []
        dense = []
        opposite = []
        scalar_pool = []
        scalar_dense = []
        for entry in stream:
            t, s = entry[2:4]
            if entry in scalar_entries:
                (scalar_pool if getattr(s, "pools", ()) else scalar_dense).append(entry)
                continue
            if entry in alternatives:
                opposite.append(entry)
                continue
            if entry in compact_entries:
                dense.append(entry)
                continue
            if getattr(s, "pools", ()):
                (grid if entry in grid_entries else streamed).append(entry)
                continue
            tags = {
                ("ring", len({r[1:] for r in s.rings}) > 1),
                ("phase", bool(s.phases)),
                ("k", t.bk),
                ("lead", len(set(sum(s.leads, ()))) > 1),
                ("depth", min(map(min, s.fragment_depths))),
                ("lookahead", min(map(min, s.leads))),
            }
            if tags - seen:
                seen.update(tags)
                yield entry
            else:
                rest.append(entry)
        # Preserve high arithmetic reuse at each physical depth as well as
        # coverage. A high-reuse mixed allocation can have a short WAR cycle.
        # Separate it from uniform allocations before picking representatives.
        frontier, rings = {}, {}
        for entry in rest:
            t, s = entry[2:4]
            m, n = t.repeat_m, t.repeat_n
            reuse = m * n / (m + n)
            bm, bn = m * t.waves_m, n * t.waves_n
            full = bm * bn / (bm + bn)
            mixed = min(map(min, s.fragment_depths)) != t.vgpr_buffers
            key = (
                t.bk,
                t.vgpr_buffers,
                mixed,
                len({r[1:] for r in s.rings}) > 1,
                0 in sum(s.leads, ()),
                any(
                    1 < h < d
                    for row, bank in zip(s.leads, s.fragment_depths)
                    for h, d in zip(row, bank)
                ),
            )
            score = (
                reuse,
                full,
                min(map(min, s.leads)),
                min((r[3] for r in s.rings), default=0),
                min((r[2] for r in s.rings), default=0),
                -max(map(len, s.cells)),
                sum(row.count(0) for row in s.leads),
                reuse_windows(
                    (s.cells, *s.phases),
                    s.fragment_depths,
                    t.bk // instruction_mnk(entry[1].dtype)[2],
                ),
            )
            # The deepest ring often wins the lookahead tie. Retain
            # alternatives at each actual copy capacity before crossing
            # other degrees of freedom. No rings outside the catalog.
            if s.rings:
                capacities = tuple(
                    (copies, slots == 1, recycles_current_write(copies, load, write))
                    for _, slots, copies, load, write in s.rings
                )
                family = rings.setdefault(key, {})
                if capacities not in family or score > family[capacities][0]:
                    family[capacities] = (score, entry)
            if key not in frontier or score > frontier[key][0]:
                frontier[key] = score, entry
        reps = dict.fromkeys(
            entry
            for _, entry in sorted(frontier.values(), key=lambda x: x[0], reverse=True)
        )
        # Interleave across distinct parent families rather than spending
        # an entire tier on a single high-reuse geometry.
        neighbors = []
        compact = []
        for k in sorted(rings, key=lambda k: frontier[k][0], reverse=True):
            peers = [
                candidate
                for _, candidate in sorted(
                    rings[k].values(), key=lambda x: x[0], reverse=True
                )
                if candidate not in reps
            ]
            if peers:
                neighbors.append(peers)
                # Mix shorter physical cycles into the residual stream.
                # Keep the best reuse and capacity queues at their cadence.
                pivot = frontier[k][1]
                limit = allocation_period(*pivot[1:4])
                shorter = [e for e in peers if allocation_period(*e[1:4]) < limit]
                if shorter:
                    compact.append(
                        min(shorter, key=lambda e: allocation_period(*e[1:4]))
                    )

        # A separate stream protects short rotations made possible by
        # address sharing without displacing other capacity frontiers.
        def space_rank(entry):
            _, p, t, s, _ = entry
            slices = t.bk // instruction_mnk(p.dtype)[2]
            reuse = t.repeat_m * t.repeat_n / (t.repeat_m + t.repeat_n)
            window = min(slices * min(r[2] for r in s.rings), t.vgpr_buffers)
            return (
                all(r[3] > r[4] for r in s.rings),
                -allocation_period(p, t, s),
                reuse,
                window * t.repeat_m * t.repeat_n,
                -max(map(len, s.cells)),
                sum(row.count(0) for row in s.leads),
            )

        dense.sort(key=space_rank, reverse=True)
        scalar_dense.sort(key=space_rank, reverse=True)
        adjacent = dict.fromkeys(interleave(neighbors))
        residual = (e for e in rest if e not in reps and e not in adjacent)
        # Preserve dedicated capacity and reuse streams. Share the remaining
        # slots with independently ranked cyclic allocations.
        from .pools import prioritize

        leftovers = interleave(
            (
                interleave(
                    (
                        # Share space-saving and complementary-parent proposals.
                        # Keep the short-rotation stream independent of both.
                        interleave(
                            (dense, prioritize(opposite, profile, complementary=True))
                        ),
                        interleave(
                            (prioritize(scalar_pool, profile), residual, scalar_dense)
                        ),
                        compact,
                    )
                ),
                prioritize(streamed, profile),
                prioritize(grid, profile),
            )
        )
        yield from interleave((reps, leftovers, adjacent))

    def paths(families):
        queues = {}
        for variants in families.values():
            sample = next(iter(variants.values()))[0]
            queues.setdefault(sample[3].staged, []).append(
                interleave(variants.values())
            )
        return interleave(diversify(interleave(row)) for row in queues.values())

    remaining = budget.evaluations - len(required)
    quota = min(
        remaining,
        max(
            len(missing), (budget.evaluations + 1) // 2, budget.evaluations - len(items)
        ),
    )
    children = []
    taken = set()
    pending = set(missing)
    active = []
    width = max(1, len(groups))
    ceiling = 1 << ((budget.evaluations - 1) // width).bit_length()
    # Empty or exhausted strata may leave more parents for a live group.
    ceiling = max(ceiling, max(layers, default=1))
    level = 1
    while level <= ceiling and len(children) < quota:
        active.extend(layers.get(level, ()))
        total = level * width
        if total >= len(required):
            families = {}
            for _, k, mechanism, variant, entry in sorted(active, key=lambda x: x[0]):
                families.setdefault(k, {}).setdefault(mechanism, {}).setdefault(
                    variant, []
                ).append(entry)
            queues = {k: paths(f) for k, f in families.items()}
            for k, q in queues.items():
                if k in pending:
                    entry = next(q)
                    pending.remove(k)
                    children.append(entry)
                    taken.add(entry)
            target = min(
                quota - len(pending),
                min(total - len(required), max((total + 1) // 2, total - len(items))),
            )
            if len(children) < target:

                def fresh(stream):
                    return (item for item in stream if item not in taken)

                eligible = {k: fresh(q) for k, q in queues.items()}
                prior = Counter(map(key, children))
                for entry in fair_prefix(eligible, prior, target - len(children)):
                    children.append(entry)
                    taken.add(entry)
        level *= 2
    if pending:
        raise ValueError("missing derived-only coverage group")
    coverage["parent_tier"] = ceiling
    choices = {}
    for item in optional:
        choices.setdefault(key(item), []).append(item)
    originals = list(required.values())
    prior = Counter(map(key, originals + children))
    originals.extend(fair_prefix(choices, prior, remaining - len(children)))
    result = originals + children
    if evaluated:
        originals = [e for e in originals if e not in evaluated]
        children = [e for e in children if e not in evaluated]
    for group in groups.values():
        group["pool"] = group["derived_pool"] = 0
    for entry in originals + children:
        groups[key(entry)]["pool"] += 1
    for entry in children:
        groups[key(entry)]["derived_pool"] += 1
    coverage["pool"] = len(originals) + len(children)
    coverage["streamed_proposals"] = sum(
        bool(getattr(s, "pools", ())) for _, _, s in seen
    )
    coverage["streamed_pool"] = sum(bool(getattr(e[3], "pools", ())) for e in children)
    coverage["recycle_pool"] = sum(
        any(recycles_current_write(*r[2:]) for r in e[3].rings) for e in children
    )
    coverage["streamed_alternative_pool"] = sum(e in alternatives for e in children)
    coverage["scalar_pool"] = sum(e in scalar_entries for e in children)
    coverage["address_pool"] = sum(e in compact_entries for e in children)
    coverage["streamed_grid_pool"] = sum(e in grid_entries for e in children)
    coverage["derived"] = len(seen)
    coverage["derived_pool"] = len(children)
    coverage["derived_deferred"] = (
        len(seen) - coverage.get("derived_rejected", 0) - len(children)
    )
    coverage["seeds_deferred"] = len(items) - len(originals)
    coverage["proposals_per_seed"] = per_seed
    return result


@lru_cache(4096)
def incidence(cells, n):
    users, owners = {}, {}
    for g, group in enumerate(cells):
        for k in operands(group, n):
            users.setdefault(k, []).append(g)
        owners.update((cell, g) for cell in group)
    return users, owners


def issue(b, q, s):
    layout = (s.cells, *s.phases)

    def table(at):
        return incidence(layout[at % len(layout)], b.tile.repeat_n)

    cells = layout[q % len(layout)]
    users, _ = table(q)

    pools = decode(getattr(s, "pools", ()))
    last_local = boundary(users, pools)
    fences = {}
    by_side = {x: (slots, copies, d, w) for x, slots, copies, d, w in s.rings}
    delayed = []
    finish = [ref(f"accG{i}", q, b.slices - 1) for i in range(len(cells))]

    def load(x):
        _, copies, d, _ = by_side[x]
        target = q + max(1, d)
        free = ref("copy_free_" + x, target)
        deps = [ref("write_" + x, target - copies)]
        if not d:
            deps.extend(finish)
        b.emit(free, "wait_lds", after=deps)
        b.load_side(x, target, free)

    for x, slots, copies, d, w in s.rings:
        h = max(s.leads["AB".index(x)])
        fences.setdefault(h, []).append(x)
        published = ref(f"pub{h}" if b.sync else f"pub{h}_wait", q)
        if slots > 1 and recycles_current_write(copies, d, w):
            b.write(x, q + w, published)
        if d and not recycles_current_write(copies, d, w):
            load(x)
        if slots > 1 and d:
            if recycles_current_write(copies, d, w):
                load(x)
            else:
                b.write(x, q + w, published)

    def publish(h):
        sides = fences[h]
        readers = [
            ref(f"read_{x}{j}", q, r)
            for x, j in users
            if x in sides
            for r in range(b.slices)
        ]
        single = [x for x in sides if by_side[x][0] == 1]
        if single:
            # Reusing the sole slot requires a separate reader drain and
            # cross-wave release before any writer may overwrite it.
            released = b.fence(
                f"release{h}", q + 1, readers + ([] if b.tile.prefetch else finish)
            )
        for x in sides:
            slots, copies, d, w = by_side[x]
            if not d:
                load(x)
            if slots == 1:
                b.write(x, q + 1, released)
                if recycles_current_write(copies, d, w):
                    load(x)
            elif not d:
                b.write(x, q + 1, ref(f"pub{h}" if b.sync else f"pub{h}_wait", q))
        b.fence(f"pub{h}", q + 1, [ref("write_" + x, q + 1) for x in sides] + readers)

    def refill(x, j, at):
        a = "AB".index(x)
        depth = s.fragment_depths[a][j]
        lead = s.leads[a][j]
        published = max(s.leads[a])
        k, r = divmod(at + lead, b.slices)
        prior, vertex = (
            pools[x].neighbor(at + lead, j, -1)
            if x in pools
            else (at + lead - depth, j)
        )
        prev, old = divmod(prior, b.slices)
        previous, _ = table(prev)
        deps = [ref(f"accG{i}", prev, old) for i in previous[x, vertex]]
        addr = "waveM,subK" if x == "A" else "subK,waveN"
        staged = x in s.staged
        visible = (
            [ref(f"pub{published}" if b.sync else f"pub{published}_wait", k)]
            if staged
            else []
        )
        src = f"LDS_{x}[{{lds}}]" if staged else x

        def deferred(*args, **kwargs):
            delayed.append((args, kwargs))

        emit = deferred if staged and not b.tile.prefetch and k > q else b.emit
        emit(
            ref(f"read_{x}{j}", k, r),
            "ds_read" if staged else "global_load",
            [f"{src}[{addr}][{j}]"],
            [f"Vfrag_{x}[{{frag}}][{j}]"],
            visible + deps,
            after_issue=deps,
            operand=x,
            fragment=j,
            access_scope="wave",
        )

    for sub in range(b.slices):
        at = q * b.slices + sub
        for x, j in sorted(users):
            if not s.leads["AB".index(x)][j] and (
                x not in pools or pools[x].neighbor(at, j, -1)[0] < at
            ):
                refill(x, j, at)
        h = b.slices - sub
        if h in fences and b.tile.prefetch and not (pools and h == 1):
            publish(h)
        offset = 0
        for g, group in enumerate(cells):
            keys = operands(group, b.tile.repeat_n)
            waits = []
            for staged, kind in [(False, "vmem"), (True, "lds")]:
                needed = [
                    ref(f"read_{x}{j}", q, sub)
                    for x, j in keys
                    if (x in s.staged) == staged
                ]
                if needed:
                    wait = ref(f"ready{g}{kind}", q, sub)
                    b.emit(wait, "wait_" + kind, after=needed)
                    waits.append(wait)
            prior, old = divmod(at - 1, b.slices)
            _, owners = table(prior)
            release = [k for k in keys if users[k][-1] == g]
            tag = f"accG{g}"
            b.emit(
                ref(tag, q, sub),
                b.math,
                ["Vfrag_A[slot][i]", "Vfrag_B[slot][j]", "V_D[i,j]"],
                ["V_D[i,j]"],
                waits
                + [
                    ref(f"accG{i}", prior, old)
                    for i in sorted({owners[c] for c in group})
                ],
                count=len(group),
                acc_indices=list(group),
                acc_range=[offset, offset + len(group)],
                retire_fragments=g == len(cells) - 1,
                release=[list(k) for k in release],
            )
            offset += len(group)
            future = []
            for x, j in release:
                if x in pools:
                    target, nxt = pools[x].neighbor(at, j, 1)
                    if target == at:
                        refill(x, nxt, at)
                    elif s.leads["AB".index(x)][nxt]:
                        future.append((x, nxt))
                elif s.leads["AB".index(x)][j]:
                    future.append((x, j))
            if h == 1 and g == last_local and b.tile.prefetch:
                publish(h)
            for x, j in future:
                refill(x, j, at)

    if not b.tile.prefetch:
        for h in fences:
            publish(h)
        for args, kwargs in delayed:
            b.emit(*args, **kwargs)
