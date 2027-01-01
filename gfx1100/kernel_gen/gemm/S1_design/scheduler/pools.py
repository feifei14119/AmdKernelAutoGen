"""Cyclic allocation for streamed operands of a bipartite product."""

from dataclasses import dataclass
from itertools import product
from math import gcd


@dataclass(frozen=True)
class Pool:
    size: int
    order: tuple

    def slot(self, at, j):
        return (at * len(self.order) + self.order.index(j)) % self.size

    def neighbor(self, at, j, direction):
        distance, index = divmod(
            self.order.index(j) + direction * self.size, len(self.order)
        )
        return at + distance, self.order[index]

    def period(self, slices):
        return self.size // gcd(self.size, slices * len(self.order))


def decode(records):
    return {x: Pool(size, tuple(order)) for x, size, order in records}


def boundary(users, pools):
    """Last group that triggers a refill for this slice before publication."""
    return max(
        (
            users[x, j][-1]
            for x, pool in pools.items()
            for j in pool.order[: -pool.size]
        ),
        default=-1,
    )


def compatible(tables, pools, leads):
    for users in tables:
        last = boundary(users, pools)
        for x, pool in pools.items():
            for j in pool.order:
                delta, nxt = pool.neighbor(0, j, 1)
                end = users[x, j][-1]
                if not delta and end >= users[x, nxt][0]:
                    return False
                if delta and leads[x][nxt] and end < last:
                    return False
        for x in leads:
            if (
                x not in pools
                and max(leads[x]) == 1
                and any(h and users[x, j][-1] < last for j, h in enumerate(leads[x]))
            ):
                return False
    return True


def options(spec, n):
    """Use earliest consumers to order a stream. Every phase must be safe."""
    from .synthesis import incidence, PooledProduct

    tables = [incidence(layout, n)[0] for layout in (spec.cells, *spec.phases)]
    choices = []
    for x, depths in zip("AB", spec.fragment_depths):
        side = [None]
        if x in spec.staged and max(depths) == 1 and len(depths) > 1:
            order = tuple(
                sorted(
                    range(len(depths)),
                    key=lambda j: (tables[0][x, j][0], tables[0][x, j][-1], j),
                )
            )
            for size in range(len(order) - 1, 0, -1):
                side.append((x, size, order))
        choices.append(side)
    for combination in product(*choices):
        records = tuple(c for c in combination if c)
        if not records:
            continue
        pools = decode(records)
        leads = dict(zip("AB", spec.leads))
        for x, pool in pools.items():
            leads[x] = tuple(
                int(any(table[x, j][0] == 0 for table in tables))
                for j in range(len(pool.order))
            )
            if any(leads[x][j] for j in pool.order[pool.size :]):
                break
        else:
            if compatible(tables, pools, {x: leads[x] for x in spec.staged}):
                yield PooledProduct(
                    **dict(vars(spec), pools=records, leads=tuple(leads.values()))
                )


def refill_windows(spec, slices):
    """Minimum intervening product count before each kind of slot is reused.

    Rank only. Do not assume a clock, an instruction sequence, or that
    memory can always be served within these windows.
    """
    from .synthesis import incidence

    m, n = map(len, spec.fragment_depths)
    tables = []
    for cells in (spec.cells, *spec.phases):
        users, _ = incidence(cells, n)
        offsets = [0]
        for group in cells:
            offsets.append(offsets[-1] + len(group))
        tables.append(
            {v: (offsets[g[0]], offsets[g[-1] + 1]) for v, g in users.items()}
        )
    pools = decode(spec.pools)
    global_gaps = [copies * slices * m * n for _, _, copies, _, _ in spec.rings]
    local_gaps = []
    for phase, table in enumerate(tables):
        for (side, j), (_, end) in table.items():
            depth = spec.fragment_depths["AB".index(side)][j]
            advance, owner = (
                pools[side].neighbor(0, j, 1) if side in pools else (depth, j)
            )
            gaps = local_gaps if side in spec.staged else global_gaps
            for offset in {advance // slices, (advance + slices - 1) // slices}:
                start = tables[(phase + offset) % len(tables)][side, owner][0]
                gaps.append(advance * m * n + start - end)
    return min(global_gaps), min(local_gaps)


def isolated_cycles(p, t, profile):
    """Single-TileK L2 demand with no panel or inter-TG sharing.

    A proposal hint only. The complete cost model still accounts for
    wave copies, cache occupancy and every path's access scope.
    """
    from gemm_types import BYTES, OP, divup, instruction_mnk
    from gemm_costs import panel_bytes

    waves = t.waves_m * t.waves_n
    op = OP[p.dtype].split()[0]
    from operand_profile import product_class

    measured = product_class(profile, waves, op, p.layout, t.lds_pad)
    if measured:
        gap = measured[0]
    else:
        gap = profile.get("wmma_tg_cycles", {}).get(str(waves), {}).get(op)
        if not gap:
            gap = profile["math_wave_cycles"][op] * divup(
                waves, profile["simds_per_wgp"]
            )
    wm, wn = t.wave_mn(p.dtype)
    a, b = wm * t.waves_m, wn * t.waves_n
    traffic = sum(
        panel_bytes(min(rows, total), t.bk, cont, ld, BYTES[p.dtype], profile)
        for rows, total, cont, ld in [
            (a, p.m, p.layout[0] == "r", p.ld[0]),
            (b, p.n, p.layout[1] == "c", p.ld[1]),
        ]
    )
    compute = t.repeat_m * t.repeat_n * (t.bk // instruction_mnk(p.dtype)[2]) * gap
    return traffic * profile["wgp"] * profile["clock_MHz"] / (
        1000 * profile["gl2_read_GBs"]
    ), compute


def prioritize(entries, profile=None, *, complementary=False):
    """Round-robin distinct storage savings, favoring arithmetic reuse."""
    from gemm_types import instruction_mnk
    from .synthesis import allocation_period
    from itertools import zip_longest

    queues = {}
    isolated = {}
    estimates = {}
    for entry in entries:
        _, p, t, s, _ = entry
        m, n = t.repeat_m, t.repeat_n
        bm, bn = m * t.waves_m, n * t.waves_n
        signature = (
            tuple((x, len(order) - size) for x, size, order in s.pools),
            t.bk,
            t.vgpr_buffers,
        )
        remote, local = refill_windows(s, t.bk // instruction_mnk(p.dtype)[2])
        quality = (
            local > 0,
            remote,
            local,
            min(r[3] - r[4] for r in s.rings) > 0,
            min(r[1] for r in s.rings) > 1,
            m * n / (m + n),
            bm * bn / (bm + bn),
            min(size for _, size, _ in s.pools),
            min(r[2] for r in s.rings),
            -allocation_period(p, t, s),
            -max(map(len, s.cells)),
        )
        queues.setdefault(signature, []).append((quality, entry))
        if (
            profile
            and local > 0
            and all(r[3] > (0 if complementary else r[4]) for r in s.rings)
        ):
            if (p, t) not in estimates:
                estimates[p, t] = isolated_cycles(p, t, profile)
            demand, math = estimates[p, t]
            slices = t.bk // instruction_mnk(p.dtype)[2]
            interval = math / (m * n * slices)
            latency = profile["chase_cycles"][
                profile.get("cache_scenario", "dram").upper()
            ]
            if demand > math or remote * interval < latency:
                continue
            key = (t.bk, t.vgpr_buffers)
            score = (math / demand, remote, -allocation_period(p, t, s), quality)
            if complementary:
                score = (
                    -allocation_period(p, t, s),
                    math / demand,
                    remote,
                    local,
                    quality,
                )
            if key not in isolated or score > isolated[key][0]:
                isolated[key] = score, entry
    ranked = [sorted(q, key=lambda e: e[0], reverse=True) for q in queues.values()]
    ranked.sort(key=lambda q: q[0][0], reverse=True)

    def alternatives():
        for layer in zip_longest(*ranked):
            for pair in layer:
                if pair:
                    yield pair[1]

    coverage = (
        e for _, e in sorted(isolated.values(), key=lambda a: a[0], reverse=True)
    )
    # These are additional coverage preferences, never rejections.
    # Keep the original sequence live when a panel cannot fit.
    seen = set()
    for layer in zip_longest(coverage, alternatives()):
        for item in layer:
            if item and item not in seen:
                seen.add(item)
                yield item
