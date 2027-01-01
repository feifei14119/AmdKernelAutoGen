"""Independent LDS and synchronization windows. No application inputs."""
from itertools import product


ORIGINAL = ("drain", "join", "compute", "reserve", "challenge", "cascade")


CONFIRM = ("relay", "interlock")
VERIFY = ("handoff", "threshold")
RECHECK = ("overlap_sync", "restart")
BLIND = ("switch", "ordering")
PANELS = ORIGINAL + CONFIRM + VERIFY + RECHECK + BLIND


def cases(panel):
    if panel in BLIND:
        orders = (("TBCMATB", "TBMCMTB", "TBCMMMMTB", "TBCMTMB") if panel == "switch"
                  else ("BTACB", "QBCMTB", "ABMCTB", "PBMTCB"))
        for width, op, n, order in product((4, 8, 16), ("r", "w", "rw", "wr"), (3, 6, 9), orders):
            yield f"lds/{width}/{op}/{n}/{order}", "holdout"
    elif panel in RECHECK:
        orders = (("TBCMTB", "TBCMMMTB", "TBMCTB", "TBCTMMB") if panel == "overlap_sync"
                  else ("QBCTB", "BMTB", "PABMCTB", "PTBCBT"))
        for width, op, n, order in product((4, 8, 16), ("r", "w", "rw", "wr"), (5, 8, 11), orders):
            yield f"lds/{width}/{op}/{n}/{order}", "holdout"
    elif panel in VERIFY:
        orders = (("ABCTB", "TBACBT", "BMMCTB", "TBCMMTB") if panel == "handoff"
                  else ("QBT", "QBMMT", "QABCTB", "QBTCB"))
        for width, op, n, order in product((4, 8, 16), ("r", "w", "rw", "wr"), (4, 7, 10), orders):
            yield f"lds/{width}/{op}/{n}/{order}", "holdout"
    elif panel == "relay":
        for width, op, n, order in product(
            (4, 8, 16), ("rw", "wr"), (4, 8, 10), ("TABCTB", "PBCTAB", "TBCTB", "BCTAB")
        ):
            yield f"lds/{width}/{op}/{n}/{order}", "holdout"
    elif panel == "interlock":
        for width, op, n, order in product(
            (4, 8, 16), ("r", "w", "rw", "wr"), (3, 7, 12),
            ("BMMMT", "BMMMMMMT", "PBMMMT", "MBMMT")
        ):
            yield f"lds/{width}/{op}/{n}/{order}", "holdout"
    elif panel == "drain":
        # Isolate release, partial counts, independent scalar work and a second burst.
        for width, op, n, order in product((4, 8, 16), "rw", (2, 6, 10),
                                          ("TB", "BT", "PB", "PTB", "TAB", "ATB", "TBC")):
            yield f"lds/{width}/{op}/{n}/{order}", "train"
    elif panel == "join":
        for width, op, n, order in product((4, 8, 16), ("rw", "wr"), (4, 8, 12),
                                          ("TB", "BT", "PB", "TBC", "TCTB", "PCBT")):
            yield f"lds/{width}/{op}/{n}/{order}", "train"
    elif panel in ("compute", "challenge"):
        test = panel == "challenge"
        for op, n, order, work in product(
            ("r", "w", "rw", "wr"), (5, 11) if test else (4, 10),
            ("PMTB", "MTBC", "TCMB", "BMPT") if test else ("MTB", "TMB", "MBT", "PTMB"),
            (2, 5) if test else (1, 4, 8),
        ):
            yield f"lds/16/{op}/{n}/{order.replace('M', 'M'*work)}", "holdout" if test else "train"
    elif panel == "cascade":
        for width, op, n, order in product(
            (4, 8, 16), ("rw", "wr"), (3, 7, 11),
            ("PTBCTB", "PABCTB", "TBCTAB", "BTCTB"),
        ):
            yield f"lds/{width}/{op}/{n}/{order}", "holdout"
    elif panel == "reserve":
        for width, op, n, order in product((4, 8, 16), ("r", "w", "rw", "wr"), (5, 9),
                                          ("TB", "PAB", "BPT", "TCBT", "PCTB", "TBB")):
            yield f"lds/{width}/{op}/{n}/{order}", "holdout"
    else:
        raise ValueError(panel)


def instructions(key):
    _, width, op, size, order = key.split("/")
    width, n = int(width), int(size)

    def request(i, store):
        base = (112 if store else 56) + i * 4
        reg = f"v{base}" if width == 4 else f"v[{base}:{base + width // 4 - 1}]"
        address = f"v5 offset:{(32768 if store else 0) + 2048*i}"
        if store:
            yield f"ds_store_b{width*8} v5, {reg} offset:{32768 + 2048*i}"
        else:
            yield f"ds_load_b{width*8} {reg}, {address}"

    for i in range(n):
        yield from request(i, op[i * len(op) // n] == "w")
    matrix = 24
    for token in order:
        if token == "M":
            dst = f"v[{matrix}:{matrix+7}]"
            yield f"v_wmma_f32_16x16x16_f16 {dst}, v[8:15], v[16:23], {dst}"
            matrix = 24 + (matrix - 16) % 32
            continue
        if token == "C":
            # Disjoint tail, again with dedicated VGPRs.
            for i in range(2):
                yield from request(12+i, op[-1] == "r")
        elif token == "A":
            yield from ["s_mov_b32 s30, 1"] * 8
        else:
            yield {"Q": "s_waitcnt lgkmcnt(1)", "P": f"s_waitcnt lgkmcnt({n//2})", "T": "s_waitcnt lgkmcnt(0)",
                   "B": "s_barrier"}[token]
