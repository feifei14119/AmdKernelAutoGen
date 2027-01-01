"""Check the linked parent and trial up to and including the final matrix op."""

import re
import subprocess

from asm_opt.core import digest, require
from asm_opt.frontend import parse
from asm_opt_plugin.measure_core import LLVM


def _prefix(dump, count):
    # Compare actual encoding including literal words, branch displacements
    # and alignment padding. Disassembler aliases need not match source names.
    words = []
    stop = None
    pc = None
    for line in dump.splitlines():
        m = re.fullmatch(r"\s*(\S+).*?//\s*([0-9A-Fa-f]+):\s*((?:[0-9A-Fa-f]{8}\s*)+)(?:<.*>)?", line)
        if not m:
            continue
        address = int(m[2], 16)
        require(pc is None or pc == address, "non-contiguous linked instructions")
        data = m[3].split()
        words.extend(int(x, 16) for x in data)
        pc = address + 4 * len(data)
        if m[1].startswith("v_wmma_"):
            count -= 1
            stop = len(words)
        if m[1] == "s_endpgm":
            require(stop and count == 0, "linked matrix work differs from frozen source")
            return words[:stop]
    raise ValueError("missing linked end of program")


def verify_binary(parent_co, trial_co, source):
    """Both objects are the single-entry, uninstrumented builds of this job."""
    count = sum(x.kind == "wmma" for x in parse(source).code)

    def read(path):
        dump = subprocess.check_output(
            [LLVM / "llvm-objdump", "--mcpu=gfx1100", "-d", path], text=True)
        return _prefix(dump, count)

    original = read(parent_co)
    require(read(trial_co) == original, "writeback changed linked compute prefix")
    return digest(original)
