"""Choose a workgroup scan for an already selected product geometry."""

from gemm_memory import global_paths


def traffic(ir, problem, hw, m_fast):
    # global_paths returns a whole TileK's demand, including repeated waves.
    # Account for each side once, irrespective of fragment partitioning.
    path = global_paths(dict(ir, m_fast=m_fast), problem, hw)
    levels = {}
    seen = set()
    for step in ir["phases"]["coreloop"]:
        if step["op"] != "global_load":
            continue
        access = step["access"]
        x = access["operand"]
        if x in seen:
            continue
        seen.add(x)
        for level, amount, bw in path(x, access["scope"], access["width_B"]):
            cycles = amount / bw * hw["clock_MHz"] / 1000 if amount else 0.0
            levels[level] = levels.get(level, 0.0) + cycles
    return levels


def scan(ir, problem, hw, orders):
    options = {axis: traffic(ir, problem, hw, axis == "M") for axis in orders}

    def priority(axis):
        values = options[axis].values()
        return max(values), sum(values), (axis == "M") != ir["m_fast"]

    chosen = min(options, key=priority)
    return chosen == "M", dict(chosen=chosen, services_per_tile=options)
