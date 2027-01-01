"""Public CPU checks of straight-line gfx1100 schedules. No hardware inference.

The worker imports the candidate. validate() only needs this trusted generator,
the raw observations and the Python standard library.
"""
from itertools import permutations, product
import json
import math
from pathlib import Path
import sys


def _cases():
    # A register conflict is the only change across the four controls.
    for hazard, waves in product(("RAW", "WAR", "WAW", "independent"), (1, 2, 4)):
        yield dict(hazard=hazard, waves=waves, cache="GL2")
    # Sweep adjacent run lengths in a small, fully enumerable window. Glossing
    # over chain depth or cache state can hide an issue-order reversal.
    for length, chains, cache in product(range(2, 13), (1, 2), ("GL0", "GL2", "DRAM")):
        yield dict(length=length, chains=chains, cache=cache, waves=1)


def _fragment(case, offset):
    if "hazard" in case:
        dst, a, b = {"RAW": (20, 4, 8), "WAR": (8, 32, 36), "WAW": (4, 32, 36),
                     "independent": (20, 32, 36)}[case["hazard"]]
        return [f"v_mov_b32 v{offset+4}, v{offset+8}", f"v_mov_b32 v{offset+12}, v{offset+16}",
                f"v_add_f32 v{offset+dst}, v{offset+a}, v{offset+b}", "s_mov_b32 s0, s5"]
    def block(start):
        return f"v[{offset+start}:{offset+start+7}]"
    code = []
    for i in range(case["length"]):
        acc = block(16 + 8 * (i % case["chains"]))
        code.append(f"v_wmma_f32_16x16x16_f16 {acc}, {block(0)}, {block(8)}, {acc}")
    return code + [f"global_load_b32 v{offset+60}, v{offset+75}, s[4:5]"]


def _variants(case):
    n = len(_fragment(case, 0))
    ids = list(range(n))
    # Move independent instructions only. The offset preserves VGPR banks.
    moved = [3, 1, 0, 2] if "hazard" in case else [n-1, *ids[:-1]]
    for order, offset in ((ids, 0), (ids, 64), (moved, 0)):
        lines = _fragment(case, offset)
        yield dict(ids=order, lines=[lines[i] for i in order])


def _oracle(case):
    # Independent enumeration. No simulator scores, historical schedules or
    # timing evidence enter the expected legality or candidate counts.
    if "hazard" in case:
        h = case["hazard"]
        edges = set() if h == "independent" else {(0, 2, h)}
        return edges, {p for p in permutations(range(4)) if not edges or p.index(0) < p.index(2)}
    n, step = case["length"], case["chains"]
    edges = {(i, i+1, "Matrix") for i in range(n-1)}
    edges.update((i, i+step, kind) for i in range(n-step) for kind in ("RAW", "WAR", "WAW"))
    return edges, {(*range(k), n, *range(k, n)) for k in range(n+1)}


def _measure(case, variant, profile):
    from asm_opt import schedule
    from gpu_sim import create_state
    from gpu_sim.isa import decode

    lines = variant["lines"]
    # One outstanding load, explicit contiguous byte addresses; no access
    # crosses another request or a consumer in this open fragment.
    addresses = {str(i): list(range(0, 128, 4)) for i, line in enumerate(lines)
                 if line.startswith("global_load")}
    launch = dict(cache=case["cache"], waves=case["waves"])
    result = schedule(lines, **launch, profile=profile, addresses=addresses,
                      algorithm="exhaustive", objective="elapsed")
    rows = []
    for ranked in result["ranked"]:
        state = create_state(profile, **launch, mixed_compute=True, detail=False)
        for i in ranked["order"]:
            state.step(decode(lines[i]), addresses=addresses.get(str(i)))
        replay = state.finish(iterations=1)
        rows.append(dict(order=list(ranked["order"]), score=ranked["score"],
                         coverage=ranked["coverage"], warnings=ranked["warnings"],
                         replay=replay["elapsed_sclk"], replay_coverage=replay["coverage"],
                         replay_warnings=replay["warnings"]))
    return dict(input=variant, edges=result["scope"]["edges"], complete=result["complete"],
                evaluated=result["stats"]["evaluated"], rejected=result["rejected"],
                rows=rows, model=result["model"], profile=result["profile"])


def run(root, out):
    sys.path.insert(0, str(root.resolve() / "gfx1100"))
    from asm_opt.analysis import cfg
    from asm_opt.frontend import parse
    from gpu_sim.profile import load

    profile = load()
    controls = []
    for label in (".Lstart", ".Lalternative"):
        text = f"{label}:\nv_mov_b32 v4, v8\ns_cbranch_scc0 {label}\ns_endpgm"
        successors, blocks = cfg(parse(text))
        controls.append(dict(source=text, successors=[successors[i] for i in range(3)], blocks=blocks))
    cases = []
    for case in _cases():
        cases.append(dict(case=case, observations=[_measure(case, v, profile) for v in _variants(case)]))
    out.mkdir(parents=True, exist_ok=True)
    with (out / "metamorphic.json").open("x") as stream:
        json.dump(dict(controls=controls, cases=cases, objective="elapsed_sclk",
                       hardware="unmeasured"), stream, allow_nan=False)
    validate(out)


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _check(case, variant, observation):
    edges, legal = _oracle(case)
    ids = variant["ids"]
    _require(observation["input"] == variant, "ISA or permutation changed")
    _require(observation["complete"] is True and observation["rejected"] == []
             and observation["evaluated"] == len(legal), "incomplete search")

    def identity(i):
        _require(type(i) is int and 0 <= i < len(ids), "invalid instruction index")
        return ids[i]

    graph = {}
    for edge in observation["edges"]:
        _require(edge["distance"] == 0, "unexpected backedge")
        key = identity(edge["src"]), identity(edge["dst"]), edge["kind"]
        reasons = graph.setdefault(key, set())
        _require(edge["reason"] not in reasons, "duplicate dependency")
        reasons.add(edge["reason"])
    _require(graph.keys() == edges, "dependency mismatch")
    for (src, _, kind), reasons in graph.items():
        if kind != "Matrix":
            if "hazard" in case:
                registers = [8 if kind == "WAR" else 4]
            else:
                start = 16 + 8 * (src % case["chains"])
                registers = range(start, start+8)
            offset = 64 if variant["lines"] == _fragment(case, 64) else 0
            _require(reasons == {f"v{offset+i}" for i in registers}, "dependency operand drift")
    mapping = {}
    last = 0
    for row in observation["rows"]:
        key = tuple(identity(i) for i in row["order"])
        score = row["score"]
        _require(key in legal and key not in mapping, "duplicate or illegal schedule")
        _require(type(score) in (int, float) and math.isfinite(score) and score > 0
                 and score >= last and score == row["replay"],
                 "uncovered, misranked or inconsistent simulator replay")
        # Working-set projections are diagnostic only. Do not silently count
        # them as modeled, or drop their warnings when comparing permutations.
        diagnostic = "length" in case and case["cache"] != "GL0"
        _require(row["coverage"] == row["replay_coverage"] == ("partial" if diagnostic else "modeled")
                 and row["warnings"] == row["replay_warnings"] and isinstance(row["warnings"], list)
                 and bool(row["warnings"]) == diagnostic, "inconsistent model coverage")
        mapping[key] = score, row["coverage"], row["warnings"]
        last = score
    _require(mapping.keys() == legal, "missing legal permutations")
    return mapping


def validate(out):
    """Rebuild expectations in the trusted process. Do not import the candidate."""
    try:
        data = json.loads((Path(out) / "metamorphic.json").read_text())
        _require(data["hardware"] == "unmeasured"
                 and data["objective"] == "elapsed_sclk", "invalid probe metadata")
        for label, row in zip((".Lstart", ".Lalternative"), data["controls"], strict=True):
            _require(row == dict(source=f"{label}:\nv_mov_b32 v4, v8\ns_cbranch_scc0 {label}\ns_endpgm",
                                 successors=[[1], [0, 2], []], blocks=[0, 2, 3]), "label changed CFG")
        models = set()
        for case, group in zip(_cases(), data["cases"], strict=True):
            _require(group["case"] == case, "wrong counterexample")
            baseline = None
            for variant, observation in zip(_variants(case), group["observations"], strict=True):
                pair = (observation["model"], observation["profile"])
                _require(all(isinstance(x, str) and len(x) == 64 for x in pair), "missing model ID")
                models.add(pair)
                try:
                    scores = _check(case, variant, observation)
                    _require(baseline is None or baseline == scores, "score or tie drift")
                    baseline = scores
                except ValueError as error:
                    raise ValueError(f"{case}, ids={variant['ids']}: {error}") from error
        _require(len(models) == 1, "model changed during replay")
    except (OSError, TypeError, KeyError, IndexError, OverflowError) as error:
        raise ValueError(f"invalid metamorphic report: {error}") from error


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
