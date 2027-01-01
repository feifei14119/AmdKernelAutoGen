"""Equal-work controls for DS dispatch, with independent register ranges."""

from random import Random

PANELS = ("dispatch", "dispatch-transfer", "dispatch-depth", "dispatch-blind", "dispatch-confirm")


def cases(panel):
    if panel == "dispatch-confirm":
        rows = []
        for width in (8, 16):
            for n in (10, 11):
                for a, b, c in ((1, 3, 3), (3, 1, 2)):
                    for first in (2, 4):
                        for last in range(1, n - first):
                            shape = (
                                "D" * first
                                + "M" * a
                                + "D" * (n - first - last)
                                + "M" * b
                                + "D" * last
                                + "M" * c
                            )
                            rows.append(f"dispatch/{width}/{shape}/bf16")
        Random(841).shuffle(rows)
        return [(name, "holdout") for name in rows]
    if panel == "dispatch-blind":
        # New operand type, different leading matrix count and request lengths.
        rows = [
            f"dispatch/{width}/" + "D" * i + "MMM" + "D" * (n - i) + "MMMMM/bf16"
            for width in (8, 16)
            for n in (8, 10, 12)
            for i in range(1, n)
        ]
        Random(7301).shuffle(rows)
        return [(name, "holdout") for name in rows]
    if panel == "dispatch-depth":
        rows = [
            f"dispatch/{width}/" + "D" * n + "M" * m
            for width in (4, 8, 16)
            for m in (3, 7)
            for n in range(1, 13)
        ]
        rows += [
            f"dispatch/{width}/" + ("D" * n + "MMM") * 2 for width in (4, 16) for n in range(1, 7)
        ]
        Random(1100).shuffle(rows)
        return [(name, "train") for name in rows]
    study = panel == "dispatch"
    rows = []
    for width in ((16, 8, 4) if study else (16, 4)):
        for gap in (("none", "s") if study else ("v", "g")):
            for first in range(1, 11):
                # Vary the longest DS run without changing the instruction multiset.
                shape = "D" * first + "MM" + "D" * (11 - first) + "MMMMM"
                if gap != "none":
                    shape = shape[:4] + gap + shape[4:]
                rows.append(f"dispatch/{width}/{shape}")
    for width in ((16, 8) if study else (16, 4)):
        for left in (1, 3, 5):
            for middle in range(1, 12 - left):
                shape = "D" * left + "MM" + "D" * middle + "MM" + "D" * (12 - left - middle)
                rows.append(f"dispatch/{width}/{shape}" + ("MMMM" if study else "MM"))
    Random(1712).shuffle(rows)
    return [(name, "train" if study else "holdout") for name in rows]


def instructions(key):
    _, size, ops, *form = key.split("/")
    dtype = form[0] if form else "f16"
    width = int(size)
    ds = matrix = 0
    for op in ops:
        if op == "D":
            lo = 56 + 4 * ds
            dest = f"v{lo}" if width == 4 else f"v[{lo}:{lo + width // 4 - 1}]"
            yield f"ds_load_b{width * 8} {dest}, v4 offset:{2048 * ds}"
            ds += 1
        elif op == "M":
            dest = f"v[{112 + 8*matrix}:{119 + 8*matrix}]"
            yield f"v_wmma_f32_16x16x16_{dtype} {dest}, v[16:23], v[24:31], {dest}"
            matrix += 1
        else:
            yield {
                "s": "s_mov_b32 s30, 1",
                "v": "v_add_f32 v50, v48, v49",
                "g": "global_load_b128 v[40:43], v5, s[36:37]",
            }[op]
    if "g" in ops:
        yield "s_waitcnt vmcnt(0)"
