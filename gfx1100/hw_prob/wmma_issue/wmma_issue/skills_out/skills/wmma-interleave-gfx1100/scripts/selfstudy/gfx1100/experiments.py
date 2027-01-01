"""Experiment families of the self-study. Each family returns a list of Cases;
``study.py`` packs them into kernels, captures and stores the timelines.

  wmma      WMMA variants: bare interval, VALU windows, trans, D->C chains
  single    every class X, k = 1..8 copies after each of 4 WMMAs (f16)
  stream    no WMMA: 16 copies of X (issue throughput / fetch limit)
  pair      no WMMA: XYXY... for representative classes (cross-class gaps)
  phase     j VALUs then X / X then 4 VALUs inside the WMMA shadow
  latency   memory/VALU/WMMA completion: X..; s_wait_* chains
  special   LDS->MSB hole, VNOP->SALU, s_nop, MSB src/dst, instruction size
  random    random mixes for held-out validation of the fitted model
  barrier   s_barrier_signal + s_barrier_wait (or s_barrier) in and between WMMA windows
  loophead  the first WMMA window after the loop back edge vs the same window in steady state
  claims    timing tests of theory claims (theory/<target>/claims.json "test", see claimtest.py)
  ...       see FAMILIES; wmmawin / wmmamix / hazard are described in their functions

Cases that use a class the target does not assemble (catalog.AVAIL) or raw text
that does not assemble are dropped, so the same families serve every target.
The generic families run on catalog.REF_WMMA (priors' reference_wmma or the
first available of a preference list).
"""
from __future__ import annotations

import random
from typing import Dict, List

from . import catalog, priors, target
from .kernel import Case

F16 = catalog.REF_WMMA
V, S = "v_add_f32", "s_add_u32"

# one representative per behaviour family (used for pair / phase / latency)
REPS = ["v_add_f32", "v_exp_f32", "v_add_f64", "v_pk_fma_f32", "v_dual_add_mul", "v_nop",
        "s_add_u32", "s_nop0", "s_load_b32", "ds_load_b32", "ds_load_b128", "ds_store_b32",
        "global_load_b32", "global_load_b128", "global_store_b32", "global_load_async_b32",
        "tensor_load_to_lds", "s_wait_dscnt_idle", "s_wait_alu_idle"]

MEM = ["ds_load_b32", "ds_load_b64", "ds_load_b128", "ds_load_tr16_b128", "ds_store_b32",
       "ds_store_b128", "ds_add_u32", "ds_bpermute_b32", "global_load_b32", "global_load_b128",
       "global_store_b32", "global_store_b128", "global_atomic_add_u32", "buffer_load_b32",
       "buffer_load_b128", "global_load_async_b32", "global_load_async_b128", "s_load_b32",
       "s_load_b128", "s_buffer_load_b32", "tensor_load_to_lds"]

WAIT_OF = {"dscnt": "s_wait_dscnt", "loadcnt": "s_wait_loadcnt", "storecnt": "s_wait_storecnt",
           "kmcnt": "s_wait_kmcnt", "asynccnt": "s_wait_asynccnt", "tensorcnt": "s_wait_tensorcnt"}


def _id(s):
    return s.replace("-", "_")


def full_variant(w: str) -> bool:
    """Every WMMA class gets the full sweeps (kept as a hook for cheaper reruns)."""
    return True


def wmma() -> List[Case]:
    out = []
    for w in catalog.names("wmma"):
        t = w.replace("wmma_", "")
        for k in (0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 16):
            out.append(Case("w_{}_v{}".format(t, k), [[V] * k] * 4, wmma=w, meta={"wmma": w, "k": k, "x": V}))
        for k in (1, 2, 4):
            out.append(Case("w_{}_t{}".format(t, k), [["v_exp_f32"] * k] * 4, wmma=w,
                            meta={"wmma": w, "k": k, "x": "v_exp_f32"}))
        for k in (2, 4):
            out.append(Case("w_{}_s{}".format(t, k), [[S] * k] * 4, wmma=w, meta={"wmma": w, "k": k, "x": S}))
        for p in (1, 2, 3, 4):
            out.append(Case("w_{}_chain{}".format(t, p), [[]] * 8, wmma=w, acc_period=p,
                            meta={"wmma": w, "chain_period": p}))
    return out


def single() -> List[Case]:
    out = []
    for x, c in catalog.C.items():
        if c.family in ("wmma", "barrier"):
            continue
        for k in (1, 2, 3, 4, 5, 6, 8):
            out.append(Case("x_{}_{}".format(x, k), [[x] * k] * 4, meta={"x": x, "k": k}))
    return out


def untimed_alone(x: str) -> bool:
    """A body made only of x leaves no traced instruction (measured: s_wait_alu, paired scale loads)."""
    return x == "s_wait_alu_idle" or ("ld_scale" in x and "paired" in x)


def stream() -> List[Case]:
    return [Case("st_" + x, stream=[x] * 16, meta={"x": x}) for x, c in catalog.C.items()
            if c.family not in ("wmma", "msb", "barrier") and not untimed_alone(x)]


def pair() -> List[Case]:
    out = []
    reps = [r for r in REPS]
    for a in reps:
        for b in reps:
            if a < b or (a == b and not untimed_alone(a)):
                out.append(Case("pr_{}__{}".format(a, b), stream=[a, b] * 8, meta={"a": a, "b": b}))
    return out


def phase() -> List[Case]:
    out = []
    for x in REPS:
        if x == V:
            continue
        for j in range(0, 6):
            out.append(Case("ph_{}_pre{}".format(x, j), [[V] * j + [x]] * 4, meta={"x": x, "pre_v": j}))
        out.append(Case("ph_{}_post4".format(x), [[x] + [V] * 4] * 4, meta={"x": x, "post_v": 4}))
        out.append(Case("ph_{}_mid".format(x), [[V, V, x, V, V]] * 4, meta={"x": x, "mid": True}))
    return out


def latency() -> List[Case]:
    out = []
    for x in MEM:
        w = WAIT_OF[catalog.get(x).counter]
        out.append(Case("lat_{}_1".format(x), stream=[x, "!{} 0x0".format(w)], meta={"x": x, "n": 1}))
        out.append(Case("lat_{}_4".format(x), stream=[x] * 4 + ["!{} 0x{:x}".format(w, n) for n in (3, 2, 1, 0)],
                        meta={"x": x, "n": 4}))
        out.append(Case("lat_{}_16".format(x), stream=[x] * 16 + ["!{} 0x0".format(w)], meta={"x": x, "n": 16}))
        # inside the WMMA shadow: X right after W, wait before the next W
        out.append(Case("latw_{}".format(x), [[x, "!{} 0x0".format(w)]] * 4, meta={"x": x, "in_wmma": True}))
    for x in ("v_add_f32", "v_fma_f32", "v_mul_lo_u32", "v_exp_f32", "v_sqrt_f32", "v_add_f64", "v_fma_f64",
              "v_pk_fma_f32", "v_pk_fma_f16", "v_dual_add_mul", "v_readfirstlane", "v_cvt_pk_bf16_f32"):
        out.append(Case("lat_{}_alu".format(x), stream=[x, "!s_wait_alu depctr_va_vdst(0)"], meta={"x": x, "n": 1}))
        out.append(Case("lat_{}_alu4".format(x), stream=[x] * 4 + ["!s_wait_alu depctr_va_vdst(0)"],
                        meta={"x": x, "n": 4}))
    for w in filter(full_variant, catalog.names("wmma")):
        out.append(Case("lat_{}_alu".format(w), stream=[w, "!s_wait_alu depctr_va_vdst(0)"],
                        meta={"x": w, "n": 1}))
        out.append(Case("lat_{}_alu_n1".format(w), stream=[w, "!s_wait_alu depctr_va_vdst(1)"],
                        meta={"x": w, "n": 1, "va": 1}))
    return out


def special() -> List[Case]:
    out = []
    M, B = "s_set_vgpr_msb_dst", "v_add_f32"
    for x in ("ds_store_b32", "ds_load_b32", "ds_load_b128", "ds_store_b128", "global_load_b32",
              "global_store_b32", "s_load_b32", "global_load_async_b32", "tensor_load_to_lds", "v_add_f32",
              "s_add_u32", "v_exp_f32"):
        out.append(Case("msb_direct_{}".format(x), [[B, x, M, B, M]] * 4, meta={"x": x, "kind": "direct"}))
        out.append(Case("msb_salu_{}".format(x), [[B, x, S, M, B, M]] * 4, meta={"x": x, "kind": "salu_between"}))
        out.append(Case("msb_ctl_{}".format(x), [[B, S, x, M, B, M]] * 4, meta={"x": x, "kind": "salu_before"}))
        out.append(Case("msb_vnop_{}".format(x), [[B, x, "v_nop", M, B, M]] * 4, meta={"x": x, "kind": "vnop"}))
        out.append(Case("msb_same_{}".format(x), [[B, x, "s_set_vgpr_msb_same", B]] * 4,
                        meta={"x": x, "kind": "redundant"}))
    for x in ("s_add_u32", "s_mov_b32", "ds_load_b32", "global_load_b32", "s_load_b32", "v_add_f32",
              "s_set_vgpr_msb_dst", "tensor_load_to_lds"):
        out.append(Case("vnop_then_{}".format(x), [["v_nop", x]] * 4, meta={"x": x, "after": "v_nop"}))
        out.append(Case("valu_then_{}".format(x), [[V, x]] * 4, meta={"x": x, "after": V}))
        out.append(Case("trans_then_{}".format(x), [["v_exp_f32", x]] * 4, meta={"x": x, "after": "v_exp_f32"}))
    for n in ("s_nop0", "s_nop3", "s_nop7"):
        out.append(Case("nop_{}_v4".format(n), [[n, V, V, V, V]] * 4, meta={"x": n}))
    # MSB flips per group: 0,1,2,4 changes with 4 VALUs
    for m in (0, 1, 2, 4):
        g = []
        for i in range(4):
            g += ([M] if i < m else []) + [V]
        if m % 2:
            g.append(M)
        out.append(Case("msbflip_{}".format(m), [g] * 4, meta={"msb_writes": m + m % 2}))
    # MSB write runs right after LDS (1..3 MSB lines)
    for r in (1, 2, 3):
        out.append(Case("msbrun_{}".format(r), [[B, "ds_store_b32"] + ["s_set_vgpr_msb_same"] * r + [B]] * 4,
                        meta={"msb_run": r}))
    # instruction size / fetch: same work, different encodings
    for x in ("v_add_f32", "v_add_f32_e64", "v_mov_b32_lit", "v_fma_f32_lit", "s_bfe_u32_lit"):
        out.append(Case("size_{}_v8".format(x), [[x] * 8] * 4, meta={"x": x}))
    return out


SGPR_PRODUCERS = ["s_add_u32", "s_mov_b32", "s_lshl_b32", "s_cmp_lt_u32", "s_and_b64", "s_mov_s96",
                  "s_load_b32", "v_readfirstlane", "v_cmp_gt_f32", "s_nop0", "v_add_f32"]
SGPR_CONSUMERS = ["global_load_b32", "global_load_b32_s96", "buffer_load_b32", "global_store_b32",
                  "global_load_async_b32", "s_load_b32", "s_buffer_load_b32", "tensor_load_to_lds",
                  "ds_load_b32", "v_add_f32_sgpr", "v_add_f32", "s_add_u32"]


def sgpr() -> List[Case]:
    """P; j neutral DS loads; X  -- which producer -> consumer pairs stall, and for how long."""
    out = []
    for p in SGPR_PRODUCERS:
        for x in SGPR_CONSUMERS:
            for j in (0, 2, 4, 6):
                out.append(Case("sg_{}__{}_{}".format(p, x, j), [[p] + ["ds_load_b32"] * j + [x]] * 4,
                                meta={"p": p, "x": x, "j": j}))
    return out


SGPR2_PRODUCERS = ["s_mul_i32", "s_mul_hi_u32", "s_cselect_b32", "s_bfe_u32_lit", "s_mov_b64", "s_add_u32",
                   "s_mov_b32", "s_load_b128", "s_buffer_load_b32", "v_add_f32_sgpr", "v_nop", "s_nop0"]
SGPR2_CONSUMERS = ["global_load_b32", "global_load_b128", "buffer_load_b128", "global_store_b128",
                   "global_load_async_b128", "global_atomic_add_u32", "s_load_b128", "tensor_load_to_lds",
                   "v_readfirstlane", "v_cmp_gt_f32", "s_add_u32", "s_mul_i32"]


def sgpr2() -> List[Case]:
    """More SGPR producers x consumers (j = 0 and 3), plus producer pairs."""
    out = []
    for p in SGPR2_PRODUCERS:
        for x in SGPR2_CONSUMERS:
            for j in (0, 3):
                out.append(Case("sg2_{}__{}_{}".format(p, x, j), [[p] + ["ds_load_b32"] * j + [x]] * 4,
                                meta={"p": p, "x": x, "j": j}))
    for p1, p2 in (("s_add_u32", "s_add_u32"), ("s_mul_i32", "s_mul_i32"), ("s_load_b32", "s_mul_i32"),
                   ("s_mul_i32", "s_add_u32"), ("s_add_u32", "s_mul_i32"), ("s_mov_b32", "s_mov_b32")):
        for x in ("global_load_b32", "global_load_b128", "s_load_b32", "tensor_load_to_lds"):
            out.append(Case("sg2p_{}_{}__{}".format(p1, p2, x), [[p1, p2, x]] * 4, meta={"p": [p1, p2], "x": x}))
    return out


SGPR3_PRE = ["v_add_f32", "v_exp_f32", "v_fma_f32", "v_nop", "global_store_b32", "global_load_b32",
             "ds_load_b32", "ds_store_b32", "s_load_b32", "s_nop0", "s_mov_b32", "s_set_vgpr_msb_dst"]


def sgpr3() -> List[Case]:
    """What precedes the SALU producer: [Y, (fill*k), s_add_u32, X] - does Y change the interlock?"""
    out = []
    for y in SGPR3_PRE:
        for k in (0, 1, 2, 4):
            for p in ("s_add_u32", "s_mov_b32"):
                for x in ("global_load_b32", "global_load_b128", "s_load_b32"):
                    if p == "s_mov_b32" and x == "s_load_b32":
                        continue
                    g = [y] + ["ds_load_b32"] * k + [p, x]
                    out.append(Case("sg3_{}_{}__{}__{}".format(y, k, p, x), [g] * 4,
                                    meta={"y": y, "k": k, "p": p, "x": x}))
    return out


def sgpr4() -> List[Case]:
    """Which in-flight ops stretch the SALU -> VMEM interlock (store did: 7 -> 9),
    and for how long: Y in group 0, [s_add, X] in group g."""
    out = []
    for y in ("tensor_load_to_lds", "global_load_async_b32", "global_load_async_b128", "global_atomic_add_u32",
              "global_store_b128", "global_store_b32", "ds_store_b128", "global_load_b128", "s_load_b128"):
        for g in (0, 1, 3, 6):
            for x in ("global_load_b32", "s_load_b32", "tensor_load_to_lds"):
                groups = [[y]] + [[] for _ in range(g)] + [["s_add_u32", x]]
                if g == 0:
                    groups = [[y, "s_add_u32", x]]
                out.append(Case("sg4_{}_{}__{}".format(y, g, x), groups, meta={"y": y, "g": g, "x": x}))
    return out


def vq() -> List[Case]:
    """VALU slot loss after a store / a VALU right before W / a wait + MSB."""
    V, M_, W_ = "v_fma_f32", "s_set_vgpr_msb_dst", "!s_wait_dscnt 0x3f"
    out = []
    for x in ("ds_store_b128", "ds_store_b32", "global_store_b128", "ds_load_b128", "s_add_u32", W_[1:]):
        it = "!" + x if x.startswith("s_wait") else x
        tag = "wait" if x.startswith("s_wait") else x
        out.append(Case("vq_pre_{}".format(tag), [[it, V, V, V, V]] * 4, meta={"x": tag, "kind": "pre"}))
        out.append(Case("vq_post_{}".format(tag), [[V, V, V, it]] * 4, meta={"x": tag, "kind": "post"}))
        out.append(Case("vq_post7_{}".format(tag), [[it, V, V, V, V], [V, V, V, V]] * 2, meta={"x": tag, "kind": "post7"}))
    out.append(Case("vq_q5", [["s_mul_i32", V, "ds_store_b128", W_, V], [V, V, V, "ds_store_b128"]] * 2,
                    wmma="wmma_f32_16x16x32_bf16", meta={"kind": "q5"}))
    out.append(Case("vq_q5b", [["s_mul_i32", V, "ds_store_b128", W_, V], [V, V, V, "ds_store_b128"]] * 2,
                    meta={"kind": "q5 f16"}))
    out.append(Case("vq_v7", [[V, V, V, V], [V, V, V, V]] * 2, meta={"kind": "v4 baseline"}))
    out.append(Case("vq_wait_v", [[W_, V, V, V, V]] * 4, meta={"kind": "wait first"}))
    out.append(Case("vq_v_wait_v", [[V, V, V, W_, V]] * 4, meta={"kind": "wait late"}))
    for k in (1, 2, 3):
        out.append(Case("vq_waitmsb{}".format(k), [["ds_load_b32", W_] + [M_] * k + [V]] * 4, meta={"kind": "wait msb", "k": k}))
        out.append(Case("vq_nopmsb{}".format(k), [["ds_load_b32", "s_nop0"] + [M_] * k + [V]] * 4, meta={"kind": "nop msb", "k": k}))
    return out


def fetch() -> List[Case]:
    """Instruction-fetch limits vs code alignment: identical bodies entered at
    every 4-byte offset of a 64-byte line."""
    G, V, D, F = "global_load_b128", "v_fma_f32", "ds_load_b128", "v_fma_f32_lit"
    pats = {
        "g3v": [[G, G, G, V]] * 4,
        "g4v": [[G, G, G, G, V]] * 4,
        "g6": [[G] * 6] * 4,
        "g2d2v": [[G, G, D, D, V]] * 4,
        "gvgv": [[G, V, G, V, G, V]] * 4,
        "f4v": [[F, F, F, F, V]] * 4,
        "d6": [[D] * 6] * 4,
    }
    out = []
    for pn, groups in pats.items():
        for off in range(0, 64, 4):
            out.append(Case("fe_{}_{:02d}".format(pn, off), groups, align=off, meta={"pat": pn, "off": off}))
    for pn, st in (("sg16", [G] * 16), ("sf16", [F] * 16), ("sv16", [V] * 16)):
        for off in range(0, 64, 4):
            out.append(Case("fe_{}_{:02d}".format(pn, off), stream=st, align=off, meta={"pat": pn, "off": off}))
    return out


ORDER_A = ["global_store_b32", "global_store_b128", "tensor_load_to_lds", "global_load_b128", "global_load_async_b32",
           "ds_store_b128", "s_load_b128", "global_atomic_add_u32"]
ORDER_B = ["global_load_b32", "global_load_async_b32", "s_load_b32", "ds_load_b32", "global_store_b32",
           "tensor_load_to_lds", "buffer_load_b32"]


def order() -> List[Case]:
    """Completion order across classes: A; B; s_wait_<cnt of B> 0 (A still pending)."""
    out = []
    for a in ORDER_A:
        for b in ORDER_B:
            w = WAIT_OF[catalog.get(b).counter]
            out.append(Case("ord_{}__{}".format(a, b), stream=[a, b, "!{} 0x0".format(w)], meta={"a": a, "b": b}))
            out.append(Case("ord4_{}__{}".format(a, b), stream=[a] * 4 + [b, "!{} 0x0".format(w)],
                            meta={"a": a, "b": b, "na": 4}))
    return out


def alulat() -> List[Case]:
    """VALU / WMMA result latency: X; s_wait_alu va_vdst(N); marker. s_wait_alu has no ATT
    token, so the marker's issue minus the calibration case gives the wait."""
    out = [Case("al_calib", stream=["s_mov_b32", "!s_wait_alu depctr_va_vdst(0)", "s_mov_b32"], meta={"x": None})]
    for x in ("v_add_f32", "v_fma_f32", "v_mul_lo_u32", "v_exp_f32", "v_sqrt_f32", "v_add_f64", "v_fma_f64",
              "v_pk_fma_f32", "v_pk_fma_f16", "v_dual_add_mul", "v_readfirstlane", "v_cvt_pk_bf16_f32",
              "v_cmp_gt_f32", "v_nop"):
        out.append(Case("al_{}".format(x), stream=[x, "!s_wait_alu depctr_va_vdst(0)", "s_mov_b32"],
                        meta={"x": x, "n": 1, "va": 0}))
        out.append(Case("al_{}_x4".format(x), stream=[x] * 4 + ["!s_wait_alu depctr_va_vdst(0)", "s_mov_b32"],
                        meta={"x": x, "n": 4, "va": 0}))
    for w in catalog.names("wmma"):
        if not full_variant(w):
            out.append(Case("al_{}_va0".format(w), stream=[w, "!s_wait_alu depctr_va_vdst(0)", "s_mov_b32"],
                            meta={"x": w, "n": 1, "va": 0}))
            continue
        for va in (0, 1):
            out.append(Case("al_{}_va{}".format(w, va), stream=[w, "!s_wait_alu depctr_va_vdst({})".format(va),
                                                                 "s_mov_b32"], meta={"x": w, "n": 1, "va": va}))
        out.append(Case("al_{}_x2_va1".format(w), stream=[w, w, "!s_wait_alu depctr_va_vdst(1)", "s_mov_b32"],
                        meta={"x": w, "n": 2, "va": 1}))
        # in the loop: wait for the previous WMMA before issuing a dependent one
        out.append(Case("alw_{}".format(w), [["!s_wait_alu depctr_va_vdst(0)"]] * 4, wmma=w,
                        meta={"x": w, "in_wmma": True}))
    return out


MENU = ["v_add_f32", "v_add_f32", "v_fma_f32", "v_exp_f32", "v_add_f64", "v_pk_fma_f32", "v_nop",
        "s_add_u32", "s_add_u32", "s_mul_i32", "s_load_b32",
        "ds_load_b32", "ds_load_b128", "ds_store_b32", "ds_store_b128",
        "global_load_b32", "global_load_b128", "global_store_b32", "global_load_async_b32",
        "tensor_load_to_lds", "s_set_vgpr_msb_dst", "s_wait_dscnt_idle"]


def random_mix(n: int = 120, seed: int = 1) -> List[Case]:
    rng = random.Random(seed)
    menu = [x for x in MENU if x in catalog.C]
    out = []
    for i in range(n):
        groups = []
        for _ in range(4):
            k = rng.randint(0, 8)
            groups.append([rng.choice(menu) for _ in range(k)])
        out.append(Case("rnd{:03d}".format(i), groups, meta={"seed": seed, "i": i}))
    return out


BF16 = catalog.REF_WMMA2


def transrun() -> List[Case]:
    """A run of trans ops in n consecutive WMMA windows, then full VALU windows:
    does the trans unit fall behind its issue rate and stall later VALUs?"""
    out = []
    tail = [[V] * 4] * 6
    for t in ("v_exp_f32", "v_rcp_f32", "v_sqrt_f32", "v_log_f32"):
        ks = (1, 2) if t == "v_exp_f32" else (2,)
        ns = (1, 2, 3, 4, 6, 8, 12, 16) if t == "v_exp_f32" else (4, 8)
        for k in ks:
            for n in ns:
                out.append(Case("tr_{}_k{}_n{}".format(t, k, n), [[t] * k] * n + tail, wmma=BF16,
                                meta={"x": t, "k": k, "n": n, "tail": "v4"}))
    for n in (4, 8, 16):
        # trans mixed with core VALU in the run windows, then the VALU tail
        out.append(Case("tr_mix_tv_n{}".format(n), [["v_exp_f32", V]] * n + tail, wmma=BF16,
                        meta={"x": "v_exp_f32", "k": 1, "n": n, "mix": "tv"}))
        out.append(Case("tr_mix_tvtv_n{}".format(n), [["v_exp_f32", V, "v_exp_f32", V]] * n + tail, wmma=BF16,
                        meta={"x": "v_exp_f32", "k": 2, "n": n, "mix": "tvtv"}))
        out.append(Case("tr_mix_vvtt_n{}".format(n), [[V, V, "v_exp_f32", "v_exp_f32"]] * n + tail, wmma=BF16,
                        meta={"x": "v_exp_f32", "k": 2, "n": n, "mix": "vvtt"}))
        # tail of 2 VALU / window and of SALU only
        out.append(Case("tr_exp_k2_n{}_t2".format(n), [["v_exp_f32"] * 2] * n + [[V] * 2] * 6, wmma=BF16,
                        meta={"x": "v_exp_f32", "k": 2, "n": n, "tail": "v2"}))
    # no WMMA: m trans back to back, then 16 core VALUs
    for m in (2, 4, 8, 16, 32):
        out.append(Case("trs_exp_{}".format(m), stream=["v_exp_f32"] * m + [V] * 16,
                        meta={"x": "v_exp_f32", "m": m, "stream": True}))
    return out


def storeread() -> List[Case]:
    """Store data reads vs VALU slots: s stores + v VALUs in each of n windows,
    then 4 full VALU windows."""
    out = []
    tail = [[V] * 4] * 4
    for st in ("ds_store_b128", "ds_store_b64", "ds_store_b32", "global_store_b128"):
        for s in (1, 2, 3):
            for v in (0, 2, 3, 4):
                for n in (2, 4, 8):
                    if st != "ds_store_b128" and (n == 8 or v == 3):
                        continue
                    out.append(Case("sr_{}_s{}_v{}_n{}".format(st, s, v, n), [[st] * s + [V] * v] * n + tail,
                                    wmma=BF16, meta={"x": st, "s": s, "v": v, "n": n, "pos": "first"}))
    for s in (1, 2):
        for n in (4, 8):
            out.append(Case("sr_last_s{}_n{}".format(s, n), [[V] * 4 + ["ds_store_b128"] * s] * n + tail,
                            wmma=BF16, meta={"x": "ds_store_b128", "s": s, "v": 4, "n": n, "pos": "last"}))
            out.append(Case("sr_mid_s{}_n{}".format(s, n), [[V] * 2 + ["ds_store_b128"] * s + [V] * 2] * n + tail,
                            wmma=BF16, meta={"x": "ds_store_b128", "s": s, "v": 4, "n": n, "pos": "mid"}))
    # store data in the high VGPR page (MSB src page 1)
    for n in (4, 8):
        hi = ["!s_set_vgpr_msb 0x4", "!ds_store_b128 v2, v[40:43] offset:8192", "!s_set_vgpr_msb 0x400"]
        out.append(Case("sr_hi_s1_v4_n{}".format(n), [hi + [V] * 4] * n + tail, wmma=BF16,
                        meta={"x": "ds_store_b128", "s": 1, "v": 4, "n": n, "pos": "first", "page": 1}))
    return out


def transdep() -> List[Case]:
    """Trans next to core VALU with explicit registers: free (no shared VGPR), WAW,
    RAW at several distances, trans->trans RAW and in-place trans.  Trans results
    use v160+, core VALU v128+, so only the named dependency exists."""
    out = []
    tail = [[V] * 4] * 6

    def T(d, s="v40"):
        return "!v_exp_f32 v{}, {}".format(d, s)

    def A(d, a="v40", b="v41"):
        return "!v_add_f32 v{}, {}, {}".format(d, a, b)

    def case(name, win, n, **meta):
        groups = [win(i) for i in range(n)] + tail
        out.append(Case(name, groups, wmma=BF16, meta=dict(meta, n=n)))

    for n in (4, 8, 16):
        case("td_tv_free_n%d" % n, lambda i: [T(160 + i % 16), A(128 + i % 16)], n, mix="tv", dep="free")
        case("td_tv_waw_n%d" % n, lambda i: [T(128 + i % 16), A(128 + i % 16)], n, mix="tv", dep="waw")
        case("td_vt_waw_n%d" % n, lambda i: [A(128 + i % 16), T(128 + i % 16)], n, mix="vt", dep="waw")
        case("td_tvtv_free_n%d" % n, lambda i: [T(160 + 2 * i % 16), A(128 + 2 * i % 16),
                                                T(161 + 2 * i % 16), A(129 + 2 * i % 16)], n, mix="tvtv", dep="free")
    n = 8
    case("td_vt_free", lambda i: [A(128 + i % 16), T(160 + i % 16)], n, mix="vt", dep="free")
    case("td_tn_free", lambda i: [T(160 + i % 16), "v_nop"], n, mix="tn", dep="free")
    case("td_ts_free", lambda i: [T(160 + i % 16), S], n, mix="ts", dep="free")
    case("td_tssv_free", lambda i: [T(160 + i % 16), S, S, A(128 + i % 16)], n, mix="tssv", dep="free")
    for g in (0, 1, 2, 3):
        case("td_raw_g%d" % g, lambda i, g=g: [T(160 + i % 16)] + [A(144 + (i * 4 + j) % 16) for j in range(g)]
             + [A(128 + i % 16, "v%d" % (160 + i % 16))], n, dep="raw", gap=g)
    for d in (1, 2, 3):
        case("td_raww_d%d" % d, lambda i, d=d: [T(160 + i % 16), A(128 + i % 16, "v%d" % (160 + (i - d) % 16))],
             n, dep="raw_win", dist=d)
    case("td_tt_raw", lambda i: [T(160 + i % 16), T(176 + i % 16, "v%d" % (160 + i % 16))], n, dep="tt_raw")
    case("td_tt_inplace", lambda i: [T(160 + 2 * i % 16, "v%d" % (160 + 2 * i % 16)),
                                     T(161 + 2 * i % 16, "v%d" % (161 + 2 * i % 16))], n, dep="inplace")
    case("td_tt_inplace_n16", lambda i: [T(160 + 2 * i % 16, "v%d" % (160 + 2 * i % 16)),
                                         T(161 + 2 * i % 16, "v%d" % (161 + 2 * i % 16))], 16, dep="inplace")
    case("td_tsstn_inplace", lambda i: [T(160 + 2 * i % 16, "v%d" % (160 + 2 * i % 16)), S, S,
                                        T(161 + 2 * i % 16, "v%d" % (161 + 2 * i % 16)), "v_nop"], n, dep="inplace")
    case("td_vv_raw", lambda i: [A(128 + i % 16), A(144 + i % 16, "v%d" % (128 + i % 16))], n, dep="vv_raw")
    case("td_vv_waw", lambda i: [A(128 + i % 16), A(128 + i % 16)], n, dep="vv_waw")
    return out


DEP_PROD = {
    "add": "v_add_f32 v{d}, v40, v41",
    "mov": "v_mov_b32 v{d}, v40",
    "fma": "v_fma_f32 v{d}, v40, v41, v42",
    "cvt": "v_cvt_pk_bf16_f32 v{d}, v40, v41",
    "exp": "v_exp_f32 v{d}, v40",
    "pkfma": "v_pk_fma_f32 v[{d}:{d1}], v[40:41], v[42:43], v[44:45]",
    "pkadd": "v_pk_add_f32 v[{d}:{d1}], v[40:41], v[42:43]",
    "max3": "v_max3_num_f32 v{d}, v40, v41, v42",
}
DEP_CONS = {
    "add": "v_add_f32 v{c}, v{s}, v41",
    "exp": "v_exp_f32 v{c}, v{s}",
    "pkfma": "v_pk_fma_f32 v[{c}:{c1}], v[{s}:{s1}], v[42:43], v[44:45]",
}


def _p(kind, d):
    return "!" + DEP_PROD[kind].format(d=d, d1=d + 1)


def _c(kind, c, s):
    return "!" + DEP_CONS[kind].format(c=c, c1=c + 1, s=s, s1=s + 1)


def _f(j):
    return "!v_add_f32 v{}, v40, v41".format(144 + j % 16)


def dep() -> List[Case]:
    """VGPR dependencies between VALUs and VALU <-> store data, with explicit
    registers (producer results v160+, consumers v128+, fillers v144+).
      dps_*  stream (no WMMA): P, g fillers, C, 4 fillers
      dpw_*  WMMA windows: P and C inside one window (positions), n = 1 / 8 windows
      dpx_*  P in the last slot of a window, C at the start of the next one
      dpc_*  chains: every VALU of the window reads the previous one
      dpwaw_/dpwar_  write-after-write / write-after-read
      dst_*  VALU result -> ds_store data, ds_store -> VALU overwriting its data"""
    out = []
    tail = [[V] * 4] * 6
    for p in DEP_PROD:
        for g in (0, 1, 2, 3, 5, 8, 12):
            body = [_p(p, 160)] + [_f(j) for j in range(g)] + [_c("pkfma" if p.startswith("pk") else "add", 128, 160)] \
                + [_f(20 + j) for j in range(4)]
            out.append(Case("dps_{}_g{}".format(p, g), stream=body, meta={"p": p, "g": g, "stream": True}))
    for c in ("exp", "pkfma"):
        for g in (0, 2, 5):
            body = [_p("add" if c == "exp" else "pkfma", 160)] + [_f(j) for j in range(g)] + [_c(c, 128, 160)] \
                + [_f(20 + j) for j in range(4)]
            out.append(Case("dps_c{}_g{}".format(c, g), stream=body, meta={"c": c, "g": g, "stream": True}))
    out.append(Case("dps_chain8", stream=[_p("add", 160)] + [_c("add", 161 + j, 160 + j) for j in range(7)]
                    + [_f(j) for j in range(4)], meta={"chain": 8, "stream": True}))
    out.append(Case("dps_chain8_exp", stream=[_p("exp", 160)] + ["!v_exp_f32 v{}, v{}".format(161 + j, 160 + j)
                                                                   for j in range(7)] + [_f(j) for j in range(4)],
                    meta={"chain": 8, "stream": True, "p": "exp"}))

    def win(name, mk, ns=(1, 8), **meta):
        for n in ns:
            groups = [mk(i) for i in range(n)] + tail
            out.append(Case("{}_n{}".format(name, n), groups, wmma=BF16, meta=dict(meta, n=n)))

    # P at window position a, C at position b (4 VALUs / window, the rest fillers)
    for p in ("add", "exp", "pkfma", "cvt", "mov", "max3"):
        for a, b in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)):
            def mk(i, p=p, a=a, b=b):
                d = 160 + (2 * i) % 32
                w = []
                for k in range(4):
                    if k == a:
                        w.append(_p(p, d))
                    elif k == b:
                        w.append(_c("pkfma" if p.startswith("pk") else "add", 128 + (2 * i) % 16, d))
                    else:
                        w.append(_f(4 * i + k))
                return w
            win("dpw_{}_{}{}".format(p, a, b), mk, p=p, a=a, b=b)
    # across the window boundary
    for p in ("add", "exp", "pkfma"):
        def mk(i, p=p):
            d, dp = 160 + (2 * i) % 32, 160 + (2 * i - 2) % 32
            first = _c("pkfma" if p.startswith("pk") else "add", 128 + (2 * i) % 16, dp) if i else _f(99)
            return [first, _f(4 * i + 1), _f(4 * i + 2), _p(p, d)]
        win("dpx_{}".format(p), mk, ns=(2, 8), p=p)
    # chains inside a window (k VALUs, each reads the previous)
    for k in (2, 3, 4):
        def mk(i, k=k):
            d = 160 + (4 * i) % 32
            return [_p("add", d)] + [_c("add", d + j + 1, d + j) for j in range(k - 1)]
        win("dpc_add_k{}".format(k), mk, k=k)
    # WAW / WAR
    for p in ("exp", "add", "pkfma"):
        for g in (0, 1, 2):
            def mk(i, p=p, g=g):
                d = 160 + (2 * i) % 32
                w2 = "!v_pk_add_f32 v[{}:{}], v[40:41], v[42:43]".format(d, d + 1) if p.startswith("pk") \
                    else "!v_add_f32 v{}, v40, v41".format(d)
                return [_p(p, d)] + [_f(4 * i + j) for j in range(g)] + [w2]
            win("dpwaw_{}_g{}".format(p, g), mk, p=p, g=g)
    for w_ in ("exp", "add"):
        def mk(i, w_=w_):
            d = 160 + (2 * i) % 32
            return ["!v_add_f32 v{}, v{}, v41".format(128 + i % 16, d), _p(w_, d)]
        win("dpwar_{}".format(w_), mk, w=w_)
    # VALU -> store data (RAW) and store -> VALU overwrite (WAR)
    for st, wd in (("ds_store_b32", 1), ("ds_store_b64", 2), ("ds_store_b128", 4)):
        rng = lambda d: "v{}".format(d) if wd == 1 else "v[{}:{}]".format(d, d + wd - 1)
        for g in (0, 1, 2):
            def mk(i, st=st, g=g, wd=wd):
                d = 160 + (4 * i) % 32
                w = ["!v_mov_b32 v{}, v40".format(d + j) for j in range(wd)][:min(wd, 2)]
                w += [_f(4 * i + j) for j in range(g)]
                return w + ["!{} v2, {} offset:{}".format(st, rng(d), 8192 + 512 * (i % 16))]
            win("dst_raw_{}_g{}".format(st, g), mk, st=st, g=g)
            def mk2(i, st=st, g=g, wd=wd):
                d = 160 + (4 * i) % 32
                return ["!{} v2, {} offset:{}".format(st, rng(d), 8192 + 512 * (i % 16))] \
                    + [_f(4 * i + j) for j in range(g)] + ["!v_mov_b32 v{}, v40".format(d + wd - 1)]
            win("dst_war_{}_g{}".format(st, g), mk2, st=st, g=g)
    return out


def storeread2() -> List[Case]:
    """Store data from distinct VGPRs per store (no data reuse):
      srd_*   s ds_store_b{32,64,128} + v VALUs per window over n windows, then 4 full VALU windows
      srw_*   ds_store_b128 then a VALU overwriting one of its data VGPRs g VALUs later,
              with b stores already queued in the window (backlog)
      srr_*   stores in the window, then VALUs reading v[48:79] (no conflict) vs fresh regs"""
    out = []
    tail = [[V] * 4] * 4
    wd = {"ds_store_b32": 1, "ds_store_b64": 2, "ds_store_b128": 4}

    def store(st, k, base=48):
        n = wd[st]
        d = base + (n * k) % 32
        rng = "v{}".format(d) if n == 1 else "v[{}:{}]".format(d, d + n - 1)
        return "!{} v2, {} offset:{}".format(st, rng, 8192 + 512 * (k % 16))

    for st in wd:
        for s in (1, 2, 3):
            for v in (0, 2, 4):
                for n in (2, 4, 8):
                    def mk(i, st=st, s=s, v=v):
                        return [store(st, s * i + j) for j in range(s)] + [_f(4 * i + j) for j in range(v)]
                    groups = [mk(i) for i in range(n)] + tail
                    out.append(Case("srd_{}_s{}_v{}_n{}".format(st, s, v, n), groups, wmma=BF16,
                                    meta={"x": st, "s": s, "v": v, "n": n, "distinct": True}))
    # WAR on store data under a backlog
    for b in (0, 1, 2, 3):
        for g in (0, 1, 2):
            for n in (1, 4):
                def mk(i, b=b, g=g):
                    k0 = (b + 1) * i
                    w = [store("ds_store_b128", k0 + j) for j in range(b + 1)]
                    last = 48 + (4 * (k0 + b)) % 32
                    w += [_f(4 * i + j) for j in range(g)]
                    return w + ["!v_mov_b32 v{}, v40".format(last + 3)]
                groups = [mk(i) for i in range(n)] + tail
                out.append(Case("srw_b{}_g{}_n{}".format(b, g, n), groups, wmma=BF16,
                                meta={"backlog": b, "g": g, "n": n}))
    # high page data (MSB src1 = 1), distinct regs
    for s in (1, 2):
        for n in (4, 8):
            def mk(i, s=s):
                w = ["!s_set_vgpr_msb 0x4"]
                w += [store("ds_store_b128", s * i + j) for j in range(s)]
                return w + ["!s_set_vgpr_msb 0x400"] + [_f(4 * i + j) for j in range(2)]
            groups = [mk(i) for i in range(n)] + tail
            out.append(Case("srd_hi_s{}_v2_n{}".format(s, n), groups, wmma=BF16,
                            meta={"x": "ds_store_b128", "s": s, "v": 2, "n": n, "page": 1}))
    return out


def winbw() -> List[Case]:
    """Instructions per WMMA window: k independent VALUs, m s_set_vgpr_msb and s SALUs in
    each of n windows (then 4 full VALU windows).  MSB writes toggle the src2 page
    (0x10 / 0x1000, unused by the VALUs) or rewrite the same value (same=1); order:
      lead  - MSBs first, then VALUs, then SALUs
      mix   - MSB, V, V, MSB, V, V, MSB ... (MSB between VALU pairs)"""
    out = []
    tail = [[V] * 4] * 4

    def msbs(m, same, i):
        if same:
            return ["!s_set_vgpr_msb 0"] * m
        return ["!s_set_vgpr_msb 0x10" if j % 2 == 0 else "!s_set_vgpr_msb 0x1000" for j in range(m)]

    def mk(k, m, s, same, order):
        def f(i):
            vs = [_f(4 * i + j) for j in range(k)]
            ms = msbs(m, same, i)
            ss = [S] * s
            if order == "lead":
                return ms + vs + ss
            w, mi = [], 0
            for j, v in enumerate(vs):
                if j % 2 == 0 and mi < len(ms):
                    w.append(ms[mi]); mi += 1
                w.append(v)
            return w + ms[mi:] + ss
        return f

    def case(k, m, s, same=0, order="lead", ns=(8, 16)):
        for n in ns:
            g = [mk(k, m, s, same, order)(i) for i in range(n)] + tail
            if not same and m % 2:
                g[n - 1] = g[n - 1] + ["!s_set_vgpr_msb 0x1000"]
            out.append(Case("wb_k{}_m{}_s{}_{}{}_n{}".format(k, m, s, order, "_same" if same else "", n), g,
                            wmma=BF16, meta={"k": k, "m": m, "s": s, "same": same, "order": order, "n": n}))

    for k in (0, 2, 3, 4):
        for m in (0, 1, 2, 3, 4):
            case(k, m, 0, same=1)
            if m in (2, 4):
                case(k, m, 0)
    for k in (2, 4):
        for m in (2, 3):
            case(k, m, 0, order="mix", same=1)
            if m == 2:
                case(k, m, 0, order="mix")
    for k in (0, 2, 3, 4):
        for s in (1, 2, 3, 4):
            case(k, 0, s, ns=(8,))
    for k, m, s in ((2, 2, 2), (4, 2, 1), (4, 1, 1), (3, 2, 1), (2, 3, 2)):
        case(k, m, s, same=1, ns=(8,))

    # MSB writes that switch the VALUs' own pages (src0/src1/dst page 1 = 0x45, src page 1 = 0x05)
    def hv(i, j):
        return "!v_add_f32 v{}, v40, v41".format(144 + (4 * i + j) % 16)
    pats = {
        "mix3": lambda i: ["!s_set_vgpr_msb 0x45", hv(i, 0), hv(i, 1), "!s_set_vgpr_msb 0x4505", hv(i, 2), hv(i, 3),
                           "!s_set_vgpr_msb 0x500"],
        "mix2": lambda i: ["!s_set_vgpr_msb 0x45", hv(i, 0), hv(i, 1), "!s_set_vgpr_msb 0x4500", hv(i, 2), hv(i, 3)],
        "lead1": lambda i: ["!s_set_vgpr_msb 0x45", hv(i, 0), hv(i, 1), hv(i, 2), hv(i, 3), "!s_set_vgpr_msb 0x4500"],
        "tail1": lambda i: [hv(i, 0), hv(i, 1), hv(i, 2), hv(i, 3), "!s_set_vgpr_msb 0x45"],
        "both": lambda i: ["!s_set_vgpr_msb 0x4545", hv(i, 0), hv(i, 1), hv(i, 2), hv(i, 3), "!s_set_vgpr_msb 0x4500"],
        "mix3_k2": lambda i: ["!s_set_vgpr_msb 0x45", hv(i, 0), "!s_set_vgpr_msb 0x4505", hv(i, 1),
                              "!s_set_vgpr_msb 0x500"],
        "w_m_m": lambda i: ["!s_set_vgpr_msb 0x45", "!s_set_vgpr_msb 0x4505", hv(i, 0), hv(i, 1),
                            "!s_set_vgpr_msb 0x500"],
    }
    for name, f in pats.items():
        for n in (8, 16):
            g = [f(i) for i in range(n)] + tail
            if name in ("tail1",):
                g[n] = ["!s_set_vgpr_msb 0x4500"] + g[n]
            out.append(Case("wbp_{}_n{}".format(name, n), g, wmma=BF16, meta={"pat": name, "n": n}))
    return out


WIN_X = ["s_mov_b32", "s_nop0", "s_set_vgpr_msb_same", "s_wait_dscnt_idle", "s_wait_loadcnt_idle",
         "s_load_b32", "ds_load_b32", "ds_load_b128", "ds_store_b32", "ds_store_b128", "global_load_b32",
         "global_load_b128", "global_store_b32", "global_store_b128", "global_load_async_b128",
         "buffer_load_b128", "tensor_load_to_lds", "v_nop", "v_pk_fma_f32", "v_add_f64", "v_dual_add_mul",
         "v_cvt_pk_bf16_f32", "barrier"]
# every other class too (standalone WMMA_LD_SCALE merges with the next instruction: not probed alone)
WIN_X += [n for n, c in catalog.C.items() if c.family not in ("wmma", "barrier")
          and not n.startswith("wmma_ld_scale") and n not in WIN_X] + list(priors.window_x())


def composite(x: str) -> List[str]:
    """Items one copy of window X stands for ("barrier" = the target's barrier sequence)."""
    if x == "barrier":
        return {"split": ["s_barrier_signal", "s_barrier_wait"], "single": ["s_barrier"]}.get(
            target.features()["barrier"], [])
    return [x]


def _window_reps():
    """Representative WMMA class of each issue-window group (from the wmma family fit)."""
    from . import wmmafit
    rows = wmmafit.derive_all()
    if not rows:
        return {w: [w] for w in catalog.names("wmma")}, {}
    return wmmafit.groups(rows), rows


def wmmawin() -> List[Case]:
    """Window capacity of non-VALU classes per WMMA window group: X*k alone,
    VALU slots filled then X*k, and X before the slot VALUs."""
    reps, rows = _window_reps()
    out = []
    for w in reps:
        t = w.replace("wmma_", "")
        s = len(rows[w]["valu_slots"]) if w in rows else 2
        for x in dict.fromkeys(WIN_X):
            u = composite(x)
            if not u or any(i not in catalog.C for i in u):
                continue
            for k in (1, 2, 4, 8):
                out.append(Case("ww_{}__{}_{}".format(t, x, k), [u * k] * 4, wmma=w,
                                meta={"wmma": w, "x": x, "k": k, "v": 0, "order": "x"}))
            for k in (1, 2):
                out.append(Case("ww_{}__{}_v{}_{}".format(t, x, s, k), [[V] * s + u * k] * 4, wmma=w,
                                meta={"wmma": w, "x": x, "k": k, "v": s, "order": "vx"}))
            out.append(Case("ww_{}__{}_1_v{}".format(t, x, s), [u + [V] * s] * 4, wmma=w,
                            meta={"wmma": w, "x": x, "k": 1, "v": s, "order": "xv"}))
    return out


def wmmamix() -> List[Case]:
    """Type switches: W_a W_b W_a ... bare and with each window's VALU slots filled."""
    reps, rows = _window_reps()
    names = sorted(reps)
    out = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            ta, tb = a.replace("wmma_", ""), b.replace("wmma_", "")
            sa = len(rows[a]["valu_slots"]) if a in rows else 0
            sb = len(rows[b]["valu_slots"]) if b in rows else 0
            meta = {"a": a, "b": b}
            out.append(Case("mx_{}__{}_v0".format(ta, tb), [[]] * 8, wmmas=[a, b], wmma=a,
                            meta=dict(meta, v=0)))
            out.append(Case("mx_{}__{}_vs".format(ta, tb), [[V] * sa, [V] * sb] * 4, wmmas=[a, b], wmma=a,
                            meta=dict(meta, v=[sa, sb])))
    return out


def barrier() -> List[Case]:
    """Barrier sequence B (signal + wait, or s_barrier) with one wave per workgroup:
    alone in a stream, next to each representative class, and at every position
    of the reference WMMA window (also split across two windows)."""
    u = composite("barrier")
    if not u or any(i not in catalog.C for i in u):
        return []
    out = [Case("br_stream", stream=u * 8, meta={"x": "barrier"})]
    for x in REPS:
        if x in catalog.C:
            out.append(Case("br_pair_{}".format(x), stream=(u + [x]) * 8, meta={"x": "barrier", "b": x}))
            out.append(Case("br_pre_{}".format(x), stream=([x] + u) * 8, meta={"x": "barrier", "a": x}))
    for j in range(0, 6):
        out.append(Case("br_w_pre{}".format(j), [[V] * j + u] * 4, meta={"x": "barrier", "pre_v": j}))
    out.append(Case("br_w_post4", [u + [V] * 4] * 4, meta={"x": "barrier", "post_v": 4}))
    if len(u) == 2:
        out.append(Case("br_w_split_v2", [[u[0], V, V, u[1]]] * 4, meta={"x": "barrier", "split": 2}))
        out.append(Case("br_w_split_v4", [[u[0]] + [V] * 4 + [u[1]]] * 4, meta={"x": "barrier", "split": 4}))
        out.append(Case("br_w_across", [[u[0]], [u[1]]] * 2, meta={"x": "barrier", "across": True}))
    for x in (S, "s_nop0", "ds_load_b32", "global_load_b32", "s_wait_dscnt_idle"):
        if x in catalog.C:
            out.append(Case("br_w_then_{}".format(x), [u + [x]] * 4, meta={"x": "barrier", "then": x}))
            out.append(Case("br_w_after_{}".format(x), [[x] + u] * 4, meta={"x": "barrier", "after": x}))
    return out


def loophead() -> List[Case]:
    """lh_<x>_head: no warmup WMMA, so measured group 0 starts right at the loop label (after the
    taken back edge); lh_<x>_mid: the same groups behind the usual 2 warmup WMMAs (control).
    Compare group 0 of the two (W -> W gap and item cycles)."""
    M = "s_set_vgpr_msb_dst"
    shapes = {"v4": [V] * 4,
              "ds": ["ds_load_b32"] + [V] * 4,
              "msb4": [M, V, M, V, M, V, M, V],
              "s3v4": [S, V, V, S, S, V, V],
              "dvv": ["ds_store_b32", V, V, "ds_store_b32", "ds_store_b32", V, V],
              "w": []}
    out = []
    for x, g in shapes.items():
        for pos, warm in (("head", 0), ("mid", 2)):
            out.append(Case("lh_{}_{}".format(x, pos), [g] * 4, warmup=warm, meta={"shape": x, "pos": pos}))
    return out


def claims() -> List[Case]:
    from . import claimtest
    return claimtest.timing_cases()


def wmma_steady() -> List[Case]:
    """Long windows to separate RDNA3's pipeline transition from steady state.

    Keep the short pilot family unchanged, including all previously measured cases.
    """
    out = wmma()
    for c in out:
        c.name += "_steady16"
        c.groups = (c.groups * 4)[:16]
        c.meta = dict(c.meta, steady_group=12, windows=16)
    return out


from . import calibration, queuefit

FAMILIES = {"calibration_v2": calibration.standalone_cases, "wmma_convergence_v2": calibration.convergence_cases, "wmma": wmma, "wmma_steady": wmma_steady, "single": single, "stream": stream, "pair": pair, "phase": phase,
            "latency": latency, "special": special, "random": random_mix, "sgpr": sgpr, "alulat": alulat,
            "sgpr2": sgpr2, "order": order, "sgpr3": sgpr3, "fetch": fetch, "sgpr4": sgpr4, "vq": vq,
            "transrun": transrun, "storeread": storeread, "transdep": transdep, "dep": dep,
            "storeread2": storeread2, "winbw": winbw, "wmmawin": wmmawin, "wmmamix": wmmamix,
            "barrier": barrier, "loophead": loophead, "claims": claims}


def usable(cases: List[Case]) -> List[Case]:
    """Drop cases whose classes are unavailable on the target or whose raw lines do not assemble."""
    raw = sorted({i[1:] for c in cases for i in list(c.pre) + [x for g in c.groups for x in g]
                  + list(c.stream or []) + list(c.setup) if isinstance(i, str) and i.startswith("!")}
                 | {t for c in cases for t in c.setup})
    bad = {raw[i] for i in target.bad_lines(raw, probe_aliases=True)} if raw else set()
    out = []
    for c in cases:
        items = list(c.pre) + [x for g in c.groups for x in g] + list(c.stream or [])
        ws = (c.wmmas or []) + ([c.wmma] if c.stream is None else [])
        if any(w not in catalog.C for w in ws):
            continue
        if any((i[1:] in bad) if i.startswith("!") else (i not in catalog.C) for i in items):
            continue
        if any(t in bad for t in c.setup):
            continue
        out.append(c)
    return out


FAMILIES["wmma_queue_v3"] = queuefit.cases

UNFILTERED_FAMILIES = dict(FAMILIES)


FAMILIES = {k: (lambda f: lambda: usable(f()))(f) for k, f in FAMILIES.items()}


def plan(family):
    proposed = UNFILTERED_FAMILIES[family]()
    eligible = usable(proposed)
    names = {c.name for c in eligible}
    if len({c.name for c in proposed}) != len(proposed):
        raise ValueError("duplicate case names in " + family)
    return eligible, {"planned": len(proposed), "eligible": len(eligible),
                      "excluded": [{"case": c.name, "reason": "unsupported class or rejected assembly"}
                                   for c in proposed if c.name not in names]}
