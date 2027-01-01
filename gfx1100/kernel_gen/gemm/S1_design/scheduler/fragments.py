"""Wave-private fragment rings. Depths and lead distances count sub-Ks."""

from dataclasses import replace

from gemm_types import FRAGMENT_VGPRS, divup


def variants(specs, rule, p, t):
    options = rule.get("fragment_depths")
    if not options:
        return specs
    m, n, d = t.repeat_m, t.repeat_n, t.vgpr_buffers
    if (
        p.dtype != "fp16"
        or p.layout != "rcr"
        or (t.waves_m, t.waves_n) != (2, 2)
        or t.bk != 32
        or t.stagger
        or t.panels_per_batch != 1
        or t.m_fast
        or p.k % t.bk
        or p.m % (32 * m)
        or p.n % (32 * n)
        or any(ld % 8 for ld in p.ld[:2])
        or max(m, n) > 8
        or d > 4
    ):
        return ()
    out = []
    for spec in specs:
        if spec.staged and (
            spec.staged not in ("A", "B") or (t.lds_buffers, t.prefetch, spec.copies, d) != (2, 2, 2, 2)
        ):
            continue
        if spec.read_lead != 1:
            continue
        for option in options:
            depths = {"A": [d] * m, "B": [d] * n}
            if isinstance(option, dict):
                depths = option
            elif option != "uniform":
                depths[option[-1]][-1] = 1
            a, b = depths["A"], depths["B"]
            if len(a) != m or len(b) != n or max(a + b) != d or (spec.staged and min(a + b) != d):
                continue
            out.append(replace(spec, fragment_depths=(tuple(a), tuple(b))))
    return tuple(dict.fromkeys(out))


def allocation(dtype, depths, staged, copies):
    """Packed load offsets, mixed LDS addressing and all dedicated banks."""
    m, n = map(len, depths)
    address = m + n + (5 if staged else 0)
    registers = FRAGMENT_VGPRS[dtype] * sum(map(sum, depths))
    payload = 4 * copies * (m if staged == "A" else n)
    reserved = m * n * 8 + registers + payload
    return reserved, address, divup(reserved + address, 8) * 8


def groups(depths):
    a, b = depths
    fast, late = [], []
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            (fast if min(x, y) > 1 else late).append(i * len(b) + j)
    return fast, late


def direct_dag(depths, slices):
    deps = {}
    split = all(groups(depths))
    for sub in range(slices):
        wait = deps[f"O{sub}"] = set()
        deps[f"C{sub}"] = {f"O{sub}"}
        if split:
            deps[f"E{sub}"] = set()
            deps[f"F{sub}"] = {f"E{sub}"}
            wait.add(f"F{sub}")
            deps[f"C{sub}"].add(f"F{sub}")
            if sub:
                deps[f"F{sub}"].add(f"C{sub - 1}")
        if sub:
            deps[f"C{sub}"].add(f"C{sub - 1}")
        for side, row in zip("AB", depths):
            for index, depth in enumerate(row):
                target = sub + depth - 1
                deps[f"R{side}{index}_{target}"] = {f"C{sub - 1}"} if sub else set()
                if sub >= depth - 1:
                    (deps[f"E{sub}"] if split and depth > 1 else wait).add(f"R{side}{index}_{sub}")
    return deps


def issue_direct(b, q, order, depths):
    from scheduler.program import ref

    fast, late = groups(depths)
    split = bool(fast and late)
    for token in order:
        if token.startswith("R"):
            side = token[1]
            index, target = map(int, token[2:].split("_"))
            depth = depths["AB".index(side)][index]
            ahead, sub = divmod(target, b.slices)
            prev, old = divmod(target - depth, b.slices)
            prior = [ref("acc", q + prev, old)]
            if split and depth > 1:
                prior.append(ref("accFast", q + prev, old))
            addr = "waveM,subK" if side == "A" else "subK,waveN"
            b.emit(
                ref(f"read_{side}{index}", q + ahead, sub),
                "global_load",
                [f"{side}[{addr}][{index}]"],
                [f"Vfrag_{side}[{{frag}}][{index}]"],
                prior,
                after_issue=prior,
                operand=side,
                fragment=index,
                access_scope="wave",
            )
        elif token[0] in "OE":
            sub = int(token[1:])
            early = token[0] == "E"
            b.emit(
                ref("early" if early else "operands", q, sub),
                "wait_vmem",
                after=[
                    ref(f"read_{x}{i}", q, sub)
                    for x, row in zip("AB", depths)
                    for i, d in enumerate(row)
                    if not early or d > 1
                ],
            )
        else:
            sub = int(token[1:])
            if split:
                early = token[0] == "F"
                tag = "accFast" if early else "acc"
                prev, old = divmod(q * b.slices + sub - 1, b.slices)
                b.emit(
                    ref(tag, q, sub),
                    b.math,
                    ["Vfrag_A[slot][i]", "Vfrag_B[slot][j]", "V_D[i,j]"],
                    ["V_D[i,j]"],
                    [ref("early" if early else "operands", q, sub), ref(tag, prev, old)],
                    count=len(fast if early else late),
                    acc_indices=fast if early else late,
                    acc_range=[0, len(fast)] if early else [len(fast), b.count],
                    retire_fragments=not early,
                )
            else:
                b.compute(q, sub, 0, b.count, per_fragment=True)
