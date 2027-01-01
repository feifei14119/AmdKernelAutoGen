"""Experimental ATT recurrence for matrix bursts separated by memory traffic.

Applies to measured single-wave loops with explicit fences. Model issue spacing,
never execution time. Unmodelled loop edges retain the legacy delay.
"""

import re


def burst(seq, norm):
    units = [norm(x) for x in seq]
    if not units or units[0]["unit"] != "wmma":
        return None
    names = [a["unit"] for a in units]
    if not {"branch", "wmma"} <= set(names) or not (
        {"seq"} <= set(names) and {"vmem", "lds"} & set(names) or "waitalu" in names
    ):
        return None
    if any(
        x not in ("wmma", "branch", "seq", "salu", "smem", "lds", "vmem", "valu", "waitalu")
        for x in names
    ):
        return None
    if len({a["cls"] for a in units if a["unit"] == "wmma"}) != 1:
        return None
    return units


def refine(seq, norm, times, why):
    if not seq or None in times:
        return
    ops = burst(seq, norm)
    if not ops:
        return
    w = ops[0]["cls"]
    # Empirical gaps across memory boundaries differ from bare queue service.
    interval = (18 if "iu4" in w else 17) - int(w.endswith("__c0"))
    service = (17 if "iu4" in w else 34) - int(w.endswith("__c0"))
    old = times.copy()
    drain = resume = -1000
    last_mem = ""
    words = 0
    last_w = -1000
    # Long vector tails after LDS traffic can carry pressure into the next iteration.
    tail = 0
    carry = 0
    queue = []
    alu_end = -1000
    was_vector = False
    for i, a in enumerate(ops):
        u = a["unit"]
        t = times[i - 1] + 1 if i else old[0]
        if u in ("wmma", "valu"):
            tail += 1
            queue = [v for v in queue if v > t]
            if len(queue) >= 8:
                t = max(t, queue[-8])
                queue = [v for v in queue if v > t]
        if u == "wmma":
            t = max(t, resume)
            drain = max(t, drain) + service + int(drain < t or was_vector)
            resume = -1000
            last_w = t
            last_mem = ""
        elif u in ("lds", "vmem"):
            if carry and u == "lds":
                drain += carry
            carry = 0
            tail = 0
            queue = []
            alu_end = -1000
            if last_mem != u:
                words = 0
                if last_mem:
                    t = max(t, resume + 1)
            t = max(t, drain)
            last_mem = u
            cls = a["cls"]
            if not cls or cls == "raw":
                x = seq[i]
                text = x.get("text", "") if isinstance(x, dict) else x.lstrip("!")
                cls = text.partition(" ")[0].replace("write", "store")
            if "store" in cls:
                width = re.search(r"b(32|64|128)", cls)
                words += int(width[1]) // 32 if width else 1
            penalty = words - (17 if words >= 12 else 0)
            resume = t + 7 + penalty + int("atomic" in cls or "permute" in cls or "add_" in cls)
        elif u == "valu":
            t = max(t, resume)
            resume = -1000
            drain = max(drain, t) + (4 if a["sub"] == "trans" else 1)
            last_mem = ""
        elif u == "waitalu":
            t = max(t, drain)
            drain = resume = -1000
        elif u in ("seq", "branch"):
            if u == "branch":
                addr = (
                    seq[i + 1].get("addr")
                    if i + 1 < len(seq) and isinstance(seq[i + 1], dict)
                    else 0
                )
                carry = (27 - ((addr or 0) % 64) // 32) if tail >= 20 else 0
                tail = 0
            t = times[i - 1] + max(1, old[i] - old[i - 1])
            queue = []
            alu_end = -1000
            drain = resume = last_w = -1000
            last_mem = ""
        elif u == "smem" and t - last_w > 1 and not last_mem:
            t = max(t, last_w + 9)
        if u in ("wmma", "valu"):
            w = u == "wmma"
            alu_end = max(alu_end + int(w and was_vector), t + 7 + int(w)) + (interval if w else 1)
            queue.append(alu_end)
        was_vector = u == "valu"
        times[i] = t
        why[i] = "experimental matrix/memory issue gap" if i and t > times[i - 1] + 1 else ""
