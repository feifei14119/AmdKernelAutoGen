"""Optional gfx11 counter hypotheses from decoded text, without a decoder patch.

Only cover explicit wait notation and common request classes. We cannot see
completion order or the actual in-flight set. Never use this as a wait proof.
"""
from collections import defaultdict
import re

_LIMIT = re.compile(r"\b(vm|lgkm)cnt\((0x[0-9a-f]+|\d+)\)")
_VDST = re.compile(r"\bdepctr_va_vdst\((0x[0-9a-f]+|\d+)\)")
_VS = re.compile(r"null,\s*(0x[0-9a-f]+|\d+)$")


def _wait(op, args):
    if op == "s_waitcnt":
        if args in ("0", "0x0"):
            return {"vm": 0, "lgkm": 0}
        return {kind: int(n, 0) for kind, n in _LIMIT.findall(args)}
    if op == "s_waitcnt_vscnt" and (match := _VS.fullmatch(args)):
        return {"vs": int(match[1], 0)}
    if op == "s_waitcnt_depctr" and (match := _VDST.search(args)):
        return {"va_vdst": int(match[1], 0)}
    return {}


def _request(op, args):
    if op.startswith(("global_load_", "buffer_load_", "scratch_load_")):
        return "vm", "vector_load"
    if op.startswith(("global_store_", "buffer_store_", "scratch_store_")):
        return "vs", "vector_store"
    if op.startswith(("ds_load_", "ds_store_", "ds_read", "ds_write")):
        return "lgkm", "ds"
    if op.startswith(("s_load_", "s_buffer_load_")):
        return "lgkm", "scalar"
    if op.startswith("v_") and re.match(r"v(?:\d|\[)", args):
        return "va_vdst", "vector_destination"
    return None


def counter_edges(nodes):
    pending = defaultdict(list)
    for i, (event, _, _) in enumerate(nodes):
        tokens = event["text"].strip().split(None, 1)
        if not tokens:
            pending.clear()
            continue
        op, args = tokens[0], tokens[1] if len(tokens) > 1 else ""
        if op.startswith("s_waitcnt"):
            limits = _wait(op, args)
            if not limits:
                # An opaque wait may already have drained an earlier request.
                pending.clear()
            for kind, limit in limits.items():
                queue = pending[kind]
                if len(queue) <= limit:
                    continue
                if limit and len({family for _, family in queue}) > 1:
                    # No FIFO assumption across mixed returning paths.
                    queue.clear()
                    continue
                ready = len(queue) - limit
                # A partial wait suggests a FIFO boundary. Full drains leave
                # all callers as alternatives, including mixed request types.
                for src, _ in queue[ready - 1:ready] if limit else queue:
                    yield src, i, "counter_" + kind
                del queue[:ready]
        elif request := _request(op, args):
            kind, family = request
            pending[kind].append((i, family))
        elif op.startswith(("flat_", "image_", "buffer_", "tbuffer_", "global_",
                            "scratch_", "ds_", "s_buffer_", "s_sendmsg")):
            # Unsupported operations can change the count and FIFO boundary.
            pending.clear()
