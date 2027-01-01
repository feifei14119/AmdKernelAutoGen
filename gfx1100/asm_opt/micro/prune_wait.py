"""Terminal deletion of redundant Mode 2 waits. No timing assumptions."""

from bisect import bisect_left
from dataclasses import replace
import re

from ..analysis import cfg
from ..core import digest, require
from ..depctr import DRAIN, validate
from ..frontend import parse
from . import duplex, frontier, generations, loan
from .witness import ONE


def _fields(x):
    if x.text in (DRAIN, ONE):
        return {"va": int(x.text == ONE)}
    pair = duplex.fields(x)
    if pair:
        return {c: v for c, v in zip(duplex.COUNTERS, pair) if v < 63}
    return {}


def _domain(p, loops, allowed, scopes, extra):
    """Both passes share the exact same known-queue intervals.

    Only canonical VA_VDST and VM/LGKM fields on homogeneous known queues.
    Segments break at every alternate entry, dynamic cut, unknown operation,
    scope, clause and barrier. Never infer completion from a barrier.
    """
    validate(p, mandatory=True)
    require(
        not any(
            x.op.startswith(("s_getpc", "s_setpc", "s_swappc", "s_call"))
            for x in p.code
        ),
        "PC-sensitive program",
    )
    hard = set()
    for e in extra:
        require(
            0 <= e.src < len(p.code)
            and 0 <= e.dst < len(p.code)
            and (e.distance > 0 or e.distance == 0 and e.src < e.dst),
            "invalid semantic edge",
        )
        hard.update((e.src, e.dst))
    require(scopes and allowed is not None, "missing scopes")
    return tuple(s for s, _ in duplex.regions(p, loops, allowed, scopes)), hard


def _proofs(p, spans, hard):
    """Keep one strongest actual (never deleted) predecessor per field."""
    for s in spans:
        prior = {}
        for i in s:
            x = p.code[i]
            if x.op.startswith("v_"):
                prior.pop("va", None)
            if x.memory:
                prior.pop(x.counter, None)
            limits = _fields(x)
            if not limits:
                continue
            if i not in hard and all(
                c in prior and prior[c][0] <= n for c, n in limits.items()
            ):
                yield i, {c: prior[c][1] for c in limits}
                continue
            for c, n in limits.items():
                if c not in prior or n < prior[c][0]:
                    prior[c] = n, i


def _arithmetic(x):
    """Direct arithmetic only, including ordinary implicit SCC effects."""
    if x.memory or not (generations.vector(x) or generations.scalar(x)):
        return False
    # Reject special sources, modifiers, indirect addressing and SGPR
    # aliases of special registers. Opcode membership alone is insufficient.
    parts = x.text.split(None, 1)
    return (
        len(parts) == 2
        and all(
            re.fullmatch(
                r"[vs](?:[0-9]+|\[[0-9]+:[0-9]+\])|-?(?:[0-9]+|0x[0-9a-fA-F]+)",
                arg.strip(),
            )
            for arg in parts[1].split(",")
        )
        and not any(
            r.startswith("s") and r[1:].isdigit() and int(r[1:]) >= 106
            for r in x.reads + x.writes
        )
    )


def _later(p, spans, removed, locked):
    """Propose one retained witness per earlier wait, subject to reproof.

    Crossing a VALU can change a partial wait's causal obligations. This
    local pattern alone never proves that the earlier wait is redundant.
    """
    for s in spans:
        witness = None
        for i in reversed(s):
            x = p.code[i]
            if x.text not in (ONE, DRAIN):
                if witness is not None and not _arithmetic(x):
                    witness = None
                continue
            if i in removed:
                continue
            if (
                i not in locked
                and i not in p.boundaries
                and witness is not None
                and (x.text == ONE or p.code[witness].text == DRAIN)
            ):
                yield i, {"va": witness}
            else:
                witness = i


def _compact(p, loops, witnesses):
    drop = sorted(witnesses)
    require(
        drop and not p.boundaries.intersection(drop), "empty deletion or block head"
    )
    ids = list(range(len(p.code)))
    keep = [i for i in ids if i not in witnesses]

    def at(i):
        return i - bisect_left(drop, i)

    # Delete instruction lines, not labels or metadata. Empty replacement
    # lines would leave trailing whitespace and noncanonical source hashes.
    lines = [v for v in p.lines if isinstance(v, str) or v not in witnesses]
    q = parse(replace(p, lines=lines).render(ids, flat=True))
    require(
        q.labels == {k: at(i) for k, i in p.labels.items()}
        and q.boundaries == {at(i) for i in p.boundaries}
        and [x.text for x in q.code] == [p.code[i].text for i in keep],
        "deletion payload drift",
    )
    old, _ = cfg(p)
    new, _ = cfg(q)
    require(
        all(new[at(i)] == sorted({at(j) for j in old[i]}) for i in keep),
        "deletion CFG drift",
    )
    paths = [
        dict(path, positions=[at(i) for i in path["positions"] if i not in witnesses])
        for path in loops
    ]
    require(all(path["positions"] for path in paths), "empty compact path")
    # Includes mandatory validate() / war_proof() on the entire compact CFG.
    loan.verify_async(q, range(256))
    proof = dict(
        parent=digest(p.source),
        child=digest(q.source),
        removed=drop,
        witnesses=[dict(witnesses[i]) for i in drop],
        paths=digest([loops, paths]),
    )
    return q, proof, paths


def variants(p, loops, *, allowed, scopes, extra=()):
    loops = tuple(loops)
    scopes = tuple(map(frozenset, scopes))
    require(
        all(
            type(i) is int and 0 <= i < len(p.code)
            for l in loops
            for i in l["positions"]
        ),
        "invalid path position",
    )
    spans, locked = _domain(p, loops, allowed, scopes, extra)
    found = dict(_proofs(p, spans, locked))
    if found:
        yield "all", *_compact(p, loops, found)

    # Preserve all original field witnesses. Add a separate proposal, and
    # never reuse the causal proof of the parent or of the preceding variant.
    if not frontier.sortable(p.code):
        return
    locked.update(j for fields in found.values() for j in fields.values())
    later = dict(_later(p, spans, found, locked))
    if later:
        try:
            q, proof, paths = _compact(p, loops, found | later)
        except ValueError:
            return
        proof["later_va"] = sorted(later)
        yield "later_va", q, proof, paths


def replay(p, loops, edit, *, allowed, scopes, extra=()):
    for _, q, z, paths in variants(
        p, loops, allowed=allowed, scopes=scopes, extra=extra
    ):
        if edit == z and digest(edit) == digest(z):
            return q, paths
    raise ValueError("pruned wait proof drift")


def kept(n, edit):
    removed = edit["removed"]
    require(
        isinstance(removed, list)
        and removed
        and all(type(i) is int and 0 < i < n for i in removed)
        and removed == sorted(set(removed)),
        "invalid removed wait IDs",
    )
    drop = set(removed)
    return [i for i in range(n) if i not in drop]


def _word(x):
    if x.text == DRAIN:
        return "BF880F9F"
    if x.text == ONE:
        return "BF881F9F"
    fields = duplex.fields(x)
    require(fields, "not a canonical wait")
    return f"{0xBF890007 | fields[0]<<10 | fields[1]<<4:08X}"


def check_binary(p, original, built, edit):
    """After cold replay, compare concrete parent PCs and relocated SOPP targets.

    Input row IDs may belong to an earlier proof. Output IDs refer to the
    immediately preceding binary. No deletion of a jump target is allowed.
    """
    old = original["pcs"]
    rows = built["pcs"]
    ids = kept(len(p.code), edit)
    require(
        original["metadata"] == built["metadata"]
        and len(old) == len(p.code)
        and [x["id"] for x in rows] == ids,
        "pruned binary identity",
    )
    pos = {i: k for k, i in enumerate(ids)}
    later = edit.get("later_va", [])
    require(
        isinstance(later, list)
        and all(type(i) is int for i in later)
        and sorted(set(later)) == later
        and set(later) <= set(edit["removed"])
        and ("later_va" not in edit or later),
        "invalid later VA set",
    )
    targets = {}
    if later:
        # Cold replay checks dynamic cuts and hard edges. Reconstruct the
        # nearest retained VA in the same static block, in linear time.
        cuts = sorted({0, *cfg(p)[1]})
        spans = (range(a, b) for a, b in zip(cuts, cuts[1:]))
        targets = dict(_later(p, spans, set(edit["removed"]) - set(later), pos))
        require(sorted(targets) == later, "later VA interval drift")
    for i, fields in zip(edit["removed"], edit["witnesses"], strict=True):
        require(
            isinstance(fields, dict)
            and fields.keys() == _fields(p.code[i]).keys()
            and old[i]["encoding"] == _word(p.code[i]),
            "removed wait encoding",
        )
        for c, j in fields.items():
            require(
                type(j) is int
                and j in pos
                and (fields == targets[i] if i in targets else j < i)
                and _fields(p.code[j]).get(c, 63) <= _fields(p.code[i])[c]
                and old[j]["encoding"] == _word(p.code[j]),
                "wait witness encoding",
            )
    for table in (old, rows):
        pc = old[0]["pc"]
        for row in table:
            require(row["pc"] == pc, "noncontiguous instruction PCs")
            pc += 4 * len(row["encoding"].split())
    for i, row in zip(ids, rows, strict=True):
        a, b = old[i]["encoding"], row["encoding"]
        x = p.code[i]
        if x.op.startswith(("s_branch", "s_cbranch")):
            target = p.labels[x.text.split()[-1]]
            require(
                target in pos and len(a) == len(b) == 8 and a[:4] == b[:4],
                "pruned branch opcode or target",
            )
            for seq, k, dst in ((old, i, target), (rows, pos[i], pos[target])):
                delta = (int(seq[k]["encoding"][-4:], 16) ^ 32768) - 32768
                require(
                    seq[k]["asm"].split()[0] == x.op
                    and seq[k]["pc"] + 4 * (1 + delta) == seq[dst]["pc"],
                    "pruned branch displacement",
                )
        else:
            require(a == b, "retained encoding drift")
