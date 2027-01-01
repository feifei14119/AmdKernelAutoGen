"""A bounded, hardware-confirmed first pass before ordinary search."""
from itertools import chain, islice
from ..depctr import DRAIN
from time import monotonic

from gpu_sim.fast.reservation import replay
from ..micro.tiered import proposal_model
from ..core import digest, require
from ..reorder import edit as permute
from .periodic import BRIDGE_STYLES, STYLES, arrange, calendar
from ..micro.screening import trusted


def _layouts(space, stats, timing):
    """Generate from each full traversal, including strict soft chains."""
    model = proposal_model(space)
    for index, path in enumerate(space.paths):
        ids, ops, _ = path
        if len(ids) != len(set(ids)):
            stats["rejected"].append("repeated position in single traversal")
            continue
        cal = calendar(*path, timing)
        baseline = replay((ops[i] for i in ids), path[2], model=model)
        stats["periodic"]["paths"].append(dict(path=index, baseline=baseline, **cal.report))
        for style in STYLES:
            order = arrange(space.domain, path, cal, style)
            yield style, order
            if any(order[i] not in ops for i in ids):
                continue
            # Re-solve once with this order's own back-edge scoreboard.
            yield style + "_warm", arrange(space.domain, path, cal, style, warm=order)
        for style in ("pressure", "calendar"):
            yield style + "_strict", arrange(space.domain, path, cal, style, strict=True)


def _estimate(space, row):
    if space.launch_waves > space.model["simds_per_wgp"] or not trusted(row):
        return float("inf")
    return row["prediction"]


def _select(space, pool, limit, stats):
    """Rank by steady evidence and diversify by actual emitted traffic."""
    selected = []
    shapes, edits = set(), set()
    sources = {digest(space.program.source)}
    while pool and len(selected) < limit:
        def rank(item):
            row, shape, source = item
            action = row["action"]
            return (action["edit"] in edits, shape in shapes,
                    _estimate(space, row), action["displacement"])
        item = min(pool, key=rank)
        pool.remove(item)
        row, shape, source = item
        if source in sources:
            stats["duplicate"] += 1
            continue
        try:
            space.prove(row)
        except ValueError as exc:
            stats["rejected"].append(str(exc))
            continue
        selected.append(row)
        shapes.add(shape)
        edits.add(row["action"]["edit"])
        sources.add(source)
    return selected


def prepare(space, n, fast):
    start = monotonic()
    timing = getattr(space, "timing", None)
    log = dict(timing=timing.digest if timing else None, paths=[], requested=n,
               steps=space.periods, selected=[])
    stats = dict(fast=0, duplicate=0, rejected=[], periodic=log)
    feedback = getattr(space, "trace_feedback", None)
    if feedback:
        stats["trace"] = dict(receipt=feedback["receipt"], proposed=0, selected=0)
    pool = []
    seen = {tuple(space.ids)}

    def score(family, order, style, edit="permutation"):
        stats["fast"] += 1
        try:
            row = space.spec(family, order, space.base["id"])
            if family in space.controls:
                child = space.controls[family][0]
                code = child.code
                source = digest(child.source)
            else:
                code = [space.program.code[j] for j in order]
                source = digest(space.program.render(order, flat=True))
            shape = digest([x.op for x in code])
            action = dict(mechanism="periodic", strategy=style, shape=shape, edit=edit,
                          displacement=sum(abs(i - j) for i, j in enumerate(order)),
                          permutation=digest([space.symbol, order, None]))
            pool.append((dict(row, action=action, origin="periodic"), shape, source))
        except ValueError as exc:
            stats["rejected"].append(str(exc))

    def layouts():
        yield from _layouts(space, stats, timing)
        if len(pool) < n:
            # Equal service and slack can tie every ready choice. Sample
            # incomparable pairs instead of timing duplicate binaries.
            for _, actions in islice(space.domain.inversions(strict=False), 2 * n):
                yield "inversion", permute(len(space.ids), actions, "L2", [])[0]

    for style, order in layouts():
        if stats["fast"] >= fast:
            break
        if tuple(order) in seen:
            stats["duplicate"] += 1
            continue
        seen.add(tuple(order))
        if any(order[i] not in ops for ids, ops, _ in space.paths for i in ids):
            stats["rejected"].append("incomplete dynamic coverage")
            continue
        if not space.domain.accepts(order):
            stats["rejected"].append("outside permutation domain")
            continue
        score("periodic_" + style, order, style)

    def controls(generate, order, style, edit, cap):
        try:
            for tag in islice(generate(order), min(cap, fast - stats["fast"])):
                score(tag, order, style, edit)
        except ValueError as exc:
            stats["rejected"].append(str(exc))

    if space.cfg["wait_level"] >= 2:
        # The producer re-proves the permutation before any control edit.
        # Keep the original parent too. A costly full drain can make the
        # best in-region permutation look unpromising in isolation.
        parents = [("original", space.ids)]
        if pool:
            row = min((r for r, _, _ in pool), key=lambda r: _estimate(space, r))
            parents.append((row["action"]["strategy"], row["order"]))
        for style, order in parents:
            if space.transforms is not None:
                controls(space.periodic_controls, order, style, "bridge", 2 * len(BRIDGE_STYLES))
            for generate in (space.retimed, space.ladders, space.partial, space.partial_vm):
                controls(generate, order, style, "wait", 1)
        # Test partial VALU release together with staged LDS consumption
        # before ranking. Full-drain parents can hide a profitable schedule.
        if (space.cfg.get("release_share", 0) and space.transforms is not None and
                space.has_exits and stats["fast"] < fast):
            def releases(order):
                for parent in chain(("asm",), islice(space.ladders(order), 3), space.anchors(order)):
                    try:
                        yield from space.witnessed(order, parent)
                    except ValueError as exc:
                        stats["rejected"].append(str(exc))

            begin = len(pool)
            controls(releases, space.ids, "causal_release", "partial_release", 24)
            # Keep one low-drain alternative alongside the simulator's picks.
            # All edits are confined to the loop, so outside waits are constant.
            if len(pool) > begin:
                def drain_rank(item):
                    row = item[0]
                    child = space.controls[row["family"]][0]
                    return sum(x.text == DRAIN for x in child.code), _estimate(space, row)

                best = min(pool[begin:], key=drain_rank)[0]
                best["action"]["edit"] = "minimum_drains"
    stats.update(pool=len(pool), candidate_scores=stats["fast"])
    stats["model_scope"] = dict(
        waves=space.launch_waves,
        shared_simd_proxy=space.launch_waves > space.model["simds_per_wgp"],
        heuristic=len(pool), converged=sum(r["prediction"] is not None for r, _, _ in pool),
        promotion=0,
    )
    selected = _select(space, pool, n, stats)
    log["selected"] = [r["id"] for r in selected]
    stats["seconds"] = monotonic() - start
    return selected, stats


def review(rounds, cfg):
    """Reconcile seed receipts with individually confirmed, distinct binaries."""
    from ..online import cycles

    seeds = cfg.get("periodic_seeds", 0)
    result = []
    if not seeds:
        return result
    seen = set()
    for rec in rounds:
        s, stats = rec["symbol"], rec["stats"]
        log = stats.get("periodic")
        if rec["round"]:
            require(log is None and s in seen, "missing or late periodic pass")
            continue
        require(log and s not in seen, "duplicate or absent periodic pass")
        seen.add(s)
        rows = rec["rows"]
        ids = [r["id"] for r in rows]
        selected = log["selected"]
        require(ids == log["measured"] and len(ids) == len(set(ids))
                and len(set(selected)) == len(selected) <= log["requested"] <= seeds
                and set(ids) <= set(selected)
                and len(selected) == len(ids) + stats["binary_duplicates"]
                and len({r["plain_sha256"] for r in [rec["base"], *rows]}) == 1 + len(rows)
                and all(r["origin"] == "periodic" and r["confirmed"] and r["confirm"]
                        and r["cycles"] == cycles(r["confirm"]) for r in rows),
                "invalid periodic measurements")
        best = min((r["cycles"] for r in rows), default=None)
        targets = {p["target_ii"] for p in log["paths"]}
        target = targets.pop() if len(targets) == 1 else None
        result.append(dict(symbol=s, pool=stats["pool"], selected=len(selected),
                           measured=len(rows), baseline=cycles(rec["asm_confirm"]) / log["steps"],
                           best=best / log["steps"] if best else None, target=target,
                           advanced=sum(bool(r.get("advance")) for r in rows)))
    return result
