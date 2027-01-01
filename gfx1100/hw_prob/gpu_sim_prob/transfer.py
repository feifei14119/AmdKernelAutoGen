"""Independent instruction families for the gfx1100 transfer audit, no timing inputs."""


def panel(unrolled=False):
    paths = {}
    for n in (4, 8, 12, 16):
        for chains in (1, 4):
            paths[f"add/{n}/{chains}"] = [
                f"v_add_f32_e32 v{112 + i % chains}, v{112 + i % chains}, v8" for i in range(n)
            ]
            paths[f"exp/{n}/{chains}"] = [
                f"v_exp_f32_e32 v{112 + i % chains}, v{112 + i % chains}" for i in range(n)
            ]
        paths[f"max_exp/{n}"] = [
            inst
            for i in range(n)
            for inst in (
                f"v_max_f32_e32 v{112 + i % 4}, v{112 + i % 4}, v8",
                f"v_exp_f32_e32 v{112 + i % 4}, v{112 + i % 4}",
                f"v_add_f32_e32 v{116 + i % 4}, v{116 + i % 4}, v{112 + i % 4}",
            )
        ]
    for n in (1, 2, 3, 4):
        for width in (1, 4):
            addr = "v4" if width == 4 else "v6"
            setup = [] if width == 4 else ["v_lshrrev_b32_e32 v6, 2, v4"]

            def reg(i):
                base = 56 + 4 * i
                return f"v[{base}:{base + 3}]" if width == 4 else f"v{base}"

            loads = [f"ds_load_b{32 * width} {reg(i)}, {addr} offset:{2048 * i}" for i in range(n)]
            stores = [
                f"ds_store_b{32 * width} {addr}, {reg(i)} offset:{32768 + 2048 * i}"
                for i in range(n)
            ]
            compute = [
                f"v_mul_f32_e32 v{56 + 4 * i + j}, v{56 + 4 * i + j}, v8"
                for i in range(n)
                for j in range(width)
            ]
            paths[f"lds{width * 32}/{n}"] = (
                setup
                + loads
                + ["s_waitcnt lgkmcnt(0)"]
                + compute
                + stores
                + ["s_waitcnt lgkmcnt(0)", "s_barrier"]
            )
        global_loads = [
            f"global_load_b128 v[{40 + 4 * i}:{43 + 4 * i}], v5, s[36:37] offset:{512 * i}"
            for i in range(n)
        ]
        reduce = [f"v_max_f32_e32 v112, v112, v{40 + i}" for i in range(n * 4)]
        paths[f"hot_max/{n}"] = global_loads + ["s_waitcnt vmcnt(0)"] + reduce
        for dtype in ("f16", "bf16"):
            mat = [f"v_wmma_f32_16x16x16_{dtype} v[112:119], v[16:23], v[24:31], v[112:119]"] * n
            paths[f"matrix_{dtype}/{n}"] = (
                mat + ["v_mul_f32_e32 v112, v112, v8", "v_add_f32_e32 v113, v113, v9"] + mat
            )
            paths[f"dependent_{dtype}/{n}"] = (
                [
                    "ds_load_b128 v[16:19], v4",
                    "ds_load_b128 v[20:23], v4 offset:2048",
                    "s_waitcnt lgkmcnt(0)",
                ]
                + mat
                + ["ds_store_b128 v4, v[112:115] offset:32768", "s_waitcnt lgkmcnt(0)", "s_barrier"]
            )
    if unrolled:
        return {"unrolled/" + name: seq * 3 for name, seq in paths.items()}
    return {"audit/" + name: seq for name, seq in paths.items()}


def execution():
    """Matched dependency depths. Differences in length remove loop overhead."""
    paths = {}
    for op in ("add", "mul", "exp", "rcp", "max", "sqrt"):
        for chains in (1, 2, 8):
            for n in (16, 32, 48, 64):
                seq = []
                for i in range(n):
                    reg = 112 + i % chains
                    suffix = ", v8" if op in ("add", "mul", "max") else ""
                    seq.append(f"v_{op}_f32_e32 v{reg}, v{reg}{suffix}")
                paths[f"execution/{op}/{chains}/{n}"] = seq
    return paths


def publication():
    """Paired LDS stores with and without a dependency on the producer."""
    paths = {}
    for producer in ("f16", "bf16", "add", "exp"):
        for n in (1, 3, 5):
            for dependent in (0, 1):
                for stores in (1, 3):
                    if producer in ("add", "exp"):
                        suffix = ", v8" if producer == "add" else ""
                        seq = [
                            f"v_{producer}_f32_e32 v{reg}, v{reg}{suffix}"
                            for _ in range(n)
                            for reg in range(112, 116)
                        ]
                    else:
                        seq = [
                            f"v_wmma_f32_16x16x16_{producer} v[112:119], v[16:23], v[24:31], v[112:119]"
                        ] * n
                    src = "v[112:115]" if dependent else "v[120:123]"
                    seq += [
                        f"ds_store_b128 v4, {src} offset:{32768 + i * 2048}" for i in range(stores)
                    ]
                    paths[f"publication/{producer}/{n}/{dependent}/{stores}"] = seq + [
                        "s_waitcnt lgkmcnt(0)",
                        "s_barrier",
                    ]
    return paths


def unseen():
    """Fixed pre-measurement draw. Only initialized operands and disjoint LDS regions."""
    from random import Random

    rng = Random(110020261217)
    paths = {}
    for family in ("valu", "trans", "lds", "hot"):
        for i in range(12):
            seq = []
            chains = rng.randint(1, 7)
            n = rng.randint(1, 4)
            if family == "lds":
                seq.extend(
                    f"ds_load_b128 v[{56 + 4 * j}:{59 + 4 * j}], v4 offset:{2048 * j}"
                    for j in range(n)
                )
            if family == "hot":
                seq.extend(
                    f"global_load_b128 v[{40 + 4 * j}:{43 + 4 * j}], v5, s[36:37] offset:{512 * j}"
                    for j in range(n)
                )
            wait = rng.randint(1, 6)
            for j in range(rng.randint(12, 45)):
                if j == wait and family in ("lds", "hot"):
                    seq.append("s_waitcnt " + ("lgkmcnt(0)" if family == "lds" else "vmcnt(0)"))
                reg = 112 + rng.randrange(chains)
                src = 8
                if j >= wait and family in ("lds", "hot"):
                    src = (56 if family == "lds" else 40) + rng.randrange(4 * n)
                if family != "valu" and j != wait and rng.random() < 0.4:
                    op = rng.choice(("exp", "sqrt", "rcp"))
                    seq.append(f"v_{op}_f32_e32 v{reg}, v{reg}")
                else:
                    op = rng.choice(("add", "mul", "max"))
                    seq.append(f"v_{op}_f32_e32 v{reg}, v{reg}, v{src}")
            if family == "lds":
                seq += [
                    "ds_store_b128 v4, v[112:115] offset:32768",
                    "s_waitcnt lgkmcnt(0)",
                    "s_barrier",
                ]
            paths[f"unseen/{family}/{i}"] = seq
    return paths
