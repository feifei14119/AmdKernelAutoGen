"""Certified ordered-load suffixes for a validated gfx1100 wave32 Flat ISA.

An explicit drain starts a homogeneous queue. After a partial wait only
the youngest N requests can still be live. Never infer arrival of a load
from counts on a different event type, including mixed VM or LGKM events.
"""

import re
from functools import lru_cache

from ..analysis import cfg
from ..bursts import _shared
from ..core import digest, require
from ..depctr import validate
from ..frontend import parse
from ..isa import resource
from .streams import stream


@lru_cache(maxsize=4096)
def _kind(counter, x):
    """None marks a boundary. Only an explicit drain restores a known state."""
    if x.op == "s_waitcnt":
        if x.text == "s_waitcnt 0":
            return 0
        if re.fullmatch(
            r"s_waitcnt (?:vm|lgkm)cnt\([0-9]+\)(?: (?:vm|lgkm)cnt\([0-9]+\))?", x.text
        ):
            fields = re.findall(r"(vm|lgkm)cnt\(([0-9]+)\)", x.text)
            if len(dict(fields)) == len(fields) and all(int(n) < 64 for _, n in fields):
                # The all-ones field is the no-wait encoding.
                n = int(dict(fields).get(counter, "63"))
                return n if n < 63 else "other"
        return None
    if x.op == "s_barrier":
        return "barrier"
    if x.op == "s_waitcnt_depctr" and re.fullmatch(
        r"s_waitcnt_depctr depctr_va_vdst\(([0-9]|1[0-5])\)", x.text
    ):
        return "other"
    if x.memory:
        track = stream(x)
        if track is None:
            return None
        if track != counter:
            return "other"
        return "read" if x.memory in ("ds:R", "global:R") else None
    if (
        "exec" in x.op
        or "cmpx" in x.op
        or "exec" in x.writes
        or re.search(r"\bexec(?:_lo|_hi)?\b", x.text)
    ):
        return None
    if resource(x) in {"scalar", "vector", "matrix"}:
        return "other"
    if re.fullmatch(r"s_cmp_(eq|lg|gt|ge|lt|le)_[iu](32|64)", x.op) and x.writes == (
        "scc",
    ):
        return "other"
    return None


class _Scope:
    def __init__(self, policy, p, loops):
        self.policy = policy
        validate(p)
        self.p = p
        active, cuts = _shared(loops)
        require(
            all(type(i) is int and 0 <= i < len(p.code) for i in active), "invalid path"
        )
        cuts.update(cfg(p)[1])
        self.ops = [
            (i, i in cuts or i - 1 not in active, _kind(policy.counter, p.code[i]))
            for i in sorted(active)
        ]
        self.sites = {}
        self.scan({})

    def scan(self, fixes, *, split=False, start=None):
        """Joint replay. No state is borrowed through a join, backedge or cut."""
        queue = None
        origin_offset = None
        open_sites = {}
        sites = {}
        guards = []

        def finish(i):
            for site in open_sites.values():
                site["until"] = i
            open_sites.clear()

        for offset in range(start or 0, len(self.ops)):
            i, boundary, kind = self.ops[offset]
            x = self.p.code[i]
            if boundary:
                origin_offset = None
                require(not open_sites, "unclosed load at path boundary")
                queue = None
            if kind == 0:
                if i not in fixes:
                    finish(i)
                    if start is not None and sites:
                        break
                    if not fixes and queue and x.text == self.policy.FULL:
                        require(origin_offset is not None, "missing load anchor")
                        self.sites[i] = (origin_offset, min(62, len(queue)))
                    queue = []
                    origin_offset = offset
                    continue
                require(
                    x.text == self.policy.FULL
                    and queue
                    and origin_offset is not None
                    and fixes[i] <= len(queue),
                    "unproven load prefix",
                )
                kind = fixes[i]
                site = {"anchor": self.ops[origin_offset][0], "pending": queue[-kind:]}
                open_sites[i] = sites[str(i)] = site
            if queue is None:
                continue
            if isinstance(kind, int):
                queue = queue[-kind:]
                continue
            if kind == "barrier" and not queue:
                continue
            touched = set(x.reads + x.writes)
            hazard = (
                kind is None
                or kind == "barrier"
                or any(
                    touched.intersection(self.p.code[j].writes)
                    or set(x.writes).intersection(self.p.code[j].reads)
                    for j in queue
                )
            )
            if hazard:
                if open_sites:
                    require(
                        split and i > max(open_sites) + 1,
                        "exposed load return or opaque event",
                    )
                    require(
                        kind in ("other", "read", "barrier"), "unproven guard boundary"
                    )
                    guards.append(i)
                    finish(i)
                    if start is not None:
                        break
                    origin_offset = offset
                else:
                    queue = None
                    continue
                queue = []
            if kind == "read":
                queue.append(i)
        require(
            not open_sites and len(sites) == len(fixes), "unclosed or inactive load"
        )
        return sites, guards

    def proof(self, changes, split=False):
        require(
            changes and all(type(i) is int and i in self.sites for i in changes),
            "unknown load site",
        )
        limits = {i: self.policy._limit(t) for i, t in changes.items()}
        sites, guards = self.scan(limits, split=split)
        require(bool(guards) == split, "unexpected load guards")
        proof = {
            self.policy.key: {
                "fixes": {str(i): changes[i] for i in sorted(changes)},
                "sites": sites,
                "parent": digest(self.p.source),
                "policy": self.policy.name,
            }
        }
        if guards:
            proof["guards"] = guards
        return proof


class OrderedLoads:
    def __init__(self, counter):
        require(counter in ("vm", "lgkm"), "unknown load queue")
        self.counter = counter
        self.key = "vmcnt" if counter == "vm" else "lgkm"
        self.name = (
            "same-wave-global-suffix-v1"
            if counter == "vm"
            else "same-wave-lds-suffix-v1"
        )
        self.FULL = f"s_waitcnt {counter}cnt(0)"
        self.part = re.compile(rf"s_waitcnt {counter}cnt\(([1-9][0-9]?)\)")
        self.shift = 10 if counter == "vm" else 4
        self.base = 0xBF89FFF7 ^ (63 << self.shift)

    def _limit(self, text):
        match = self.part.fullmatch(text) if isinstance(text, str) else None
        require(match and int(match[1]) <= 62, "invalid partial load limit")
        return int(match[1])

    def prove(self, p, loops, fixes):
        """Independently prove {static index: new wait text} against all supplied loops."""
        return _Scope(self, p, loops).proof(fixes)

    def _emit(self, p, proof):
        edits = {int(k): text for k, text in proof[self.key]["fixes"].items()}
        guards = proof.get("guards", [])
        for i in guards:
            require(i not in edits, "overlapping load edit")
            edits[i] = self.FULL + "\n    " + p.code[i].text
        source = p.render(list(range(len(p.code))), edits, flat=True)
        child = parse(source)
        expected = [
            line.strip()
            for x in p.code
            for line in edits.get(x.id, x.text).splitlines()
        ]
        require([x.text for x in child.code] == expected, "load source drift")
        require(
            child.labels
            == {k: v + sum(i < v for i in guards) for k, v in p.labels.items()},
            "load label drift",
        )
        validate(child)
        return child

    def prove_split(self, p, loops, fixes):
        """Prove separately the edits requiring added full load waits."""
        return _Scope(self, p, loops).proof(fixes, split=True)

    def replay(self, p, loops, proof):
        """Recompute the entire certificate before emitting a new Flat program."""
        require(
            isinstance(proof, dict)
            and isinstance(proof.get(self.key), dict)
            and isinstance(proof[self.key].get("fixes"), dict),
            "bad load proof",
        )
        fixes = {int(i): text for i, text in proof[self.key]["fixes"].items()}
        checked = _Scope(self, p, loops).proof(fixes, split="guards" in proof)
        require(digest(checked) == digest(proof), "load proof drift")
        return self._emit(p, checked)

    def _variants(self, p, loops, limit, split):
        if limit <= 0:
            return
        scope = _Scope(self, p, loops)
        choices = {}
        for i, (start, n) in scope.sites.items():
            # In split mode the first conflict can lie at the next instruction
            # (no useful gap), after useful work, or beyond the active block.
            # Unlike a fixed wait, guard feasibility is not monotone in N.
            if split:
                best = (-1, 0)
                for n_live in range(n, 0, -1):
                    try:
                        _, guards = scope.scan({i: n_live}, start=start, split=True)
                    except ValueError:
                        continue
                    if not guards:
                        break
                    # Leave the v1 LDS search order stable. For VM, a partial
                    # wait can otherwise expose only another wait. Prefer an
                    # interval with actual work and substantial overlap.
                    if self.counter == "lgkm":
                        choices[i] = n_live
                        break
                    work = sum(
                        not x.op.startswith("s_wait") for x in p.code[i + 1 : guards[0]]
                    )
                    best = max(best, (work * n_live, n_live))
                if best[0] > 0:
                    choices[i] = best[1]
                continue
            lo, hi = 0, n
            while lo < hi:
                mid = (lo + hi + 1) // 2
                try:
                    scope.scan({i: mid}, start=start)
                    lo = mid
                except ValueError:
                    hi = mid - 1
            if lo:
                choices[i] = lo
        seen = set()

        def options():
            for index in (choices, list(choices)[::2], list(choices)[1::2]):
                yield {i: choices[i] for i in index}
            yield {i: max(1, n // 2) for i, n in choices.items()}
            yield {i: 1 for i in choices}
            for i, n in choices.items():
                yield {i: n}

        for limits in options():
            key = tuple(limits.items())
            if not limits or key in seen:
                continue
            try:
                proof = scope.proof(
                    {i: f"s_waitcnt {self.counter}cnt({n})" for i, n in limits.items()},
                    split,
                )
            except ValueError:
                continue
            child = self._emit(p, proof)
            seen.add(key)
            yield (
                self.key + ("_split_" if split else "_partial_") + str(len(seen)),
                child,
                proof,
            )
            if len(seen) >= limit:
                break

    def variants(self, p, loops, limit=12):
        """Generate bounded, jointly certified immediate-only changes."""
        yield from self._variants(p, loops, limit, False)

    def split_variants(self, p, loops, limit=12):
        """Separate lane restoring a full drain immediately before the first hazard."""
        yield from self._variants(p, loops, limit, True)

    def check_binary(self, original, built, proof, order):
        """Check ISA against the unmodified base and its certified permutation.

        Order maps input slots to original instruction IDs. Only the load field
        of a plain full wait can change. For inserted guards the common branch
        verifier checks relocated targets and all unchanged instruction bytes.
        """
        from ..bursts import check_hints, expanded_order

        pcs = original["pcs"].copy()
        require(
            sorted(order) == list(range(len(pcs))) == [r["id"] for r in pcs],
            "bad original load identity",
        )
        guards = proof.get("guards", [])
        require(
            guards == sorted(set(guards))
            and all(type(i) is int and 0 <= i < len(pcs) for i in guards),
            "bad load insertion",
        )
        inserted = [{"start": i} for i in guards]
        require(
            expanded_order(order, inserted) == [r["id"] for r in built["pcs"]],
            "load identity drift",
        )
        for key, text in proof[self.key]["fixes"].items():
            i = int(key)
            require(0 <= i < len(pcs) and key == str(i), "bad load site")
            j = order[i]
            require(
                pcs[j]["encoding"].upper() == f"{self.base:08X}",
                "not a plain load drain",
            )
            # GFX11 SOPP S_WAITCNT: VM[15:10], LGKM[9:4], 0, EXP[2:0].
            pcs[j] = dict(
                pcs[j], encoding=f"{self.base | (self._limit(text) << self.shift):08X}"
            )
        check_hints(dict(original, pcs=pcs), built, inserted, **{self.key: True})
