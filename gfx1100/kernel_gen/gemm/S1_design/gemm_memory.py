"""Physical access annotations for DAG lowering and analysis."""

from functools import lru_cache
from math import gcd

from gemm_costs import fit, panel_bytes
from gemm_types import BYTES, divup


def pack_row(r, q, rows, chunks):
    """XOR only within complete power-of-two groups, including 12-row FP32 panels."""
    return r ^ ((q * max(1, 8 // chunks)) % gcd(rows, 8))


@lru_cache(maxsize=None)
def pack_bank_degree(rows, chunks, contiguous):
    """Most distinct 16B writes to one four-bank group in an eight-lane phase."""
    worst = 1
    for start in range(0, min(rows * chunks, 32), 8):
        groups = [set() for _ in range(8)]
        for i in range(start, min(start + 8, rows * chunks)):
            r, q = divmod(i, chunks) if contiguous else (i % rows, i // rows)
            addr = q * rows + pack_row(r, q, rows, chunks)
            groups[addr % 8].add(addr)
        worst = max(worst, max(map(len, groups)))
    return worst


def global_widths(dtype, layout, ld, k, staged):
    elem = BYTES[dtype]
    return tuple(
        16 if side in staged and cont and stride * elem % 16 == 0 and k * elem % 16 == 0 else elem
        for side, cont, stride in zip("AB", (layout[0] == "r", layout[1] == "c"), ld)
    )


def memory_layout(ir, profile):
    """Work out physical widths and bank assumptions once, at IR generation."""
    p = ir["problem"]
    elem = BYTES[p["dtype"]]
    bm, bn, bk = ir["block_mnk"]
    if ir["lds_layout"] not in ("none", "xor16"):
        raise ValueError(f"不支持的 LDS 布局 {ir['lds_layout']}")
    packed = ir["lds_layout"] == "xor16"
    contiguous = (p["layout"][0] == "r", p["layout"][1] == "c")
    widths = global_widths(
        p["dtype"], p["layout"], p["ld"], p["k"], "AB" if ir.get("fragment_depths") else ir["staged"]
    )
    if packed:
        degrees = [
            pack_bank_degree(rows, bk * elem // 16, cont) for rows, cont in zip((bm, bn), contiguous)
        ]
        # No calibrated b128 read conflict model yet. Penalize the writes only.
        read_factor, write_factors = 1, degrees
    else:
        degrees, read_factor, write_factors = None, 1, (1, 1)
    return dict(
        global_widths=list(widths),
        bank_degree=degrees,
        read_factor=read_factor,
        write_factors=write_factors,
        read_width=16 if packed and ir["sub_k"] > 1 else 4,
        write_width=16 if packed else 4,
    )


@lru_cache(maxsize=2048)
def panel_counts(grid_m, grid_n, m_fast, active, wgps_per_sa, stagger=0, tiles=1):
    """Same-step panel sharing requires both the output axis and physical K."""
    coords = []
    for i in range(active):
        m, n = (i % grid_m, i // grid_m) if m_fast else (i // grid_n, i % grid_n)
        phase = i * stagger % tiles
        coords.append(((m, phase), (n, phase)))

    def counts(group):
        return len({a for a, _ in group}), len({b for _, b in group})

    local = []
    for start in range(0, active, wgps_per_sa):
        group = coords[start : start + wgps_per_sa]
        local.append((len(group), *counts(group)))
    return local, *counts(coords)


def tile_traffic(rows, bk, contiguous, ld, elem, k, profile):
    """Average adjacent K panels over a cache-line period, independent of unrolling."""
    if not profile.get("retain_neighbor_lines", True):
        return panel_bytes(rows, bk, contiguous, ld, elem, profile)
    period = profile["line_bytes"] // gcd(profile["line_bytes"], bk * elem) if contiguous else 1
    complete, tail = divmod(k, period * bk)
    total = complete * panel_bytes(rows, period * bk, contiguous, ld, elem, profile)
    if tail:
        total += panel_bytes(rows, tail, contiguous, ld, elem, profile)
    return total / divup(k, bk)


def global_paths(ir, p, profile):
    """Cache traffic and bandwidth for one TileK, keyed by physical access."""
    bm, bn, bk = ir["block_mnk"]
    wm, wn = ir["wave_grid_mn"]
    elem = BYTES[p.dtype]
    wgp = profile["wgp"]
    active = min(wgp, ir["grid"])
    share = active / wgp
    m_fast, stagger = ir["m_fast"], ir["stagger"]
    # Compute cache capacity and reuse per logical TileK. Larger unroll
    # factors repeat these requests without changing the physical working set.
    a = tile_traffic(min(bm, p.m), bk, p.layout[0] == "r", p.ld[0], elem, p.k, profile)
    b = tile_traffic(min(bn, p.n), bk, p.layout[1] == "c", p.ld[1], elem, p.k, profile)
    # [K / TileK, rows, TileK] has a single contiguous run per TG,
    # including when adjacent K tiles are assumed not to share lines.
    packed = ir.get("pre_shuffle", "")
    if "A" in packed:
        a = panel_bytes(1, bm * bk, True, bm * bk, elem, profile)
    if "B" in packed:
        b = panel_bytes(1, bn * bk, True, bn * bk, elem, profile)
    gl0_fit = fit(profile["gl0_per_cu"], a + b)
    local, distinct_m, distinct_n = panel_counts(
        *ir["grid_mn"], m_fast, active, profile["wgps_per_sa"], stagger, ir["tiles"]
    )
    if not profile.get("share_panels_within_sa", True):
        # Separate the local panel IDs only. GL2 and farther levels still
        # see the original physical addresses and the same unique set.
        local = [(count, count, count) for count, _, _ in local]
    cache = profile.get("cache_scenario", "dram")
    total_unique = distinct_m * a + distinct_n * b
    # Stagger breaks simultaneous sharing. Reuse separated by K steps can
    # still hit farther out if the intervening working set fits the cache.
    _, sweep_m, sweep_n = panel_counts(*ir["grid_mn"], m_fast, active, profile["wgps_per_sa"])
    distance = min(ir["tiles"], 1 + (active - 1) * stagger)
    reuse_bytes = (sweep_m * a + sweep_n * b) * distance

    @lru_cache(maxsize=None)
    def path(side, scope, width):
        axis = "AB".index(side)
        amount, copies, distinct = ((a, wn, distinct_m), (b, wm, distinct_n))[axis]
        l1_bytes = amount * (1 if scope == "tg" else 1 + (1 - gl0_fit) * (copies - 1))
        l2_bytes = 0.0
        for tg_count, local_m, local_n in local:
            unique = (local_m, local_n)[axis] * amount
            l2_bytes += unique + (tg_count * l1_bytes - unique) * (
                1 - fit(profile["gl1_per_sa"], local_m * a + local_n * b)
            )
        unique = distinct * amount
        mall_bytes = unique + (l2_bytes - unique) * (1 - fit(profile["gl2_chip"], total_unique))
        if stagger:
            minimum = (sweep_m, sweep_n)[axis] * amount
            mall_bytes -= (unique - minimum) * fit(profile["gl2_chip"], reuse_bytes)
            if cache == "dram":
                dram_bytes = minimum + (mall_bytes - minimum) * (
                    1 - fit(profile["mall_bytes"], reuse_bytes)
                )
        elif cache == "dram":
            dram_bytes = unique + (mall_bytes - unique) * (1 - fit(profile["mall_bytes"], total_unique))
        if cache in ("mall", "gl2"):
            dram_bytes = 0.0
        if cache == "gl2":
            mall_bytes = 0.0
        dram_bw = profile["dram_read_GBs" if width == 16 else "scalar_read_GBs"] if dram_bytes else None
        return (
            ("L1 读", l1_bytes, profile["gl1_read_GBs"] / wgp),
            ("L2 读", l2_bytes, profile["gl2_read_GBs"] * share),
            ("Infinity Cache 读", mall_bytes, profile["mall_read_GBs"] * share if mall_bytes else None),
            ("显存读", dram_bytes, dram_bw * share if dram_bytes else None),
        )

    return path
