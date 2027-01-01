"""Find the best interleave of a bag of instructions into N WMMAs, using the
self-learned issue model (model.py + results/knowledge.json).

    python3 -m selfstudy.query --wmma f16 --nw 4 \
        valu*4 salu*2 ds_load*4 tdm global_load*5 s_waitcnt

Items are catalog class names or aliases (see ALIAS), optionally "*count".
"!raw text" items are taken verbatim (e.g. "!s_wait_dscnt 0x0" really waits
for the DS ops issued before it).

Objective (default --mode loop): the block is the body of a loop
(W g1 W g2 ... W gN, then back to W) and the cost is the predicted steady-state ATT ticks
per iteration. --mode once: ATT ticks from the first W until the WMMA that would
follow the block can issue (the block is followed by another WMMA).

Constraints: --order "A<B" (every A before every B), --first X (X must be in
group 1), --group "X@k" (all X in group k, 1-based).

--wmma takes an alias, a WMMA class or a sequence "A*8,B*4" (W1..W8 are A,
W9..W12 are B; --nw defaults to its length).  "barrier" expands to the target's
barrier (s_barrier_signal + s_barrier_wait, kept paired and in order).
--top N prints the N best distinct candidates; --json FILE writes them (with
assembly) for tools that pick candidates and measure them.
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import random
import re
import sys
from collections import Counter
from typing import Dict, List, Optional, Sequence, Tuple

from . import catalog
from . import model as M

WMMA_ALIAS = {
    "f16": "wmma_f32_16x16x16_f16", "bf16": "wmma_f32_16x16x16_bf16",
    "f16out": "wmma_f16_16x16x16_f16", "bf16out": "wmma_bf16_16x16x16_bf16",
    "iu8": "wmma_i32_16x16x16_iu8", "iu4": "wmma_i32_16x16x16_iu4",
}
ALIAS = {
    "valu": "v_fma_f32", "vlu": "v_fma_f32", "v": "v_fma_f32", "valu4b": "v_add_f32", "trans": "v_exp_f32",
    "salu": "s_add_u32", "slu": "s_add_u32", "s": "s_add_u32",
    "ds": "ds_load_b128", "ds_load": "ds_load_b128", "lds": "ds_load_b128", "ds_store": "ds_store_b128",
    "ds_read": "ds_load_b128", "ds_write": "ds_store_b128",
    "global_load": "global_load_b128", "vmem": "global_load_b128", "gl": "global_load_b128",
    "buffer_load": "buffer_load_b128", "global_store": "global_store_b128", "async": "global_load_async_b128",
    "tdm": "tensor_load_to_lds", "tensor": "tensor_load_to_lds",
    "smem": "s_load_b32", "s_load": "s_load_b32",
    "s_waitcnt": "!s_waitcnt vmcnt(0) lgkmcnt(0)", "waitcnt": "!s_waitcnt vmcnt(0) lgkmcnt(0)",
    "wait": "!s_waitcnt vmcnt(0) lgkmcnt(0)", "s_wait_alu": "!s_waitcnt_depctr depctr_va_vdst(0)",
    "msb": "s_set_vgpr_msb_dst", "set_vgpr_msb": "s_set_vgpr_msb_dst", "s_set_vgpr_msb": "s_set_vgpr_msb_dst",
    "nop": "s_nop0", "s_nop": "s_nop0", "v_nop": "v_nop",
}
BARRIER = ("s_barrier_signal", "s_barrier_wait")


def barrier_items() -> List[str]:
    from . import experiments
    return experiments.composite("barrier")


def resolve(item: str) -> str:
    if item.startswith("!"):
        return item
    if item in catalog.C:
        return item
    if item in ALIAS and (ALIAS[item].startswith("!") or ALIAS[item] in catalog.C):
        return ALIAS[item]
    raise SystemExit("unknown instruction class {!r}; use a catalog class ({}) or an alias ({})".format(
        item, ", ".join(sorted(catalog.C)), ", ".join(sorted(ALIAS))))


def parse_items(specs: Sequence[str]) -> List[str]:
    out = []
    for s in specs:
        m = re.match(r"^(.*?)(?:\*(\d+))?$", s)
        name, n = m.group(1), int(m.group(2) or 1)
        if name in ("barrier", "s_barrier", "bar"):
            u = barrier_items()
            if not u:
                raise SystemExit("the target has no barrier instruction")
            out += u * n
            continue
        out += [resolve(name)] * n
    return out


def parse_wmma(spec: str) -> List[str]:
    """"f16" -> [class]; "A*8,B*4" -> [A]*8 + [B]*4."""
    out = []
    for part in spec.split(","):
        m = re.match(r"^(.*?)(?:\*(\d+))?$", part.strip())
        w = WMMA_ALIAS.get(m.group(1), m.group(1))
        if w not in catalog.C or catalog.get(w).family != "wmma":
            raise SystemExit("unknown WMMA class {!r}; use an alias ({}) or one of: {}".format(
                m.group(1), ", ".join(sorted(WMMA_ALIAS)), ", ".join(catalog.names("wmma"))))
        out += [w] * int(m.group(2) or 1)
    return out


# ---------------------------------------------------------------------------
# a schedule = list of groups (items after W1, after W2, ...)
# ---------------------------------------------------------------------------
class Problem:
    def __init__(self, wmma, nw: int, items: List[str], mode: str = "loop", order=(), pins=None,
                 params=None):
        """wmma: one class (every W) or a list of classes (W1..Wn; nw = its length)."""
        self.wmmas = list(wmma) if isinstance(wmma, (list, tuple)) else [wmma] * nw
        nw = len(self.wmmas)
        self.wmma, self.nw, self.items, self.mode = self.wmmas[0], nw, items, mode
        self.order = list(order)        # (A, B): all A before all B
        self.pins = pins or {}          # class -> allowed group indices
        self.P = params or M.load_params()
        self.interval = self.P["wmma"][self.wmma]["interval"]
        self.cache: Dict[tuple, float] = {}
        # long-latency throughput limits (TDM in-flight, f64) need more copies to reach steady state
        slow = any(M._norm_cached(x)["unit"] == "tdm" or M._norm_cached(x)["sub"] == "dp" for x in items)
        self.reps = 10 if slow else 4

    def body(self, groups) -> List[str]:
        seq = []
        for gi, g in enumerate(groups):
            seq.append(self.wmmas[gi % self.nw])
            seq += list(g)
        return seq

    def bound(self) -> float:
        """Cycles of the bare WMMA sequence (no other instruction): the WMMA-bound lower bound."""
        return self.cost([[] for _ in range(self.nw)])

    @staticmethod
    def pair_barriers(groups):
        """Relabel barrier tokens in program order as signal, wait, signal, ... (pairs stay valid)."""
        flat = [(gi, i) for gi, g in enumerate(groups) for i, x in enumerate(g) if x in BARRIER]
        if not flat:
            return groups
        g = [list(x) for x in groups]
        for k, (gi, i) in enumerate(flat):
            g[gi][i] = BARRIER[k % 2]
        return g

    def valid(self, groups) -> bool:
        flat = [(gi, x) for gi, g in enumerate(groups) for x in g]
        open_ = 0
        for _gi, x in flat:
            if x in BARRIER:
                open_ += 1 if x == BARRIER[0] else -1
                if open_ not in (0, 1):
                    return False
        for x, allowed in self.pins.items():
            if any(c == x and gi not in allowed for gi, c in flat):
                return False
        for a, b in self.order:
            pos_a = [i for i, (_g, c) in enumerate(flat) if c == a]
            pos_b = [i for i, (_g, c) in enumerate(flat) if c == b]
            if pos_a and pos_b and max(pos_a) > min(pos_b):
                return False
        return True

    def cost(self, groups) -> float:
        key = tuple(tuple(g) for g in groups)
        c = self.cache.get(key)
        if c is not None:
            return c
        body = self.body(groups)
        if self.mode == "loop":
            reps, k0 = self.reps, self.reps // 2
            out = M.simulate(body * reps, self.P)
            n = len(body)
            c = (out[(reps - 1) * n] - out[k0 * n]) / (reps - 1 - k0)
        else:
            out = M.simulate(body + [self.wmmas[0]], self.P)
            c = out[-1] - out[0]
        c += self.fetch_penalty(body)
        self.cache[key] = c
        return c

    def fetch_penalty(self, body) -> float:
        """Runs of >= 4 back-to-back 12-byte instructions stall 0-1 cycle depending
        on code alignment (fetch family); keep them out of the schedule when free."""
        run, pen = 0, 0.0
        for x in body:
            a = M._norm_cached(x)
            if a["unit"] == "msb":
                continue
            run = run + 1 if a["size"] >= 12 else 0
            if run >= 4:
                pen += 0.25
        return pen

    def detail(self, groups):
        body = self.body(groups)
        reps = self.reps if self.mode == "loop" else 1
        seq = body * reps + ([] if self.mode == "loop" else [self.wmmas[0]])
        out, why = M.simulate(seq, self.P, explain=True)
        base = (reps - 1) * len(body) if self.mode == "loop" else 0
        rows, w0 = [], out[base]
        for i in range(base, base + len(body)):
            rows.append((body[i - base], out[i], None if out[i] is None else out[i] - w0, why[i]))
        nxt = out[base + len(body)] if self.mode == "once" else None
        return rows, nxt


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------
def _split_even(items, nw):
    groups = [[] for _ in range(nw)]
    for i, x in enumerate(items):
        groups[i % nw].append(x)
    return groups


def greedy(pb: Problem, rng=None) -> List[List[str]]:
    """Build group by group; at every step append the class whose insertion
    keeps the prefix fastest (ties: the class with most remaining instances)."""
    rem = Counter(pb.items)
    groups = [[] for _ in range(pb.nw)]
    total = len(pb.items)
    for gi in range(pb.nw):
        quota = math.ceil(sum(rem.values()) / (pb.nw - gi)) if gi < pb.nw - 1 else sum(rem.values())
        for _ in range(quota):
            best = None
            for c in sorted(rem):
                if not rem[c]:
                    continue
                trial = [list(g) for g in groups]
                trial[gi].append(c)
                if not pb.valid(trial + [[]]):
                    continue
                pref = pb.body(trial[:gi + 1])
                out = M.simulate(pref + [pb.wmmas[(gi + 1) % pb.nw]], pb.P)
                key = (out[-1], -rem[c], rng.random() if rng else 0)
                if best is None or key < best[0]:
                    best = (key, c)
            if best is None:
                break
            groups[gi].append(best[1])
            rem[best[1]] -= 1
    left = [c for c, n in rem.items() for _ in range(n)]
    groups[-1] += left
    return pb.pair_barriers(groups)


def neighbours(groups, rng):
    g = [list(x) for x in groups]
    nw = len(g)
    kind = rng.random()
    cells = [(gi, i) for gi in range(nw) for i in range(len(g[gi]))]
    if not cells:
        return g
    if kind < 0.45:                                 # move one item anywhere
        gi, i = rng.choice(cells)
        x = g[gi].pop(i)
        gj = rng.randrange(nw)
        g[gj].insert(rng.randint(0, len(g[gj])), x)
    elif kind < 0.9:                                # swap two items
        (a, i), (b, j) = rng.choice(cells), rng.choice(cells)
        g[a][i], g[b][j] = g[b][j], g[a][i]
    else:                                           # move a block of 2-3 items
        gi = rng.randrange(nw)
        if len(g[gi]) >= 2:
            k = rng.randint(2, min(3, len(g[gi])))
            s = rng.randint(0, len(g[gi]) - k)
            blk = g[gi][s:s + k]
            del g[gi][s:s + k]
            gj = rng.randrange(nw)
            p = rng.randint(0, len(g[gj]))
            g[gj][p:p] = blk
    return g


def anneal(pb: Problem, start, iters=4000, seed=0, t0=2.0):
    rng = random.Random(seed)
    cur, cur_c = start, pb.cost(start)
    best, best_c = cur, cur_c
    for k in range(iters):
        T = t0 * (1 - k / iters) + 1e-3
        cand = pb.pair_barriers(neighbours(cur, rng))
        if not pb.valid(cand):
            continue
        c = pb.cost(cand)
        # prefer, among equal-cost schedules, those that issue memory ops earlier
        if c < cur_c or rng.random() < math.exp(-(c - cur_c) / T):
            cur, cur_c = cand, c
            if c < best_c:
                best, best_c = cand, c
    return best, best_c


def tiebreak(pb: Problem, groups) -> Tuple:
    """Among equal-cost schedules prefer earlier memory issue (more latency
    hiding) and fewer stalls."""
    rows, _ = pb.detail(groups)
    mem = sum(t for c, _t, t, _w in rows if t is not None and M._norm_cached(c)["counter"])
    stalls = sum(1 for *_x, w in rows if w)
    return (pb.cost(groups), stalls, mem)


def repair(pb: Problem, groups):
    """Make a start schedule satisfy --group pins and --order constraints."""
    g = [list(x) for x in groups]
    for _ in range(4):
        for x, allowed in pb.pins.items():
            tgt = min(allowed)
            for gi in range(len(g)):
                if gi not in allowed:
                    n = g[gi].count(x)
                    g[gi] = [c for c in g[gi] if c != x]
                    g[tgt] += [x] * n
        for a, b in pb.order:
            flat = [(gi, c) for gi, grp in enumerate(g) for c in grp]
            pos_b = [i for i, (_gi, c) in enumerate(flat) if c == b]
            if not pos_b:
                continue
            first_b = min(pos_b)
            late = [i for i, (_gi, c) in enumerate(flat) if c == a and i > first_b]
            if not late:
                continue
            gb = flat[first_b][0]
            for gi in range(len(g)):
                g[gi] = [c for c in g[gi] if c != a] if gi >= gb else g[gi]
            n_a = sum(1 for _gi, c in flat if c == a) - sum(g[gi].count(a) for gi in range(len(g)))
            k = g[gb].index(b) if b in g[gb] else len(g[gb])
            g[gb][k:k] = [a] * n_a
        if pb.valid(g):
            break
    return g


def solve(pb: Problem, iters=4000, restarts=4, seed=0):
    cands = []
    rng = random.Random(seed)
    starts = [greedy(pb), _split_even(pb.items, pb.nw)]
    for r in range(restarts - 2):
        sh = list(pb.items)
        rng.shuffle(sh)
        starts.append(_split_even(sh, pb.nw))
    starts = [pb.pair_barriers(s) for s in starts]
    starts = [s if pb.valid(s) else pb.pair_barriers(repair(pb, s)) for s in starts]
    for i, s in enumerate(starts):
        if not pb.valid(s):
            continue
        b, c = anneal(pb, s, iters=iters, seed=seed + i)
        cands.append(b)
    uniq = {}
    for g in cands + starts:
        if pb.valid(g):
            uniq[tuple(tuple(x) for x in g)] = g
    ranked = sorted(uniq.values(), key=lambda g: tiebreak(pb, g))
    return ranked


def naive(pb: Problem):
    return pb.pair_barriers([list(pb.items)] + [[] for _ in range(pb.nw - 1)])


# ---------------------------------------------------------------------------
# reporting
# ---------------------------------------------------------------------------
def render(pb: Problem, groups, title=""):
    rows, nxt = pb.detail(groups)
    lines = []
    c = pb.cost(groups)
    lb = pb.bound()
    lines.append("{}: {:g} ATT ticks per {} (ATT issue bound {}, relative score {:.0f}%)".format(
        title, c, "iteration" if pb.mode == "loop" else "block", lb, 100.0 * lb / c if c else 0))
    gi = 0
    for cls, t, rel, why in rows:
        txt = cls[1:] if cls.startswith("!") else cls
        if M._norm_cached(cls)["unit"] == "wmma":
            gi += 1
            lines.append("  W{}  {:<34s} @{:>4}".format(gi, txt, rel))
        else:
            lines.append("      {:<34s} @{:>4}  {}".format(txt, "-" if rel is None else rel, why))
    return "\n".join(lines)


def to_asm(pb: Problem, groups) -> str:
    out, k = [], 0
    for gi, g in enumerate(groups):
        out.append(catalog.get(pb.wmmas[gi]).render(gi) + "        // W{}".format(gi + 1))
        for x in g:
            out.append("  " + (x[1:] if x.startswith("!") else catalog.get(x).render(k)))
            k += 1
    return "\n".join(out)


def verify(pb: Problem, groups, name="q_verify"):
    """Measure the schedule on HW (one small probe kernel, two copies of the
    block between warm-up and sentinel) and compare with the model."""
    import os
    from . import capture, kernel as K, paths
    from . import analyze as A
    gl = [list(g) for g in groups] * 2
    case = K.Case(name, gl, wmma=pb.wmma, wmmas=pb.wmmas if len(set(pb.wmmas)) > 1 else None,
                  meta={"query": True})
    res = capture.run(name, [case], paths.WORK)
    r = res["cases"][name]
    s = M.score_case(r, pb.P)
    w = r["w_issue"]
    n = pb.nw
    meas = w[2 * n] - w[n] if len(w) > 2 * n else None
    pred, measr, rows = M.predict_case(r, pb.P)
    wp = [p for p, x in zip(pred, rows) if x["role"] in ("W", "sentinel")]
    predc = wp[2 * n] - wp[n] if len(wp) > 2 * n else None
    return {"measured_block": meas, "predicted_block": predc, "row_exact": "{}/{}".format(s["exact"], s["n"]),
            "abs_err": s["abs"], "first_bad": s["first_bad"]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("items", nargs="+")
    ap.add_argument("--wmma", default="f16")
    ap.add_argument("--nw", type=int, default=None, help="number of WMMAs (default 4, or the --wmma sequence length)")
    ap.add_argument("--mode", choices=("loop", "once"), default="loop")
    ap.add_argument("--order", action="append", default=[], help="A<B: all A before all B")
    ap.add_argument("--group", action="append", default=[], help="X@k: all X in group k (1-based)")
    ap.add_argument("--first", action="append", default=[], help="X: all X in group 1 (= --group X@1)")
    ap.add_argument("--iters", type=int, default=4000)
    ap.add_argument("--restarts", type=int, default=4)
    ap.add_argument("--top", type=int, default=1)
    ap.add_argument("--asm", action="store_true")
    ap.add_argument("--verify", action="store_true", help="measure the best schedule on the GPU (one small run)")
    ap.add_argument("--verify-name", default="q_verify")
    ap.add_argument("--json", metavar="FILE", help="write the --top candidates (timeline + assembly) as JSON")
    a = ap.parse_args(argv)
    ws = parse_wmma(a.wmma)
    if len(ws) == 1:
        ws = ws * (a.nw or 4)
    elif a.nw and a.nw != len(ws):
        raise SystemExit("--nw {} does not match the --wmma sequence ({} WMMAs)".format(a.nw, len(ws)))
    items = parse_items(a.items)
    order = []
    for o in a.order:
        x, y = o.split("<")
        order.append((resolve(x), resolve(y)))
    pins = {}
    for gspec in a.group + [x + "@1" for x in a.first]:
        x, k = gspec.split("@")
        pins.setdefault(resolve(x), set()).add(int(k) - 1)
    pb = Problem(ws, len(ws), items, a.mode, order, pins)
    ranked = solve(pb, a.iters, a.restarts)
    if not ranked:
        raise SystemExit("no schedule satisfies the --order / --group constraints (contradictory?)")
    print("items: {}".format(dict(Counter(items))))
    print(render(pb, naive(pb), "naive (all items after W1)"))
    print()
    for i, g in enumerate(ranked[:a.top]):
        print(render(pb, g, "best #{}".format(i + 1)))
        if a.asm:
            print(to_asm(pb, g))
        print()
    if a.json:
        rows = []
        for i, g in enumerate(ranked[:a.top]):
            det, _ = pb.detail(g)
            rows.append({"rank": i + 1, "cycles": pb.cost(g), "groups": g,
                         "timeline": [{"cls": c, "cycle": rel, "reason": why} for c, _t, rel, why in det],
                         "asm": to_asm(pb, g)})
        with open(a.json, "w") as f:
            json.dump({"unit": "ATT ticks", "wmma": pb.wmmas, "items": items, "mode": pb.mode, "bound": pb.bound(),
                       "naive": pb.cost(naive(pb)), "candidates": rows}, f, indent=1)
        print("wrote", a.json)
    if a.verify:
        print("verify on HW:", verify(pb, ranked[0], name=a.verify_name))


if __name__ == "__main__":
    main()
