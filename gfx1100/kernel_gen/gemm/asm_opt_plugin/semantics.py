"""Execute the scalar loop predicates of the supported full-tile family.

Assume the shared index setup. Check dynamic K addresses and the logical
traffic actually issued by each branch, including uneven waves.
"""

from collections import Counter, defaultdict

from asm_opt.analysis import wait_limits
from asm_opt.core import require


def path(m, tiles, high, order):
    # At prologue entry get_indices has already computed the initial stagger.
    # Model TG 1 (including wrap). Control flow is independent of s_pos.
    p = m.p
    pos = m.base.pipe["stagger"] % tiles
    regs = {"s18": tiles, "s20": pos, "s11": high}
    pc = next(i for i in order if m.meta[m.roles[i]]["phase"] == "prologue")

    def value(r):
        return regs[r] if r.startswith("s") else int(r)

    scc = None
    pointers = {}
    carry = None
    for _ in range((tiles + 1) * len(order)):
        x = p.code[order[pc]]
        if m.clamped and x.op.startswith("global_load"):
            ptr = "s22" if "s22" in x.reads else "s24"
            require(pointers.get(ptr) == regs["s20"] * 2 * m.base.bk, "wrong VMEM byte offset")
        if carry and "scc" in x.writes and x.op != "s_addc_u32":
            raise ValueError("lost VMEM address carry")
        yield x, regs["s20"]
        pc += 1
        args = x.text.replace(",", "").split()[1:]
        if x.op == "s_endpgm":
            return
        if x.op == "s_branch":
            pc = p.labels[args[0]]
        elif x.op.startswith("s_cbranch"):
            require(
                scc is not None and x.op in ("s_cbranch_scc1", "s_cbranch_scc0"),
                "unsupported branch",
            )
            if int(x.op[-1]) == scc:
                pc = p.labels[args[0]]
            scc = None
        elif x.op.startswith("s_cmp"):
            a, b = map(value, args)
            scc = {"s_cmp_gt_u32": a > b, "s_cmp_eq_u32": a == b}[x.op]
        elif m.clamped and x.op == "s_lshl_b32" and args[0] == "s21":
            regs["s21"] = value(args[1]) << value(args[2])
            scc = None
        elif m.clamped and args and args[0] in ("s22", "s24"):
            src = "s4" if args[0] == "s22" else "s6"
            require(x.op == "s_add_u32" and args[1:] == [src, "s21"], "wrong VMEM base")
            pointers.pop(args[0], None)
            carry = args[0]
            scc = None
        elif m.clamped and args and args[0] in ("s23", "s25"):
            ptr, src = ("s22", "s5") if args[0] == "s23" else ("s24", "s7")
            require(
                x.op == "s_addc_u32" and args[1:] == [src, "0"] and carry == ptr, "wrong VMEM carry"
            )
            pointers[ptr] = regs["s21"]
            carry = None
            scc = None
        elif args and (args[0] in ("s19", "s20") or (m.clamped and args[0] == "s21")):
            vals = list(map(value, args[1:]))
            if x.op == "s_mov_b32":
                v = vals[0]
            elif x.op == "s_add_u32":
                v = sum(vals)
            elif x.op == "s_sub_u32":
                v = vals[0] - vals[1]
            elif x.op == "s_cselect_b32":
                require(scc is not None, "missing select predicate")
                v = vals[0] if scc else vals[1]
            else:
                raise ValueError("unknown loop update")
            regs[args[0]] = v
            scc = None
        elif "scc" in x.writes:
            scc = None
    raise ValueError("loop did not terminate")


def replay(m, tiles, high, order):
    p = m.base.pipe
    slots = m.base.slots
    packs = 2 - high if m.slices == 1 else 3
    c = m.constants
    count = Counter()
    copy = {}
    vm = []
    pending = []
    fragments = {}
    outputs = set()
    published = -1
    released = -1
    # Extra transfers own distinct slots and issue IDs. Only their physical
    # address is clamped. A write may itself be redundant for deeper pipelines.
    loads = tiles + (p["prefetch_tiles"] - 1 if m.clamped else 0)
    writes = tiles + (next(k[1] for k in m.design if k[0] == "write_A") - 1 if m.clamped else 0)
    q = 0 if m.clamped else -1
    full = tiles - 1
    if m.tail_steps:  # Archived kernels dispatch a separate partial period.
        full -= full % m.period
    stores = 0
    entries = {g[0].ids[0] for g in m.by_step.values()}
    visits = defaultdict(list)
    barriers = []
    last_read = {}
    last_write = {}
    for x, pos in path(m, tiles, high, order):
        if not m.clamped and x.id in entries:
            q += 1
        name = m.roles[x.id]
        info = m.meta[name]
        tag = info["tag"]
        phase = info["phase"]
        if m.clamped and info["step"] is not None:
            require(
                q < tiles - 1 and phase == ("coreloop" if q < full else "remainder"),
                "wrong full period or remainder",
            )
            if x.text == "s_sub_u32 s19, s19, 1":
                require(count["acc"] == (q + 1) * m.slices * 9, "incomplete advance")
                q += 1
        if tag == "control/address":
            continue
        idx = count[tag]
        count[tag] += 1
        base = max(q, 0)
        node = info.get("node")
        if node:
            require(q % m.period == info["step"], "wrong unroll step")
            actual = (node[0], base + node[1], node[2])
        else:
            actual = None
        if tag == "wait":
            limits = wait_limits(x)
            if "vm" in limits:
                del vm[: max(0, len(vm) - limits["vm"])]
            if "lgkm" in limits:
                del pending[: max(0, len(pending) - limits["lgkm"])]
            if "vs" in limits:
                stores = min(stores, limits["vs"])
            continue
        if tag == "zero":
            require(x.text == f"v_mov_b32 v{c['v_acc'] + idx}, 0", "zero initialization")
            actual = ("zero", 0, 0)
        elif tag.startswith(("load_", "write_")):
            side = tag[-1].lower()
            tile, j = divmod(idx, packs)
            require(
                tile < (loads if tag.startswith("load_") else writes)
                and (actual is None or actual[1] == tile),
                "wrong prefetch distance",
            )
            actual = (tag, tile, 0)
            start = c["v_copy_" + side] + 4 * (
                (tile % p["copy_slots"]) * (2 if m.slices == 1 else 3) + j
            )
            regs = {f"v{start + d}" for d in range(4)}
            if tag.startswith("load_"):
                require(pos == (min(tile, tiles - 1) + p["stagger"]) % tiles, "wrong physical K")
                if m.clamped:
                    ptr = 22 if side == "a" else 24
                    require({f"s{ptr}", f"s{ptr + 1}"} <= set(x.reads), "wrong VMEM pointer")
                require(
                    set(x.writes) == regs and f"v{c['v_global_' + side] + j}" in x.reads,
                    "wrong VMEM pack",
                )
                require(start not in copy, "live copy overwrite")
                copy[start] = tile
                vm.append(start)
            else:
                slot = tile % slots
                require(start not in vm and copy.pop(start, None) == tile, "VMEM not ready")
                require(
                    regs | {f"v{c['v_store_' + side]}", "exec"} == set(x.reads), "LDS store source"
                )
                require(
                    int(x.text.split("offset:")[1])
                    == slot * m.slot_bytes + j * (1024 if m.slices == 1 else 512),
                    "store displacement",
                )
                old = tile - slots
                if old >= 0:
                    require(
                        released >= old and last_read.get(slot) == old, "overwrite before release"
                    )
                last_write[slot] = tile
                pending.append(x.id)
        elif tag == "barrier":
            require(not pending, "LDS publication before drain")
            if actual is None:
                actual = ("published", 0, 0)
            if actual[0] == "release":
                require(
                    min(count["read_A"], count["read_B"]) >= (q + 1) * m.slices * 6,
                    "release before final read",
                )
                released = q
            else:
                published += 1
                require(
                    published == actual[1] and last_write[published % slots] == published,
                    "bad publication",
                )
                require(
                    min(count["write_A"], count["write_B"]) >= (published + 1) * packs,
                    "incomplete publication",
                )
                if slots > 1:
                    # A barrier can release only reads already issued by every wave.
                    released = max(
                        released,
                        min((count["read_A"] // 6) // m.slices, (count["read_B"] // 6) // m.slices)
                        - 1,
                    )
            barriers.append(actual)
        elif tag.startswith("read_"):
            part, j = divmod(idx, 6)
            tile, sub = divmod(part, m.slices)
            if actual is None:
                if phase == "epilogue":
                    require(m.clamped and q == tiles - 1 and m.slices == 2, "invalid tail read")
                    actual = (tag, q, 1)
                else:
                    actual = (tag, 0, 0)
                m.check_read(x, tag, actual[1], actual[2], part % 2, j)
            require(
                actual == (tag, tile, sub)
                and tile <= published
                and last_write[tile % slots] == tile,
                "unpublished fragment",
            )
            require(count["acc"] >= 9 * (part - 1), "live fragment overwrite")
            last_read[tile % slots] = tile
            fragments[tag, part % 2] = part
            pending.append(x.id)
        elif tag == "acc":
            part, column = divmod(idx, 9)
            if m.clamped and phase == "epilogue":
                require(
                    q == tiles - 1
                    and not pending
                    and count["read_A"] == count["read_B"] == tiles * m.slices * 6,
                    "final fragments not ready",
                )
                actual = ("acc", q, part % m.slices)
                m.check_acc(x, part % 2, column)
            # Independent of grouping and L2 order, each dynamic sub-K
            # must update the nine distinct destination tuples exactly once.
            dest = frozenset(x.writes)
            require(dest not in outputs, "duplicate accumulator in sub-K")
            outputs.add(dest)
            if column == 8:
                outputs.clear()
            require(
                actual == ("acc", part // m.slices, part % m.slices) and q == actual[1],
                "unordered accumulation",
            )
            require(
                all(fragments["read_" + side, part % 2] == part for side in "AB"), "wrong fragment"
            )
            require(
                not any(set(x.reads).intersection(m.p.code[i].writes) for i in pending),
                "acc before operands",
            )
        elif tag == "store":
            require(not vm and not pending, "writeback before drain")
            stores += 1
            i, r = divmod(idx, 24)
            e, j = divmod(r, 3)
            reg = c["v_acc"] + 8 * (3 * i + j) + e
            require(
                count["acc"] == tiles * m.slices * 9
                and f"v{reg}" in x.reads
                and int(x.text.split("offset:")[1]) == 64 * j,
                "output coverage",
            )
            actual = ("store", tiles - 1, 0)
        else:
            raise ValueError("unknown GEMM role")
        visits[actual].append(x.id)
    require(
        not vm
        and not pending
        and not stores
        and q + 1 == tiles
        and published == tiles - 1
        and len(copy) == 2 * packs * (loads - writes)
        and all(writes <= tile < loads for tile in copy.values()),
        "incomplete drain",
    )
    for side in "AB":
        require(
            count["read_" + side] == tiles * m.slices * 6
            and count["load_" + side] == loads * packs
            and count["write_" + side] == writes * packs,
            "incomplete tile",
        )
    require(
        count["store"] == count["zero"] == 72 and count["acc"] == tiles * m.slices * 9,
        "incomplete output",
    )
    return dict(
        tiles=tiles,
        high_wave=bool(high),
        counts=count,
        barriers=barriers,
        bindings=[dict(ref=node, ids=ids) for node, ids in visits.items()],
    )


def check(m, order):
    from asm_opt.depctr import validate

    validate(m.p, order)
    if hasattr(m, "steady"):
        return m.check(order)
    p = m.base.pipe
    require(
        not p["m_fast"] and p["wave_grid_mn"] == [2, 2] and p["lds_layout"] == "xor16",
        "unknown address mapping",
    )
    cases = []
    end = m.period + p["prefetch_tiles"] + 1
    if m.clamped:
        end = max(end, 3 * m.period)
    for n in sorted({p["tiles"], *range(1, end + 1)}):
        low = replay(m, n, 0, order)
        if m.slices == 1:
            high = replay(m, n, 1, order)
            require(low["barriers"] == high["barriers"], "divergent barrier protocol")
            cases.append(high)
        cases.append(low)
    return cases
