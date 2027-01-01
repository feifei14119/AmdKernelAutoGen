"""Bind physical whole-TG address proofs to GEMM input versions and ring metadata."""

from itertools import product

from asm_opt.core import require
from asm_opt.lds_address import access_spec, byte_mask, invariant_addresses
from asm_opt.semantic import SCHEMA


def _prove(space, p, order, loops, frame):
    base = space.program
    m = space.mapped
    doc = m.doc
    attrs = doc["attributes"]
    pipe = m.base.pipe
    cand = m.base.cand
    threads, limit = cand["threads"], cand["lds"]
    require(
        doc["schema"] == SCHEMA
        and doc["architecture"] == "gfx1100"
        and doc["mode"] == 2
        and attrs["operator"] == "gemm"
        and attrs["slots"] == pipe["rings"]
        and doc["entry"] == cand["kernel_symbol"]
        and type(threads) is int
        and 0 < threads <= 1024
        and threads == 32 * attrs["waves"] == 32 * pipe["waves_per_tg"]
        and type(limit) is int
        and 0 < limit <= 65536,
        "unsupported LDS launch",
    )
    require(p.labels[doc["entry"]] == 0 and p.code[0].dep_mode == 2, "entry drift")
    ids, _ = frame.verify(p, loops, space.loops, space.scopes)
    n = len(base.code)
    require(
        len(doc["instructions"]) == n
        and sorted(order) == sorted(ids) == list(range(n))
        and tuple(sorted(frame.owner)) == frame.owner
        and doc["loops"] == space.loops,
        "coordinate drift",
    )
    start, end = doc["regions"]["coreloop"]
    require(
        0 < start < end <= n
        and tuple(frame.source[:start]) == tuple(range(start))
        and all(
            x.text == y.text
            for x, y in zip(base.code[:start], p.code[:start], strict=True)
        ),
        "setup drift",
    )
    stop = next((i for i, j in enumerate(frame.owner) if j >= end), len(p.code))
    values, cuts = invariant_addresses(p, doc["entry"], start, stop, threads, limit)
    batch = pipe["tiles_per_round"]
    admitted = {i for loop in loops for i in loop["positions"]}
    groups = {}
    masks = {}
    segment = 0
    for pc in range(start, stop):
        x = p.code[pc]
        if pc in cuts or x.op == "s_barrier":
            segment += 1
        if x.memory not in ("ds:R", "ds:W") or pc not in admitted:
            continue
        src = frame.source[pc]
        row = doc["instructions"][src]
        phase = row["phase"]
        lo, hi = doc["steps"][phase]
        op = row["operation"]
        orig = base.code[src]
        access = access_spec(x)
        require(
            lo <= frame.owner[pc] < hi
            and lo <= src < hi
            and row["id"] == src
            and row["isa"] == orig.text
            and row["memory"] == x.memory
            and op["address"] == orig.text.split(None, 1)[1]
            and access == access_spec(orig),
            "unbound LDS address",
        )
        side = op["operand"]
        depth = attrs["slots"][side]["lds"]
        tile = op["tile"]
        require(
            type(depth) is int
            and depth > 0
            and len(doc["steps"]) % depth == 0
            and type(tile) is int
            and tile >= 0
            and tile == phase // batch * batch + op["event"][1],
            "unbound ring",
        )
        key = (side, tile % depth, access)
        _, width, addr, offset = access
        require(addr in values, "unknown or loop-variant LDS address")
        if key not in masks:
            masks[key] = byte_mask(values[addr], width, offset, limit)
        reads, writes = groups.setdefault((phase, segment), ([], []))
        (reads if x.memory == "ds:R" else writes).append((pc, masks[key]))
    return frozenset(
        (min(i, j), max(i, j))
        for reads, writes in groups.values()
        for (i, r), (j, w) in product(reads, writes)
        if not r & w
    )


def disjoint(space, p, order, proof, loops, *, frame):
    """Current-PC pairs, independent of direction. The caller already proved
    the parent and derived frame from order/proof. Never trust a serialized
    alias assertion. This does not grant counter, CFG or ordering changes.
    """
    try:
        return _prove(space, p, order, loops, frame)
    except (
        AttributeError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        ArithmeticError,
    ):
        return frozenset()
