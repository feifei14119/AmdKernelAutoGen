"""Lower DAG operations and validate cyclic storage ownership."""

from .pools import decode


def recycles_current_write(copies, load, write):
    """A new load reuses the copy slot of the write issued in this iteration."""
    return copies > 0 and load - copies == write


def bank_period(panels, slices, rings, depths, pools=()):
    """TileK period of phase, shared storage, copy and fragment assignments."""
    from math import gcd, lcm

    return lcm(
        panels,
        *(pool.period(slices) for pool in decode(pools).values()),
        *(count for pair in rings for count in pair),
        *(d // gcd(d, slices) for row in depths for d in row),
    )


def ref(tag, q, sub=0):
    return [tag, q, sub]


class TileProgram:
    def __init__(self, tile, sets, slices, copies, math_op, emit):
        self.tile, self.sets, self.slices = tile, sets, slices
        self.copies, self.emit = copies, emit
        self.sync = tile.waves_m * tile.waves_n > 1
        self.math = math_op
        self.count = tile.repeat_m * tile.repeat_n

    def load_side(self, side, q, free=None):
        if free is None:
            free = ref("copy_free_" + side, q)
            self.emit(free, "wait_lds", after=[ref("write_" + side, q - self.copies)])
        addr = "A[tgM,k:k+TileK]" if side == "A" else "B[k:k+TileK,tgN]"
        self.emit(
            ref("load_" + side, q),
            "global_load",
            [addr],
            [f"Vcopy_{side}[{{copy}}]"],
            [free],
            operand=side,
            access_scope="tg",
        )

    def write(self, side, q, released):
        loaded = ref("loaded_" + side, q)
        self.emit(loaded, "wait_vmem", after=[ref("load_" + side, q)])
        self.emit(
            ref("write_" + side, q),
            "ds_write",
            [f"Vcopy_{side}[{{copy}}]"],
            [f"LDS_{side}[{{lds}}]"],
            [loaded, released],
            operand=side,
            access_scope="tg",
        )

    def fence(self, tag, q, deps):
        waited = ref(tag + "_wait", q)
        self.emit(waited, "wait_lds", after=deps, max_outstanding=0)
        if self.sync:
            self.emit(ref(tag, q), "barrier", after=[waited])
            return ref(tag, q)
        return waited

    def visible(self, q):
        return ref("published" if self.sync else "published_wait", q)

    def compute(self, q, sub, begin, end, final=True, group="head", per_fragment=False):
        if begin == end:
            return
        tag = "acc" if final else "acc_" + group
        prev_q, prev_sub = divmod(q * self.slices + sub - 1, self.slices)
        slot = "slot" if per_fragment else "{frag}"
        self.emit(
            ref(tag, q, sub),
            self.math,
            [f"Vfrag_A[{slot}][i]", f"Vfrag_B[{slot}][j]", "V_D[i,j]"],
            ["V_D[i,j]"],
            [ref("operands", q, sub), ref(tag, prev_q, prev_sub)],
            count=end - begin,
            acc_range=[begin, end],
            retire_fragments=final,
        )


def validate_rotation(ir):
    """Check one periodic issue template against rotating physical storage.

    Integer positions extend to adjacent rounds. Wait watermarks denote the
    latest issued request known complete, or visible to all waves at a barrier.
    """
    core = ir["phases"]["coreloop"]
    batch, n = ir["tiles_per_round"], len(core)
    slices = ir["block_mnk"][2] // ir["sub_k"]
    ids, moves, groups = {}, {}, {}
    for i, step in enumerate(core):
        tag, q, sub = step["id"]
        key = (tag, q % batch, sub)
        if key in ids:
            raise ValueError(f"重复步骤 {key}")
        ids[key] = (i, q)
        if "operand" in step:
            index = (step["op"], step["operand"], q % batch, sub, step.get("fragment"))
            if index in moves:
                raise ValueError(f"重复搬运 {index}")
            moves[index] = tag
        if "acc_range" in step:
            groups.setdefault((q % batch, sub), []).append(step)

    def pos(tag, q, sub=0):
        key = (tag, q % batch, sub)
        if key not in ids:
            raise ValueError(f"缺少流水步骤 {key}")
        i, origin = ids[key]
        return i + (q - origin) // batch * n

    def move(op, side, q, sub=0, index=None):
        tag = moves.get((op, side, q % batch, sub, index))
        if tag is None:
            raise ValueError(f"缺少操作数 {side} 的 {op}，TileK {q} sub-K {sub}")
        return pos(tag, q, sub)

    # Counters are wave-local. Only a subsequent TG barrier publishes the
    # local DS completion watermark to other waves. Two preceding rounds
    # seed the most recent wait and then its most recent rendezvous.
    vm = ds = shared = float("-inf")
    before = []
    for r in (-2, -1, 0):
        for i, step in enumerate(core):
            if r == 0:
                before.append((vm, ds, shared if ir["waves_per_tg"] > 1 else ds))
            op = step["op"]
            if op in ("wait_vmem", "wait_lds"):
                if step.get("max_outstanding") == 0:
                    upto = r * n + i - 1
                else:
                    upto = float("-inf")
                    for dep in step["after"]:
                        j = pos(*dep)
                        kind = core[j % n]["op"]
                        if kind in (
                            ("global_load",)
                            if op == "wait_vmem"
                            else ("ds_read", "ds_write")
                        ):
                            upto = max(upto, r * n + j)
                if op == "wait_vmem":
                    vm = max(vm, upto)
                else:
                    ds = max(ds, upto)
            elif op == "barrier":
                shared = ds

    def ready(producer, consumer, domain):
        cycle, i = divmod(consumer, n)
        if producer >= consumer or before[i][domain] + cycle * n < producer:
            raise ValueError(
                f"{core[i]['id']} 使用或覆盖槽过早，未等待 {core[producer % n]['id']}"
            )

    pools = decode(ir.get("fragment_pools", ()))
    last_reads = set()
    outputs = ir["wave_repeat_mn"][0] * ir["wave_repeat_mn"][1]
    for q in range(batch):
        for side in ir.get("staged", "AB"):
            load = move("global_load", side, q)
            write = move("ds_write", side, q)
            ready(load, write, 0)
            ring = ir.get("rings", {}).get(side, {})
            ready(
                write,
                move("global_load", side, q + ring.get("copy", ir["copy_slots"])),
                1,
            )
            indices = (
                range(len(ir["fragment_depths"][side])) if "rings" in ir else [None]
            )
            reads = [
                (move("ds_read", side, q, sub, j), sub, j)
                for sub in range(slices)
                for j in indices
            ]
            _, last, j = max(reads)
            last_reads.add((side, q, last, j))
            for read, _, _ in reads:
                ready(write, read, 2)
                ready(
                    read,
                    move("ds_write", side, q + ring.get("lds", ir["lds_slots"])),
                    2,
                )
        for sub in range(slices):
            prior_q, prior_sub = divmod(q * slices + sub - 1, slices)
            nxt, nxt_sub = divmod(q * slices + sub + ir["fragment_sets"], slices)
            spans = groups.get((q, sub), [])
            end = 0
            for j, step in enumerate(spans):
                begin, stop = step["acc_range"]
                if (
                    begin != end
                    or stop <= begin
                    or stop - begin != step["count"]
                    or step["retire_fragments"] != (j == len(spans) - 1)
                ):
                    raise ValueError("累加区间或片段释放顺序错误")
                i = pos(step["id"][0], q, sub)
                for side in "AB":
                    staged = side in ir.get("staged", "AB")
                    op = "ds_read" if staged else "global_load"
                    if ir.get("fragment_depths") and (
                        not ir["staged"] or "rings" in ir
                    ):
                        for index, depth in enumerate(ir["fragment_depths"][side]):
                            if "acc_indices" in step:
                                cols = ir["wave_repeat_mn"][1]
                                if not any(
                                    divmod(k, cols)["AB".index(side)] == index
                                    for k in step["acc_indices"]
                                ):
                                    continue
                            ready(move(op, side, q, sub, index), i, int(staged))
                            at = q * slices + sub
                            nxt, owner = (
                                pools[side].neighbor(at, index, 1)
                                if side in pools
                                else (at + depth, index)
                            )
                            future, part = divmod(nxt, slices)
                            if i >= move(op, side, future, part, owner):
                                raise ValueError("片段在最后一次消费前被覆盖")
                        continue
                    ready(move(op, side, q, sub), i, int(staged))
                    if i >= move(op, side, nxt, nxt_sub):
                        raise ValueError("计算片段在最后一次 WMMA 读取前被覆盖")
                for prev in groups.get((prior_q % batch, prior_sub), []):
                    a, b = prev["acc_range"]
                    raw = ref(prev["id"][0], prior_q + step["id"][1] - q, prior_sub)
                    overlap = (
                        bool(set(step["acc_indices"]).intersection(prev["acc_indices"]))
                        if "rings" in ir
                        else max(begin, a) < min(stop, b)
                    )
                    if overlap and (
                        raw not in step["after"] or raw in step.get("after_issue", ())
                    ):
                        raise ValueError(f"缺少累加 RAW 依赖 {raw}")
                end = stop
            if end != outputs:
                raise ValueError("每个 sub-K 必须恰好覆盖所有输出累加器")
    return last_reads
