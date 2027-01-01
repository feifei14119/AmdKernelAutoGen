"""Bounded wave-state diagnostic. Never used for ranking or calibration."""
import argparse
import json
import fcntl
import os
from pathlib import Path
import subprocess
import time

from .common import CORE, require, sha
from .witness import compile_source, render, verify_programs

DRAIN = "s_waitcnt_depctr depctr_va_vdst(0)"
MODE = "hwreg(26, 0, 2)"
WAVES = 2
REGS = 16
# Inject into wave one only. Both waves always reach the rendezvous.
FAULTS = {"clean": 0, "reuse": 0, "unaligned": 4, "outside": 1024}


STORE = ("store_auto", "store_vsrc")


def body(mode, fault):
    require(mode in (0, 2), "invalid mode")
    require(fault in FAULTS or fault in STORE, "unknown probe")
    delta = FAULTS.get(fault, 0)
    # Read the old load destination, define a new value in the same
    # packet, and regenerate the address before each overwrite. The
    # load depends on v3 (RAW), v8 (WAR), and v9 (WAW).
    load = "buffer_load_b128 v[8:11], v3, s[8:11], 0 offen"
    wait = "s_waitcnt vmcnt(0)"
    reuse = ["v_add_nc_u32 v3, v3, v8", "v_sub_nc_u32 v3, v3, v8",
             "v_mov_b32 v9, -1", DRAIN, load, wait]
    return [
        f"s_setreg_imm32_b32 {MODE}, {mode}",
        "s_load_b128 s[4:7], s[0:1], null",
        "s_waitcnt 0",
        "s_mov_b64 s[8:9], s[6:7]",
        "s_mov_b32 s6, 0x10000",
        "s_mov_b32 s10, 0x400",
        "s_mov_b32 s7, 0x31004000",
        "s_mov_b32 s11, 0x31004000",
        "s_lshl_b32 s12, s2, 10",
        "v_lshlrev_b32 v1, 4, v0",
        "v_lshrrev_b32 v2, 5, v0",
        f"v_mul_lo_u32 v2, {hex(delta) if delta > 64 else delta}, v2",
        "v_add_nc_u32 v4, v2, v1",
        "v_and_b32 v3, -16, v4",
        DRAIN,
        load, wait,
        *(reuse * 16 if fault == "reuse" else []),
        "s_getreg_b32 s13, hwreg(HW_REG_TRAPSTS, 15, 1)",
        f"s_getreg_b32 s14, {MODE}",
        "v_mov_b32 v5, s14",
        "v_mov_b32 v6, s13",
        "v_mov_b32 v7, v8",
        DRAIN,
        "s_barrier",
        "buffer_store_b128 v[4:7], v1, s[4:7], s12 offen",
        # Toggle the lane pair immediately after issuing the store. If the
        # new address leaks into that store, both records are displaced.
        *(["s_waitcnt_depctr depctr_vm_vsrc(0)"] if fault=="store_vsrc" else []),
        *(["v_xor_b32 v1, 16, v1", DRAIN] if fault in STORE else []),
        "s_waitcnt_vscnt null, 0",
        "s_endpgm",
    ]


def build(folder, fault, *, records=None):
    programs = [body(m, fault) for m in (0, 2)]

    def audit(*files):
        a, b = verify_programs(programs, WAVES, REGS, *files)
        require(a[:2] == [0xB980081A, 0] and b[:2] == [0xB980081A, 2]
                and a[2:] == b[2:], "entry-only contrast lost")
        if records is not None:
            records[fault] = a

    return compile_source(folder, render(programs, WAVES, REGS), audit)


def run(directory, gpu=False, *, stores=False):
    directory.mkdir()
    src = Path(__file__).with_suffix(".hip")
    exe = directory/"bench"
    subprocess.run([CORE/"bin/hipcc", "--offload-arch=gfx1100", "-O2", src, "-o", exe], check=True)
    cases = STORE if stores else tuple(FAULTS)
    records = {}
    manifest = {fault: build(directory/fault, fault, records=records) for fault in cases}
    if stores:
        control, explicit = (records[k] for k in STORE)
        encoded = 0xBF88FF83
        require(explicit.count(encoded)==1 and control==[x for x in explicit if x!=encoded],
                "only a VM_VSRC drain may differ")
    manifest.update(source=sha(src), host=sha(exe), gpu=gpu)
    (directory/"manifest.json").write_text(json.dumps(manifest, indent=2))
    if not gpu:
        return
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        capture(directory, exe, cases)


def capture(directory, exe, cases):
    print("AUTO, 5 ms before input setup, 128 warm dispatches per pair; no timing.", flush=True)
    for fault in cases:
        here = directory/fault
        start = int(time.time())
        try:
            with (here/"run.log").open("x") as log:
                subprocess.run([exe.resolve(), "--gpu", fault], cwd=here,
                               stdout=log, stderr=subprocess.STDOUT, check=True, timeout=120)
        finally:
            end = int(time.time())
            with (here/"kernel.log").open("x") as log:
                print(start, end, flush=True, file=log)
                events = subprocess.run(["journalctl", "-k", "--since", f"@{start}",
                                         "--until", f"@{end+1}", "--no-pager"],
                                        stdout=log, stderr=subprocess.STDOUT)
                print("journalctl status", events.returncode, file=log)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--store-reuse", action="store_true")
    args = parser.parse_args()
    run(args.directory, args.gpu, stores=args.store_reuse)
