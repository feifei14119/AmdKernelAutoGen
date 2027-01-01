"""GEMM core timer ABI, compiler checks and input rotation."""
import os
import re
import shutil
import subprocess as sp
from pathlib import Path

from asm_opt.core import require, sha
from asm_opt.frontend import parse

ROCM = Path(os.environ.get("ROCM_PATH", "/opt/rocm"))
LLVM = ROCM / "llvm/bin"
STAMP_SGPRS = range(38, 48)


WGPS = 48
SIMDS = 4


def dispatch_width(waves):
    require(type(waves) is int and 1 <= waves <= 16, "unsupported clock wave count")
    return WGPS * waves


def clock_waves(source):
    """Read the actual launch width, independent of kernel naming or candidate IDs."""
    sizes = re.findall(r"\.reqd_workgroup_size:\s*\[\s*(\d+),\s*1,\s*1\s*\]", source)
    require(len(sizes) == 1 and int(sizes[0]) % 32 == 0, "missing or invalid wave32 metadata")
    waves = int(sizes[0]) // 32
    dispatch_width(waves)
    return waves


def clock_record(m, n, waves):
    """Encode a completed timestamp pair in the per-thread C trailer."""
    # Preserve the legacy four-wave image. Large grids need 15 bits for the
    # lane ID. Store TG in the unused high bits of the 20-bit start cycle
    # and the low 13 global ID bits in the lane field, keeping all 19 real-time bits.
    base = "s_lshl_b32 s43, s2, 7" if waves == 4 else f"s_mul_i32 s43, s2, {32 * waves}"
    encode = "v_or_b32 v7, s38, v7"
    if dispatch_width(waves) * 32 > (1 << 13):
        # Keep s43 immutable through the vector address calculation. The
        # upper start-clock word s39 is dead after delta extraction.
        encode = """v_and_b32 v7, 8191, v7
    v_or_b32 v7, s38, v7
    s_lshl_b32 s39, s2, 20
    s_or_b32 s40, s40, s39"""
    return f"""    s_waitcnt lgkmcnt(0)
    s_sub_u32 s38, s46, s38
    s_lshl_b32 s38, s38, 13
    s_getreg_b32 s42, hwreg(23)
    s_add_u32 s44, s8, {4 * m * n}
    s_addc_u32 s45, s9, 0
    {base}
    v_add_nc_u32 v7, s43, v0
    v_lshlrev_b32 v0, 4, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    {encode}
    v_mov_b32 v4, s42
    v_mov_b32 v5, s40
    v_mov_b32 v6, s41
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v0, v[4:7], s[44:45]
    s_waitcnt_vscnt null, 0
"""


def stamp(source, m, n, window=None):
    """Use instruction coordinates. The clock backend needs two dead entry words."""
    from asm_opt.semantic import cyclic_region,target
    p=parse(source)
    busy={r for x in p.code for r in x.reads+x.writes}
    require(not busy.intersection(f"s{i}" for i in STAMP_SGPRS), "stamp SGPR collision")
    work=lambda x:x.kind=="wmma"
    if window is None:
        # Standalone diagnostics derive the range from the actual back edge.
        stop=max(x.id for x in p.code if work(x))+1
        if p.code[stop].op=="s_branch":
            stop=target(p,p.code[stop])
        if any(target(p,x) is not None and target(p,x)<=x.id for x in p.code):
            lo,_=cyclic_region(p,work)
        else:
            lo=next(x.id+1 for x in p.code if x.op.startswith("s_cbranch"))
    else:
        lo,stop=window
    require(2<=lo<stop<len(p.code) and p.code[lo-2].op.startswith("s_cmp") and
            p.code[lo-1].op.startswith("s_cbranch") and
            all(not work(x) for x in p.code[stop:]), "unsupported clock interval")
    lines=source.splitlines(keepends=True)
    # Jump out and back so both timing domains leave every core PC intact.
    lines[p.code[lo-2].line-1]="    s_branch .Lclock_enter\n.Lclock_back:\n"
    lines[p.code[lo-1].line-1]="    s_getreg_b32 s40, hwreg(29,0,20)\n"
    require(p.code[-1].op=="s_endpgm" and p.code[-2].op=="s_waitcnt_vscnt","unknown log ABI")
    waves = clock_waves(source) if ".reqd_workgroup_size:" in source else 4
    lines[p.code[-2].line-1:p.code[-1].line]=[
        f"""    s_waitcnt_vscnt null, 0
{clock_record(m, n, waves)}    s_branch .Lclock_done
.Lclock_enter:
    s_waitcnt vmcnt(0) lgkmcnt(0)
    s_waitcnt_depctr depctr_va_vdst(0)
    s_sendmsg_rtn_b64 s[38:39], 0x83
    s_waitcnt lgkmcnt(0)
    s_branch .Lclock_back
.Lclock_done:
    s_endpgm
"""]
    # A writeback comparison ends after the terminal store drain. Keep
    # the wait inside the measured bytes and the logging stores outside.
    if stop == p.code[-1].id:
        index = p.code[-2].line - 1
        wait, log = lines[index].split("\n", 1)
        lines[index:index + 1] = [wait + "\n", log]
        position = index + 1
    else:
        position = p.code[stop].line - 1
    lines.insert(position,"    s_waitcnt_depctr depctr_va_vdst(0)\n    s_getreg_b32 s41, hwreg(29,0,20)\n    s_sendmsg_rtn_b64 s[46:47], 0x83\n")
    out="".join(lines)
    for key in (".amdhsa_next_free_sgpr", ".sgpr_count:"):
        out, count = re.subn(re.escape(key) + r" (?:32|48)\b", key + " 48", out)
        require(count == 1, "unrecognized SGPR metadata")
    return out


def build(tmp, source, name, m, n, symbol, verified_build=None, *, window=None):
    def compile_one(text, suffix):
        base = tmp / (name + suffix)
        src, obj, co = [Path(str(base) + ext) for ext in (".s", ".o", ".co")]
        src.write_text(text)
        sp.run(
            [LLVM / "clang", "-target", "amdgcn-amd-amdhsa", "-mcpu=gfx1100", "-c", src, "-o", obj],
            check=True,
        )
        sp.run([LLVM / "ld.lld", "-shared", obj, "-o", co], check=True)
        raw = src.with_suffix(".text")
        sp.run([LLVM / "llvm-objcopy", "--dump-section", f".text={raw}", co], check=True)
        return co, raw.read_bytes()

    if verified_build:
        plain = tmp / (name + ".co")
        shutil.copyfile(verified_build / "kernel.co", plain)
        shutil.copyfile(verified_build / "kernel.s", tmp / (name + ".s"))
        raw = tmp / (name + ".text")
        sp.run([LLVM / "llvm-objcopy", "--dump-section", f".text={raw}", plain, tmp / (name + ".copy")], check=True)
        original = raw.read_bytes()
    else:
        plain, original = compile_one(source, "")
    clock, stamped = compile_one(stamp(source, m, n, window), ".clock")
    from S3_asm.inst_prefetch import source_distance, verify_image
    distance = source_distance(source)
    if distance is not None:
        verify_image(original, distance)
        verify_image(stamped, distance)
    dump = sp.check_output([LLVM / "llvm-objdump", "--mcpu=gfx1100", "-d", clock], text=True)
    from asm_opt.depctr import binary
    def audit(text, path):
        meta = (sp.check_output([LLVM / "llvm-readelf", "-n", path], text=True)
                if "BF881F9F" in text.upper() else None)
        binary(text, symbol, metadata=meta)

    audit(dump, clock)
    if not verified_build:
        audit(sp.check_output([LLVM / "llvm-objdump", "--mcpu=gfx1100", "-d", plain], text=True), plain)
    pcs = [int(x, 16) for x in re.findall(r"s_getreg_b32 s4[01],.*?// ([\da-fA-F]+):", dump)]
    start = int(re.search(r"([\da-fA-F]+) <" + re.escape(symbol) + ">:", dump)[1], 16)
    require(len(pcs) == 2, "ambiguous timestamps")
    lo, hi = pcs[0] + 4 - start, pcs[1] - start - 4
    require(stamped[hi:hi+4] == bytes.fromhex("9f0f88bf"), "missing VALU drain at stop")
    require(
        0 < lo < hi <= min(len(stamped), len(original)) and stamped[lo:hi] == original[lo:hi],
        "clocking changed compute bytes or PC",
    )
    return dict(plain_sha256=sha(plain), clock_sha256=sha(clock), same_core_bytes=[lo, hi])


def rotation(m, n, profile, k=640):
    # Count intervening A/B reads only. C and instrumentation never subsidize it.
    size = 2 * (m + n) * k
    capacity = max(profile["gl2_chip"], profile["mall_bytes"])
    require(capacity > 0 and size > 0, "invalid cache or input size")
    copies = 2 + (2 * capacity) // size
    return dict(copies=copies, warmup=((128 + copies - 1) // copies) * copies, intervening_bytes=(copies-1)*size)
