"""Correctness probes: which WMMA dependencies does the hardware interlock, and
how many filler instructions must separate producer and consumer otherwise?

    python3 -m selfstudy.hazard [--mode 2] [--force] [CLASS ...]

Timing traces cannot show a hazard (a too-early read issues on time and simply
returns stale data), so every probe is run for its result.  One block =

    init registers; s_wait_alu 0
    producer; filler * k; consumer
    s_wait_alu 0; s_wait_idle; store two result VGPRs of every lane

and is compared bit for bit with two companions built from the same text:

    ref    filler replaced by "s_wait_alu 0" (fully ordered, the right answer)
    stale  the producer removed / moved so the consumer sees the old value

A test is "sensitive" when ref != stale; only then does a k verdict mean
anything.  Every block exists for two register data sets (DATASETS: uniform and
per-VGPR varied A/B; each hides a few tests by rounding) and every kernel runs
REPEAT times; verdict at k over the sensitive data sets and runs: ok (== ref
always), flaky (only sometimes), stale (== stale) or other (neither).
min_safe = smallest k from which every larger probed k is ok (None: not even KS[-1]).

Tests (W = the WMMA class, D1/A/B/C its operands, W2 a second instance):

  d_valu0 / d_valuN   W; F; v_mov v200, D1[0] / D1[last]          (D -> VALU RAW)
  waw_d               W; F; v_mov D1[0], const                     (VALU WAW on D)
  war_a / war_b       W; F; v_mov A[0] / B[0], const                (VALU WAR on A / B)
  dc / da / db        W; F; W2 with C / A / B = D1                  (D -> next WMMA)
  va / vb / vc        v_mov A[0] / B[0] / C[0]; F; W                (VALU -> WMMA RAW)
  vs / ss             v_mov v40 / s_mov s40 (scale); F; W           (scale RAW)
  vi                  v_mov v40 (sparse index); F; W

Fillers: v_nop, independent v_add_f32, independent v_exp_f32 (trans), s_nop 0; k in KS.  The SCHED_MODE the
wave starts with is recorded too (s_getreg at kernel entry).
Results: results/wmma_hazard.json  {mode: {class: {test: {filler: {k: verdict}, sensitive, min_safe}}}}
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
from typing import Dict, List, Optional, Tuple

from . import capture, catalog, kernel, paths, target

OUT = os.path.join(paths.RESULTS, "wmma_hazard.json")
KS = tuple(range(17)) + (24,)   # dense to 16: a gap (e.g. no 9) reports min_safe one step too high
FILLERS = {"v_nop": lambda i: "v_nop",
           "v_add": lambda i: "v_add_f32 v{}, v50, v51".format(232 + i % 8),
           "v_exp": lambda i: "v_exp_f32 v{}, v50".format(232 + i % 8),
           "s_nop": lambda i: "s_nop 0"}
REPEAT = 3              # a k counts as safe only if every run matches ref
DATASETS = ("uniform", "varied", "bytes")
ONE16 = 0x3C003C00      # A/B base data (about f16 1.0 pairs; non-zero in every format)
SCALE1 = 0x7F7F7F7F     # E8M0 1.0 in every byte
NEW = 0x40404040        # value the probes write
TINY = 0x00010001       # WAW value: lost when added to a product (D = A*B + D would hide a large one)
D1, D2 = 64, 96         # W / W2 destination bases (16 VGPRs each)
BLOCK = 256             # bytes stored per block (2 VGPRs x 32 lanes)
MAX_BLOCKS = 4000       # per kernel (out buffer is 4 MiB)


def _v(r, w):
    return "v{}".format(r) if w == 1 else "v[{}:{}]".format(r, r + w - 1)


def tests(w: str) -> Dict[str, Tuple[List[str], List[str], List[str], Tuple[int, int]]]:
    """{test: (pre, producer, consumer, result regs)} - block = pre + producer + F + consumer;
    stale variants are derived in blocks()."""
    wd = catalog.wmma_widths(w)
    tag = catalog.WMMA_VARIANT[w][1]
    sp = catalog.WMMA_VARIANT[w][0].startswith("swmmac")
    dn = wd["d"]
    W = catalog.wmma_text(w, D1)
    res1 = (D1, D1 + dn - 1)
    res2 = (D2, D2 + dn - 1)
    w2 = lambda **kw: catalog.wmma_text(w, kw.pop("d", D2), **kw)
    t = {
        "d_valu0": ([], [W], ["v_mov_b32 v200, v{}".format(D1)], (200, 200)),
        "d_valuN": ([], [W], ["v_mov_b32 v200, v{}".format(D1 + dn - 1)], (200, 200)),
        "waw_d": ([], [W], ["v_mov_b32 v{}, 0x{:x}".format(D1, TINY)], (D1, D1)),
        "war_a": ([], [W], ["v_mov_b32 v8, 0"], res1),
        "war_b": ([], [W], ["v_mov_b32 v24, 0"], res1),
        "da": ([], [W], [w2(a=D1)], res2),
        "db": ([], [W], [w2(b=D1)], res2),
        "va": ([], ["v_mov_b32 v8, 0x{:x}".format(NEW)], [W], res1),
        "vb": ([], ["v_mov_b32 v24, 0x{:x}".format(NEW)], [W], res1),
    }
    if sp:
        t["dc"] = ([], [W], [catalog.wmma_text(w, D1)], res1)       # in-place accumulator
        t["vc"] = ([], ["v_mov_b32 v{}, 0x{:x}".format(D1, NEW)], [W], res1)
        t["vi"] = ([], ["v_mov_b32 v40, 0x{:x}".format(0x55555555)], [W], res1)
        if wd["idx"] > 1:
            t["vi1"] = ([], ["v_mov_b32 v41, 0x{:x}".format(0x55555555)], [W], res1)
    elif tag != "c0":
        t["dc"] = ([], [W], [w2(c=D1)], res2)
        t["vc"] = ([], ["v_mov_b32 v{}, 0x{:x}".format(D1, NEW)], [W], res1)
    if "scale" in wd:
        if tag == "sscale":
            t["ss"] = ([], ["s_mov_b32 s40, 0x{:x}".format(0x80808080)], [W], res1)
        else:
            t["vs"] = ([], ["v_mov_b32 v40, 0x{:x}".format(0x80808080)], [W], res1)
    return t


def _init(w: str, ds: str) -> List[str]:
    """ds "uniform": every A/B VGPR = ONE16; "varied": A/B differ per VGPR (sparse indices and
    partial operand reads change the result).  Each hides some tests (rounding), so both run."""
    if ds == "bytes":       # every byte different (8-bit sparse selection within one VGPR)
        val = lambda r: sum((0x30 + (r * 4 + b) % 16) << (8 * b) for b in range(4))
    else:
        step = 0x01010101 if ds == "varied" else 0
        val = lambda r: ONE16 + step * ((r - 8) % 13)
    out = ["v_mov_b32 v{}, 0x{:x}".format(r, val(r)) for r in range(8, 40)]
    out += ["v_mov_b32 v{}, 0x{:x}".format(r, SCALE1) for r in range(40, 48)]
    out += ["v_mov_b32 v{}, 0".format(r) for r in list(range(D1, D1 + 16)) + list(range(D2, D2 + 16)) + [200]]
    out += ["s_mov_b32 s{}, 0x{:x}".format(r, SCALE1) for r in range(40, 44)]
    if catalog.WMMA_VARIANT[w][0].startswith("swmmac"):
        out.append("v_mov_b32 v40, 0x{:x}".format(0xE4E4E4E4))      # sparse index pattern
    return out


def blocks(w: str, only: Optional[List[str]] = None) -> List[Tuple[dict, List[str]]]:
    """[(meta, lines)] for class w: per data set and test a ref, a stale and filler x k blocks."""
    return [b for ds in DATASETS for b in _blocks(w, ds, only)]


def _blocks(w: str, ds: str, only: Optional[List[str]]) -> List[Tuple[dict, List[str]]]:
    out = []
    for name, (pre, prod, cons, res) in tests(w).items():
        if only and name not in only:
            continue
        variants = [("ref", None, ["s_wait_alu 0"] + ["s_nop 7"] * 4), ("stale", None, None)]
        for f, mk in FILLERS.items():
            for k in KS:
                variants.append((f, k, [mk(i) for i in range(k)]))
        for f, k, fill in variants:
            if f != "stale":
                body = pre + prod + fill + cons
            elif name in ("waw_d", "war_a", "war_b"):
                body = pre + cons + ["s_wait_alu 0"] + prod      # the write lands first, W after it
            else:
                body = pre + cons                                # producer removed: old value
            meta = {"cls": w, "test": name, "filler": f, "k": k, "res": res, "ds": ds}
            out.append((meta, body))
    return out


def default_modes() -> List[int]:
    """Legacy alias-based selection; gfx1100 currently probes only launch default.

    Numeric SCHED_MODE exists (hwreg 26), but changing its mode is not implemented here.
    """
    return [2, -1] if target.features()["sched_mode"] else [-1]


def build(name: str, w_blocks: List[Tuple[str, List[Tuple[dict, List[str]]]]], mode: Optional[int]):
    k = kernel.Kernel(name)
    e = lambda t: k.emit(t, role="pro")
    e("s_load_b64 s[8:9], s[0:1], 0x0")
    e("s_wait_kmcnt 0x0")
    e("s_mov_b32 s50, 0xffffffff")  # Historical unknown-mode sentinel, not a register readback.
    e("v_and_b32 v1, 0x3ff, v0")
    e("v_lshlrev_b32 v0, 2, v1")
    e("v_mov_b32 v2, s50")
    e("global_store_b32 v0, v2, s[8:9]")
    e("s_add_co_u32 s8, s8, {}".format(BLOCK))
    e("s_add_co_ci_u32 s9, s9, 0")
    if mode is not None:
        raise ValueError("gfx1100 hazard probes implement launch-default mode only; use the launch default")
    metas = []
    for w, bl in w_blocks:
        inits = {ds: _init(w, ds) for ds in DATASETS}
        for meta, body in bl:
            for t in inits[meta["ds"]]:
                e(t)
            e("s_wait_alu 0")
            e("s_wait_idle")
            for t in body:
                e(t)
            e("s_wait_alu 0")
            e("s_wait_idle")
            r0, r1 = meta["res"]
            e("global_store_b32 v0, v{}, s[8:9]".format(r0))
            e("global_store_b32 v0, v{}, s[8:9] offset:128".format(r1))
            e("s_add_co_u32 s8, s8, {}".format(BLOCK))
            e("s_add_co_ci_u32 s9, s9, 0")
            metas.append(meta)
    e("s_wait_idle")
    e("s_endpgm")
    return k, metas


@paths.serialized_gpu
def run(k: kernel.Kernel, timeout: int = 120) -> Optional[bytes]:
    from . import target
    target.require_current()
    d = os.path.join(paths.WORK, "hazard")
    co = capture.assemble(k, d)
    dump = os.path.join(d, k.name + ".bin")
    env = dict(os.environ, SELFSTUDY_DUMP=dump, HSA_COREDUMP_PATTERN="/dev/null")
    r = subprocess.run([capture.runner(), co, k.name, "1", "1"], capture_output=True, text=True,
                       timeout=timeout, env=env)
    if r.returncode:
        raise RuntimeError("probe failed rc={}: {}".format(r.returncode, r.stderr[-400:]))
    with open(dump, "rb") as f:
        return f.read()


def judge(metas: List[dict], runs: List[bytes]) -> Tuple[int, Dict]:
    entry_mode = struct.unpack_from("<I", runs[0], 0)[0]
    by: Dict[Tuple[str, str], Dict] = {}
    for i, m in enumerate(metas, start=1):
        by.setdefault((m["cls"], m["test"]), {}).setdefault(m["ds"], {})[(m["filler"], m["k"])] = [
            d[BLOCK * i: BLOCK * (i + 1)] for d in runs]
    rank = {"ok": 0, "flaky": 1, "stale": 2, "other": 3}
    out: Dict[str, Dict] = {}
    for (w, t), per_ds in by.items():
        sens = {ds: v for ds, v in per_ds.items() if v[("ref", None)][0] != v[("stale", None)][0]}
        rec = {"sensitive": bool(sens), "datasets": sorted(sens),
               "ref_stable": all(x == v[("ref", None)][0] for v in per_ds.values() for x in v[("ref", None)])}

        def verdict(v, got):
            ref, stale = v[("ref", None)][0], v[("stale", None)][0]
            good = [g == ref for g in got]
            if all(good):
                return "ok"
            if any(good):
                return "flaky"
            return "stale" if all(g == stale for g in got) else "other"
        probed = [fk for fk in next(iter(per_ds.values())) if fk[0] not in ("ref", "stale")]
        for f in dict.fromkeys(f for f, _ in probed):
            fks = sorted(kk for ff, kk in probed if ff == f)
            ks = {}
            for kk in fks:
                vs = [verdict(v, v[(f, kk)]) for v in (sens or per_ds).values()]
                ks[str(kk)] = max(vs, key=rank.get)
            rec[f] = ks
            safe = None
            for kk in reversed(fks):
                if ks[str(kk)] != "ok":
                    break
                safe = kk
            rec[f + "_min_safe"] = safe
        out.setdefault(w, {})[t] = rec
    return entry_mode, out


def load(own: bool = False) -> Dict:
    """Results of the current results dir, else the bundled ones (readers);
    own=True: only the current results dir (what this run has measured)."""
    for p in (OUT,) if own else (OUT, os.path.join(paths.BUNDLED, "wmma_hazard.json")):
        if os.path.exists(p):
            with open(p) as f:
                return json.load(f)
    return {}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("classes", nargs="*")
    ap.add_argument("--mode", type=int, action="append", help="SCHED_MODE to set (default: 2 and launch default)")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    modes = a.mode or default_modes()
    if a.force:
        paths.guard_overwrite("hazard", {w for v in load(own=True).values() if isinstance(v, dict) for w in v
                                         if not a.classes or w in a.classes})
    res = {} if a.force and not a.classes else load(own=True)
    for mode in modes:
        key = "mode{}".format(mode) if mode >= 0 else "launch"
        done = res.setdefault(key, {})
        todo = [w for w in (a.classes or catalog.names("wmma")) if a.force or w not in done]
        for batch in batches(todo):
            kn, metas = build("hz_probe", batch, mode if mode >= 0 else None)
            entry, out = judge(metas, [run(kn) for _ in range(REPEAT)])
            res.setdefault("entry_mode", entry)
            done.update(out)
            os.makedirs(os.path.dirname(OUT), exist_ok=True)
            paths.save_measurements(OUT, res)
            print("  [{}] {} classes done (gfx1100 launch mode; entry mode not sampled here)".format(key, len(done)), flush=True)
    return res


def batches(classes: List[str]) -> List[List[Tuple[str, List[Tuple[dict, List[str]]]]]]:
    """Group the classes' blocks into kernels of at most MAX_BLOCKS blocks."""
    out, cur, n = [], [], 0
    for w in classes:
        bl = blocks(w)
        if cur and n + len(bl) > MAX_BLOCKS:
            out.append(cur)
            cur, n = [], 0
        cur.append((w, bl))
        n += len(bl)
    if cur:
        out.append(cur)
    return out


if __name__ == "__main__":
    main()
