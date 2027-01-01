"""Interleave independent scalar-addressed reads by their common consumers.

A proposal is a stable merge of the entire non-read skeleton with a re-ordered
GLOBAL read substream. No wait edit, no control move, no source-level pointer
algebra. A local SGPR version can disappear only if *all* users are rewritten.
"""

import re
from collections import defaultdict

from ..analysis import cfg, liveness, register_edges
from ..core import require
from ..depctr import DRAIN, validate
from ..frontend import parse
from ..isa import REG, registers
from ..reorder import versions
from . import allocation
from . import generations as g
from .ordered_loads import _kind
from .streams import stream


def scalar(x):
    return g.scalar(x) and all(
        r == "scc" or re.fullmatch(r"s[0-9]+", r) for r in x.reads + x.writes
    )


def _abi(p):
    # HSA scalar input widths. Do not infer unused slots from the first
    # observed operands or assume that system inputs are mentioned in code.
    widths = {
        "user_sgpr_private_segment_buffer": 4,
        "user_sgpr_dispatch_ptr": 2,
        "user_sgpr_queue_ptr": 2,
        "user_sgpr_kernarg_segment_ptr": 2,
        "user_sgpr_dispatch_id": 2,
        "user_sgpr_flat_scratch_init": 2,
        "user_sgpr_private_segment_size": 1,
        "system_sgpr_workgroup_id_x": 1,
        "system_sgpr_workgroup_id_y": 1,
        "system_sgpr_workgroup_id_z": 1,
        "system_sgpr_workgroup_info": 1,
        "system_sgpr_private_segment_wavefront_offset": 1,
    }
    enabled = set()
    seen = set()
    for line in p.source.splitlines():
        fields = line.split()
        if not fields or not fields[0].startswith(".amdhsa_"):
            continue
        name = fields[0].removeprefix(".amdhsa_")
        if "preload" in name:
            return None
        if not name.startswith(("user_sgpr", "system_sgpr")):
            continue
        if (
            name not in widths
            or name in seen
            or len(fields) != 2
            or fields[1] not in ("0", "1")
        ):
            return None
        seen.add(name)
        if fields[1] == "1":
            enabled.add(name)
    # Reserve an additional system field conservatively for a private
    # segment offset. Workgroup X can be implicit when its directive is absent.
    return 1 + sum(widths[k] for k in enabled | {"system_sgpr_workgroup_id_x"})


def _pool(p, reserved_sgprs=()):
    # Limit to normal GFX11 SGPRs (ISA §3.3.1.1). Use only exact HSA
    # counts. Reserve the implicit input region even when never mentioned.
    am = re.findall(r"(?m)^\s*\.amdhsa_next_free_sgpr\s+(\d+)\s*$", p.source)
    md = re.findall(r"(?m)^\s*\.sgpr_count:\s+(\d+)\s*$", p.source)
    if len(am) != 1 or am != md or not 0 < int(am[0]) <= 106:
        return []
    if not allocation.direct_versions(p) or any(
        x.op.startswith(
            (
                "s_delay_alu",
                "s_getpc",
                "s_setpc",
                "s_sendmsg_rtn",
                "s_setreg_b32",
                "s_cbranch_g_fork",
                "s_cbranch_i_fork",
            )
        )
        or (x.id and x.op.startswith("s_setreg"))
        for x in p.code
    ):
        return []
    if any(x.op == "s_waitcnt" and _kind("vm", x) is None for x in p.code):
        return []
    used = {
        int(r[1:])
        for x in p.code
        for r in registers(x.text)
        if re.fullmatch(r"s[0-9]+", r)
    }
    count = int(am[0])
    if max(used, default=-1) >= count:
        return []
    # Client-owned scratch may be absent from this uninstrumented parent.
    used.update(reserved_sgprs)
    abi = _abi(p)
    if abi is None:
        return []
    return [
        s for s in range(0, count - 1, 2) if s >= abi and used.isdisjoint((s, s + 1))
    ]


def _segments(p, loops, allowed, scopes):
    _, ranges = g.ranges(p, loops, allowed, scopes)
    for s in ranges:
        start = s.start
        for i in s:
            x = p.code[i]
            if not (scalar(x) or g.vector(x) or stream(x) == "vm" or x.text == DRAIN):
                if i >= start:
                    yield range(start, i)
                start = i + 1
        if start < s.stop:
            yield range(start, s.stop)


def _index(p):
    succ, _ = cfg(p)
    uses = defaultdict(set)
    defs = defaultdict(set)
    needs = defaultdict(lambda: defaultdict(set))
    for e in register_edges(p.code, succ):
        if e.kind != "RAW":
            continue
        a, b = p.code[e.src], p.code[e.dst]
        if re.fullmatch(r"s[0-9]+", e.reason):
            uses[e.src, e.reason].add(e.dst)
            if stream(b) == "vm":
                defs[e.dst].add((e.src, e.reason))
        if stream(a) == "vm" and g.vector(b):
            needs[e.dst][e.src].add(e.reason)
    return uses, defs, needs


def _groups(p, seg, loads, index):
    users, defs, _ = index
    groups = defaultdict(list)
    for i in loads:
        if len(defs[i]) != 2:
            continue
        pair = tuple(sorted(defs[i], key=lambda t: int(t[1][1:])))
        (a, r), (b, t) = pair
        lo = int(r[1:])
        if (
            a not in seg
            or b not in seg
            or a >= i
            or b >= i
            or lo % 2
            or t != f"s{lo + 1}"
        ):
            continue
        if not all(
            scalar(p.code[j])
            and not set(p.code[j].reads).intersection((r, t))
            and set(p.code[j].writes) <= {r, t, "scc"}
            for j in (a, b)
        ):
            continue
        groups[pair].append(i)
    for pair, reads in groups.items():
        if all(users[k] == set(reads) for k in pair):
            yield pair, reads


def _bundle(p, seg, pool, index):
    if not pool:
        return None
    loads = [i for i in seg if stream(p.code[i]) == "vm"]
    if len(loads) < 2:
        return None
    runs = []
    families = {}
    for pair, reads in _groups(p, seg, loads, index):
        (a, r), (b, t) = pair
        families.update({i: pair for i in reads})
        # Require a complete local overwrite. Never change even a
        # nominally dead live-out or depend on an absent exit path.
        if not all(
            any(reg in p.code[j].writes for j in range(reads[-1] + 1, seg.stop))
            for reg in (r, t)
        ):
            continue
        runs.append({"lo": int(r[1:]), "sites": sorted({a, b}) + reads})
    if not runs:
        return None
    demands = []
    for dst, prod in index[2].items():
        part = frozenset(set(prod) & set(loads))
        if len(part) < 2 or len({families.get(i) for i in part}) < 2:
            continue
        if set().union(*(prod[k] for k in part)) == set().union(*prod.values()):
            demands.append((dst, part))
    if demands:
        return loads, runs, sorted(demands)


def _rewrite(text, lo, target):
    def sub(m):
        if m[1] != "s":
            return m[0]
        a = int(m[2] or m[4])
        b = int(m[3] or a)
        if b < lo or a > lo + 1:
            return m[0]
        require(
            lo <= a <= b <= lo + 1 and m[0] in (f"s{a}", f"s[{a}:{b}]"),
            "partial scalar operand",
        )
        return f"s{target + a - lo}" if a == b else f"s[{target}:{target + 1}]"

    return REG.sub(sub, text)


def fixes(p, runs):
    edits = {}
    for r in runs:
        for i in r["sites"]:
            require(i not in edits, "overlapping scalar edits")
            src = p.code[i].text
            edits[i] = _rewrite(src, r["lo"], r["target"])
            require(
                src != edits[i] and _rewrite(edits[i], r["target"], r["lo"]) == src,
                "scalar rename inversion",
            )
    return edits


def _arrange(seg, loads, demands, policy):
    issued = set()
    result = []
    while True:
        remaining = [(dst, v - issued) for dst, v in demands if not v <= issued]
        if not remaining:
            break

        def score(item, remaining=remaining):
            dst, x = item
            complete = sum(y <= x for _, y in remaining)
            adjacent = sum(len(y & x) for _, y in remaining)
            if policy == "reuse":
                return (len(x), -complete, -adjacent, dst)
            if policy == "consumer":
                return (dst, len(x))
            if policy == "late":
                return (len(x), -complete, -dst)
            return (len(x), max(x), -complete, dst)

        _, chosen = min(remaining, key=score)
        result.extend(sorted(chosen))
        issued.update(chosen)
    result.extend(i for i in loads if i not in issued)
    # Never hoist a read across a non-read. Sink only within the
    # block and preserve *every* other instruction, including SCC.
    seq = []
    free = set(loads)
    start = seg.start
    for i in result:
        if i >= start:
            seq.extend(j for j in range(start, i) if j not in free)
            start = i + 1
        seq.append(i)
    seq.extend(i for i in range(start, seg.stop) if i not in free)
    return seq


def _completion(q, reads):
    """Track each actual moved VM destination until proved retired.

    A same-kind younger load raises the age by one. Partial VM waits of
    at most this age retire the producer, no other event gives credit.
    The minimum age at a CFG join dominates larger ages. Do not transfer
    an inference through opaque events or a loop/exit without evidence.
    """
    succ, _ = cfg(q)
    for start in reads:
        mask = set(q.code[start].writes)
        pending = [(i, 0) for i in succ[start]]
        require(pending, "unterminated request")
        seen = {}
        visiting = set()
        while pending:
            i, age = pending.pop()
            if age == -1:
                visiting.remove(i)
                continue
            require(i not in visiting, "unresolved VM cycle")
            if seen.get(i, 63) <= age:
                continue
            seen[i] = age
            x = q.code[i]
            kind = _kind("vm", x)
            if isinstance(kind, int) and kind <= age:
                continue
            require(
                kind is not None
                or x.op in ("s_branch", "s_cbranch_scc0", "s_cbranch_scc1"),
                "opaque VM path",
            )
            require(mask.isdisjoint(x.reads + x.writes), "outstanding VM destination")
            require(succ[i], "unclosed VM path")
            if kind == "read":
                age = min(age + 1, 62)
            visiting.add(i)
            pending.append((i, -1))
            pending.extend((j, age) for j in succ[i])


def _raw(p, order, back):
    edges = set()
    for e in register_edges(p.code, cfg(p)[0]):
        if e.kind != "RAW":
            continue
        src, dst = order[e.src], order[e.dst]
        r = back.get((src, e.reason), e.reason)
        require(r == back.get((dst, e.reason), e.reason), "stolen scalar definition")
        edges.add((src, dst, e.distance, r))
    return edges


def _block(p, seg, seq, runs, pool, index):
    require(sorted(seq) == list(seg), "read escaped scope")
    loads = [i for i in seg if stream(p.code[i]) == "vm"]
    fixed = [i for i in seg if i not in loads]
    require([i for i in seq if i not in loads] == fixed, "scalar, vector or wait drift")
    pos = {j: i for i, j in enumerate(seq)}
    require(
        all(pos[j] < pos[i] for i in loads for j in fixed if j < i),
        "read moved before original payload",
    )
    # Prove local definitions afresh. An arbitrary read with the same
    # register number or a dead non-address value cannot be substituted.
    valid = {
        (int(pair[0][1][1:]), tuple(sorted({a for a, _ in pair}) + reads))
        for pair, reads in _groups(p, seg, loads, index)
    }
    used = set()
    for run in runs:
        lo, target, sites = run["lo"], run["target"], run["sites"]
        require(
            (lo, tuple(sites)) in valid and target in pool and target not in used,
            "invalid private address version",
        )
        require(
            all(
                any(r in p.code[j].writes for j in range(sites[-1] + 1, seg.stop))
                for r in (f"s{lo}", f"s{lo + 1}")
            ),
            "unrestored address",
        )
        used.add(target)
    return loads


def prove(p, loops, proof, *, allowed=None, scopes=(), extra=(), reserved_sgprs=()):
    """Verify substitutions, CFG and FIFO safety without rerunning ranking."""
    validate(p, mandatory=True)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    ids = list(range(len(p.code)))
    order = proof["address"]["order"]
    runs = proof["address"]["runs"]
    require(
        all(type(i) is int for i in order)
        and sorted(order) == ids
        and runs
        and order != ids,
        "invalid address schedule",
    )
    pool = _pool(p, reserved_sgprs)
    require(pool, "no private scalar address slots")
    changes = defaultdict(list)
    for run in runs:
        require(
            set(run) == {"lo", "target", "sites"}
            and type(run["lo"]) is int
            and type(run["target"]) is int
            and run["sites"]
            and all(type(i) is int and 0 <= i < len(ids) for i in run["sites"]),
            "invalid address sites",
        )
        changes[run["sites"][0]].append(run)
    index = _index(p)
    edits = fixes(p, runs)
    base = parse(p.render(ids, edits, flat=True))
    q = parse(p.render(order, edits, flat=True))
    succ = cfg(p)[0]
    require(
        all(
            v.boundaries == p.boundaries and v.labels == p.labels and cfg(v)[0] == succ
            for v in (base, q)
        )
        and [x.text for x in q.code] == [base.code[i].text for i in order],
        "CFG drift",
    )
    validate(base, mandatory=True)
    validate(q, mandatory=True)
    live = liveness(p.code, succ)
    after = liveness(q.code, succ)
    changed = {j for i, j in enumerate(order) if i != j}
    pos = {j: i for i, j in enumerate(order)}
    moved = []
    for seg in _segments(p, loops, allowed, scopes):
        local = [run for i in seg for run in changes.pop(i, ())]
        if changed.isdisjoint(seg):
            require(not local, "unused address rename")
            continue
        require(local, "unrelated permutation")
        seq = order[seg.start : seg.stop]
        loads = _block(p, seg, seq, local, pool, index)
        require(
            versions(base.code, seg) == versions(base.code, seq),
            "address operand changed",
        )
        require(
            all(live[i] == after[i] for i in (seg.start, *succ[seg.stop - 1])),
            "boundary liveness drift",
        )
        moved.extend(pos[i] for i in loads)
        changed.difference_update(seg)
    require(not changes and not changed, "edit outside scheduler range")
    require(all(e.distance or pos[e.src] < pos[e.dst] for e in extra), "operator edge")
    back = {
        (i, f"s{r['target'] + k}"): f"s{r['lo'] + k}"
        for r in runs
        for i in r["sites"]
        for k in (0, 1)
    }
    require(_raw(p, ids, {}) == _raw(q, order, back), "address or SCC RAW drift")
    _completion(q, moved)
    return q


def _plan(p, segments, index, pool, policy):
    order = list(range(len(p.code)))
    runs = []
    for s in segments:
        item = _bundle(p, s, pool, index)
        if item is None:
            continue
        loads, local, demands = item
        seq = _arrange(s, loads, demands, policy)

        def cost(ids, demands=demands):
            pos = {i: k for k, i in enumerate(ids)}
            return min(max(pos[i] for i in req) for _, req in demands)

        if cost(seq) >= cost(s):
            continue
        # Allocate only versions actually displaced by a later definition.
        # Nonoverlapping lifetimes are independent in different segments.
        before = versions(p.code, s)[0]
        after = versions(p.code, seq)[0]
        displaced = {i for (i, r), v in before.items() if after[i, r] != v}
        needed = [r for r in local if not displaced.isdisjoint(r["sites"])]
        if not needed or len(needed) > len(pool):
            continue
        order[s.start : s.stop] = seq
        runs.extend(dict(r, target=t) for r, t in zip(needed, pool))
    if runs:
        # Filter individually blocked windows without weakening the final
        # joint proof. The same suffix can feed alternate exits or a backedge.
        q = parse(p.render(order, fixes(p, runs), flat=True))
        for seg in segments:
            if order[seg.start : seg.stop] == list(seg):
                continue
            try:
                _completion(q, [i for i in seg if stream(q.code[i]) == "vm"])
            except ValueError:
                order[seg.start : seg.stop] = list(seg)
                runs = [r for r in runs if r["sites"][0] not in seg]
    return {"address": {"order": order, "runs": runs}}


def variants(p, loops, *, allowed=None, scopes=(), extra=(), reserved_sgprs=()):
    """Exclude client-reserved SGPR indices before choosing aligned pairs."""
    reserved_sgprs = frozenset(reserved_sgprs)
    if not p.code or p.code[0].dep_mode != 2 or not (pool := _pool(p, reserved_sgprs)):
        return
    loops = tuple(loops)
    extra = tuple(extra)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    segments = list(_segments(p, loops, allowed, scopes))
    index = _index(p)
    seen = set()
    for policy in ("ready", "reuse", "consumer", "late"):
        try:
            proof = _plan(p, segments, index, pool, policy)
        except ValueError:
            continue
        key = tuple(proof["address"]["order"])
        if not proof["address"]["runs"] or key in seen:
            continue
        seen.add(key)
        try:
            child = prove(
                p, loops, proof, allowed=allowed, scopes=scopes, extra=extra,
                reserved_sgprs=reserved_sgprs,
            )
        except ValueError:
            continue
        yield "address_" + policy, child, proof


def check_binary(original, built, proof):
    """Compare with unmodified CO disassembly. No descriptor or width change."""
    from ..harness import check_binary as check

    data = proof["address"]
    pcs = original["pcs"]
    require(
        [x["id"] for x in pcs] == list(range(len(pcs)))
        and [x["id"] for x in built["pcs"]] == data["order"],
        "address binary identity drift",
    )
    edits = {}
    for r in data["runs"]:
        for i in r["sites"]:
            text = pcs[i]["asm"]
            edits[i] = _rewrite(text, r["lo"], r["target"])
            require(
                text != edits[i] and _rewrite(edits[i], r["target"], r["lo"]) == text,
                "address binary inversion",
            )
    require(
        all(len(x["encoding"]) == len(pcs[x["id"]]["encoding"]) for x in built["pcs"]),
        "address encoding width",
    )
    check(original, built, edits)
