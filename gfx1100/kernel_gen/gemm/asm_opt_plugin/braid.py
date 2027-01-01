"""Only typed conservative counter/VA guards may be re-proved."""

from .anchors import DrainGuard
from .fragments import CounterGuard


def constraints(p, edges):
    for e in edges:
        if (
            e.origin == "gemm"
            and e.kind == "Semantic"
            and e.distance == 0
            and e.src < e.dst
        ):
            pair = p.code[e.src], p.code[e.dst]
            if type(e) is DrainGuard and any(x.op == "s_waitcnt_depctr" for x in pair):
                continue
            if type(e) is CounterGuard and any(x.op == "s_waitcnt" for x in pair):
                continue
        yield e
