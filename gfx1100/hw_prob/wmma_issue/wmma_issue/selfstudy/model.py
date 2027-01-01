"""Experimental gfx1100 issue-model adapter.

The constraint engine is inherited from the earlier architecture, but its
performance defaults are not. Uncalibrated mechanisms are disabled; fit reads
only gfx1100 measurements. This model has not passed the 90% acceptance gate.
See results/port_status.json and design_doc/13-gfx1100-port.md.

simulate accepts catalog names, raw assembly, or {cls,text} rows. Native RDNA3
wait instructions are modeled. An instruction-scoped shared queue handles
independent WMMA/v_add_f32 streams; other interactions remain experimental.
Do not use a prediction as evidence of hardware performance.
"""
from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import tempfile
from typing import Dict, List, Optional

from . import catalog, paths

HERE = paths.HERE
KNOWLEDGE = paths.KNOWLEDGE
SIZES = paths.SIZES
LLVM = paths.LLVM

# ---------------------------------------------------------------------------
# Neutral parameter schema. Measured values are written by fit.py to knowledge.json.
# ---------------------------------------------------------------------------
# Uncalibrated constraints are disabled. fit learns only from gfx1100 records.
PARAMS: Dict = {'backedge': 0,
 'barrier_period': 0,
 'dep': {'on': False},
 'fetch_cap': 64,
 'fetch_on': False,
 'fetch_rate': 16,
 'inflight': {},
 'mem': {},
 'msb_free_run': 0,
 'msb_hole': [0, 0],
 'msb_run_extra': 0,
 'msb_seq_hole': [0],
 'msb_w_hole': 0,
 'queues': {},
 'salu_lat': 0,
 'seq_after_seq': 0,
 'seq_after_w': 0,
 'seq_after_x': 0,
 'sgpr_chain_occ': {},
 'sgpr_salu_base': {},
 'sgpr_salu_to_mem': 0,
 'sgpr_salu_to_mem_wide': 0,
 'sgpr_salu_to_vw': 0,
 'sgpr_store_pending_extra': 0,
 'sgpr_valu_to_mem': 0,
 'sgpr_valu_to_mem_wide': 0,
 'sgpr_valu_to_salu': 0,
 'store_read': {'cap': 0, 'issue_blocks': 0, 'steal': 0},
 'tdm_after': 0,
 'tdm_after_stall': 0,
 'tdm_block': {'ahead_after': 0, 'behind': 0, 'offset': 0, 'pending': 1},
 'trans_to_dp': 0,
 'valu': {'core': {'coexec': True, 'lat': 0, 'rate': 1},
          'dp': {'coexec': True, 'lat': 0, 'rate': 1},
          'quarter': {'coexec': True, 'lat': 0, 'rate': 1},
          'trans': {'coexec': True, 'lat': 0, 'rate': 1, 'rate_in_window': 1},
          'vnop': {'coexec': True, 'lat': 0, 'rate': 1}},
 'valu_lat_override': {},
 'valu_sgpr_src_to_salu': 0,
 'vmem_after_store': 0,
 'vnop_to_salu': 0,
 'wait_alu_after_seq': 0,
 'wmma': {},
 'wmma_after_wait_alu': 0}


def load_params() -> Dict:
    p = copy.deepcopy(PARAMS)
    known = next((x for x in (KNOWLEDGE, os.path.join(paths.BUNDLED, "knowledge.json")) if os.path.exists(x)), None)
    if known:
        with open(known) as f:
            k = json.load(f)
        for key, v in k.get("params", {}).items():
            p[key] = v
    if not p["wmma"]:
        raise RuntimeError("gfx1100 has no measured model; run study wmma_steady and fit first")
    return p


# ---------------------------------------------------------------------------
# instruction attributes
# ---------------------------------------------------------------------------
_TRANS = re.compile(r"v_(exp|rcp|sqrt|log|rsq|sin|cos)_")
_RAW_CNT = [("s_wait_dscnt", "dscnt"), ("s_wait_loadcnt", "loadcnt"), ("s_wait_storecnt", "storecnt"),
            ("s_wait_kmcnt", "kmcnt"), ("s_wait_asynccnt", "asynccnt"), ("s_wait_tensorcnt", "tensorcnt"),
            ("s_wait_xcnt", "xcnt")]
_SIZE_CACHE: Dict[str, int] = {}


def sizes() -> Dict[str, int]:
    """Encoded size of every catalog class (assembled once, cached)."""
    if _SIZE_CACHE:
        return _SIZE_CACHE
    cached = next((x for x in (SIZES, os.path.join(paths.BUNDLED, "sizes.json")) if os.path.exists(x)), None)
    if cached:
        with open(cached) as f:
            _SIZE_CACHE.update(json.load(f))
        if all(n in _SIZE_CACHE for n in catalog.C):
            return _SIZE_CACHE
    names = list(catalog.C)
    with tempfile.TemporaryDirectory() as d:
        s = os.path.join(d, "x.s")
        with open(s, "w") as f:
            f.write(".amdgcn_target \"{}\"\n.text\n".format(paths.TRIPLE))
            for n in names:
                f.write(catalog.get(n).render(0) + "\n")
            f.write("s_endpgm\n")
        o = os.path.join(d, "x.o")
        subprocess.run([os.path.join(LLVM, "clang"), "-x", "assembler", "-target", "amdgcn-amd-amdhsa",
                        "-mcpu=" + paths.TARGET, "-c", s, "-o", o], check=True, capture_output=True)
        txt = subprocess.run([os.path.join(LLVM, "llvm-objdump"), "-d", "--mcpu=" + paths.TARGET, o],
                             check=True, capture_output=True, text=True).stdout
    addrs = [int(m.group(1), 16) for m in re.finditer(r"//\s*([0-9A-Fa-f]{6,}):", txt)]
    for n, a, b in zip(names, addrs, addrs[1:]):
        _SIZE_CACHE[n] = b - a
    try:
        os.makedirs(os.path.dirname(SIZES), exist_ok=True)
        with open(SIZES, "w") as f:
            json.dump(_SIZE_CACHE, f, indent=1)
    except OSError:
        pass  # read-only install: keep the sizes in memory for this run
    return _SIZE_CACHE


def attrs(cls: str, text: str = "") -> Dict:
    """unit: wmma valu salu smem lds vmem tdm seq msb waitalu barrier (s_barrier_signal) other."""
    a = {"cls": cls, "unit": "other", "sub": "", "size": 4, "counter": "", "sgpr_w": False,
         "sgpr_vw": False, "sgpr_r": False, "wide": False, "nop": 0, "wait": None}
    text = text or (catalog.get(cls).render(0) if cls in catalog.C else "")
    if text.startswith("s_waitcnt_depctr"):
        m = re.search(r"va_vdst\((\d+)\)", text)
        a.update(unit="waitalu", wait=("alu", int(m.group(1)) if m else 0))
        return a
    if text.startswith("s_waitcnt"):
        waits = [(c, int(n, 0)) for c, n in re.findall(r"(vmcnt|lgkmcnt|expcnt)\((0x[0-9a-f]+|\d+)\)", text)]
        if text.startswith("s_waitcnt_vscnt"):
            waits = [("vscnt", int(text.rsplit(",", 1)[1].strip(), 0))]
        if not waits:
            raise ValueError("use symbolic s_waitcnt counters on gfx1100: " + text)
        a.update(unit="seq", wait=waits[0], waits=waits)
        return a
    if cls and cls in catalog.C:
        ic = catalog.get(cls)
        fam = ic.family
        a["size"] = sizes().get(cls, 8)
        a["counter"] = {"dscnt":"lgkmcnt", "kmcnt":"lgkmcnt", "loadcnt":"vmcnt", "storecnt":"vscnt"}.get(ic.counter, ic.counter)
        text = text or ic.render(0)
        if fam == "wmma":
            a["unit"] = "wmma"
        elif fam == "valu":
            a["unit"] = "valu"
            a["sub"] = ("trans" if _TRANS.match(text) else "dp" if "_f64" in text
                        else "quarter" if "v_mul_lo_u32" in text else "core")
            a["sgpr_vw"] = text.startswith(("v_readfirstlane", "v_cmp"))
            a["sgpr_vw_salu"] = text.startswith("v_readfirstlane")
            a["sgpr_src"] = bool(re.search(r",\s*s(\d+|\[)", text))
        elif cls == "v_nop":
            a["unit"], a["sub"] = "valu", "vnop"
        elif fam == "salu":
            a["unit"], a["sgpr_w"] = "salu", True
        elif fam == "nop":
            a["unit"], a["nop"] = "seq", int(text.split()[1]) if len(text.split()) > 1 else 0
        elif fam == "wait":
            if text.startswith("s_wait_alu"):
                a["unit"] = "waitalu"
                m = re.search(r"va_vdst\((\d+)\)", text)
                a["wait"] = ("alu", int(m.group(1)) if m else 0)
            else:
                a["unit"] = "seq"
                a["wait"] = (next((c for p, c in _RAW_CNT if text.startswith(p)), ""), int(text.split()[1], 0))
        elif fam == "msb":
            a["unit"] = "msb"
        elif fam == "smem":
            a["unit"], a["sgpr_w"], a["sgpr_r"] = "smem", True, True
        elif fam == "lds":
            a["unit"] = "lds"
        elif fam in ("vmem", "async"):
            a["unit"], a["sgpr_r"] = "vmem", True
            a["wide"] = text.startswith("global_store") or text.startswith("global_atomic")
        elif fam == "tdm":
            a["unit"], a["sgpr_r"], a["wide"] = "tdm", True, True
        elif fam == "barrier":
            a["unit"] = "barrier" if text.startswith("s_barrier_signal") else "seq"
            a["barrier"] = "signal" if "signal" in text else "wait" if "wait" in text else "single"
        return a
    # raw text
    t = text.strip()
    if t.startswith("s_set_vgpr_msb"):
        a["unit"] = "msb"
    elif t.startswith("s_cbranch") or t.startswith("s_branch"):
        a["unit"] = "branch"
    elif t.startswith("s_wait_alu"):
        m = re.search(r"va_vdst\((\d+)\)", t)
        a["unit"], a["wait"] = "waitalu", ("alu", int(m.group(1)) if m else 0)
    elif t.startswith("s_wait_"):
        cnt = next((c for p, c in _RAW_CNT if t.startswith(p)), "")
        a["unit"], a["wait"] = "seq", (cnt, int(t.split()[1].rstrip(","), 0) if len(t.split()) > 1 else 0)
    elif t.startswith("s_nop"):
        a["unit"], a["nop"] = "seq", int(t.split()[1], 0)
    elif t.startswith(("v_wmma", "v_swmmac")) and "ld_scale" not in t.split()[0]:
        a["unit"] = "wmma"
        a["cls"] = catalog.wmma_class(t)[0] or cls
    elif t.startswith("s_barrier"):
        a["barrier"] = "signal" if "signal" in t else "wait" if "wait" in t else "single"
        a["unit"] = "barrier" if a["barrier"] == "signal" else "seq"
    elif t.startswith(("s_load", "s_buffer_load")):
        a["unit"], a["sgpr_w"], a["sgpr_r"], a["counter"] = "smem", True, True, "kmcnt"
    elif t.startswith("s_"):
        a["unit"], a["sgpr_w"] = "salu", True
    elif t.startswith("ds_"):
        a["unit"], a["counter"] = "lds", "dscnt"
    elif t.startswith(("global_", "buffer_")):
        a["unit"], a["sgpr_r"] = "vmem", True
        a["counter"] = ("asynccnt" if "async" in t else "storecnt" if ("store" in t or "atomic" in t)
                        else "loadcnt")
        a["wide"] = "store" in t or "atomic" in t
    elif t.startswith("v_"):
        a["unit"] = "valu"
        a["sub"] = "trans" if _TRANS.match(t) else "dp" if "_f64" in t else "core"
    a["counter"] = {"dscnt":"lgkmcnt", "kmcnt":"lgkmcnt", "loadcnt":"vmcnt", "storecnt":"vscnt"}.get(a["counter"], a["counter"])
    return a


def _ref_wmma(P: Dict) -> str:
    return catalog.REF_WMMA if catalog.REF_WMMA in P["wmma"] else next(iter(P["wmma"]))


def _norm(x) -> Dict:
    if isinstance(x, dict):
        cls, text = x.get("cls") or "", x.get("text") or ""
        if cls == "raw":
            cls = ""
    elif x.startswith("!"):
        cls, text = "", x[1:]
    else:
        cls, text = x, ""
    return attrs(cls, text)


_VR = re.compile(r"(?<![\w/])v(?:\[(\d+):(\d+)\]|(\d+)\b)")


def _operands(text: str) -> List[str]:
    t = text.split("//")[0].strip()
    parts = t.split(None, 1)
    if len(parts) < 2:
        return []
    ops, depth, cur = [], 0, ""
    for ch in parts[1]:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        if ch == "," and depth == 0:
            ops.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        ops.append(cur.strip())
    return ops


def _vgprs(op: str, page: int) -> List[int]:
    m = _VR.search(op.split()[0] if op else "")
    if not m:
        return []
    lo = int(m.group(1) if m.group(1) is not None else m.group(3))
    hi = int(m.group(2)) if m.group(2) is not None else lo
    return [256 * page + r for r in range(lo, hi + 1)]


_REG_CACHE: Dict[tuple, tuple] = {}


def vregs(text: str, msb: int = 0) -> tuple:
    """(dst VGPRs, src VGPRs) of a VALU / WMMA / DS / VMEM op, physical numbers
    (s_set_vgpr_msb fields: [1:0] src0, [3:2] src1, [5:4] src2, [7:6] dst)."""
    key = (text, msb)
    if key in _REG_CACHE:
        return _REG_CACHE[key]
    mn = text.strip().split()[0] if text.strip() else ""
    ops = _operands(text)
    if msb:
        raise ValueError("gfx1100 has no VGPR paging")
    pg, dpg = [0, 0, 0], 0
    dst, src = [], []
    if mn.startswith("v_dual"):
        for half in text.split("::"):
            ds, ss = vregs(half.strip().replace("v_dual_", "v_", 1))
            dst += ds
            src += ss
    elif mn.startswith("v_nop") or not ops:
        pass
    elif mn.startswith(("ds_write", "ds_store", "global_store", "buffer_store", "ds_add", "global_atomic")):
        src = _vgprs(ops[0], pg[0]) + (_vgprs(ops[1], pg[1]) if len(ops) > 1 else [])
    elif mn.startswith(("ds_read", "ds_load", "global_load", "buffer_load", "ds_bpermute")):
        dst = _vgprs(ops[0], dpg)
        src = _vgprs(ops[1], pg[0]) if len(ops) > 1 else []
    elif mn.startswith("v_"):
        sdst = mn.startswith(("v_cmp", "v_readfirstlane", "v_readlane"))
        if not sdst:
            dst = _vgprs(ops[0], dpg)
        for i, o in enumerate(ops[1:4]):
            src += _vgprs(o, pg[i])
    _REG_CACHE[key] = (dst, src)
    return dst, src


def sgpr_dist(p: Dict, x: Dict, P: Dict) -> int:
    """Min issue distance producer p -> consumer x through the SGPR interlock
    (0 = none). The measured table (sgpr family, j = 0) wins over the family
    defaults."""
    d = P.get("sgpr_pair", {}).get(p["cls"] + "|" + x["cls"])
    if d is not None:
        return d if d > 1 else 0
    reads = x["sgpr_r"] and x["unit"] in ("vmem", "smem", "tdm")
    wide = x["wide"] or x["unit"] == "tdm"
    if p["unit"] in ("salu", "smem"):
        base = P["sgpr_salu_base"].get(p["cls"], P["sgpr_salu_to_mem"])
        if reads and not (p["unit"] == "smem" and x["unit"] == "smem"):
            extra = P["sgpr_salu_to_mem_wide"] - P["sgpr_salu_to_mem"]
            if p["unit"] == "smem":
                wide = x["unit"] == "tdm" and not p["cls"].startswith("s_buffer")
            return base + (extra if wide else 0)
        if x["unit"] == "valu" and x["sgpr_vw"]:
            return base + (1 if p["unit"] == "salu" and x["cls"].startswith("v_cmp") else 0)
        return 0
    if p["unit"] == "valu":
        if reads:
            return P["sgpr_valu_to_mem_wide" if wide else "sgpr_valu_to_mem"]
        if x["unit"] == "salu" and p.get("sgpr_vw_salu"):
            return P["sgpr_valu_to_salu"]
    return 0


# ---------------------------------------------------------------------------
# the simulator
# ---------------------------------------------------------------------------
STORE_DATA = {"ds_store_b32", "ds_store_b64", "ds_store_b128", "ds_add_u32", "ds_bpermute_b32",
              "global_store_b32", "global_store_b128", "global_atomic_add_u32"}


class State:
    def __init__(self):
        self.t = -1                 # last issue cycle (incl. invisible ops)
        self.prev = None            # attrs of the previous visible (non-MSB) instruction
        self.prev_t = -10 ** 6
        self.next_min = 0           # next instruction must issue >= this
        self.next_why = ""
        self.last_w = None          # (cycle, variant)
        self.last_w_dst = set()     # D VGPRs of that WMMA (D->C chain)
        self.w_overflow = False     # a VALU issued past that WMMA's interval
        self.valu_next = -10 ** 6   # next VALU allowed (pipe busy, dp / quarter)
        self.last_trans = -10 ** 6
        self.last_dp = -10 ** 6
        self.sgpr_prod: Dict[str, tuple] = {}   # producer class -> (cycle, attrs)
        self.sgpr_chain = -10 ** 6              # ready cycle of the latest SALU / SMEM SGPR write
        self.store_done = -10 ** 6              # completion of the latest VMEM store / atomic
        self.tdm_stalled = False
        self.tdm_issued: List[tuple] = []       # (issue, completion) of every TDM
        self.last_vnop = -10 ** 6
        self.last_vsrc = -10 ** 6
        self.last_bsig = -10 ** 6
        self.msb_run = 0
        self.msb_after_mem = None   # cycle of the memory op preceding the current MSB run
        self.msb_after_seq = None   # cycle of the s_wait/s_nop preceding the current MSB run
        self.msb_after_w = None     # cycle of the WMMA preceding the current MSB run
        self.sdr = 0                # store data reads waiting for a free VGPR read cycle
        self.sdr_t = 0
        self.rbusy: set = set()     # cycles whose VGPR read port is used by VALU / WMMA
        self.fetch_level = None
        self.fetch_t = 0
        self.queues: Dict[str, float] = {}
        self.inflight: Dict[str, List[int]] = {}
        self.outstanding: Dict[str, List[int]] = {}
        self.alu: List[int] = []    # completion cycles of VALU / WMMA / SALU, issue order
        self.msb = 0                # current s_set_vgpr_msb low byte
        self.be_last = -10 ** 6     # back-end execution cycle of the latest VALU / WMMA
        self.be_w = None            # (exec cycle, variant) of the latest WMMA
        self.be_ws: List[tuple] = []  # (start, variant) of recent WMMAs (w_at_issue)
        self.ready: Dict[int, int] = {}       # VGPR -> cycle its VALU result can be forwarded
        self.trans_ready: Dict[int, int] = {}  # VGPR -> pending trans result
        self.lag = 0                # execution lag behind issue (mode "lag")
        self.lag_t = 0              # issue of the latest ALU op seen by the lag model
        self.lt_trans = None        # (issue, exec, W-relative issue) of a trans just issued


_ATTR_CACHE: Dict[tuple, Dict] = {}


def _norm_cached(x) -> Dict:
    key = (x.get("cls") or "", x.get("text") or "") if isinstance(x, dict) else x
    a = _ATTR_CACHE.get(key)
    if a is None:
        a = _ATTR_CACHE[key] = _norm(x)
    return a


def _text_of(x) -> str:
    if isinstance(x, dict):
        return x.get("text") or ""
    return x[1:] if x.startswith("!") else ""


def _lag(st: State, a: Dict, x, t: int, P: Dict, D: Dict) -> None:
    """Execution lag S: every ALU op executes at issue + S; a VGPR consumer whose
    producer result is not forwardable yet raises S (in-order, never recovered)."""
    idle = t - st.lag_t - D.get("decay_after", 10 ** 6)
    if idle > 0:
        st.lag = max(0, st.lag - idle * D.get("decay_rate", 1))
    st.lag_t = t
    if a["unit"] == "wmma":
        return
    txt = _text_of(x)
    sub = a["sub"]
    dst, src = vregs(txt, st.msb) if txt else ([], [])
    e = t + st.lag
    for r in src:
        e = max(e, st.ready.get(r, -10 ** 6))
    if D.get("waw_trans") is not None:
        for r in dst:
            e = max(e, st.trans_ready.get(r, -10 ** 6) - D["waw_trans"])
    tt = D.get("trans_tail")
    if tt and st.lt_trans is not None and t - st.lt_trans[0] == 1 and st.lt_trans[2] in tt["rel"]:
        e = max(e, st.lt_trans[1] + tt["gap"])
    st.lt_trans = None
    if sub == "trans":
        rel = t - st.last_w[0] if st.last_w is not None else -1
        st.lt_trans = (t, e, rel)
    st.lag = e - t
    kind = "pk" if txt.startswith("v_pk_") else sub
    f = D["fwd"].get(kind, D["fwd"]["core"])
    for r in dst:
        st.ready[r] = e + f
        if sub == "trans":
            st.trans_ready[r] = e + f
        else:
            st.trans_ready.pop(r, None)


def _backend(st: State, a: Dict, x, t: int, P: Dict, D: Dict) -> None:
    if D.get("mode") == "lag":
        return _lag(st, a, x, t, P, D)
    txt = _text_of(x)
    if a["unit"] == "wmma":
        v = a["cls"] if a["cls"] in P["wmma"] else _ref_wmma(P)
        if D.get("w_at_issue"):
            # the WMMA starts at issue; late VALUs then fit into its free read cycles
            st.be_ws.append((t, v))
            if len(st.be_ws) > 8:
                st.be_ws = st.be_ws[-8:]
            return
        e = max(t, st.be_last + D["w_after_valu"])
        if st.be_w is not None:
            e = max(e, st.be_w[0] + P["wmma"][st.be_w[1]]["interval"])
        st.be_w, st.be_last = (e, v), e
        return
    sub = a["sub"]
    dst, src = vregs(txt, st.msb) if txt else ([], [])
    e = max(t, st.be_last + 1)
    for r in src:
        e = max(e, st.ready.get(r, -10 ** 6))
    if D.get("waw_trans") is not None:
        for r in dst:
            e = max(e, st.trans_ready.get(r, -10 ** 6) - D["waw_trans"])
    if D.get("w_at_issue"):
        for _ in range(64):
            w = next(((c, v) for c, v in reversed(st.be_ws) if c <= e), None)
            if w is None:
                break
            wp = P["wmma"][w[1]]
            rel = e - w[0]
            if rel < wp["valu_free"] and rel not in wp["valu_slots"]:
                e += 1
            else:
                break
    elif D.get("slot_exec") and st.be_w is not None:
        wp = P["wmma"][st.be_w[1]]
        while e - st.be_w[0] < wp["valu_free"] and (e - st.be_w[0]) not in wp["valu_slots"]:
            e += 1
    kind = "pk" if txt.startswith("v_pk_") else sub
    f = D["fwd"].get(kind, D["fwd"]["core"])
    for r in dst:
        st.ready[r] = e + f
        if sub == "trans":
            st.trans_ready[r] = e + f
        else:
            st.trans_ready.pop(r, None)
    st.be_last = e


def simulate(seq, params: Dict = None, return_state: bool = False, explain: bool = False):
    """explain=True also returns, per instruction, the constraint that set its
    issue cycle ("" = issued right after its predecessor)."""
    P = params or load_params()
    st = State()
    from . import issue_queue
    qp = P.get('issue_queue', {})
    prepared = issue_queue.prepare(seq, qp, _norm_cached, vregs)
    if prepared is not None:
        out, whys, st = issue_queue.run(prepared, qp, P, st)
        if explain:
            return (out, whys, st) if return_state else (out, whys)
        return (out, st) if return_state else out
    standalone = P.get("standalone", {}) if not any(_norm_cached(x)["unit"] == "wmma" for x in seq) else {}
    class_next = {}
    out: List[Optional[int]] = []
    whys: List[str] = []
    member = {}
    for qn, q in P["queues"].items():
        for m in q["members"]:
            member[m] = qn
    inflight_of = {}
    for k, v in P["inflight"].items():
        for m in v.get("members", [k]):
            inflight_of[m] = k
    why = [""]

    def drain_store_reads(t):
        if st.sdr:
            for c in range(max(st.sdr_t, t - 64), t):
                if st.sdr and c not in st.rbusy:
                    st.sdr -= 1
        st.sdr_t = max(st.sdr_t, t)
        if len(st.rbusy) > 256:
            st.rbusy = {c for c in st.rbusy if c >= t - 8}

    def up(t, v, r):
        if v > t:
            why[0] = r
            return v
        return t

    for x in seq:
        a = _norm_cached(x)
        u = a["unit"]
        if u == "msb":
            if st.msb_run == 0 and st.prev is not None and st.prev["unit"] in ("lds", "vmem", "smem", "tdm") \
                    and st.prev_t == st.t:
                st.msb_after_mem = st.prev_t
            if st.msb_run == 0 and st.prev is not None and st.prev["unit"] == "seq" and st.prev_t == st.t:
                st.msb_after_seq = st.prev_t
            if st.msb_run == 0 and st.prev is not None and st.prev["unit"] == "wmma" and st.prev_t == st.t:
                st.msb_after_w = st.prev_t
            st.msb_run += 1
            txt = x.get("text", "") if isinstance(x, dict) else (x[1:] if x.startswith("!") else "")
            m = re.search(r"s_set_vgpr_msb\s+(0x[0-9a-fA-F]+|\d+)", txt or "")
            if m:
                st.msb = int(m.group(1), 0) & 0xff
            out.append(None)
            whys.append("")
            continue
        why[0] = st.next_why if st.next_min > st.t + 1 else ""
        t = max(st.t + 1, st.next_min)
        # MSB run effects
        if st.msb_run:
            if st.msb_after_mem is not None:
                t = up(t, st.msb_after_mem + P["msb_hole"][0 if st.msb_run == 1 else 1], "mem->msb hole")
            if st.msb_after_seq is not None:
                sh = P["msb_seq_hole"]
                k = st.msb_run
                h = sh[k - 1] if k <= len(sh) else sh[-1] + 2 * (k - len(sh))
                t = up(t, st.msb_after_seq + h, "s_wait/s_nop->msb hole")
            if st.msb_after_w is not None and st.msb_run >= 2:
                t = up(t, st.msb_after_w + P["msb_w_hole"], "WMMA->2+ MSB hole")
            if st.msb_run > P["msb_free_run"]:
                t = up(t, st.prev_t + st.msb_run + P["msb_run_extra"], "long msb run")
        pa, pt = st.prev, st.prev_t
        if u == "waitalu":
            n = a["wait"][1]
            done = st.alu[:-n] if n else st.alu
            ready = max([c for c in done], default=-10 ** 6)
            if pa is not None and pa["unit"] == "seq":
                st.t += P["wait_alu_after_seq"]
            if ready + 1 > st.next_min:
                st.next_min, st.next_why = ready + 1, "s_wait_alu (ALU result)"
            st._wait_alu_ready = ready
            if n == 0:
                st.lag = 0
            # RDNA3 emits ATT records for s_waitcnt_depctr, including idle waits.
            st.t = max(t, ready)
            out.append(st.t)
            whys.append("s_waitcnt_depctr (ALU result)" if ready > t else "")
            continue
        # fetch (bytes token bucket)
        if st.fetch_level is None:
            st.fetch_level, st.fetch_t = P["fetch_cap"], t
        def fetch_ok(tt):
            if not P.get("fetch_on", False):
                return True
            lvl = min(P["fetch_cap"], st.fetch_level + (tt - st.fetch_t) * P["fetch_rate"])
            return lvl >= a["size"] - 1e-9
        # generic pairwise constraints
        if pa is not None:
            if u == "seq" or u == "tdm":
                t = up(t, pt + (P["seq_after_seq"] if pa["unit"] == "seq" else P["seq_after_x"]),
                       "X->sequencer op (s_nop/s_wait/TDM)")
            if pa["unit"] == "tdm":
                t = up(t, pt + P["tdm_after"], "TDM->next")
                if u == "tdm" and st.tdm_stalled:
                    t = up(t, pt + P["tdm_after_stall"], "TDM->TDM after stall")
        if st.last_w is not None and u in ("seq", "tdm"):
            t = up(t, st.last_w[0] + P["seq_after_w"], "WMMA->sequencer op")
        if a.get("barrier") in ("signal", "single"):
            t = up(t, st.last_bsig + P.get("barrier_period", 0), "barrier->next barrier")
        # Independently calibrated same-class spacing. Scope excludes WMMA mixtures.
        if a["cls"] in standalone.get("rates", {}):
            t = up(t, class_next.get(a["cls"], -10**6), "standalone measured issue spacing")
        # SGPR interlock: most recent instance of every SGPR producer class
        store_pending = st.store_done > t or any(c > t for c in st.outstanding.get("tensorcnt", ()))
        for pc, (pt_, pa_) in st.sgpr_prod.items():
            d = sgpr_dist(pa_, a, P)
            if d:
                if store_pending and pa_["unit"] == "salu" and a["unit"] in ("vmem", "smem", "tdm") \
                        and not (a["wide"] or a["unit"] == "tdm"):
                    d += P["sgpr_store_pending_extra"]
                t = up(t, pt_ + d, "SGPR interlock after " + pc)
        if u in ("salu", "smem"):
            t = up(t, st.last_vsrc + P["valu_sgpr_src_to_salu"], "VALU(sgpr src)->SALU")
            t = up(t, st.last_vnop + P["vnop_to_salu"], "v_nop->SALU")
        if u == "wmma":
            if st.last_w is not None:
                pw = P["wmma"][st.last_w[1]]
                cw = P["wmma"].get(a["cls"]) or {}
                g = P.get("wmma_switch", {}).get("{}|{}".format(pw.get("group"), cw.get("group")))
                t = up(t, st.last_w[0] + (pw["interval"] if g is None or pw.get("group") == cw.get("group")
                                          else g), "WMMA interval")
                if st.w_overflow:
                    t = up(t, st.last_w[0] + pw["valu_free"], "VALU beyond the WMMA window")
                if cw.get("ld_scale"):
                    # the scale-load prefix issues like a VALU of the previous WMMA's window
                    t = up(t, st.t + 1, "")
                    while t - st.last_w[0] < pw["valu_free"] and t - st.last_w[0] not in pw["valu_slots"]:
                        t = up(t, t + 1, "WMMA_LD_SCALE prefix needs a VALU slot")
                txt = _text_of(x)
                if pw.get("acc_chain") and txt and st.last_w_dst and pw.get("group") == cw.get("group"):
                    d, s = vregs(txt, st.msb)
                    if st.last_w_dst & set(s + (d if txt.startswith("v_swmmac") else [])):
                        t = up(t, st.last_w[0] + pw["acc_chain"], "WMMA D->C accumulate chain")
            t = up(t, st.valu_next, "VALU pipe busy (f64/mul_lo)")
            if getattr(st, "_wait_alu_ready", None) is not None:
                t = up(t, st._wait_alu_ready + P["wmma_after_wait_alu"], "s_wait_alu (ALU result)")
        if u == "valu":
            drain_store_reads(t)
            if st.sdr > P["store_read"]["cap"]:
                # backed-up store data reads take the read port ahead of this VALU
                k = P["store_read"]["steal"]
                if st.last_w is not None and t - st.last_w[0] < P["wmma"][st.last_w[1]]["valu_free"]:
                    st.last_w = (st.last_w[0] + k, st.last_w[1])
                    why[0] = "store data reads backed up (VGPR read port)"
                else:
                    t = up(t, t + k, "store data reads backed up (VGPR read port)")
                st.rbusy |= set(range(t, t + k))
                st.sdr = 0
            t = up(t, st.valu_next, "VALU pipe busy (f64/mul_lo)")
            if a["sub"] == "dp":
                t = up(t, st.last_trans + P["trans_to_dp"], "trans->f64")
        D = P.get("dep") or {}
        if D.get("on") and u in ("valu", "wmma") and D.get("mode") == "lag":
            b = D["backlog_w"] if u == "wmma" else D["backlog_trans"] if a["sub"] == "trans" else D["backlog"]
            if st.lag > b:
                t = up(t, t + st.lag - b, "VALU execution behind (VGPR dependency)")
                st.lag = b
        elif D.get("on") and u in ("valu", "wmma"):
            b = D.get("backlog_w", D["backlog"]) if u == "wmma" else D["backlog"]
            t = up(t, st.be_last - b, "VALU back end behind (VGPR dependency)")
        # queues / in-flight
        qn = member.get(a["cls"])
        ik = inflight_of.get(a["cls"])
        inf = P["inflight"][ik] if ik else None
        # search the earliest cycle satisfying slot windows, queues, in-flight, fetch
        t0_inf = t
        for _ in range(100000):
            ok, r_ = True, ""
            if u == "valu" and st.last_w is not None:
                wp = P["wmma"][st.last_w[1]]
                rel = t - st.last_w[0]
                vp = P["valu"][a["sub"]]
                if rel < wp["valu_free"] and (not vp["coexec"] or rel not in wp["valu_slots"]):
                    ok, r_ = False, "VALU slot window of WMMA"
                if ok and a["sub"] == "trans":
                    r = vp["rate_in_window"] if rel < wp["valu_free"] else vp["rate"]
                    ok, r_ = t >= st.last_trans + r, "trans rate"
            elif u == "valu" and a["sub"] == "trans":
                ok, r_ = t >= st.last_trans + P["valu"]["trans"]["rate"], "trans rate"
            if ok and qn:
                q = P["queues"][qn]
                ok, r_ = st.queues.get(qn, -10 ** 6) - t <= q["B"], "queue " + qn
            if ok and inf:
                fl = st.inflight.get(ik, [])
                ok, r_ = sum(1 for r in fl if r > t) < inf["N"], "in-flight limit " + ik
            if ok and not fetch_ok(t):
                ok, r_ = False, "instruction fetch (12B ops)"
            if ok:
                break
            why[0] = r_
            t += 1
        drain_store_reads(t)
        if a["cls"] in STORE_DATA:
            st.sdr += 1
        if P["store_read"].get("issue_blocks"):
            st.rbusy.add(t)
        # issue
        if a["cls"] in standalone.get("rates", {}):
            class_next[a["cls"]] = t + standalone["rates"][a["cls"]]
        lvl = min(P["fetch_cap"], st.fetch_level + (t - st.fetch_t) * P["fetch_rate"])
        st.fetch_level, st.fetch_t = lvl - a["size"], t
        if qn:
            q = P["queues"][qn]
            st.queues[qn] = max(st.queues.get(qn, -10 ** 6), t) + q["S"]
        if inf:
            fl = st.inflight.setdefault(ik, [])
            if u == "tdm":
                st.tdm_stalled = sum(1 for r in fl if r > t0_inf) >= inf["N"]
            fl.append(t + inf["release"])
        obs = t
        whys.append(why[0])
        st.next_min = t + P["backedge"] if u == "branch" else 0
        st.next_why = "loop back-edge"
        st._wait_alu_ready = None
        if u == "seq":
            for cnt, n in a.get("waits", [a["wait"]] if a["wait"] and a["wait"][0] else []):
                lst = sorted(st.outstanding.get(cnt, []))
                if len(lst) > n:
                    obs = max(obs, lst[len(lst) - n - 1])
                    if obs > t:
                        whys[-1] = "waiting for " + cnt
                st.outstanding[cnt] = [c for c in lst if c > obs][-n:] if n else []
            obs = obs + a["nop"]
            st.t = obs
        else:
            st.t = t
        if D.get("on") and u in ("valu", "wmma"):
            _backend(st, a, x, t, P, D)
        if u == "wmma":
            v = a["cls"] if a["cls"] in P["wmma"] else _ref_wmma(P)
            st.last_w = (t, v)
            txt = _text_of(x)
            st.last_w_dst = set(vregs(txt, st.msb)[0]) if txt else set()
            st.w_overflow = False
            wp = P["wmma"][v]
            if wp.get("ld_scale"):
                st.t = max(st.t, t + 1)   # the WMMA itself issues one cycle after its scale-load prefix
            st.rbusy |= {t + r for r in range(wp["interval"]) if r not in wp["valu_slots"]}
            st.alu.append(t + st.lag + wp["latency"])
        elif u == "valu":
            st.rbusy.add(t)
            if st.last_w is not None and t - st.last_w[0] >= P["wmma"][st.last_w[1]]["interval"]:
                st.w_overflow = True
            vp = P["valu"][a["sub"]]
            st.valu_next = t + vp["rate"] if a["sub"] in ("dp", "quarter") else st.valu_next
            if a["sub"] == "trans":
                st.last_trans = t
            if a["sub"] == "dp":
                st.last_dp = t
            if a["sub"] == "vnop":
                st.last_vnop = t
            if a.get("sgpr_src"):
                st.last_vsrc = t
            st.alu.append(t + st.lag + P["valu_lat_override"].get(a["cls"], vp["lat"]))
        elif u == "salu":
            st.alu.append(t + P["salu_lat"])
        if a.get("barrier") in ("signal", "single"):
            st.last_bsig = t
        if a["sgpr_w"]:
            # back-to-back SGPR writers: each becomes ready no earlier than the previous one + occupancy
            base = P["sgpr_salu_base"].get(a["cls"], P["sgpr_salu_to_mem"])
            eff = max(t + base, st.sgpr_chain + P["sgpr_chain_occ"].get(a["cls"], 1))
            st.sgpr_chain = eff
            st.sgpr_prod[a["cls"] or a["unit"]] = (eff - base, a)
        elif a["sgpr_vw"]:
            st.sgpr_prod[a["cls"] or a["unit"]] = (t, a)
        if a["counter"]:
            lat, sp = P["mem"].get(a["cls"], [0, 1])
            lst = st.outstanding.setdefault(a["counter"], [])
            done = t + lat
            if lst:
                done = max(done, max(lst) + sp)
            if u == "vmem":
                tb = P["tdm_block"]
                pend = sorted(c for c in st.outstanding.get("tensorcnt", []) if c > t)
                if len(pend) >= tb["pending"]:
                    done = max(done, pend[0] + lat - tb["offset"])
                # a TDM issued long enough before is already ahead in the return path
                old = [c for i_, c in st.tdm_issued if c > t and t - i_ >= tb["ahead_after"]]
                if old:
                    done = max(done, max(old) + tb["behind"])
            if u == "tdm":
                st.tdm_issued.append((t, done))
            if u in ("vmem", "tdm"):
                done = max(done, st.store_done + P["vmem_after_store"])
                if a["counter"] == "vscnt":
                    st.store_done = done
            lst.append(done)
        if len(st.alu) > 64:
            st.alu = st.alu[-64:]
        st.prev, st.prev_t = a, st.t
        st.msb_run, st.msb_after_mem, st.msb_after_seq, st.msb_after_w = 0, None, None, None
        out.append(None if u == "waitalu" else obs)
    if explain:
        return (out, whys, st) if return_state else (out, whys)
    return (out, st) if return_state else out


# ---------------------------------------------------------------------------
# glue to the measured cases
# ---------------------------------------------------------------------------
def case_seq(r: Dict) -> List[Dict]:
    """One loop iteration (warm W .. fence .. loop control), as recorded."""
    return [{"cls": x["cls"], "text": x["text"], "role": x["role"], "addr": x.get("addr")} for x in r["rows"]
            if x["role"] != "label" and not (x["role"] == "ctrl" and x["text"].startswith("s_mov_b32 s32"))]


def loop_timeline(seq, rounds, params=None):
    """ATT loop projection including the taken branch, with per-instruction reasons."""
    from . import memory_issue
    body = list(seq) * rounds
    times, reasons = simulate(body, params, explain=True)
    memory_issue.refine(body, _norm_cached, times, reasons)
    return times, reasons


def predict_case(r: Dict, params: Dict = None) -> List[Optional[int]]:
    """Predict a loop with carried state, relative to its first measured W.

    The queue engine settles for a fixed nine iterations; the legacy engine
    retains two. Neither iteration count nor phase is fitted to measured time.
    """
    seq = case_seq(r)
    body = [i for i, x in enumerate(seq) if x["role"] not in ("ctrl", "branch")]
    from . import issue_queue
    params = params or load_params()
    qp = params.get('issue_queue', {})
    rounds = qp.get('iterations', 9) if issue_queue.prepare(seq, qp, _norm_cached, vregs) is not None else 2
    pred = loop_timeline(seq, rounds, params)[0][-len(seq):]
    pred = [pred[i] for i in body]
    rows = [x for x in r["rows"] if x["role"] not in ("ctrl", "branch", "label")]
    ref = next((i for i, x in enumerate(rows) if x["role"] == "W"), None)
    if ref is None:
        ref = next((i for i, x in enumerate(rows) if x["issue"] is not None), 0)
    base_m = rows[ref]["issue"]
    base_p = pred[ref]
    return [None if p is None else p - base_p for p in pred], [None if x["issue"] is None else x["issue"] - base_m
                                                               for x in rows], rows


def score_case(r: Dict, params: Dict = None, roles=("W", "item", "sentinel", "warm")) -> Dict:
    pred, meas, rows = predict_case(r, params)
    err, n, exact = 0, 0, 0
    first_bad = None
    for p, m, x in zip(pred, meas, rows):
        if m is None or x["role"] not in roles:
            continue
        if p is None:
            raise ValueError("no prediction for measured instruction: " + x["text"])
        n += 1
        e = abs(p - m)
        err += e
        exact += e == 0
        if e and first_bad is None:
            first_bad = (x["text"], p, m)
    return {"n": n, "abs": err, "exact": exact, "first_bad": first_bad}
