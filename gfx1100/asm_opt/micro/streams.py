"""Scoped reordering of ordinary VM reads and disjoint LDS requests."""

from functools import lru_cache
import re
from ..analysis import wait_limits
from ..core import require
from ..isa import resource


def _span(token, kind, width):
    if width == 1:
        return re.fullmatch(kind + r"[0-9]+", token) is not None
    match = re.fullmatch(kind + r"\[([0-9]+):([0-9]+)\]", token)
    return bool(match and int(match[2]) - int(match[1]) + 1 == width)


@lru_cache(maxsize=4096)
def stream(x):
    """Only unmodified, explicit-width register tuples on known segments.

    In particular, GLOBAL with LDS redirection is not an ordinary VM read.
    Trust neither a prefix nor the counter alone as an alias proof.
    """
    if not x.memory or resource(x) not in {"global:R", "ds:R", "ds:W"}:
        return None
    fields = x.text.split(maxsplit=1)
    if len(fields) != 2 or fields[0] != x.op:
        return None
    width = int(x.op.rsplit("_b", 1)[1]) // 32
    parts = re.split(r"\s*,\s*", re.sub(r"\s+offset:-?[0-9]+$", "", fields[1]))
    if x.memory == "global:R":
        if x.counter != "vm" or len(parts) != 3 or not _span(parts[0], "v", width):
            return None
        if (_span(parts[1], "v", 1) and _span(parts[2], "s", 2)) or (
            _span(parts[1], "v", 2) and parts[2] == "off"
        ):
            return "vm"
    elif x.counter == "lgkm" and len(parts) == 2:
        addr, data = parts if x.memory == "ds:W" else reversed(parts)
        if _span(addr, "v", 1) and _span(data, "v", width):
            return "lgkm"
    return None


def independent(a, b):
    return (
        a.counter != b.counter
        and {stream(a), stream(b)} == {"vm", "lgkm"}
        and not set(a.writes).intersection(b.writes + b.reads)
        and not set(b.writes).intersection(a.reads)
    )


@lru_cache(maxsize=4096)
def counter_wait(x):
    return tuple(k for k in wait_limits(x) if k in ("vm", "lgkm"))


def stream_order(code, ids, seq):
    """Same-stream read swaps remain a separate all-path proof.

    A new mixed inversion cannot be composed with a same-stream inversion.
    Compare static IDs, including each partial/full wait, not opcode counts.
    """
    counters = ("vm", "lgkm")
    events = {}
    for i in ids:
        x = code[i]
        if x.counter in counters:
            events[i] = (x.counter,)
        elif x.op == "s_waitcnt":
            events[i] = counter_wait(x)

    if not any(j != i and i in events for i, j in zip(ids, seq, strict=True)):
        return None

    def projection(order):
        streams = {k: [] for k in counters}
        prior = {}
        for i in order:
            for k in events.get(i, ()):
                prior[i, k] = len(streams["vm" if k == "lgkm" else "lgkm"])
                streams[k].append(i)
        return streams, prior

    before, counts = projection(ids)
    after, other = projection(seq)
    if counts != other:
        require(before == after, "request or wait order changed within counter")
        return before
    return None
