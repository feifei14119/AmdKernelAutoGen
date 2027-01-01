"""Which matrix classes does the hardware execute?

    python3 -m selfstudy.hwcheck [--force]

The assembler accepting an opcode (isa.py) does not mean the GPU runs it: some
opcodes trap with an illegal-instruction fault, and under rocprofv3 such a
kernel hangs instead of failing.  Every WMMA / WMMA-scale-load class is run once
in its own small kernel (no tracing, with a timeout) and the verdict is stored
in results/wmma_hw.json: "ok", "illegal", "timeout" or "error: ...".
catalog.py drops every class whose verdict is not "ok".
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

from . import capture, catalog, kernel, paths

HW = os.path.join(paths.RESULTS, "wmma_hw.json")


def classes():
    return [n for n, c in catalog.ALL.items() if c.family == "wmma" or "ld_scale" in n]


def build(cls: str) -> kernel.Kernel:
    if catalog.ALL[cls].family == "wmma":
        case = kernel.Case("hw_" + cls, [[]] * 2, wmma=cls, iters=2)
    else:
        case = kernel.Case("hw_" + cls, [[cls]] * 2, iters=2)
    return kernel.build("hw_probe", [case])


@paths.serialized_gpu
def probe(cls: str, timeout: int = 40) -> str:
    from . import target
    target.require_current()
    name = "hw_probe"
    d = os.path.join(paths.WORK, "hwcheck")
    try:
        co = capture.assemble(build(cls), d)
        r = subprocess.run([capture.runner(), co, name, "4", "1"], capture_output=True, text=True,
                           timeout=timeout, env=dict(os.environ, HSA_COREDUMP_PATTERN="/dev/null"))
    except subprocess.TimeoutExpired:
        return "timeout"
    except Exception as e:  # assembler / runner build problems
        return "error: " + str(e)[:200]
    if r.returncode == 0:
        return "ok"
    return "illegal" if "ILLEGAL_INSTRUCTION" in r.stderr else "error: rc={} {}".format(
        r.returncode, r.stderr.strip()[-200:])


def load(own: bool = False) -> dict:
    """Verdicts of the current results dir, else the bundled ones (readers);
    own=True: only the current results dir (what this run has measured)."""
    for p in (HW,) if own else (HW, os.path.join(paths.BUNDLED, "wmma_hw.json")):
        if os.path.exists(p):
            with open(p) as f:
                return json.load(f)
    return {}


def main(argv):
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return
    if "--force" in argv:
        paths.guard_overwrite("hwcheck", load(own=True))
    done = {} if "--force" in argv else load(own=True)
    for n in classes():
        if n in done:
            continue
        done[n] = probe(n)
        print("  {:48s} {}".format(n, done[n]), flush=True)
        os.makedirs(os.path.dirname(HW), exist_ok=True)
        paths.save_measurements(HW, done)
    bad = {n: v for n, v in done.items() if v != "ok"}
    print("{} classes, {} ok, not executable: {}".format(len(done), len(done) - len(bad), sorted(bad)))


if __name__ == "__main__":
    main(sys.argv[1:])
