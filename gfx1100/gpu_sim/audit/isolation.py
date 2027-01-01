"""Offline split audit. Probe descriptors only, never used as model parameters."""

from collections import Counter
from hw_prob.gpu_sim_prob import traffic
from ..isa import decode
from ..profile import check, digest

PANELS = "levels depth share roof stores duplex joint transfer_mix confirm".split()


def structure(lines):
    """Coarse register-dependence fingerprint. Not a legality or alias proof."""
    code = [decode(line) for line in lines]
    check(code, "empty probe")
    # Collapse identical loop-body repetitions before comparing register roles.
    for step in range(1, len(code)):
        if len(code) % step == 0 and lines == lines[:step] * (len(code) // step):
            code = code[:step]
            break
    # Each register is described by its readers and writers, including uses
    # before its first write. This retains fan-out, WAR and loop-carried uses.
    roles = {}
    nodes = []
    for i, inst in enumerate(code):
        nodes.append((inst.unit, inst.op, inst.width, inst.wait))
        for role, regs in (("read", inst.read), ("write", inst.write)):
            for reg in regs:
                roles.setdefault(reg, []).append((i, role))
    graph = digest([nodes, sorted((reg[0], uses) for reg, uses in roles.items())])
    family = digest(sorted({x.unit for x in code}))
    return graph, family


def inventory():
    rows = []
    for panel in PANELS:
        for c in traffic.cases(panel):
            body = traffic.body(c)
            graph, family = structure(body)
            rows.append(dict(panel=panel, split=c["split"], body=digest(body),
                             config=digest({k:v for k,v in c.items() if k != "split"}),
                             graph=graph, family=family))
    return rows


def audit(rows):
    check(all(r["split"] in ("train", "holdout") for r in rows), "bad split")
    train = [r for r in rows if r["split"] == "train"]
    test = [r for r in rows if r["split"] == "holdout"]
    check(train and test, "empty split")
    counts = {}
    for key in ("config", "body", "graph", "family"):
        seen = {r[key] for r in train}
        duplicate = Counter(r["panel"] for r in test if r[key] in seen)
        counts[key] = dict(overlap=sum(duplicate.values()), by_panel=dict(duplicate))
    check(not counts["config"]["overlap"], "same configuration in training and holdout")
    return dict(train=len(train), holdout=len(test), manifest=digest(rows), overlap=counts,
                unseen_operators="unknown")


if __name__ == "__main__":
    import json
    print(json.dumps(audit(inventory()), indent=2))
