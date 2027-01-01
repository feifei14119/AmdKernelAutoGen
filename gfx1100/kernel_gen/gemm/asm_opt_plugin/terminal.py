"""Independently certify the last counted compute step, never the output."""

from collections import defaultdict
from asm_opt.core import digest, require
from asm_opt.semantic import target
from . import generations as plugin


def domain(mapped, parent):
    """Translate all exits after a separately certified main-body edit."""
    origin = mapped.p
    shift = len(parent.code) - len(origin.code)
    attrs = mapped.doc["attributes"]
    stop = attrs["clock"]["stop"]
    start = mapped.steady.stop
    exits = attrs["exits"]
    require(
        start < stop <= len(origin.code) and shift >= 0 and len(exits) == mapped.period,
        "invalid final compute range",
    )
    require(
        [x.text for x in origin.code[start:]]
        == [x.text for x in parent.code[start + shift :]],
        "prefix changed final step",
    )
    paths, allowed = [], set()
    for ix, pc in enumerate(exits):
        lo = mapped.doc["steps"][ix][0]
        label = origin.code[lo - 1].text.split()[-1]
        require(
            start <= pc < stop and parent.labels.get(label) == pc + shift,
            "final exit drift",
        )
        path = []
        while pc < stop:
            x = origin.code[pc]
            path.append(pc + shift)
            nxt = target(origin, x)
            if nxt is None:
                nxt = pc + 1
            else:
                require(
                    x.op == "s_branch"
                    and target(parent, parent.code[pc + shift]) == nxt + shift,
                    "unsupported terminal branch",
                )
            require(pc < nxt <= stop, "bad terminal path")
            pc = nxt
        require(
            sum(parent.code[i].op == mapped.opcode for i in path) == mapped.wmma_per_tile,
            "terminal workload drift",
        )
        allowed.update(path)
        paths.append(dict(positions=path, period=1))
    # Keep all branches and execution path cuts. Even paths that are not
    # taken for the selected K participate in the proof.
    scopes = [list(range(start + shift, stop + shift))]
    return paths, allowed, scopes


def certify(mapped, parent, child, change):
    paths, allowed, scopes = domain(mapped, parent)
    require(
        "allocation" not in change
        and change["depctr"].get("fifo")
        and change["depctr"].get("bridge"),
        "terminal requires fixed FIFO replay",
    )
    order = change["depctr"]["merged_order"]
    evidence = plugin.replay(parent, child, change, (), allowed, scopes, loops=paths)
    shift = len(parent.code) - len(mapped.p.code)
    counts = []
    for path in paths:
        ids = path["positions"]
        moved = [order[i] for i in ids]
        require(sorted(moved) == ids, "changed terminal path")

        # Preserve each cell's full reduction sequence. Non-compute payload
        # and the entire memory stream are stationary relative to one another.
        def cells(seq):
            by = defaultdict(list)
            for i in seq:
                if parent.code[i].op == mapped.opcode:
                    a = mapped.ops[i - shift]
                    by[a["cell"]].append((a["sub"], i))
            return by

        require(cells(ids) == cells(moved), "terminal reduction drift")
        counts.append(len(ids))
    return digest([counts, evidence])
