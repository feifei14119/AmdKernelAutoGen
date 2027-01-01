"""Build lane maps for one representative wave, with conservative reuse edges."""

from functools import lru_cache
import json
from pathlib import Path
import sys


def pipeline_steps(total, capacity, slots):
    """One stripe enters per tick. Read before reuse for a single slot."""
    if slots not in (1, 2) or capacity % slots or not 0 < capacity <= total:
        raise ValueError("invalid writeback ring")
    batch = capacity // slots
    count = (total + batch - 1) // batch
    order = "RWS" if slots == 1 else "WRS"
    for tick in range(count + 2):
        for stage in order:
            i = tick - "WRS".index(stage)
            if 0 <= i < count:
                yield tick, stage, i, i % slots * batch, range(i*batch, min(total, (i+1)*batch))


def operations(rm, rn, ldc, width=4, group=0, layout="direct", slots=0, n_permutation=None):
    """Output ownership is logical. The representative even wave has no pair exchange."""
    ops = []

    def add(kind, after, addresses=None, size=None):
        node = dict(id=str(len(ops)), kind=kind, after=list(after))
        if addresses is not None:
            node.update(addresses=addresses, width_B=size)
        ops.append(node)
        return node["id"]

    def global_map(cell, u):
        row, col = divmod(cell, rn)
        return [4*((16*row + i//16)*ldc + 16*col + i%16) for i in u]

    if not group:
        done = []
        for i in range(rm):
            for e in range(8):
                addr = add("valu", done)
                u = [32*e + lane for lane in range(32)]
                done = [add("global_write", [addr], global_map(i*rn+j, u), 4) for j in range(rn)]
        return ops

    pitch = 80 if layout == "padded" else 64
    elements = width // 4
    def lds(slot, u):
        return [(16*slot + i//16)*pitch + 4*((i%16) ^ (8 if layout == "xor" and (i//16)%2 else 0))
                for i in u]

    def publish(free, slot):
        if n_permutation:
            for e in (0, 4):
                band = [16*(lane % 16) + 8*(lane//16) + e for lane in range(32)]
                yield add("lds_write", [free], lds(slot, band), 16)
        else:
            for e in range(8):
                yield add("lds_write", [free], lds(slot, range(32*e, 32*(e+1))), 4)

    ready = add("barrier", [])
    for _ in range(dict(compact=1, padded=4, xor=5)[layout]):
        ready = add("valu", [ready])
    if slots:
        # Each stripe reads into its own retired accumulator registers.
        # Recycle LDS after the read, without waiting for the global store.
        published, consumed = {}, {}
        previous_store = None
        bands = [range(32*e, 32*(e+elements), elements) for e in range(0, 8, elements)]
        for tick, stage, i, offset, cells in pipeline_steps(rm*rn, group, slots):
            first = len(ops)
            if stage == "W":
                free = ready
                if i >= slots:
                    free = add("salu", consumed[i-slots])
                published[i] = [op for j, _ in enumerate(cells, offset) for op in publish(free, j)]
            elif stage == "R":
                fence = add("salu", published[i])
                reads = [add("lds_read", [fence], lds(j, band), width)
                         for j, _ in enumerate(cells, offset) for band in bands]
                # Join at the first dependent user, not immediately after issue.
                consumed[i] = reads
            else:
                available = add("salu", consumed[i])
                for cell in cells:
                    for band in bands:
                        deps = [available]
                        if previous_store is not None:
                            deps.append(previous_store)
                        addr = add("valu", deps)
                        previous_store = add("global_write", [addr], global_map(cell, band), width)
            for node in ops[first:]:
                node.update(tick=tick, stage=stage, stripe=i)
        return ops

    # A wait represents one join; avoid quadratic fan-in on every consumer.
    for first in range(0, rm*rn, group):
        cells = range(first, min(first+group, rm*rn))
        writes = [op for slot, _ in enumerate(cells) for op in publish(ready, slot)]
        published = add("salu", writes)
        bands = [range(32*e, 32*(e+elements), elements) for e in range(0, 8, elements)]
        reads = [add("lds_read", [published], lds(slot, band), width)
                 for slot, _ in enumerate(cells) for band in bands]
        ready = add("salu", reads)
        for cell in cells:
            for band in bands:
                addr = add("valu", [ready])
                ready = add("global_write", [addr], global_map(cell, band), width)
    return ops


@lru_cache(maxsize=8)
def _predictor(snapshot):
    root = str(Path(__file__).resolve().parents[4])
    if root not in sys.path:
        sys.path.append(root)
    from gpu_sim.bounds import predict

    profile = json.loads(snapshot)

    @lru_cache(maxsize=8192)
    def estimate(waves, rm, rn, ldc, width, group, layout, slots, permutation):
        ops = operations(rm, rn, ldc, width, group, layout, slots, permutation)
        return predict(ops, waves, profile)
    return estimate


def estimator(ir, hw):
    model = _predictor(json.dumps(hw, sort_keys=True, separators=(",", ":")))
    rm, rn = ir["wave_repeat_mn"]
    def estimate(width=4, group=0, layout="direct", slots=0):
        return model(ir["waves_per_tg"], rm, rn, ir["problem"]["ld"][2], width, group, layout, slots,
                     ir.get("writeback", {}).get("n_permutation"))
    return estimate


def selected(ir, hw):
    wb = ir.get("writeback", {})
    return estimator(ir, hw)(wb.get("width_B", 4), wb.get("fragments_per_pass", 0),
                             wb.get("layout", "direct"), wb.get("pipeline", {}).get("slots", 0))


def separated(candidate, alternatives):
    """A heuristic interval never certifies exclusion."""
    return candidate["certified"] and any(
        other["certified"] and candidate["lower"] > other["upper"] for other in alternatives
    )
