"""Reschedule only VA_VDST waits, after certifying a plain instruction order."""

from ..analysis import cfg
from ..bursts import _shared
from ..core import require
from ..depctr import DRAIN, validate, wait_trials
from ..frontend import parse
from ..isa import resource


def legacy_payload(x):
    """Subset of the retiming whitelist for gathering VA readers."""
    return x.op.startswith((
        "v_", "s_add", "s_sub", "s_mul", "s_cmp", "s_mov", "s_lsh", "s_cselect",
    ))


def register_payload(x):
    return resource(x) in {"matrix", "scalar", "vector"}


def variants(p, loops, radius=8, limit=12, *, joins=None):
    """Keep all non-DEPCTR instruction order, branch PCs and loop cuts intact.

    Do not infer completion from distance. Even a partial wait is accepted
    only if the CFG proof succeeds without crediting it as a full drain.
    """
    if p.code[0].dep_mode != 2 or limit <= 0:
        return
    legal = wait_trials(p)
    active, cuts = _shared(loops)
    _, blocks = cfg(p)
    cuts.update(blocks)
    code = p.code
    ids = list(range(len(code)))
    # Preserve clause membership. Never interpose a wait in its payload.
    from gpu_sim.isa import decode

    for i, x in enumerate(code):
        if x.op == "s_clause":
            cuts.update(range(i, i + decode(x.text).width + 1))
    sites = [
        i
        for i in sorted(active)
        if code[i].op == "s_waitcnt_depctr" and code[i].text == DRAIN
    ]
    if not sites:
        return
    emitted = set()

    def candidates():
        if joins is not None:
            # Each interval ends before the next drain. Recheck the union,
            # including the back edge, without changing any threshold.
            moves = []
            for i, targets in joins:
                if i not in sites or not targets:
                    continue
                stop = i
                for k in range(i + 1, max(targets) + 1):
                    if k not in active or k in cuts or not register_payload(code[k]):
                        break
                    stop = k
                j = max((t for t in targets if i < t <= stop), default=i)
                if j > i:
                    moves.append((i, j))
            moves.sort()
            require(all(a[1] < b[0] for a, b in zip(moves, moves[1:])), "overlapping drains")
            for subset in (moves, moves[::2], moves[1::2]):
                if not subset:
                    continue
                order = ids.copy()
                for i, j in subset:
                    order.insert(j, order.pop(i))
                if legal(order, {}):
                    yield order, {}
            return

        # Jointly certify the largest safe threshold for each wait given
        # earlier changes. Smaller limits are monotone strengthenings.
        relaxed = {}
        for i in sites:
            low, high = 0, 15
            while low + 1 < high:
                mid = (low + high) // 2 if legal.has_ordered else 14
                if legal(ids, {**relaxed, i: DRAIN.replace("(0)", f"({mid})")}):
                    low = mid
                else:
                    high = mid if legal.has_ordered else 1
            if low:
                relaxed[i] = DRAIN.replace("(0)", f"({low})")
        if relaxed:
            yield ids, relaxed
            for n in (1, 2):
                trial = {i: DRAIN.replace("(0)", f"({n})") for i in relaxed}
                if legal(ids, trial):
                    yield ids, trial
        singles = []
        for direction in (-1, 1):
            groups = {}
            for i in sites:
                for distance in range(1, radius + 1):
                    j = i + direction * distance
                    if j not in active or max(j, j - direction) in cuts:
                        break
                    x = code[j]
                    if x.op == "s_waitcnt_depctr" or not (
                        legacy_payload(x)
                        or x.op.startswith(("ds_", "global_", "flat_", "s_waitcnt"))
                    ):
                        break
                    order = ids.copy()
                    order.insert(j, order.pop(i))
                    if not legal(order, {}):
                        continue
                    groups.setdefault(distance, []).append((i, j))
                    singles.append(order)
            for distance, moves in groups.items():
                order = ids.copy()
                for i, j in moves:
                    order.insert(j, order.pop(i))
                if legal(order, {}):
                    yield order, {}
        for order in singles:
            yield order, {}

    for order, fixes in candidates():
        key = tuple(order), tuple(fixes.items())
        if key in emitted:
            continue
        emitted.add(key)
        moves = {str(i): order.index(i) for i in sites if order[i] != i}
        # Keep existing replay ordinals, but never emit a movement across
        # an unknown or fixed register operation (notably EXEC changes).
        if any(
            legacy_payload(code[k]) and not register_payload(code[k])
            for key, j in moves.items()
            for k in range(min(int(key), j), max(int(key), j) + 1)
        ):
            continue
        require(
            [j for j in order if j not in sites] == [j for j in ids if j not in sites],
            "payload moved",
        )
        child = parse(p.render(order, fixes, flat=True))
        require(
            child.labels == p.labels and child.boundaries == p.boundaries,
            "control drift",
        )
        require(
            [x.text for x in child.code] == [fixes.get(j, code[j].text) for j in order],
            "wait drift",
        )
        validate(child, mandatory=True)
        tag = "depctr_" + ("limit" if fixes else "shift") + "_" + str(len(emitted))
        if joins is not None:
            tag = "depctr_join_" + str(len(emitted))
        yield (
            tag,
            child,
            dict(
                depctr=dict(moves=moves, limits={str(i): v for i, v in fixes.items()})
            ),
        )
        if len(emitted) >= limit:
            break


def binary_order(order, proof):
    """Map machine instructions back to original IDs, including relocated waits."""
    change = proof.get("depctr", {})
    perm = list(range(len(order)))
    if "merged_order" in change:
        merged = change["merged_order"]
        require(not change["moves"] and not change["limits"] and sorted(merged)==perm,
                "invalid release stream")
        return [order[i] for i in merged], {}
    for i, j in sorted(change.get("moves", {}).items(), key=lambda kv: int(kv[0])):
        i = int(i)
        require(perm[i] == i and 0 <= j < len(order), "overlapping wait moves")
        perm.insert(j, perm.pop(i))
    return [order[i] for i in perm], {
        order[int(i)]: text for i, text in change.get("limits", {}).items()
    }
