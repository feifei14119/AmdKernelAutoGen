"""Conservative scope hypothesis for the read admission experiment only."""


def exposed(p, code, waves):
    # Full workgroup service plus a return tail. Only already supplied matrix
    # service can cover the queue. No speculative overlap with scalar instructions.
    debt = 0
    for inst in code:
        if inst.unit == "lds_read":
            op = "read" + str(inst.width)
            debt = max(debt, p["completion"][op]) + waves * p["lds_service"][op][1]
        elif inst.unit == "matrix":
            debt = max(0, debt - p["matrix"][inst.op])
        elif inst.unit == "wait" and ("lgkmcnt", 0) in inst.wait and debt:
            return True
    return debt > 0
