"""Independent symbolic execution of a finite launch. No scheduler imports."""

from collections import Counter

from gemm_types import OP, divup, instruction_mnk


def verify_product(ir):
    """Reconstruct every consumer and slot predecessor from the actual MACs."""
    phases = ir["phases"]
    core = phases["coreloop"]
    spec = ir["schedule"]["structure"]
    if not (
        "rings" in ir
        or "cells" in spec
        or any("release" in x or x["id"][0].startswith("accG") for x in core)
    ):
        return

    def check(valid):
        if not valid:
            raise ValueError("合成流水分组、末用、物理槽或依赖不一致")

    rings = ir.get("rings")
    staged = ir["staged"]
    check(
        isinstance(rings, dict)
        and sorted(rings) == list(staged)
        and spec["staged"] == staged
    )
    check(
        [list(r) for r in spec.get("rings", ())]
        == [
            [x, *[rings[x][k] for k in ("lds", "copy", "load", "write")]]
            for x in staged
        ]
    )
    for r in rings.values():
        check(
            1 <= r["write"] <= max(1, r["lds"] - 1)
            and 1 <= r["lds"] <= ir["lds_slots"]
            and 0 <= r["load"] <= ir["prefetch_tiles"]
            and r["write"] <= max(1, r["load"])
            and bool(r["load"]) == bool(ir["prefetch_tiles"])
            and max(1, r["load"] - r["write"]) <= r["copy"] <= ir["copy_slots"]
        )
    check(
        max((r["copy"] for r in rings.values()), default=0)
        == ir["copy_slots"]
        == spec["copies"]
    )
    for field, total in [
        ("load", ir["prefetch_tiles"]),
        ("lds", ir["lds_slots"]),
        ("write", spec["write_lead"]),
    ]:
        check(max((r[field] for r in rings.values()), default=0) == total)
    m, n = ir["wave_repeat_mn"]
    slices = ir["block_mnk"][2] // ir["sub_k"]
    batch = ir["tiles_per_round"]
    layout = [spec.get("cells", ()), *spec.get("phases", ())]
    check(len(layout) in (1, batch))
    tables = []
    for q in range(batch):
        acc = [x for x in core if x["id"][1:] == [q, 0] and x["op"] in ("wmma", "fma")]
        cells = [x.get("acc_indices", []) for x in acc]
        check(
            all(cells)
            and cells == list(map(list, layout[q % len(layout)]))
            and sorted(cell for group in cells for cell in group) == list(range(m * n))
        )
        users, inputs = {}, []
        for g, group in enumerate(cells):
            keys = sorted({key for cell in group for key in zip("AB", divmod(cell, n))})
            inputs.append(keys)
            for key in keys:
                users.setdefault(key, []).append(g)
        tables.append((cells, users, inputs))
    leads = spec.get("leads", ())
    check(
        len(leads) == 2
        and list(map(len, leads)) == [m, n]
        and ir.get("fragment_depths")
    )
    multi = ir["waves_per_tg"] > 1
    fences = {}
    for a, x in enumerate("AB"):
        if x in staged:
            h = max(leads[a])
            check(
                1 <= h <= slices and (set(leads[a]) == {h} or set(leads[a]) == {0, 1})
            )
            fences.setdefault(h, []).append(x)
        for j, h in enumerate(leads[a]):
            check(
                type(h) is int
                and (0 if x in staged else 1) <= h <= ir["fragment_depths"][x][j]
            )

    records = ir.get("fragment_pools", ())
    check(records == spec.get("pools", ()))
    check(ir["allocation_policy"] == ("streamed" if records else "dedicated"))
    pools = {}
    for x, size, order in records:
        check(
            x in staged
            and x not in pools
            and type(size) is int
            and 0 < size < len(order)
        )
        check(
            sorted(order) == list(range(len(ir["fragment_depths"][x])))
            and all(type(j) is int for j in order)
        )
        check(all(d == 1 for d in ir["fragment_depths"][x]))
        check(
            all(
                leads["AB".index(x)][j]
                == int(any(table[1][x, j][0] == 0 for table in tables))
                for j in order
            )
        )
        check(not any(leads["AB".index(x)][j] for j in order[size:]))
        pools[x] = (size, order)
    check(spec["read_lead"] == min(slices, max(map(max, leads))))

    def pub(h, q):
        return (f"pub{h}" + ("" if multi else "_wait"), q, 0)

    def edges(step, deps, war=()):
        check(sorted(map(tuple, step["after"])) == sorted(deps))
        check(sorted(map(tuple, step.get("after_issue", ()))) == sorted(war))

    for fill in (True, False):
        steps = phases["prologue"] if fill else core
        lookup = {tuple(x["id"]): x for x in steps}
        check(len(lookup) == len(steps))
        last = latest = None
        started = set()
        for step in steps:
            tag, q, sub = step["id"]
            if step["op"] in ("wmma", "fma"):
                started.add((q, sub))
                last = latest = (tag, q * slices + sub)
            elif "fragment" in step:
                x, j = step["operand"], step["fragment"]
                check((x, j) in users and tag == f"read_{x}{j}")
                h = leads["AB".index(x)][j]
                at = q * slices + sub
                origin = at - h
                users = tables[(origin // slices) % batch][1]
                vertex = j
                previous = at - ir["fragment_depths"][x][j]
                if x in pools:
                    size, order = pools[x]
                    previous, rank = divmod(
                        at * len(order) + order.index(j) - size, len(order)
                    )
                    vertex = order[rank]
                    check(previous <= origin)
                    if fill:
                        check(origin < 0)
                    elif previous < origin:
                        check((q, sub) not in started)
                    elif ir["prefetch_tiles"] or origin // slices == q:
                        check(latest == (f"accG{users[x, vertex][-1]}", origin))
                elif not fill and h == 0:
                    check(x in staged and (q, sub) not in started)
                elif (
                    not fill
                    and x in staged
                    and not ir["prefetch_tiles"]
                    and origin // slices < q
                ):
                    # Deferred read after post-compute publication. The edge
                    # checks below enforce the full compute → load → read path.
                    check(origin // slices == q - 1)
                else:
                    check(
                        origin < 0
                        if fill
                        else (latest if pools else last)
                        == (f"accG{users[x, j][-1]}", origin)
                    )
                prev, k = divmod(previous, slices)
                war = [
                    (f"accG{i}", prev, k)
                    for i in tables[prev % batch][1][x, vertex]
                    if not fill or prev >= 0
                ]
                edges(
                    step,
                    war + ([pub(max(leads["AB".index(x)]), q)] if x in staged else []),
                    war,
                )
            else:
                last = None
        if fill:
            continue
        for q, (cells, users, inputs) in enumerate(tables):
            finish = (
                []
                if ir["prefetch_tiles"]
                else [(f"accG{i}", q, slices - 1) for i in range(len(cells))]
            )
            for x, r in rings.items():
                d, w = q + max(1, r["load"]), q + r["write"]
                h = max(leads["AB".index(x)])
                for key, deps in [
                    (
                        ("copy_free_" + x, d, 0),
                        [("write_" + x, d - r["copy"], 0)] + finish,
                    ),
                    (("load_" + x, d, 0), [("copy_free_" + x, d, 0)]),
                    (("loaded_" + x, w, 0), [("load_" + x, w, 0)]),
                    (
                        ("write_" + x, w, 0),
                        [
                            ("loaded_" + x, w, 0),
                            pub(h, q)
                            if r["lds"] > 1
                            else (f"release{h}" + ("" if multi else "_wait"), q + 1, 0),
                        ],
                    ),
                ]:
                    check(key in lookup)
                    edges(lookup[key], deps)
            for h, sides in fences.items():
                if any(rings[x]["lds"] == 1 for x in sides):
                    released = (f"release{h}_wait", q + 1, 0)
                    check(
                        released in lookup
                        and lookup[released].get("max_outstanding") == 0
                    )
                    edges(
                        lookup[released],
                        [
                            (f"read_{x}{j}", q, k)
                            for x, j in users
                            if x in sides
                            for k in range(slices)
                        ]
                        + finish,
                    )
                    if multi:
                        barrier = (f"release{h}", q + 1, 0)
                        check(barrier in lookup and lookup[barrier]["op"] == "barrier")
                        edges(lookup[barrier], [released])
                wait = (f"pub{h}_wait", q + 1, 0)
                check(
                    wait in lookup
                    and lookup[wait].get("max_outstanding") == 0
                    and pub(h, q + 1) in lookup
                )
                edges(
                    lookup[wait],
                    [("write_" + x, q + 1, 0) for x in sides]
                    + [
                        (f"read_{x}{j}", q, k)
                        for x, j in users
                        if x in sides
                        for k in range(slices)
                    ],
                )
                if multi:
                    edges(lookup[pub(h, q + 1)], [wait])
            for sub in range(slices):
                offset = 0
                for g, keys in enumerate(inputs):
                    tag = f"accG{g}"
                    step = lookup.get((tag, q, sub), {})
                    check(
                        step.get("acc_indices") == cells[g]
                        and step.get("acc_range") == [offset, offset + len(cells[g])]
                        and step.get("release")
                        == [list(k) for k in keys if users[k][-1] == g]
                    )
                    offset += len(cells[g])
                    prev, old = divmod(q * slices + sub - 1, slices)
                    deps = [
                        (f"accG{i}", prev, old)
                        for i, row in enumerate(tables[prev % batch][0])
                        if set(row).intersection(cells[g])
                    ]
                    for kind in ("lds", "vmem"):
                        src = [
                            (f"read_{x}{j}", q, sub)
                            for x, j in keys
                            if (x in staged) == (kind == "lds")
                        ]
                        if src:
                            wait = (f"ready{g}{kind}", q, sub)
                            check(
                                wait in lookup and lookup[wait]["op"] == "wait_" + kind
                            )
                            edges(lookup[wait], src)
                            deps.append(wait)
                    edges(step, deps)


def verify(ir):
    p = ir["problem"]
    s = ir["block_mnk"][2] // ir["sub_k"]
    m, n, bk = ir["block_mnk"]
    rm, rn = ir["wave_repeat_mn"]
    wm, wn = ir["wave_grid_mn"]
    im, in_, ik = instruction_mnk(p["dtype"])
    batch, tiles = ir["tiles_per_round"], ir["tiles"]
    staged, sets = ir["staged"], ir["fragment_sets"]
    depths = ir.get("fragment_depths")
    derived = "rings" in ir
    if "pre_shuffle" in ir and (
        not derived or ir["pre_shuffle"] not in ("A", "B", "AB")
        or p["dtype"] != "fp16" or p["layout"] != "rcr"
        or p["m"] % m or p["n"] % n or p["k"] % bk
        or any(ld % 8 for ld in p["ld"][:2])
    ):
        raise ValueError("无效 Product 输入预排布")
    if "inst_prefetch_distance" in ir:
        distance = ir["inst_prefetch_distance"]
        if not derived or type(distance) is not int or distance not in (1, 2, 3):
            raise ValueError("无效 Product 指令预取距离")
    if "lds_pair_axis" in ir:
        side = ir["lds_pair_axis"]
        if (
            side not in ("A", "B")
            or side not in ir.get("rings", {})
            or (wm * wn) % 2
            or (rm if side == "A" else rn) % 2
            or "operand_layout" not in ir.get("resources", {})
        ):
            raise ValueError("无效 Product LDS 配对轴")
    split = depths is not None and (not staged or derived)
    if depths is not None and (
        set(depths) != {"A", "B"}
        or len(depths["A"]) != rm
        or len(depths["B"]) != rn
        or any(
            type(d) is not int
            or not 1 <= d <= (sets if derived else 4)
            or (staged and not derived and d != sets)
            for row in depths.values()
            for d in row
        )
        or max(map(max, depths.values())) != sets
        or list(map(list, ir["schedule"]["structure"]["fragment_depths"]))
        != [depths["A"], depths["B"]]
    ):
        raise ValueError("片段深度与物理分配不符")
    verify_product(ir)
    multi = ir["waves_per_tg"] > 1
    if (
        ir["instruction"] != OP[p["dtype"]]
        or (m, n, ir["sub_k"]) != (wm * rm * im, wn * rn * in_, ik)
        or ir["wave_mn"] != [rm * im, rn * in_]
        or wm * wn != ir["waves_per_tg"]
        or tiles != divup(p["k"], bk)
        or ir["rounds"] != divup(tiles, batch)
        or ir["grid_mn"] != [divup(p["m"], m), divup(p["n"], n)]
        or (ir["stagger"] and p["k"] % bk)
        or bk % ik
    ):
        raise ValueError("几何、K 顺序或计算指令不一致")
    # Every slot rule is translation invariant. For long K preserve tail
    # residue and run past two complete lifetimes of every kind of storage.
    horizon = max(sets, ir["lds_slots"], ir["copy_slots"], ir["prefetch_tiles"], batch)
    cap = 3 * horizon + 2 * batch
    if tiles > cap:
        tiles = cap - (cap - tiles) % batch
    rounds = divup(tiles, batch)
    phases = ir["phases"]
    if len(phases["epilogue"]) != 1 or phases["epilogue"][0]["op"] != "global_store":
        raise ValueError("必须恰好一次写回")
    steps = [(phases["prologue"], 0)] + [
        (phases["coreloop"], i * batch) for i in range(rounds)
    ]
    steps.append((phases["epilogue"], (rounds - 1) * batch))
    pools = {x: (size, order) for x, size, order in ir.get("fragment_pools", ())}

    def physical(x, at, j, d):
        if x not in pools:
            return x, at % d, j
        size, order = pools[x]
        return x, (at * len(order) + order.index(j)) % size, None

    issued, copy, shared, frag = {}, {}, {}, {}
    counts = Counter()
    acc = [-1] * (rm * rn)
    last = [None] * (rm * rn)
    vm = ds = visible = -1
    math = "wmma" if ik == 16 else "fma"
    for phase, base in steps:
        for step in phase:
            tag, offset, sub = step["id"]
            q = base + offset
            if q >= tiles:
                continue
            event = tag, q, sub
            op = step["op"]
            side = step.get("operand")
            serial = len(issued)

            def require(ok, reason):
                if not ok:
                    raise ValueError(f"{event}: {reason}")

            depth = sets
            index = step.get("fragment")
            ring = ir.get("rings", {}).get(side, {})
            copies = ring.get("copy", ir["copy_slots"])
            slots_lds = ring.get("lds", ir["lds_slots"])
            if split and (
                op == "ds_read" or op == "global_load" and side not in staged
            ):
                require(
                    side in depths
                    and type(index) is int
                    and 0 <= index < len(depths[side]),
                    "片段索引错误",
                )
                depth = depths[side][index]
            else:
                require(index is None, "意外的片段索引")

            def resolve(names):
                slots = dict(
                    copy=q % max(1, copies),
                    lds=q % max(1, slots_lds),
                    frag=(q * s + sub) % depth,
                )
                return [x.format(**slots) for x in names]

            require(q >= 0 and event not in issued and 0 <= sub < s, "重复或越界事件")
            deps = {
                (name, base + i, j)
                for name, i, j in step["after"]
                if 0 <= base + i < tiles
            }
            require(deps <= issued.keys(), "缺少前驱或先读后写")
            src, dst = resolve(step["src"]), resolve(step["dst"])
            if op == "clear":
                require(not serial and dst == ["V_D"], "累加器未在首步清零")
            elif op in ("wait_lds", "wait_vmem"):
                domain = (
                    ("ds_read", "ds_write") if op == "wait_lds" else ("global_load",)
                )
                watermark = (
                    serial - 1
                    if step.get("max_outstanding") == 0
                    else max(
                        (issued[x][0] for x in deps if issued[x][1] in domain),
                        default=-1,
                    )
                )
                if op == "wait_lds":
                    ds = max(ds, watermark)
                else:
                    vm = max(vm, watermark)
            elif op == "barrier":
                require(multi, "单 wave 多余的组屏障")
                visible = ds
            elif op in ("global_load", "ds_write", "ds_read"):
                require(side in ("A", "B"), "无效矩阵操作数")
                a = side == "A"
                ck = side, q % max(1, copies)
                lk = side, q % max(1, slots_lds)
                fk = side, (q * s + sub) % depth, index
                cslot = f"Vcopy_{side}[{ck[1]}]"
                lslot = f"LDS_{side}[{lk[1]}]"
                fslot = f"Vfrag_{side}[{fk[1]}]"
                suffix = f"[{index}]" if split else ""
                fslot += suffix
                safe = visible if multi else ds
                if op == "global_load" and side in staged:
                    require(
                        src == ["A[tgM,k:k+TileK]" if a else "B[k:k+TileK,tgN]"]
                        and dst == [cslot]
                        and sub == 0,
                        "copy 地址或物理槽错误",
                    )
                    if ck in copy:
                        require(copy[ck][2] and copy[ck][1] <= ds, "copy 过早复用")
                    copy[ck] = (q, serial, False)
                elif op == "ds_write":
                    require(
                        side in staged and src == [cslot] and dst == [lslot],
                        "LDS 写地址错误",
                    )
                    require(
                        ck in copy
                        and copy[ck][0] == q
                        and not copy[ck][2]
                        and copy[ck][1] <= vm,
                        "写入错误 TileK 或 VMEM 未完成",
                    )
                    if lk in shared:
                        _, reader, used = shared[lk]
                        require(
                            used == s * (len(depths[side]) if split else 1)
                            and reader <= safe,
                            "覆盖了未释放的 LDS",
                        )
                    copy[ck] = (q, serial, True)
                    shared[lk] = (q, serial, 0)
                else:
                    indices = "waveM,subK" if a else "subK,waveN"
                    fk = physical(side, q * s + sub, index, depth)
                    require(fk not in frag and dst == [fslot], "片段槽错误或提前覆盖")
                    if side in staged:
                        require(
                            op == "ds_read"
                            and src == [f"{lslot}[{indices}]{suffix}"]
                            and lk in shared,
                            "LDS 读取位置错误",
                        )
                        owner, prev, used = shared[lk]
                        require(
                            owner == q
                            and (used // len(depths[side]) if split else used) == sub
                            and (used or prev <= safe),
                            "LDS 未发布或版本错误",
                        )
                        shared[lk] = (q, serial, used + 1)
                    else:
                        require(
                            op == "global_load"
                            and src == [f"{side}[{indices}]{suffix}"],
                            "直读地址错误",
                        )
                    frag[fk] = (q, sub, serial, index)
            elif op == math:
                lo, hi = step["acc_range"]
                require(
                    0 <= lo < hi <= len(acc) and hi - lo == step["count"],
                    "累加区间错误",
                )
                pos = q * s + sub
                outputs = step.get("acc_indices", range(lo, hi))
                require(
                    len(outputs) == hi - lo and all(0 <= k < len(acc) for k in outputs),
                    "累加映射错误",
                )
                slot = "slot" if split else pos % sets
                require(
                    src == [f"Vfrag_A[{slot}][i]", f"Vfrag_B[{slot}][j]", "V_D[i,j]"]
                    and dst == ["V_D[i,j]"],
                    "计算槽或累加器错误",
                )
                for x in "AB":
                    for i, d in enumerate(depths[x]) if split else [(None, sets)]:
                        if (
                            split
                            and ("release" in step or not step["retire_fragments"])
                            and not any(
                                divmod(k, rn)["AB".index(x)] == i for k in outputs
                            )
                        ):
                            continue
                        key = physical(x, pos, i, d)
                        require(
                            key in frag
                            and frag[key][:2] == (q, sub)
                            and frag[key][3] == i
                            and frag[key][2] <= (ds if x in staged else vm),
                            "计算读取未就绪的片段",
                        )
                        if (
                            [x, i] in step["release"]
                            if "release" in step
                            else step["retire_fragments"]
                        ):
                            del frag[key]
                for j in outputs:
                    require(
                        acc[j] == pos - 1 and (not pos or last[j] in deps),
                        "累加重复、缺失或顺序错误",
                    )
                    last[j], acc[j] = event, pos
            elif op == "global_store":
                require(
                    not frag
                    and src == ["V_D"]
                    and dst == ["C[tgM,tgN]"]
                    and min(acc) == tiles * s - 1
                    and set(last) <= deps,
                    "写回过早或遗漏输出",
                )
            else:
                raise ValueError(f"不支持的操作 {op}")
            counts[op] += 1
            issued[event] = serial, op
    staged_reads = sum(len(depths[x]) if split else 1 for x in staged)
    direct_reads = sum(
        (len(depths[x]) if split else 1) for x in "AB" if x not in staged
    )
    if (
        counts["clear"] != 1
        or counts["global_store"] != 1
        or counts["ds_write"] != len(staged) * tiles
        or counts["global_load"] != (len(staged) + direct_reads * s) * tiles
        or counts["ds_read"] != staged_reads * s * tiles
    ):
        raise ValueError("装填、消费或写回数量错误")
    return tiles
