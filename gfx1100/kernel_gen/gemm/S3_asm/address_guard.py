"""Wave32 bounded B128 accesses for fixed dense/decode kernels.

One immutable raw SRD covers each matrix in a single rotation slot. Both
the scalar and vector offsets are in bytes. A right rotation by four maps every
misaligned offset above 2**28-1, so one unsigned compare proves alignment
and range. A bad active lane rejects the entire wave. No workgroup barrier is
permitted on either path.
"""
from pathlib import Path
import re

SUFFIX = "__b128_guard_v1"
FLAG = "b128_guard_v1"
SGPRS = 56
DRAIN = "s_waitcnt_depctr depctr_va_vdst(0)"


# AMD RDNA3 ISA §9.4.1 table 46, §9.6 table 47. Matching gfx11 definition in
# ROCm ck/ck.hpp and ck/utility/amd_buffer_addressing_builtins.hpp.
# Stride and swizzle zero. OOB_SELECT=3 subtracts SOFFSET from the byte
# range before comparing the per-lane offset, including the immediate.
RAW_WORD3 = 0x31004000


def sizes(p):
    element = 4 if p.dtype=="fp32" else 2
    output = 4 if p.output=="fp32" else 2
    b_rows = p.n if p.layout=="rcr" else p.k
    lengths = (p.m*p.lda*element,b_rows*p.ldb*element,p.m*p.ldc*output,16)
    if any(not 0 < n < 2**32 for n in lengths):
        raise ValueError("raw buffer length must fit NUM_RECORDS")
    return lengths


def resources(p):
    # 48-bit base pointers were loaded into the low two dwords of each
    # four-SGPR resource. Reject unsupported addresses instead of folding
    # their high bits into stride/swizzle. The marker is initialized first.
    for i,n in reversed(list(enumerate(sizes(p)))):
        start=40+4*i
        yield f"s_cmp_lt_u32 s{start+1}, 65536"
        yield "s_cbranch_scc0 " + (".Lendpgm" if i==3 else ".Lbad_address")
        yield f"s_mov_b32 s{start+2}, {n}"
        yield f"s_mov_b32 s{start+3}, {RAW_WORD3:#x}"
    for offset in (4,6,8):
        yield f"s_mov_b32 s{offset}, 0"


def audit_raw(dump, p):
    """Check linked GFX11 MUBUF opcodes, SRD routing and exact byte counts."""
    # A wave-local rejection jumps straight to the marker and exits.
    # Any workgroup rendezvous would leave the surviving waves stranded.
    if re.search(r"(?m)^\s*s_barrier", dump):
        raise ValueError("wave-local address failure cannot bypass a barrier")
    lengths = sizes(p)
    seen = set()
    for i,n in enumerate(lengths):
        start = 40+4*i
        for reg,value in ((start+2,n),(start+3,RAW_WORD3)):
            values = re.findall(rf"(?m)^\s*s_mov_b32 s{reg}, (\S+)",dump)
            if len(values)!=1 or (int(values[0],0) & 0xffffffff)!=value:
                raise ValueError("bad SRD byte count or control word")
    if not re.search(r"s_getreg_b32 s34, hwreg\(HW_REG_TRAPSTS, 15, 1\).*B8A203C3",dump):
        raise ValueError("missing hardware OOB check")
    for line in dump.splitlines():
        if line.strip().startswith("s_buffer_"):
            match = re.search(r"s_buffer_load_b32 s21, s\[(40|44):(?:43|47)\], null",line)
            if not match or lengths[(int(match[1])-40)//4]!=4:
                raise ValueError("scalar buffer access requires a physical singleton")
        if not line.strip().startswith(("buffer_load","buffer_store")):
            continue
        # OFFEN=1, IDXEN=0. Mask out only the 12-bit immediate in DWORD0
        # and the independent vector data/address registers in DWORD1.
        first,second = (int(x,16) for x in line.split("//")[1].split()[1:3])
        pair = (first & 0xfffff000,second >> 16)
        binding = {(0xe05c0000,0x044a):0, (0xe05c0000,0x064b):1,
                   (0xe0740000,0x084c):2, (0xe0740000,0x804d):3}.get(pair)
        if binding is None or first & 15 or lengths[binding]<16:
            raise ValueError("bad B128 opcode, alignment or SRD binding")
        seen.add(binding)
    if seen!={i for i,n in enumerate(lengths) if n>=16}:
        raise ValueError("missing raw resource")


def descriptor(vgprs, lds):
    text = (Path(__file__).parent/"templates/descriptor.s.inc").read_text()
    needle = ".amdhsa_kernarg_size 48"
    if text.count(needle) != 1 or ".offset: 44," not in text:
        raise ValueError("unexpected base ABI")
    text = text.replace(needle, ".amdhsa_kernarg_size 56")
    text = text.replace("LDS_BYTES",str(lds)).replace("VGPR_COUNT",str(vgprs)).replace("SGPR_COUNT",str(SGPRS))
    return text + ("      - {.name: " + FLAG + ", .value_kind: global_buffer, .offset: 48, "
                   ".size: 8, .address_space: global}\n")


def check(address, limit):
    """Limit is the maximum byte offset or a scalar register in B128 units."""
    if isinstance(limit,int):
        if not 0 <= limit < 2**32 or limit%16:
            raise ValueError("invalid B128 bound")
        limit = limit//16
    elif limit not in ("s35","s36"):
        raise ValueError("unknown dynamic bound")
    yield f"v_alignbit_b32 v14, v{address}, v{address}, 4"
    yield f"v_cmp_gt_u32_e64 s34, v14, {limit}"
    yield DRAIN
    yield "s_cmp_lg_u32 s34, 0"
    yield "s_cbranch_scc1 .Lbad_address"


def decode_limits(plan):
    """Remaining vectors after the scalar tile offset, including short tails."""
    p = plan.problem
    yield f"s_sub_u32 s36, s{12 if p.n==1 else 13}, s11"
    if not p.outer:
        if p.layout=="rcr":
            yield "s_sub_u32 s35, s36, 1"
            yield f"s_mul_i32 s35, s35, {p.ldb//8}"
            yield f"s_add_u32 s35, s35, {plan.tile_k//8-1}"
        else:
            yield "s_lshr_b32 s35, s36, 3"
            yield "s_sub_u32 s35, s35, 1"
            yield f"s_add_u32 s35, s35, {(plan.tile_k-1)*(p.ldb//8)}"
    shift = 3 if p.width==8 or (not p.outer and p.layout=="rrr") else 2
    yield f"s_lshr_b32 s36, s36, {shift}"
    yield "s_sub_u32 s36, s36, 1"
    if shift==3 and p.width==4:
        yield "s_lshl_b32 s36, s36, 1"


# Always write the same nonzero marker, including simultaneous bad waves.
# The flag address comes from a separate ABI argument, never from a data VGPR.
# TRAPSTS.BUFFER_OOB is sticky per wave, including MUBUF accesses that
# hardware replaced by zeros. Check it after all stores have retired.
ABORT = """    s_getreg_b32 s34, hwreg(HW_REG_TRAPSTS, 15, 1)
    s_cmp_eq_u32 s34, 0
    s_cbranch_scc1 .Lendpgm
.Lbad_address:
    s_waitcnt vmcnt(0) lgkmcnt(0)
    s_waitcnt_vscnt null, 0
    s_waitcnt_depctr depctr_va_vdst(0)
    s_mov_b32 exec_lo, 1
    v_mov_b32 v0, 0
    v_mov_b32 v1, -1
    v_mov_b32 v2, -1
    v_mov_b32 v3, -1
    v_mov_b32 v4, -1
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_store_b128 v[1:4], v0, s[52:55], 0 offen
    s_waitcnt_vscnt null, 0"""
