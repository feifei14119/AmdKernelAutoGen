"""Target features that change how probe kernels are written.

    python3 -m selfstudy.gfx1100.target [--force]

Each feature is detected by assembling a one-line snippet for paths.TARGET with
llvm-mc (no GPU); facts the assembler cannot tell (LDS size) come from the
priors file (knowledge/<target>/priors.json, "target" section) or a default.
Result cached in results/target.json:

  sched_mode   LLVM accepts the HW_REG_WAVE_SCHED_MODE alias (legacy probe flag).
               False does not mean the hardware register is absent: gfx1100
               SCHED_MODE is hwreg(26). Keep launch-default probes; do not turn
               this flag on merely because numeric encoding assembles.
  wait_alu     s_wait_alu depctr_* exists
  msb          s_set_vgpr_msb exists (VGPRs above 255)
  tdm          tensor_load_to_lds exists
  barrier      "split" (s_barrier_signal/_wait) | "single" (s_barrier) | None
  max_vgpr     highest VGPR the assembler accepts in a plain VALU
  lds_bytes    LDS allocated per workgroup (forces one workgroup per CU)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import warnings
from typing import Dict

from . import assembler, provenance
from . import paths, encoding

OUT = os.path.join(paths.RESULTS, "target.json")
DEFAULT_LDS = {"gfx1100": 65536}

SNIPPETS = {
    "sched_mode": "s_setreg_imm32_b32 hwreg(HW_REG_WAVE_SCHED_MODE, 0, 2), 2",
    "wait_alu": "s_wait_alu depctr_va_vdst(0)",
    "msb": "s_set_vgpr_msb 0",
    "tdm": "tensor_load_to_lds s[16:19], s[20:27]",
}


def assembles(lines, mcpu: str = None) -> bool:
    """True when every line assembles for the target."""
    r = subprocess.run([os.path.join(paths.LLVM, "llvm-mc"), "-arch=amdgcn", "-mcpu=" + (mcpu or paths.TARGET)],
                       input="\n".join(lines) + "\n", capture_output=True, text=True)
    return not assembler.rejected_lines(r, len(lines))


def bad_lines(lines, probe_aliases=False) -> set:
    """Indices of the lines that do not assemble for the target (one llvm-mc run)."""
    expanded, owner = [], []
    for i, line in enumerate(lines):
        translated = (encoding.translate(line) if probe_aliases else line).splitlines()
        expanded.extend(translated)
        owner.extend([i] * len(translated))
    r = subprocess.run([os.path.join(paths.LLVM, "llvm-mc"), "-arch=amdgcn", "-mcpu=" + paths.TARGET],
                       input="\n".join(expanded) + "\n", capture_output=True, text=True)
    return {owner[i] for i in assembler.rejected_lines(r, len(expanded))}


def detect() -> Dict:
    f = {k: assembles([s]) for k, s in SNIPPETS.items()}
    if assembles(["s_barrier_signal -1", "s_barrier_wait -1"]):
        f["barrier"] = "split"
    elif assembles(["s_barrier"]):
        f["barrier"] = "single"
    else:
        f["barrier"] = None
    f["max_vgpr"] = next((n for n in (1023, 511, 255, 127) if assembles(["v_mov_b32 v{}, 0".format(n)])), 127)
    from . import priors
    f["lds_bytes"] = priors.target().get("lds_bytes", DEFAULT_LDS.get(paths.TARGET, 65536))
    f["target"] = paths.TARGET
    return f


_cache: Dict = {}


def features(force: bool = False) -> Dict:
    """Detected features (cached in results/target.json; detected once if missing)."""
    if _cache and not force:
        return _cache
    if not force and os.path.exists(OUT):
        with open(OUT) as fh:
            d = json.load(fh)
        if d.get("target") == paths.TARGET:
            if not d.get("environment_hash"):
                warnings.warn("legacy target profile: offline reproduction only; run target --force before GPU capture")
            elif d["environment_hash"] != provenance.digest(provenance.environment()):
                raise RuntimeError("target profile belongs to a different toolchain/device environment; run target --force")
            _cache.update(d)
            return _cache
    d = detect()
    d["environment_hash"] = provenance.digest(provenance.environment())
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    paths.atomic_json(OUT, d)
    _cache.clear()
    _cache.update(d)
    return _cache


def require_current():
    f = features()
    if f.get("environment_hash") != provenance.digest(provenance.environment()):
        raise RuntimeError("GPU capture requires a current target profile; run target --force")


def main(argv):
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return
    print(json.dumps(features("--force" in argv), indent=1, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1:])
