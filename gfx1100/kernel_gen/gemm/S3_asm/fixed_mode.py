"""Fixed dense/decode only. Keep VA drains while enabling full HW checking."""
from dataclasses import replace

from asm_opt import depctr
from asm_opt.frontend import _expand_program

MODE0 = "s_setreg_imm32_b32 hwreg(26, 0, 2), 0"


def parse(source):
    program = _expand_program(source)
    if (not program.code or program.code[0].text != MODE0 or
            any(ins.op.startswith("s_setreg") for ins in program.code[1:])):
        raise ValueError("fixed kernel requires a single SCHED_MODE=0 entry")
    program.code = [replace(ins, dep_mode=0) for ins in program.code]
    # Retain conservative RAW/WAR/WAW checks even with hardware tracking.
    depctr._analyse(program, None)
    return program


def protect(source):
    # Compute the stronger software waits on an in-memory scheduling draft.
    # Both emitted representations and actual linked instructions use Mode 0.
    if source.count(MODE0) != 1:
        raise ValueError("expected one fixed entry")
    draft = depctr.protect(source.replace(MODE0, depctr.MODE2))
    return draft.replace(depctr.MODE2, MODE0)


def binary(dump, symbol):
    parse(depctr.linked_source(dump, symbol, entry_mode=0))
