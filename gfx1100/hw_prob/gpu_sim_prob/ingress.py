"""Independent LDS retirement and initial wave phase controls."""

from random import Random

PANELS = ("ingress-depth", "ingress-phase", "ingress-use", "ingress-confirm", "ingress-transfer")


def cases(panel):
    keys = []
    if panel == "ingress-transfer":
        for width in (4, 8, 16):
            for n in (3, 6, 9, 12, 15, 18, 21, 24):
                for k in (0, n // 3, n - 1):
                    for a in (0, 1):
                        keys.append(f"ingress-bf16/{width}/{'D'*n}{'M'*a}P{'M'*(3-a)}/{k}/0")
    elif panel == "ingress-confirm":
        for width in (4, 8, 16):
            for n in (5, 7, 11, 13, 15, 17, 19, 21, 23):
                for m in (2, 4):
                    for k in (0, n // 3, n - 2):
                        keys.append(f"ingress/{width}/{'D'*n}P{'M'*m}/{k}/0")
    elif panel == "ingress-depth":
        for width in (4, 8, 16):
            for n in (1, 2, 4, 6, 8, 9, 10, 12, 14, 16, 18, 20, 22, 24):
                for k in sorted({0, n // 2, n - 1}):
                    keys.append(f"ingress/{width}/{'D'*n}PMMM/{k}/0")
    elif panel == "ingress-use":
        for width in (8, 16):
            for n in (4, 8, 12, 16):
                for a in range(5):
                    for kind in ("C", "I"):
                        keys.append(f"ingress/{width}/{'D'*n}{'M'*a}T{kind}{'M'*(4-a)}/0/0")
    elif panel == "ingress-phase":
        for width in (8, 16):
            for shape in (
                (2, 9),
                (3, 8),
                (5, 6),
                (9, 2),
                (1, 10, 1),
                (3, 7, 2),
                (5, 5, 2),
                (5, 4, 3),
            ):
                ops = "M".join("D" * n for n in shape) + "M" * (5 - len(shape))
                for delay in (0, 1, 4, 12):
                    keys.append(f"ingress/{width}/{ops}/0/{delay}")
    else:
        raise ValueError(panel)
    Random(431).shuffle(keys)
    return [
        (key, "holdout" if panel in ("ingress-confirm", "ingress-transfer") else "train")
        for key in keys
    ]


def instructions(key):
    _, width, ops, remain, _ = key.split("/")
    size = int(width)
    d = m = 0
    dtype = "bf16" if key.startswith("ingress-bf16/") else "f16"
    for op in ops:
        if op == "D":
            lo = 56 + 4 * d
            dest = f"v{lo}" if size == 4 else f"v[{lo}:{lo+size//4-1}]"
            yield f"ds_load_b{size*8} {dest}, v4 offset:{2048*d}"
            d += 1
        elif op == "M":
            dest = f"v[{152+8*m}:{159+8*m}]"
            yield f"v_wmma_f32_16x16x16_{dtype} {dest}, v[16:23], v[24:31], {dest}"
            m += 1
        elif op == "P":
            yield f"s_waitcnt lgkmcnt({remain})"
        elif op == "T":
            yield "s_waitcnt lgkmcnt(0)"
        elif op in ("C", "I"):
            yield f"v_add_f32_e32 v50, v{56+4*(d-1) if op=='C' else 48}, v49"
        else:
            raise ValueError(op)


def preclock(key, *, runtime_phase=False):
    # Even waves take the branch, odd waves execute the delay sled. Same
    # layout for every case. No delay is repeated on the timed backedge.
    count = int(key.split("/")[-1])
    return (
        [".p2align 7"]
        + ["s_nop 0"] * (28 - count)
        + [
            "v_readfirstlane_b32 s31, %[tid]",
            "s_and_b32 s31, s31, %[mask]" if runtime_phase else "s_and_b32 s31, s31, 32",
            "s_barrier",
            "s_cbranch_scc0 .Lwindow_start",
        ]
        + ["s_nop 15"] * count
        + [".Lwindow_start:"]
    )
