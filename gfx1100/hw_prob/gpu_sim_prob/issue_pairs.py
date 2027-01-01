"""Equal-work probe. The tuple fixes request count and recurrence before capture."""

from itertools import product


def panel():
    for (split, n, chains), kind in product(
        (("train", 2, 1), ("holdout", 3, 2), ("holdout", 4, 4)),
        ("lds", "global", "both"),
    ):
        loads, partial, drain, first, rest = [], [], [], [], []
        for op, addr, counter, dst in (
            ("ds_load_b128", "v4", "lgkmcnt", 16),
            ("global_load_b128", "v5, s[36:37]", "vmcnt", 40),
        ):
            if kind != "both" and (kind == "lds") != (dst == 16):
                continue
            for i in range(n):
                d = dst + 4*i
                loads.append(f"{op} v[{d}:{d+3}], {addr} offset:{(2048 if dst == 16 else 512)*i}")
                acc = 112 + i % chains
                (rest if i else first).append(f"v_add_f32_e32 v{acc}, v{acc}, v{d}")
            partial.append(f"s_waitcnt {counter}({n-1})")
            drain.append(f"s_waitcnt {counter}(0)")
        work = []
        for i in range(2*n):
            work.extend([f"v_rcp_f32_e32 v{120+i}, v{8+i}",
                         f"s_mov_b32 s30, {i+1}",
                         f"v_max_f32_e32 v{132+i}, v{120+i}, v{8+i}"])
        for order, seq in (
            ("parent", work + loads + partial + drain + first),
            ("overlap", loads + work + partial + drain + first),
            ("consume", loads + partial + first + work + drain),
            ("interleave", loads + work[:3*n] + partial + first + work[3*n:] + drain),
        ):
            yield f"issue/{kind}/{n}/{chains}/{order}", split, seq + rest
