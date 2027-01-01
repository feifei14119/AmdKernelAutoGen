"""RDNA3 probe classes; stable family names are rendered in gfx1100 syntax.

Read-only operand pools: A v8..23, B v24..39, other sources v40..55.
WMMA destinations v64..127, VALU v128..159, LDS v160..191,
VMEM v192..223. No high VGPR page exists. Classes unavailable to the
assembler are removed. Sources are replicated across lanes for RDNA3 WMMA.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple

from . import isa, paths, priors, target, encoding


@dataclass(frozen=True)
class IClass:
    name: str
    family: str          # wmma | valu | salu | smem | lds | vmem | async | tdm | msb | wait | nop
    render: Callable[[int], str]
    counter: str = ""    # wait counter the op increments (fence before loop back-edge)
    note: str = ""


def _rot(base, n, width=1):
    return lambda k: base + (k * width) % n


def _v(r, w=1):
    return "v{}".format(r) if w == 1 else "v[{}:{}]".format(r, r + w - 1)


def _s(r, w=1):
    return "s{}".format(r) if w == 1 else "s[{}:{}]".format(r, r + w - 1)


VD = _rot(128, 32)          # VALU single dst
VD2 = _rot(128, 32, 2)      # VALU pair dst
LD = lambda w: _rot(160, 32, w)
GD = lambda w: _rot(192, 32, w)
SD = _rot(48, 32)
SD2 = _rot(48, 32, 2)
MD = lambda w: _rot(80, 16, w)


def _valu(fmt, dst=VD, w=1):
    return lambda k: fmt.format(d=_v(dst(k), w))


C: Dict[str, IClass] = {}


def add(name, family, render, counter="", note=""):
    C[name] = IClass(name, family, lambda k: encoding.translate(render(k)), counter, note)


# --- WMMA ------------------------------------------------------------------
# Every matrix opcode of the target (results/wmma_forms.json, written by isa.py)
# plus modifier variants "<opcode>__<tag>":
#   __<a>_<b>   A / B data formats of the f8f6f4 opcodes (widths from the forms)
#   __reuse     matrix_a_reuse matrix_b_reuse
#   __c0        C = inline constant 0 (no C read)
#   __sscale    scale factors from SGPRs instead of VGPRs
# k selects the accumulator block: blocks of max(8, D, C) VGPRs inside v[64:127].
WMMA_FMTS = ("fp6_fp6", "fp4_fp4", "fp8_fp4", "fp4_fp8")
WMMA_VARIANT: Dict[str, Tuple[str, str]] = {}   # class -> (opcode class, tag)
WMMA_FORMS = isa.load()


def _acc(k, stride=8):
    return 64 + stride * (k % (64 // stride))


def _wmma_render(opc, f, fmt="", extra="", sgpr=False):
    stride = max(8, f.get("d", 8), f.get("c", 8))
    return lambda k: isa.render("v_" + opc, f, d=_acc(k, stride), fmt=fmt, sgpr_scale=sgpr, extra=extra)


def _wmma_add(name, opc, tag, render):
    add(name, "wmma", render)
    WMMA_VARIANT[name] = (opc, tag)


for _opc, _f in sorted(WMMA_FORMS.items()):
    if _f.get("ld_scale"):
        add(_opc, "valu", (lambda o, f: lambda k: isa.render("v_" + o, f))(_opc, _f), note="WMMA scale load")
        continue
    _wmma_add(_opc, _opc, "", _wmma_render(_opc, _f))
    for _fm in WMMA_FMTS:
        if _fm in _f.get("fmts", {}):
            _wmma_add("{}__{}".format(_opc, _fm), _opc, _fm, _wmma_render(_opc, _f, fmt=_fm))
    if "reuse" in _f["mods"]:
        _wmma_add(_opc + "__reuse", _opc, "reuse", _wmma_render(_opc, _f, extra="reuse"))
    if "c_const" in _f["mods"]:
        _wmma_add(_opc + "__c0", _opc, "c0", _wmma_render(_opc, _f, extra="c_const"))
    if "sgpr_scale" in _f["mods"]:
        _wmma_add(_opc + "__sscale", _opc, "sscale", _wmma_render(_opc, _f, sgpr=True))


def wmma_text(name: str, d: int, a: int = 8, b: int = 24, c: Optional[int] = None) -> str:
    """Assembly of WMMA class `name` with explicit operand bases (scales v40/v42 or s40/s42, index v40)."""
    opc, tag = WMMA_VARIANT[name]
    return isa.render("v_" + opc, WMMA_FORMS[opc], d=d, a=a, b=b, c=c, fmt=tag if tag in WMMA_FMTS else "",
                      sgpr_scale=tag == "sscale", extra={"reuse": "reuse", "c0": "c_const"}.get(tag, ""))


def wmma_widths(name: str) -> Dict[str, int]:
    """VGPR widths {d, a, b, c, scale, idx} of class `name` (A/B follow the data format)."""
    opc, tag = WMMA_VARIANT[name]
    f = dict(WMMA_FORMS[opc])
    if tag in WMMA_FMTS:
        f["a"], f["b"] = f["fmts"][tag]
    return {k: f[k] for k in ("d", "a", "b", "c", "scale", "idx") if k in f}


def wmma_class(text: str) -> Tuple[Optional[str], bool]:
    """(catalog WMMA class, exact?) of an assembly line; None if not a matrix op."""
    t = text.split("//")[0].strip()
    m = t.split()[0] if t else ""
    opc = m[2:]
    if opc not in WMMA_FORMS or WMMA_FORMS[opc].get("ld_scale"):
        return None, False
    low = t.lower()
    fa = re.search(r"matrix_a_fmt:matrix_fmt_(\w+)", low)
    fb = re.search(r"matrix_b_fmt:matrix_fmt_(\w+)", low)
    tags = []
    if fa or fb:
        fmt = "{}_{}".format(fa.group(1) if fa else "fp8", fb.group(1) if fb else "fp8")
        if fmt != "fp8_fp8":
            tags.append(fmt)
    if "matrix_a_reuse" in low or "matrix_b_reuse" in low:
        tags.append("reuse")
    ops = [o.strip() for o in re.split(r",(?![^\[]*\])", t[len(m):].split(" matrix_")[0])]
    if len(ops) > 3 and not opc.startswith("swmmac") and re.match(r"^-?(\d|0x)", ops[3]):
        tags.append("c0")
    if len(ops) > 4 and ops[4].startswith("s"):
        tags.append("sscale")
    for tag in tags:
        name = "{}__{}".format(opc, tag)
        if name in C:
            return name, len(tags) == 1
    return opc, not tags

# --- VALU ------------------------------------------------------------------
add("v_add_f32", "valu", _valu("v_add_f32 {d}, v40, v41"), note="VOP2 core 4B")
add("v_add_f32_e64", "valu", _valu("v_add_f32_e64 {d}, v40, v41"), note="VOP3 core 8B")
add("v_fma_f32", "valu", _valu("v_fma_f32 {d}, v40, v41, v42"), note="VOP3 3-src")
add("v_mov_b32", "valu", _valu("v_mov_b32 {d}, v40"))
add("v_mov_b32_lit", "valu", _valu("v_mov_b32 {d}, 0x3f800001"), note="32-bit literal 8B")
add("v_fma_f32_lit", "valu", _valu("v_fma_f32 {d}, v40, 0x3f800001, v42"), note="VOP3 + literal 12B")
add("v_add_nc_u32", "valu", _valu("v_add_nc_u32 {d}, v40, v41"))
add("v_mul_lo_u32", "valu", _valu("v_mul_lo_u32 {d}, v40, v41"), note="quarter-rate int mul")
add("v_max_f32", "valu", _valu("v_max_num_f32 {d}, v40, v41"))
add("v_perm_b32", "valu", _valu("v_perm_b32 {d}, v40, v41, v42"))
add("v_cvt_f32_f16", "valu", _valu("v_cvt_f32_f16 {d}, v40"))
add("v_cvt_pk_bf16_f32", "valu", _valu("v_cvt_pk_bf16_f32 {d}, v40, v41"))
add("v_pk_fma_f16", "valu", _valu("v_pk_fma_f16 {d}, v40, v41, v42"), note="packed 16")
add("v_pk_add_f32", "valu", _valu("v_pk_add_f32 {d}, v[40:41], v[42:43]", VD2, 2), note="packed f32")
add("v_pk_fma_f32", "valu", _valu("v_pk_fma_f32 {d}, v[40:41], v[42:43], v[44:45]", VD2, 2))
add("v_dual_add_mul", "valu",
    lambda k: "v_dual_add_f32 {}, v40, v41 :: v_dual_mul_f32 {}, v42, v43".format(
        _v(128 + (2 * k) % 32), _v(129 + (2 * k) % 32)), note="VOPD dual issue")
add("v_cndmask_b32", "valu", _valu("v_cndmask_b32 {d}, v40, v41, vcc_lo"), note="reads VCC")
add("v_cmp_gt_f32", "valu", lambda k: "v_cmp_gt_f32 vcc_lo, v40, v41", note="writes VCC")
add("v_exp_f32", "valu", _valu("v_exp_f32 {d}, v40"), note="trans")
add("v_rcp_f32", "valu", _valu("v_rcp_f32 {d}, v40"), note="trans")
add("v_sqrt_f32", "valu", _valu("v_sqrt_f32 {d}, v40"), note="trans")
add("v_log_f32", "valu", _valu("v_log_f32 {d}, v40"), note="trans")
add("v_add_f64", "valu", _valu("v_add_f64 {d}, v[40:41], v[42:43]", VD2, 2), note="dp")
add("v_fma_f64", "valu", _valu("v_fma_f64 {d}, v[40:41], v[42:43], v[44:45]", VD2, 2), note="dp")
add("v_mul_f64", "valu", _valu("v_mul_f64 {d}, v[40:41], v[42:43]", VD2, 2), note="dp")
add("v_readfirstlane", "valu", lambda k: "v_readfirstlane_b32 {}, v40".format(_s(SD(k))), note="VALU->SGPR")
add("v_nop", "nop", lambda k: "v_nop")

# --- SALU / scalar control ----------------------------------------------------
add("s_add_u32", "salu", lambda k: "s_add_co_u32 {}, s40, s41".format(_s(SD(k))))
add("s_mov_b32", "salu", lambda k: "s_mov_b32 {}, s40".format(_s(SD(k))))
add("s_mul_i32", "salu", lambda k: "s_mul_i32 {}, s40, s41".format(_s(SD(k))))
add("s_mul_hi_u32", "salu", lambda k: "s_mul_hi_u32 {}, s40, s41".format(_s(SD(k))))
add("s_lshl_b32", "salu", lambda k: "s_lshl_b32 {}, s40, 2".format(_s(SD(k))))
add("s_and_b64", "salu", lambda k: "s_and_b64 {}, s[40:41], s[42:43]".format(_s(SD2(k), 2)))
add("s_bfe_u32_lit", "salu", lambda k: "s_bfe_u32 {}, s40, 0x40004".format(_s(SD(k))), note="literal 8B")
add("s_cselect_b32", "salu", lambda k: "s_cselect_b32 {}, s40, s41".format(_s(SD(k))))
add("s_cmp_lt_u32", "salu", lambda k: "s_cmp_lt_u32 s40, s41", note="writes SCC only")
add("s_mov_b64", "salu", lambda k: "s_mov_b64 {}, s[40:41]".format(_s(SD2(k), 2)))
add("s_mov_s96", "salu", lambda k: "s_mov_b32 s96, s10", note="writes the SGPR read by *_s96 consumers")
add("v_add_f32_sgpr", "valu", _valu("v_add_f32 {d}, s40, v41"), note="VALU reading an SGPR")
add("global_load_b32_s96", "vmem", lambda k: "global_load_b32 {}, v0, s[96:97] offset:{}".format(
    _v(GD(1)(k)), 128 * (k % 32)), "loadcnt")
add("s_nop0", "nop", lambda k: "s_nop 0")
add("s_nop3", "nop", lambda k: "s_nop 3")
add("s_nop7", "nop", lambda k: "s_nop 7")
add("s_set_vgpr_msb_dst", "msb", lambda k: "s_set_vgpr_msb 0x{:x}".format(0x40 if k % 2 == 0 else 0x4000),
    note="alternates dst page 1/0; renders the (prev<<8)|cur encoding")
add("s_set_vgpr_msb_same", "msb", lambda k: "s_set_vgpr_msb 0x0", note="redundant (page 0 -> 0)")

# --- waits with nothing outstanding (pure issue cost) -------------------------
for _w in ("dscnt", "loadcnt", "storecnt", "kmcnt", "asynccnt", "tensorcnt"):
    add("s_wait_{}_idle".format(_w), "wait", (lambda w: lambda k: "s_wait_{} 0x0".format(w))(_w))
add("s_wait_alu_idle", "wait", lambda k: "s_wait_alu depctr_va_vdst(0)")

# --- SMEM ------------------------------------------------------------------
add("s_load_b32", "smem", lambda k: "s_load_b32 {}, s[10:11], 0x{:x}".format(_s(MD(1)(k)), 4 * (k % 64)), "kmcnt")
add("s_load_b128", "smem", lambda k: "s_load_b128 {}, s[10:11], 0x{:x}".format(_s(MD(4)(k), 4), 16 * (k % 64)), "kmcnt")
add("s_buffer_load_b32", "smem", lambda k: "s_buffer_load_b32 {}, s[12:15], 0x{:x}".format(_s(MD(1)(k)), 4 * (k % 64)), "kmcnt")

# --- LDS -------------------------------------------------------------------
# addresses: v0 = lane*4 (b32), v2 = lane*16 (b64/b128); offset spreads instances
add("ds_load_b32", "lds", lambda k: "ds_load_b32 {}, v0 offset:{}".format(_v(LD(1)(k)), 128 * (k % 32)), "dscnt")
add("ds_load_b64", "lds", lambda k: "ds_load_b64 {}, v2 offset:{}".format(_v(LD(2)(k), 2), 512 * (k % 16)), "dscnt")
add("ds_load_b128", "lds", lambda k: "ds_load_b128 {}, v2 offset:{}".format(_v(LD(4)(k), 4), 512 * (k % 16)), "dscnt")
add("ds_load_2addr_b32", "lds", lambda k: "ds_load_2addr_b32 {}, v0 offset1:32".format(_v(LD(2)(k), 2)), "dscnt")
add("ds_load_tr16_b128", "lds", lambda k: "ds_load_tr16_b128 {}, v2 offset:{}".format(_v(LD(4)(k), 4), 512 * (k % 16)), "dscnt")
add("ds_store_b32", "lds", lambda k: "ds_store_b32 v0, v40 offset:{}".format(4096 + 128 * (k % 32)), "dscnt")
add("ds_store_b64", "lds", lambda k: "ds_store_b64 v2, v[40:41] offset:{}".format(8192 + 512 * (k % 16)), "dscnt")
add("ds_store_b128", "lds", lambda k: "ds_store_b128 v2, v[40:43] offset:{}".format(8192 + 512 * (k % 16)), "dscnt")
add("ds_add_u32", "lds", lambda k: "ds_add_u32 v0, v40 offset:{}".format(16384 + 128 * (k % 32)), "dscnt")
add("ds_bpermute_b32", "lds", lambda k: "ds_bpermute_b32 {}, v0, v40".format(_v(LD(1)(k))), "dscnt")

# --- VMEM ------------------------------------------------------------------
# global: s[10:11] + v0/v2 + offset (inside the 4 MiB `in` buffer, L2-resident)
add("global_load_b32", "vmem", lambda k: "global_load_b32 {}, v0, s[10:11] offset:{}".format(_v(GD(1)(k)), 128 * (k % 32)), "loadcnt")
add("global_load_b64", "vmem", lambda k: "global_load_b64 {}, v2, s[10:11] offset:{}".format(_v(GD(2)(k), 2), 512 * (k % 8)), "loadcnt")
add("global_load_b128", "vmem", lambda k: "global_load_b128 {}, v2, s[10:11] offset:{}".format(_v(GD(4)(k), 4), 512 * (k % 8)), "loadcnt")
add("global_store_b32", "vmem", lambda k: "global_store_b32 v0, v40, s[8:9] offset:{}".format(128 * (k % 32)), "storecnt")
add("global_store_b128", "vmem", lambda k: "global_store_b128 v2, v[40:43], s[8:9] offset:{}".format(512 * (k % 8)), "storecnt")
add("global_atomic_add_u32", "vmem", lambda k: "global_atomic_add_u32 v0, v40, s[8:9] offset:{}".format(2048 + 128 * (k % 8)), "storecnt")
add("buffer_load_b32", "vmem", lambda k: "buffer_load_b32 {}, v0, s[12:15], null offen offset:{}".format(_v(GD(1)(k)), 128 * (k % 32)), "loadcnt")
add("buffer_load_b128", "vmem", lambda k: "buffer_load_b128 {}, v2, s[12:15], null offen offset:{}".format(_v(GD(4)(k), 4), 512 * (k % 8)), "loadcnt")
# async global -> LDS: v3 = LDS address (lane*4 + 32 KiB), v0 = global offset
add("global_load_async_b32", "async", lambda k: "global_load_async_to_lds_b32 v3, v0, s[10:11] offset:{}".format(128 * (k % 32)), "asynccnt")
add("global_load_async_b128", "async", lambda k: "global_load_async_to_lds_b128 v3, v2, s[10:11] offset:{}".format(512 * (k % 8)), "asynccnt")
# TDM: descriptor in s[16:27] built by the prologue (see kernel.py)
add("tensor_load_to_lds", "tdm", lambda k: "tensor_load_to_lds s[16:19], s[20:27]", "tensorcnt")

# --- workgroup barrier (one wave per workgroup: measures the issue cost only) --
add("s_barrier_signal", "barrier", lambda k: "s_barrier_signal -1")
add("s_barrier_wait", "barrier", lambda k: "s_barrier_wait -1")
add("s_barrier", "barrier", lambda k: "s_barrier")

# --- extra classes from the priors file (knowledge/<target>/priors.json) -----
for _p in priors.classes():
    add(_p["name"], _p.get("family", "salu"), (lambda t: lambda k: t)(_p["text"]), _p.get("counter", ""),
        note="prior")

# classes the target does not assemble (results/avail.json, written by write_available())
# or the hardware does not execute (results/wmma_hw.json, written by hwcheck.py)
# leave C; ALL keeps every class so hwcheck can still render them
ALL: Dict[str, IClass] = dict(C)
AVAIL_FILE = os.path.join(paths.RESULTS, "avail.json")


def write_available() -> Dict[str, bool]:
    """Assemble one instance of every class for the target -> results/avail.json."""
    names = sorted(ALL)
    lines = []
    for n in names:
        lines.append(ALL[n].render(1).splitlines()[0])
    bad = target.bad_lines(lines)
    res = {n: i not in bad for i, n in enumerate(names)}
    os.makedirs(paths.RESULTS, exist_ok=True)
    with open(AVAIL_FILE, "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
    return res


def _available() -> Dict[str, bool]:
    if os.path.isfile(AVAIL_FILE):
        with open(AVAIL_FILE) as f:
            return json.load(f)
    return {}


AVAIL = _available()
for _n, _ok in AVAIL.items():
    if not _ok and _n in C:
        del C[_n]
        WMMA_VARIANT.pop(_n, None)


def _hw_verdicts() -> Dict[str, str]:
    for p in (os.path.join(os.environ.get("SELFSTUDY_RESULTS") or "", "wmma_hw.json"),
              os.path.join(os.path.dirname(os.path.abspath(__file__)), "results", "wmma_hw.json")):
        if os.path.isfile(p):
            with open(p) as f:
                return json.load(f)
    return {}


HW = _hw_verdicts()
for _n, _verdict in HW.items():
    if _verdict != "ok" and _n in C:
        del C[_n]
        WMMA_VARIANT.pop(_n, None)


def _reference() -> str:
    """WMMA class the generic families run with: priors' reference_wmma, else the first
    available of a preference list, else the first WMMA class."""
    pref = [priors.load().get("reference_wmma"), "wmma_f32_16x16x32_f16", "wmma_f32_16x16x32_bf16",
            "wmma_f32_16x16x16_f16", "wmma_f32_16x16x16_bf16"]
    ws = [n for n, c in C.items() if c.family == "wmma"]
    return next((w for w in pref if w in ws), sorted(ws)[0] if ws else "")


REF_WMMA = _reference()
REF_WMMA2 = next((w for w in (REF_WMMA.replace("_f16", "_bf16"), "wmma_f32_16x16x32_bf16")
                  if w in C and w != REF_WMMA), REF_WMMA)


def available(name: str) -> bool:
    return name in C


def get(name: str) -> IClass:
    return C[name] if name in C else ALL[name]


def family(name: str) -> str:
    return get(name).family


def names(fam: str = None):
    return [n for n, c in C.items() if fam is None or c.family == fam]


COUNTER_WAIT = {"dscnt": "s_wait_dscnt 0x0", "loadcnt": "s_wait_loadcnt 0x0",
                "storecnt": "s_wait_storecnt 0x0", "kmcnt": "s_wait_kmcnt 0x0",
                "asynccnt": "s_wait_asynccnt 0x0", "tensorcnt": "s_wait_tensorcnt 0x0"}


def hazard_free(seq: Tuple[str, ...]) -> bool:
    """Classes whose instances could collide: writers of VCC vs readers."""
    return not ("v_cmp_gt_f32" in seq and "v_cndmask_b32" in seq)
