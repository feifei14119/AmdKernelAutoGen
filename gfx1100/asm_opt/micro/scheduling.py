"""Ready-list beam search over the union of homologous windows' constraints."""

from collections import defaultdict
from random import Random
from gpu_sim import create_state
from gpu_sim.isa import decode, encoded_size

from ..core import require
from ..isa import resource, LDS_READ, MATRIX
from ..ready import beam_paths, random_order
from .profile import Profile
from .proof import SCALAR


def windows(p, graph, allowed, generic=False):
    allowed = set(allowed)
    groups = defaultdict(list)
    for a, b in zip(graph["blocks"], graph["blocks"][1:]):
        start = a
        for i in range(a, b + 1):
            if i < b and i in allowed:
                x = p.code[i]
                if generic and not x.fixed or not generic and resource(x):
                    continue
            if i - start >= 2:
                w = list(range(start, i))
                key = tuple(p.code[j].op for j in w)
                # Avoid conflating unrelated scalar blocks in unannotated code.
                if generic or len(set(key)) > 1:
                    groups[(start if generic else None, key)].append(w)
            start = i + 1
    return list(groups.values())


def predecessors(p, graph, ws, *, free_matrix=False, free_reads=False):
    n = len(ws[0])
    need = [0] * n
    for w in ws:
        require(len(w) == n and w == list(range(w[0], w[0] + n)), "bad scheduling window")
        for e in graph["edges"]:
            if not e.distance and w[0] <= e.src <= w[-1] and w[0] <= e.dst <= w[-1]:
                if (
                    free_reads
                    and e.origin == "isa"
                    and e.kind == "Memory"
                    and p.code[e.src].op in LDS_READ
                    and p.code[e.dst].op in LDS_READ
                ):
                    # Proposal only. certify must still prove disjointness and drain.
                    continue
                need[e.dst - w[0]] |= 1 << (e.src - w[0])
        last = {}
        for j, i in enumerate(w):
            x = p.code[i]
            # Keep request, matrix and SCC chain order. The separately proven
            # rules can also permute independent reads and accumulator blocks.
            group = (
                "memory"
                if x.memory
                else (
                    "scalar"
                    if x.op in SCALAR
                    else "matrix" if x.op in MATRIX and not free_matrix else None
                )
            )
            if group == "memory" and free_reads:
                # Keep every non-read request on the same side of all DS loads.
                for k in range(j):
                    prev = p.code[w[k]]
                    if prev.memory and not (prev.op in LDS_READ and x.op in LDS_READ):
                        need[j] |= 1 << k
                continue
            if group:
                if group in last:
                    need[j] |= 1 << last[group]
                last[group] = j
    return need


def beam(p, graph, ws, profile, width, random_count, seed):
    w = ws[0]
    need = predecessors(p, graph, ws)
    rng = Random(seed)
    start = max(a for a in graph["blocks"] if a <= w[0])
    init = None
    code = None
    if profile.device is not None:
        try:
            code = [decode(p.code[i].text, dep_mode=p.code[i].dep_mode) for i in w]
            prefix = [decode(x.text, dep_mode=x.dep_mode) for x in p.code[start : w[0]]]
            pc = sum(encoded_size(x.text) for x in p.code[:start])
            init = create_state(
                profile.device,
                **profile.launch,
                pc=pc,
                detail=False,
                mixed_compute=any(x.unit in ("matrix", "vector", "trans") for x in prefix + code)
            )
            for inst in prefix:
                init.step(inst)
            paths = list(beam_paths(need, code, init, width, rng, {}, defaultdict(int)))
        except (ValueError, KeyError):
            init = None
    if init is None:
        paths = beam_paths(need, None, None, width, rng, {}, defaultdict(int))
    for seq, _ in paths:
        yield "model_beam" if init else "unscored_beam", seq
    for _ in range(random_count):
        yield "random_dag", random_order(need, rng)


def proposals(p, graph, domain, profile, config):
    cfg = config["scheduler"]
    groups = domain["mixed"]
    streams = [
        beam(p, graph, ws, profile, cfg["beam_width"], cfg["random_paths"], config["seed"] + i)
        for i, ws in enumerate(groups)
    ]
    options = [[] for _ in groups]
    # Round robin between blocks, including on a small proposal budget.
    for _ in range(cfg["beam_width"] + cfg["random_paths"]):
        for idx, (ws, stream) in enumerate(zip(groups, streams)):
            item = next(stream, None)
            if item:
                family, seq = item
                actions = [
                    dict(op="schedule_region", region=w, order=[w[j] for j in seq]) for w in ws
                ]
                if list(seq) != list(range(len(seq))):
                    options[idx].append(actions)
                    yield family, actions
    options = [x for x in options if x]
    if len(options) > 1:
        rng = Random(config["seed"])
        for _ in range(cfg["random_paths"]):
            sample = rng.sample(options, rng.randint(2, min(5, len(options))))
            yield "joint_dag", [act for group in sample for act in rng.choice(group)]


def clock_proposals(p, graph, mixed, device, cache, seed, *, width=4, random_paths=4):
    """Seed windows in sclk using the device snapshot. Final scoring needs the full WGP."""
    if not device:
        return
    require(
        type(width) is int and width > 0 and type(random_paths) is int and random_paths >= 0,
        "invalid proposal budget",
    )
    profile = Profile(device=device, cache=cache)
    cfg = dict(seed=seed, scheduler=dict(beam_width=width, random_paths=random_paths))
    yield from proposals(p, graph, dict(mixed=mixed), profile, cfg)


def interleaved_windows(p, positions):
    """Find actual LDS/WMMA mixes in contiguous dynamic runs, ignoring proposal names."""
    runs = []
    block = []
    for i in [*positions, None]:
        kind = resource(p.code[i]) if i is not None else None
        if kind in ("ds:R", "ds:W", "matrix"):
            block.append("D" if kind == "ds:R" else "W" if kind == "ds:W" else "M")
            continue
        if sum((a == "M") != (b == "M") for a, b in zip(block, block[1:])) >= 2:
            runs.append("".join(block))
        block = []
    return runs
