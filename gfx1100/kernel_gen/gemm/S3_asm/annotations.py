"""Lowering-time contract writer. Template knowledge ends at this boundary."""

from collections import Counter

from asm_opt.core import digest, require, save
from asm_opt.semantic import contract, cyclic_region, target
from asm_opt.isa import MATRIX


def design_id(b):
    return digest(b.pipe)


def event_sites(source):
    """Call site markers survive Mode 2 insertion, unlike stored line numbers."""
    return {line: text.strip() for line, text in enumerate(source.splitlines(), 1)
            if "// @event " in text}


def event_bindings(p, events):
    """Follow the expansion stack to the tagged call, including shared helpers."""
    if not events:
        return {}
    sites = {n: text.split("// @event ")[1] for n, text in event_sites(p.source).items()}
    require(set(sites.values()) == events.keys(), "missing or unknown product event")
    bindings = {}
    for x in p.code:
        lines = [int(frame.split("@")[1].split("#")[0]) for frame in x.stack]
        keys = [sites[n] for n in [x.line, *lines] if n in sites]
        require(len(keys) <= 1, "ambiguous product event")
        if keys:
            bindings[x.id] = keys[0]
    require(set(bindings.values()) == events.keys(), "unexpanded product event")
    return bindings


def emitted(b, p):
    """Collect operation IDs from the emitter, before discarding macro provenance."""
    events = {}
    legacy = None
    if "rings" in b.pipe:
        from S3_asm.product import Product
        from S3_asm.product_isa import assembly, addresses, accumulator_base

        r = Product(b)
        expected = assembly(r, events)
        require(list(event_sites(p.source).values()) == list(event_sites(expected).values()),
                "product event call drift")
        acc = accumulator_base(r, addresses(r)[1])
        period = r.period
    elif b.pipe["staged"] == "AB":
        from S3_asm.legacy import Mapping

        legacy = Mapping(p, b)
        acc = legacy.constants["v_acc"]
        period = legacy.period
    else:
        from S3_asm.fragment import Mapping

        r = Mapping(b)
        period, acc = r.period, r.acc
    return events, legacy, period, acc


def export(b, p, flat, directory=None):
    opcode = b.pipe["instruction"]
    require(opcode in MATRIX, "unsupported matrix operation")
    require(
        all(x.op == opcode and not x.fixed for x in p.code if x.kind == "wmma"),
        "matrix opcode drift",
    )
    events, legacy, period, acc = emitted(b, p)
    lo, hi = cyclic_region(p, lambda x: x.op == opcode)
    ends = [
        x.id + 1
        for x in p.code[lo:hi]
        if (dst := target(p, x)) is not None and (dst >= hi or dst <= lo)
    ]
    require(len(ends) == period and ends[-1] == hi, "ASM phase count")
    steps = list(map(list, zip([lo] + ends, ends)))
    ns = b.bk // b.pipe["sub_k"]
    m, n = b.pipe["wave_repeat_mn"]
    if legacy:
        from S3_asm.static_search import StaticPaths

        loops = StaticPaths(legacy, list(range(len(p.code)))).loops()
    else:
        loops = [dict(name="low", period=period, positions=list(range(lo, hi)))]
    for path in loops:
        path.update(wmma_per_tile=m * n * ns, waves=b.pipe["waves_per_tg"])
    bindings = event_bindings(p, events)
    operations = {}
    counts = Counter()
    for x in p.code:
        if not (x.memory or x.op == opcode or x.kind in ("wait", "barrier")):
            continue
        key = bindings.get(x.id)
        row = dict(group=key or (x.stack[-1] if x.stack else str(x.id)), kind=x.kind)
        if key:
            row.update(events[key])
        if legacy:
            tag = legacy.meta[legacy.roles[x.id]]
            row.update(
                group=legacy.roles[x.id], purpose=tag["tag"], event=tag.get("node")
            )
        if x.op == opcode:
            cell, rem = divmod(min(int(v[1:]) for v in x.writes) - acc, 8)
            require(not rem and 0 <= cell < m * n, "invalid accumulator")
            if key:
                require(cell in row["cells"], "wrong emitted cell")
            i, j = divmod(cell, n)
            sub = counts[cell] % ns
            counts[cell] += 1
            row.update(
                cell=cell,
                sub=sub,
                consumes=[["A", i, sub], ["B", j, sub], ["C", cell, sub]],
                produces=["C", cell, sub + 1],
            )
        if x.memory:
            row["address"] = x.text.split(None, 1)[1]
        operations[x.id] = row
    # Each physical control edge points at the final tile for its residue.
    exits = [target(p, p.code[lo - 1])] + [target(p, p.code[e - 1]) for e in ends[:-1]]
    stop = max(x.id for x in p.code if x.op == opcode) + 1
    while stop < len(p.code) and p.code[stop].op == "s_branch":
        stop = target(p, p.code[stop])
    attrs = dict(
        operator="gemm",
        repeat=[m, n],
        subtiles=ns,
        accumulators=[list(range(acc + 8 * i, acc + 8 * i + 8)) for i in range(m * n)],
        exits=exits,
        clock=dict(start=lo, stop=stop),
        tiles=b.pipe.get("tiles"),
        waves=b.pipe["waves_per_tg"],
        slots=b.pipe.get("rings", {}),
        depths=b.pipe.get("fragment_depths", {}),
    )
    if "fragment_pools" in b.pipe:
        attrs["fragment_pools"] = [
            [x, size, list(order)] for x, size, order in b.pipe["fragment_pools"]
        ]
    doc = contract(
        flat,
        entry=b.cand["kernel_symbol"],
        design=design_id(b),
        steps=steps,
        loops=loops,
        operations=operations,
        attributes=attrs,
    )
    if directory is not None:
        save(directory / (b.cand["kernel_symbol"] + ".semantic.json"), doc)
    return doc
