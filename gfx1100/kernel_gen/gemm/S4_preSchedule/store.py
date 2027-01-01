"""Freeze the core prefix and construct a legal writeback reference."""
from asm_opt.terminal_store import pre_schedule, region


def prepare(source, *, reserved=(), exclusive_output=False):
    stream = region(source, reserved, exclusive_output=exclusive_output)
    return stream, pre_schedule(stream)
