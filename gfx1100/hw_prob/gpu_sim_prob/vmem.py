"""Steady hot global reads. Repeated drains separate round trip from loop cost."""


def cases():
    for width in (4, 8, 16):
        for count in (1, 2, 4, 8):
            for repeat in (1, 4):
                yield f"vmem/{width}/{count}/{repeat}/drain", "train"
        for count in (3, 6):
            for mode in ("drain", "partial", "gap16", "gap48", "chain"):
                yield f"vmem/{width}/{count}/2/{mode}", "holdout"


def body(key):
    _, width, count, repeat, mode = key.split("/")
    width, count, repeat = map(int, (width, count, repeat))
    for _ in range(repeat):
        for j in range(count):
            base = 56 + 4 * j
            dst = f"v{base}" if width == 4 else f"v[{base}:{base + width // 4 - 1}]"
            yield f"global_load_b{8 * width} {dst}, v5, s[36:37] offset:{32 * width * j}"
        if mode.startswith("gap"):
            for i in range(int(mode[3:])):
                yield f"v_add_f32_e32 v{120 + i % 8}, v{120 + i % 8}, v8"
        if mode == "partial":
            yield f"s_waitcnt vmcnt({count - 1})"
            yield "v_add_f32_e32 v112, v112, v56"
        yield "s_waitcnt vmcnt(0)"
        if mode == "chain":
            for i in range(count):
                yield f"v_mul_f32_e32 v112, v112, v{56 + 4 * i}"


def overlap_cases():
    for width in (4, 8, 16):
        for count in (1, 4):
            for mode in ("none", "before", "inside", "after"):
                if count == 1 and mode == "inside":
                    continue
                yield f"overlap/{width}/{count}/4/{mode}", "train"
        for count in (5, 7):
            for mode in ("spread", "reduce", "window", "second"):
                yield f"overlap/{width}/{count}/3/{mode}", "holdout"


def overlap_body(key):
    _, width, count, repeat, mode = key.split("/")
    count = int(count)
    loads = list(body(f"vmem/{width}/{count}/1/drain"))[:-1]
    add = "v_add_f32_e32 v120, v120, v8"
    for _ in range(int(repeat)):
        if mode == "before":
            yield add
        for j, load in enumerate(loads):
            yield load
            if mode == "inside" and j == 0 or mode == "after" and j == count - 1:
                yield add
            if mode == "spread":
                yield f"v_mul_f32_e32 v{120 + j}, v{120 + j}, v9"
        if mode == "window":
            for i in range(29):
                yield f"v_max_f32_e32 v{120 + i % 6}, v{120 + i % 6}, v10"
        if mode == "second":
            yield f"s_waitcnt vmcnt({count - 2})"
            yield "v_max_f32_e32 v112, v112, v60"
        yield "s_waitcnt vmcnt(0)"
        if mode == "reduce":
            for j in range(count):
                yield f"v_add_f32_e32 v{112 + j % 3}, v{112 + j % 3}, v{56 + 4 * j}"
