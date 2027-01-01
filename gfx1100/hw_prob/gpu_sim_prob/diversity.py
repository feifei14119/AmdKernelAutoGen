"""Holdout controls with equal-work schedules. No operator or model inputs."""

from itertools import product


def panel():
    # The mixed probe initializes v8..v55 and v112..v183 and supplies v5
    # as the per-lane address. Only touch the first 2 KiB of the input.
    for n, chains, kind in product((2, 3, 4), (1, 2), ("hot", "register")):
        loads = [f"global_load_b128 v[{40+4*i}:{43+4*i}], v5, s[36:37] offset:{512*i}"
                 for i in range(n)] if kind == "hot" else []
        drain = ["s_waitcnt vmcnt(0)"] if loads else []
        scalar = [f"s_mov_b32 s30, {i+1}" for i in range(n)]
        trans = [f"v_rcp_f32_e32 v{120+i}, v{8+i}" for i in range(n)]
        vector = [f"v_add_f32_e32 v{112+i%chains}, v{112+i%chains}, v{120+i}"
                  for i in range(n)]
        consume = [f"v_max_f32_e32 v112, v112, v{40+4*i}" for i in range(len(loads))]
        streams = {
            "early": loads + trans + scalar + vector,
            "late": scalar + trans + vector + loads,
            "alternating": [op for i in range(n) for op in
                            (loads[i:i+1] + [trans[i], scalar[i], vector[i]])],
        }
        for order, stream in streams.items():
            yield f"diversity/{kind}/{n}/{chains}/{order}", stream + drain + consume
