"""Deterministic sampling of nominal co-winners from the full scored index."""


def features(row):
    t, s = row["tile"], row["structure"]
    return dict(
        path=s["staged"],
        lds=t["lds_buffers"],
        geometry=tuple(t[k] for k in ("waves_m", "waves_n", "repeat_m", "repeat_n", "bk")),
        prefetch=t["prefetch"],
        copies=s["copies"],
        fragments=t["vgpr_buffers"],
        unroll=t["panels_per_batch"],
        write=s["write_lead"],
        read=s["read_lead"],
        barriers=row["barriers_per_tile"],
        residency=row["active_workgroups"],
    )


def representatives(rows, limit):
    pool = [r for r in rows if r["ranks"]["nominal"] == 1]
    selected = []
    seen = {}
    while pool and len(selected) < limit:

        def priority(row):
            values = features(row)
            novel = {k for k, v in values.items() if v not in seen.get(k, ())}
            return (
                len(novel & {"path", "lds", "geometry"}),
                len(novel),
                -row["worst_loss"],
                -row["rank"],
            )

        chosen = max(pool, key=priority) if selected else pool[0]
        pool.remove(chosen)
        new = []
        for key, value in features(chosen).items():
            if value not in seen.setdefault(key, set()):
                new.append(key)
                seen[key].add(value)
        reason = "名义首选" if not selected else ("新增差异 " + ", ".join(new) if new else "补充同分结构")
        chosen["reasons"].append(reason)
        selected.append(chosen)
    return selected


def rotation_period(ir):
    """TileK steps to repeat phase, LDS, copy and per-fragment banks."""
    from .program import bank_period

    return bank_period(
        ir["tiles_per_round"],
        ir["block_mnk"][2] // ir["sub_k"],
        ((r["copy"], r["lds"]) for r in ir["rings"].values()),
        ir["fragment_depths"].values(),
        ir.get("fragment_pools",()),
    )


def rotation_priority(row):
    """Prefer stable reconstructions and lower local demand at identical costs."""
    proof = row["conservative_service"]
    checks = [
        status
        for op in proof.get("sensitivity", {}).get("operations", {}).values()
        for test, status in op.items()
        if test.startswith("extra_")
    ]
    peak = max(
        (x["fraction"] for x in proof.get("demand_windows", {}).values()),
        default=float("inf"),
    )
    return (not checks, any(s != "constructed" for s in checks), peak, row["rank"])


def rotation_front(rows, cases=()):
    """Keep distinct tradeoffs among highest-throughput verified service plans."""
    from .scenarios import cohorts
    from collections import defaultdict

    groups = defaultdict(list)
    for row in rows:
        if (
            row.get("conservative_service", {}).get("status") == "constructed"
            and "rotation_tiles" in row
            and all(row.get(k, {}).get("service", {}).get("status") == "constructed"
                    for k in cases)
        ):
            groups[row["waves"]].append(row)
    for pool in groups.values():
        best = min(r["ranks"]["nominal"] for r in pool)
        tied = [r for r in pool if r["ranks"]["nominal"] == best]
        axes = [lambda r: r["bound"]["transfer_pressure"]]
        axes.extend(lambda r, k=k: r[k]["pressure"] for k in cases)
        ranks = [{id(r): n for n, r in cohorts(tied, metric)} for metric in axes]
        points = {}
        for row in tied:
            point = (*(axis[id(row)] for axis in ranks), row["rotation_tiles"], row["vgpr"])
            # Equal costs do not make different staging paths equivalent.
            # Operand ownership changes coalescing and LDS traffic.
            paths = points.setdefault(point, {})
            path = row.get("structure", {}).get("staged", "")
            if path not in paths or rotation_priority(row) < rotation_priority(paths[path]):
                paths[path] = row
        frontier = []
        for point in sorted(points):
            if not any(all(a <= b for a, b in zip(other, point)) for other in frontier):
                frontier.append(point)
                yield from sorted(points[point].values(), key=rotation_priority)


def portfolio_representatives(rows, exploration=False):
    """Cover independent storage mechanisms, including non-winning bounds."""

    def priority(row):
        if "transfer_pressure" in row["bound"]:
            return (-row["rank"],)
        t = row["tile"]
        m, n = t["repeat_m"], t["repeat_n"]
        depths = row["structure"]["fragment_depths"]
        # Compare equal-depth alternatives by arithmetic reuse before the
        # optimistic bound. Break ties by geometry and depth vector.
        return (m * n / (m + n), row["rates"]["nominal"], m, depths, -row["rank"])

    best = {}
    buckets = {}
    for row in rows:
        t, s = row["tile"], row["structure"]
        depths = s["fragment_depths"]
        delayed = bool(depths and min(map(min, depths)) < t["vgpr_buffers"])
        key = (
            row["waves"],
            s["staged"],
            t["lds_buffers"],
            t["vgpr_buffers"],
            delayed,
            t["repeat_m"] == t["repeat_n"],
        )
        if exploration:
            # Retain one witness per group, but diversify within each data path.
            key = (row["waves"], s["staged"], bool(s.get("cells")) and not row.get("uniform_seed"), t["repeat_m"] == t["repeat_n"], delayed)
            buckets.setdefault(key, []).append(row)
        elif s.get("cells"):
            key += ("derived",)
        if key not in best or priority(row) > priority(best[key]):
            best[key] = row
    if exploration:
        # Keep the highest-ranked witness per path and origin. For remaining
        # groups prefer unseen mechanism values, breaking ties by model rank.
        seen = {}
        for key in sorted(best, key=lambda k: best[k]["rank"]):
            covered = seen.setdefault(key[:3], set())

            def axes(row):
                t, s = row["tile"], row["structure"]
                return set(enumerate((
                    t["bk"], t["lds_buffers"], t["vgpr_buffers"], t["prefetch"],
                    t["panels_per_batch"], s["copies"], s["write_lead"], s["read_lead"],
                    tuple(map(tuple, s.get("rings", ()))),
                    tuple(sorted(set(map(len, s.get("cells", ()))))),
                    len(s.get("phases", ())),
                )))

            leader = best[key]
            peers = (r for r in buckets[key] if r["ranks"]["nominal"] <= leader["ranks"]["nominal"])
            chosen = max(peers, key=lambda r: (len(axes(r) - covered), priority(r)))
            if chosen is not leader:
                chosen["reasons"].append("名义吞吐不低于组内首选，增加机制覆盖")
            covered.update(axes(chosen))
            best[key] = chosen
    selected = sorted(best.values(), key=lambda r: r["rank"])
    # Preserve the pressure leader and one constructive witness per wave
    # count. Do not silently replace a theoretical tie by an old winner.
    if exploration:
        for field, reason in [("joint_service", "同上界且存在联合资源时间表"),
                              ("conservative_service", "同上界且完整释放和按序服务可构造")]:
            witnessed = set()
            for row in sorted(rows, key=lambda r: r["rank"]):
                if (row["ranks"]["nominal"] != 1 or row["waves"] in witnessed
                        or row.get(field, {}).get("status") != "constructed"):
                    continue
                witnessed.add(row["waves"])
                if row not in selected:
                    selected.append(row)
                row["reasons"].append(reason)
        # A cyclic owner change and an independent ring have different
        # release hazards, even at equal predicted throughput.
        witnessed = set()
        for row in sorted(rows, key=lambda r: r["rank"]):
            pools = row["structure"].get("pools")
            if not pools or row.get("conservative_service", {}).get("status") != "constructed":
                continue
            key = (row["waves"], row["structure"]["staged"], tuple(x for x, _, _ in pools))
            if key not in witnessed:
                witnessed.add(key)
                if row not in selected:
                    selected.append(row)
                row["reasons"].append("同波数及访存路径下共享片段槽的保守构造")
        from .locality import CASES, frontier
        for case, label in CASES.items():
            for row in frontier(rows, case):
                if row not in selected:
                    selected.append(row)
                row["reasons"].append(f"同波数可保留峰值构造的名义与「{label}」压力非支配点")
        for row in frontier(rows, "separate_both", controlled=True):
            if row not in selected:
                selected.append(row)
            row["reasons"].append("计入基址和逐 TileK 控制的四情景同表，名义与双去共享压力非支配")
        witnessed = set()
        best_rank = {}
        for row in sorted(rows, key=lambda r: r["rank"]):
            best_rank.setdefault(row["waves"], row["ranks"]["nominal"])
            control = row.get("nominal_control", row.get("control_calendar", {}))
            if (row["waves"] in witnessed or row["ranks"]["nominal"] != best_rank[row["waves"]]
                    or control.get("counter_calendar", {}).get("status") != "constructed"):
                continue
            witnessed.add(row["waves"])
            if row not in selected:
                selected.append(row)
            row["reasons"].append("同波数名义峰值下通过逐 TileK 控制与计数等待的最低压力代表")
        drainable = (row for row in rows if row.get("control_calendar", {}).get(
            "counter_calendar", {}).get("status") == "constructed")
        for row in frontier(drainable, "separate_both", controlled=True):
            if row not in selected:
                selected.append(row)
            row["reasons"].append("四情景同表可满足 LDS 全排空与 VMEM 前缀，名义与双去共享压力非支配")
        stressed = (row for row in rows if row.get("service_stress", {}).get("status") == "constructed")
        for row in frontier(stressed, "separate_both", controlled=True):
            if row not in selected:
                selected.append(row)
            row["reasons"].append("联合扰动前后四情景同表可满足控制和等待，名义与双去共享压力非支配")
        for row in rotation_front(rows):
            if row not in selected:
                selected.append(row)
            row["reasons"].append("同波数保守构造的吞吐首组中，搬运压力、轮换周期和 VGPR 的非支配点")
        for row in rotation_front(rows, tuple(CASES)):
            if row not in selected:
                selected.append(row)
            row["reasons"].append("全部局部性对照可构造，各情景压力、物理周期和 VGPR 的联合非支配点")
        selected.sort(key=lambda r: r["rank"])
    for row in selected:
        row["reasons"].append(
            "覆盖路径、合成与原始、方形与矩形、统一与混合深度"
            if exploration
            else "覆盖路径、方形与矩形、槽数、片段深度与延迟读取，组内使用设计目标排序"
        )
    return selected


def calibration_leaders(rows):
    """Compare wave counts with the same kind of throughput evidence."""
    from .scenarios import cohorts

    classes = {}
    for row in rows:
        classes.setdefault(row["compute_basis"], []).append(row)
    leaders = {}
    for basis, pool in classes.items():
        for rank, row in cohorts(pool, lambda r: r["rates"]["nominal"], descending=True):
            if rank == 1:
                leaders[row["waves"]] = basis
    return leaders


def layout_controls(selected):
    """Hold one baseline per evidence class and one per memory path fixed."""
    bases = {}
    for row in selected:
        bases.setdefault(("path", row["structure"]["staged"]), row)
        if "compute_basis" in row:
            bases.setdefault(("basis", row["compute_basis"]), row)
    return {r["id"]: r for r in bases.values()}.values()
