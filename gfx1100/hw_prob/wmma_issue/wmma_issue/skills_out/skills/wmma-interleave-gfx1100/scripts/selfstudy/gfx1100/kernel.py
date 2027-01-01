"""Build one gfx1100 probe kernel holding many cases, each in its own loop.

Case layout (one loop per case, R iterations):

    L_c:  WARM x warmup WMMAs (no interleave)     -> steady WMMA pipeline
          G1: W, items...  G2: W, items ... Gn    -> measured groups
          sentinel W                              -> cost of the last group
          fence: s_wait_<cnt> 0 for every counter the body touched
          s_add_co_i32 s32, s32, 1; s_cmp_lt_u32 s32, R; s_cbranch_scc1 L_c

A case item is a catalog class name (rendered with a per-case instance index)
or a raw line prefixed with "!" (e.g. "!s_wait_dscnt 0x1"). Cases with no
WMMA ("stream" cases) are just the item list between two fences.

Every emitted line is recorded in ``Kernel.lines`` as (text, meta) so the trace
parser can map ATT code addresses back to (case, role, group, item).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from . import catalog, paths, target, encoding



@dataclass
class Case:
    name: str
    groups: List[List[str]] = field(default_factory=list)   # items after each measured W
    wmma: str = ""                        # default: catalog.REF_WMMA
    warmup: int = 2
    sentinel: bool = True
    stream: Optional[List[str]] = None    # no-WMMA case: items only
    pre: List[str] = field(default_factory=list)   # items before the first measured W
    iters: int = 12
    acc_period: int = 8   # WMMA k uses accumulator block k % acc_period (1 = D->C chain)
    meta: Dict = field(default_factory=dict)
    align: Optional[int] = None   # loop entry address mod 64 (capture.run pads with s_nop 0 before the label)
    pad: int = 0                  # number of s_nop 0 emitted before the loop label
    setup: List[str] = field(default_factory=list)  # raw lines run once before the loop (register init)
    fence: bool = True            # s_wait_<cnt> 0 before the loop branch for every counter the body uses
    vgprs: int = 256              # RDNA3 has no VGPR paging.
    wmmas: Optional[List[str]] = None   # WMMA class of measured group g = wmmas[g % len]; warmup uses wmmas[-1]
    threads: int = 32             # launch block size: 32 = one wave; 64..128 = waves on the other SIMDs (all run the case)

    def __post_init__(self):
        if not self.wmma:
            self.wmma = catalog.REF_WMMA


@dataclass
class Line:
    text: str
    case: Optional[str] = None
    role: str = ""        # pro | warm | W | item | sentinel | fence | ctrl | epi
    group: int = -1       # measured group index (0-based), -1 = n/a
    item: int = -1        # index of the item inside its group
    cls: str = ""         # catalog class (or "raw")


def _items_counters(items: Sequence[str]) -> List[str]:
    out = []
    for it in items:
        if it.startswith("!"):
            t = it[1:].split()[0]
            c = {"ds_": "dscnt", "global_load_async": "asynccnt", "global_load": "loadcnt",
                 "buffer_load": "loadcnt", "global_store": "storecnt", "global_atomic": "storecnt",
                 "s_load": "kmcnt", "s_buffer_load": "kmcnt", "tensor_": "tensorcnt"}
            cnt = next((v for k, v in c.items() if t.startswith(k)), "")
        else:
            cnt = catalog.get(it).counter
        if cnt and cnt not in out:
            out.append(cnt)
    return out


class Kernel:
    def __init__(self, name: str):
        self.name = name
        self.lines: List[Line] = []
        self.cases: List[Case] = []

    def emit(self, text, **meta):
        for line in encoding.translate(text).splitlines():
            self.lines.append(Line(line, **meta))

    # --- prologue / epilogue -------------------------------------------------
    def prologue(self):
        e = lambda t: self.emit(t, role="pro")
        e("s_load_b64 s[8:9], s[0:1], 0x0")
        e("s_load_b64 s[10:11], s[0:1], 0x8")
        e("s_wait_kmcnt 0x0")
        e("v_and_b32 v1, 0x3ff, v0")
        e("v_lshlrev_b32 v0, 2, v1")
        e("v_lshlrev_b32 v2, 4, v1")
        e("v_add_nc_u32 v3, 0x8000, v2")
        for r in range(8, 40):
            e("v_mov_b32 v{}, 0x3c003c00".format(r))        # f16 pairs of 1.0
        for r in range(40, 56):
            e("v_mov_b32 v{}, 1.0".format(r))
        for r in list(range(64, 128)) + list(range(224, 240)):
            e("v_mov_b32 v{}, 0".format(r))
        for r in range(40, 48):
            e("s_mov_b32 s{}, {}".format(r, r - 37))
        # buffer V#: base = in, num_records = 4 MiB (bits 101:57), stride 0, type 0
        e("s_mov_b32 s12, s10")
        e("s_and_b32 s13, s11, 0xffff")
        e("s_mov_b32 s14, 0x400000")
        e("s_mov_b32 s15, 0x2104bfac")
        f = target.features()
        # TDM D#: 2-D tile 64 x 4 dwords (1 KiB) from in+1MiB into LDS 64 KiB
        e = (lambda t: self.emit(t, role="pro")) if f["tdm"] else (lambda t: None)
        e("s_mov_b32 s16, 1")                    # count = 1 valid tensor
        e("s_mov_b32 s17, 0x10000")              # lds_addr
        e("s_add_co_u32 s18, s10, 0x100000")     # global_addr lo
        e("s_add_co_ci_u32 s19, s11, 0")
        e("s_and_b32 s19, s19, 0x1ffffff")
        e("s_or_b32 s19, s19, 0x80000000")       # type = 2
        e("s_mov_b32 s20, 0x20000")              # data_size = 4 B
        e("s_mov_b32 s21, 0x400000")             # tensor_dim0 = 64
        e("s_mov_b32 s22, 0x40000")              # tensor_dim1 = 4
        e("s_mov_b32 s23, 0x400000")             # tile_dim0 = 64
        e("s_mov_b32 s24, 4")                    # tile_dim1 = 4
        e("s_mov_b32 s25, 64")                   # tensor_dim0_stride
        e("s_mov_b32 s26, 0x1000000")            # tensor_dim1_stride = 256
        e("s_mov_b32 s27, 0")
        e = lambda t: self.emit(t, role="pro")
        e("s_mov_b32 s33, 0")
        e("s_mov_b64 s[96:97], s[10:11]")
        if f["wait_alu"]:
            e("s_wait_alu depctr_va_vdst(0)")
        if f["sched_mode"]:
            e("s_setreg_imm32_b32 hwreg(HW_REG_WAVE_SCHED_MODE, 0, 2), 2")
        e("s_wait_idle")

    def epilogue(self):
        e = lambda t: self.emit(t, role="epi")
        if any(c.setup for c in self.cases) and target.features()["msb"]:
            e("s_set_vgpr_msb 0")
        e("s_wait_idle")
        e("global_store_b32 v0, v64, s[8:9]")
        e("s_endpgm")

    # --- cases ---------------------------------------------------------------
    def _render(self, it, k, **meta):
        if it.startswith("!"):
            self.emit(it[1:], cls="raw", **meta)
            return k
        cnt = k.get(it, 0)
        k[it] = cnt + 1
        self.emit(catalog.get(it).render(cnt), cls=it, **meta)
        return k

    def add_case(self, c: Case):
        self.cases.append(c)
        lab = "L_{}".format(c.name)
        all_items = list(c.pre) + [i for g in c.groups for i in g] + list(c.stream or [])
        self.emit("s_mov_b32 s32, 0", case=c.name, role="ctrl")
        for t in c.setup:
            self.emit(t, case=c.name, role="ctrl", cls="raw")
        for _ in range(c.pad):
            self.emit("s_nop 0", case=c.name, role="pad")
        self.emit("{}:".format(lab), case=c.name, role="label")
        k: Dict[str, int] = {}
        wk = 0
        kinds = c.wmmas or [c.wmma]
        wm = lambda w, i: catalog.get(w).render(i % c.acc_period)
        if c.stream is not None:
            for j, it in enumerate(c.stream):
                self._render(it, k, case=c.name, role="item", group=0, item=j)
        else:
            for _ in range(c.warmup):
                self.emit(wm(kinds[-1], wk), case=c.name, role="warm", cls=kinds[-1])
                wk += 1
            for j, it in enumerate(c.pre):
                self._render(it, k, case=c.name, role="pre", group=-1, item=j)
            for g, items in enumerate(c.groups):
                w = kinds[g % len(kinds)]
                self.emit(wm(w, wk), case=c.name, role="W", group=g, cls=w)
                wk += 1
                for j, it in enumerate(items):
                    self._render(it, k, case=c.name, role="item", group=g, item=j)
            if c.sentinel:
                w = kinds[len(c.groups) % len(kinds)]
                self.emit(wm(w, wk), case=c.name, role="sentinel", group=len(c.groups), cls=w)
        msb = sum(1 for it in all_items if it == "s_set_vgpr_msb_dst")
        if msb % 2:
            self.emit("s_set_vgpr_msb 0x4000", case=c.name, role="fence")
        for cnt in (_items_counters(all_items) if c.fence else []):
            self.emit(catalog.COUNTER_WAIT[cnt], case=c.name, role="fence")
        self.emit("s_add_co_i32 s32, s32, 1", case=c.name, role="ctrl")
        self.emit("s_cmp_lt_u32 s32, {}".format(c.iters), case=c.name, role="ctrl")
        self.emit("s_cbranch_scc1 {}".format(lab), case=c.name, role="branch")

    # --- text ------------------------------------------------------------------
    def text(self) -> str:
        n = self.name
        f = target.features()
        vgprs = max([512] + [c.vgprs for c in self.cases]) if f["msb"] else f["max_vgpr"] + 1
        lds = f["lds_bytes"]
        out = ['.amdgcn_target "{}"'.format(paths.TRIPLE), ".amdhsa_code_object_version 6",
               ".text", ".globl {}".format(n), ".p2align 8", ".type {},@function".format(n),
               "{}:".format(n)]
        for ln in self.lines:
            out.append(ln.text if ln.role == "label" else "  " + ln.text)
        out += [".size {0}, .-{0}".format(n), "", ".rodata", ".p2align 6",
                ".amdhsa_kernel {}".format(n),
                "  .amdhsa_group_segment_fixed_size {}".format(lds),
                "  .amdhsa_private_segment_fixed_size 0",
                "  .amdhsa_kernarg_size 16",
                "  .amdhsa_user_sgpr_kernarg_segment_ptr 1",
                "  .amdhsa_next_free_vgpr {}".format(vgprs),
                "  .amdhsa_next_free_sgpr 106",
                "  .amdhsa_reserve_vcc 1",
                "  .amdhsa_system_sgpr_workgroup_id_x 1",
                "  .amdhsa_system_vgpr_workitem_id 0",
                "  .amdhsa_wavefront_size32 1",
                "  .amdhsa_float_denorm_mode_16_64 3",
                ".end_amdhsa_kernel", "",
                ".amdgpu_metadata", "---", "amdhsa.kernels:",
                "  - .args:",
                "      - {.address_space: global, .name: out, .offset: 0, .size: 8, .value_kind: global_buffer}",
                "      - {.address_space: global, .name: in, .offset: 8, .size: 8, .value_kind: global_buffer}",
                "    .group_segment_fixed_size: {}".format(lds),
                "    .kernarg_segment_align: 8",
                "    .kernarg_segment_size: 16",
                "    .max_flat_workgroup_size: 128",
                "    .name: {}".format(n),
                "    .private_segment_fixed_size: 0",
                "    .sgpr_count: 106",
                "    .symbol: {}.kd".format(n),
                "    .vgpr_count: {}".format(vgprs),
                "    .wavefront_size: 32",
                "amdhsa.target: " + paths.TRIPLE,
                "amdhsa.version:", "  - 1", "  - 2", "...", ".end_amdgpu_metadata", ""]
        return "\n".join(out)


def build(name: str, cases: Sequence[Case]) -> Kernel:
    k = Kernel(name)
    k.prologue()
    for c in cases:
        k.add_case(c)
    k.epilogue()
    return k
