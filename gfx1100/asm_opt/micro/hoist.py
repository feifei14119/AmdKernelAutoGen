"""Move an ordered compute run into earlier memory traffic within a scope."""

from collections import defaultdict
from ..isa import resource
from .sync import FENCES, can_cross
from .streams import independent


def hoists(p, graph, scopes, allowed, *, focus=None):
    groups = defaultdict(list)
    code = p.code
    blocks = set(graph["blocks"])
    for scope in scopes:
        active = set(scope) & set(allowed)
        classes = {j: resource(code[j]) for j in active}
        for tag in sorted(set(classes.values()) - {None}):
            for i in scope:
                if i not in active or classes[i] != tag or i in blocks:
                    continue
                if i - 1 in active and classes[i - 1] == tag:
                    continue
                end = i + 1
                while end in active and end not in blocks and classes[end] == tag:
                    end += 1
                left = i
                while left not in blocks and left - 1 in active:
                    x = code[left - 1]
                    if x.op in FENCES:
                        if not all(can_cross(x, t) for t in code[i:end]):
                            break
                    elif classes[left - 1] in (None, tag):
                        break
                    elif x.memory and code[i].memory and not all(
                        independent(x, t) for t in code[i:end]
                    ):
                        break
                    left -= 1
                if left == i or (not code[i].memory and not any(x.memory for x in code[left:i])):
                    continue
                key = tuple(x.op for x in code[left:end]), i - left
                groups[tag, key].append((left, i, end))

    for (tag, _), spans in groups.items():
        left, i, end = spans[0]
        if focus is not None and focus[1] != i:
            continue
        widths = (
            range(1, end - i + 1)
            if focus
            else sorted({1, (end - i + 1) // 2, end - i}, reverse=True)
        )
        for width in widths:
            for offset in range(i - left):
                if focus and abs(left + offset - focus[0]) > 1:
                    continue
                for spaced in ((False,) if focus else (False, True)):
                    if spaced and (width == 1 or i - left - offset == 1):
                        continue
                    actions = []
                    for a, b, _ in spans:
                        start = a + offset
                        before = list(range(start, b))
                        run = list(range(b, b + width))
                        if spaced:
                            count = len(before)
                            for j, r in enumerate(run):
                                before.insert(j + j * count // width, r)
                            order = before
                        else:
                            order = run + before
                        actions.append(
                            dict(
                                op="schedule_region",
                                region=list(range(start, b + width)),
                                order=order,
                            )
                        )
                    family = ("spread_" if spaced else "hoist_") + tag
                    # Preserve runs inserted *inside* memory cohorts even when
                    # quick scores prefer moving work only to their edges.
                    at = left + offset
                    x = code[at]
                    if at > left and x.memory and code[at - 1].memory == x.memory:
                        family += "_inside_" + x.memory.replace(":", "_")
                        if not spaced:
                            # Distinguish the leading edge of each memory run
                            # and the fraction of the compute packet moved.
                            first = at - 1
                            while first > left and code[first - 1].memory == x.memory:
                                first -= 1
                            if at - first == 1:
                                cohort = sum(
                                    code[t].memory == x.memory
                                    and (t == left or code[t - 1].memory != x.memory)
                                    for t in range(left, first + 1)
                                )
                                fraction = (
                                    "one" if width == 1 else "all" if width == end - i else "half"
                                )
                                if focus:
                                    fraction = f"width{width}"
                                family += f"_run{cohort}_{fraction}"
                    yield family, actions


def neighbors(p, graph, scopes, allowed, actions):
    """All prefix widths at the anchor cut and either adjacent instruction."""
    if not actions or actions[0].get("op") != "schedule_region":
        return
    first = actions[0]
    start, origin = first["region"][0], first["order"][0]
    yield from hoists(p, graph, scopes, allowed, focus=(start, origin))
