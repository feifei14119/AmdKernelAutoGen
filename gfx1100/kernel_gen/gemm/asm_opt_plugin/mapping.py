"""Semantic GEMM contract consumer. No template matching at search time."""

from collections import Counter, defaultdict
from itertools import groupby

from S3_asm.legacy import Mapping  # archived group scheduling API
from asm_opt.analysis import dependencies
from asm_opt.core import Group, digest, require
from asm_opt.isa import MATRIX
from asm_opt.reorder import versions
from asm_opt.semantic import target, verify
from asm_opt_plugin.fragments import guarded_edges, replay_epochs


class SemanticMapping:
    def __init__(self, p, b, doc):
        verify(p, doc, entry=b.cand["kernel_symbol"], design=digest(b.pipe))
        self.p, self.base, self.doc = p, b, doc
        self.opcode = b.pipe["instruction"]
        require(self.opcode in MATRIX, "unsupported matrix operation")
        self.loops = doc["loops"]
        self.steady = range(*doc["regions"]["coreloop"])
        self.period = len(doc["steps"])
        self.slices = b.bk // b.pipe["sub_k"]
        self.clamped = False
        self.groups, self.extra = [], []
        self.by_step, self.roles, self.meta, self.lookup = {}, {}, {}, {}
        self.ops = [r["operation"] for r in doc["instructions"]]
        self.validate_gemm()
        self.graph = dependencies(p)

        def append(ids, phase, q=None):
            ids = tuple(ids)
            if not ids:
                return
            name = f"{phase}/{ids[0]}"
            g = Group(name, ids, False)
            self.groups.append(g)
            self.lookup[name] = g
            op = self.ops[ids[0]] or {}
            self.meta[name] = dict(
                phase=phase,
                step=q,
                tag=op.get("purpose", op.get("kind", "control")),
                ids=ids,
            )
            self.roles.update(dict.fromkeys(ids, name))
            if q is not None:
                self.by_step.setdefault(q, []).append(g)

        append(range(self.steady.start), "prologue")
        self.packets = []
        for q, (start, end) in enumerate(doc["steps"]):
            append([start], "coreloop", q)
            packets = defaultdict(list)

            def key(i):
                op = self.ops[i]
                return (op["group"], op["kind"]) if op else ("control", i)

            for k, ids in groupby(range(start + 1, end), key):
                seq = list(ids)
                append(seq, "coreloop", q)
                if self.ops[seq[0]] and p.code[seq[0]].kind not in ("barrier", "wait"):
                    packets[k].extend(seq)
            self.packets.extend(list(packets.values()))
            self.extra.extend(guarded_edges(p, self.graph, list(range(start, end)), refill=True))
        append(range(self.steady.stop, len(p.code)), "epilogue")

    def verify_inputs(self, loop):
        """Replay logical providers over enough periods to retire every live-in."""
        pipe = self.base.pipe
        graph = {tuple(r["id"]): r for r in pipe.get("phases", {}).get("coreloop", ())}
        if not pipe.get("schedule", {}).get("structure", {}).get("cells"):
            return
        rows = self.doc["instructions"]
        batch = pipe["tiles_per_round"]
        defs = {}
        horizon = (
            1
            + max((op.get("tile", 0) for op in self.ops if op), default=0)
            // self.period
        )
        for lap in range(horizon + 1):
            for idx in loop["positions"]:
                op = self.ops[idx]
                x = self.p.code[idx]
                q = rows[idx]["phase"]
                if not x.memory and x.op != self.opcode:
                    for reg in x.writes:
                        defs.pop(reg, None)
                    continue
                event = tuple(op.get("event", ()))
                require(event in graph, "missing Design operation")
                node = graph[event]
                tile = q - q % batch + event[1]
                require(
                    tile == op["tile"]
                    and op["purpose"] == node["op"]
                    and op.get("operand") == node.get("operand")
                    and op.get("fragment") == node.get("fragment"),
                    "wrong operation version",
                )
                t = tile + lap * self.period
                if x.op == self.opcode:
                    c = op["cell"]
                    require(
                        c in node["acc_indices"]
                        and event[2] == op["sub"]
                        and tile == q,
                        "wrong Design MAC",
                    )
                    if lap == horizon:
                        regs = [
                            r
                            for r in x.reads
                            if r.startswith("v") and r not in x.writes
                        ]
                        expected = Counter(
                            {
                                (side, frag, t, u): 8
                                for side, frag, u in op["consumes"][:2]
                            }
                        )
                        require(
                            Counter(defs.get(r) for r in regs) == expected,
                            "wrong input version or premature release",
                        )
                elif "fragment" in node:
                    require(x.memory in ("ds:R", "global:R"), "missing fragment load")
                    for reg in x.writes:
                        defs[reg] = (node["operand"], node["fragment"], t, event[2])
                elif node["op"] == "global_load":
                    for reg in x.writes:
                        defs[reg] = (node["operand"], t)
                elif node["op"] == "ds_write" and lap == horizon:
                    require(
                        sum(defs.get(r) == (node["operand"], t) for r in x.reads)
                        == pipe["copy_pack_bytes"] // 4,
                        "copy version drift",
                    )

    def validate_gemm(self):
        a = self.doc["attributes"]
        b = self.base.pipe
        m, n = b["wave_repeat_mn"]
        self.wmma_per_tile = m * n * self.slices
        require(
            a["operator"] == "gemm"
            and a["repeat"] == [m, n]
            and a["subtiles"] == self.slices
            and a["waves"] == b["waves_per_tg"]
            and a["tiles"] == b["tiles"]
            and a["slots"] == b.get("rings", {})
            and a["depths"] == b.get("fragment_depths", {})
            and a.get("fragment_pools", []) == [
                [x, size, list(order)]
                for x, size, order in b.get("fragment_pools", ())
            ],
            "GEMM layout drift",
        )
        regs = a["accumulators"]
        require(
            len(regs) == m * n and len({x for r in regs for x in r}) == m * n * 8,
            "aliased accumulator",
        )
        for x, op in zip(self.p.code, self.ops):
            if x.memory:
                require(
                    op and op["address"] == x.text.split(None, 1)[1],
                    "memory binding drift",
                )
            if x.op != self.opcode:
                require(x.kind != "wmma" and not (op and "cell" in op), "matrix opcode drift")
                continue
            require(not x.fixed, "unsupported matrix operands")
            require(op and 0 <= op["cell"] < m * n, "missing GEMM cell")
            c, u = op["cell"], op["sub"]
            i, j = divmod(c, n)
            require(
                op["consumes"] == [["A", i, u], ["B", j, u], ["C", c, u]]
                and op["produces"] == ["C", c, u + 1]
                and set(x.writes) == {f"v{v}" for v in regs[c]}
                and set(x.writes) <= set(x.reads),
                "accumulator binding drift",
            )
        for loop in self.loops:
            self.verify_inputs(loop)
            require(
                loop["period"] == self.period
                and loop["wmma_per_tile"] == self.wmma_per_tile
                and loop["waves"] == a["waves"],
                "loop geometry",
            )
            for q, (lo, hi) in enumerate(self.doc["steps"]):
                coverage = Counter()
                for i in loop["positions"]:
                    if lo <= i < hi and self.p.code[i].op == self.opcode:
                        op = self.ops[i]
                        cell = op["cell"]
                        require(op["sub"] == coverage[cell], "K accumulation order")
                        coverage[cell] += 1
                require(
                    coverage == Counter(dict.fromkeys(range(m * n), self.slices)),
                    "incomplete GEMM phase",
                )
        require(
            len(a["exits"]) == self.period
            and all(self.steady.stop <= x < len(self.p.code) for x in a["exits"]),
            "invalid tail",
        )
        clock = a["clock"]
        require(
            clock["start"] == self.steady.start
            and self.steady.stop <= clock["stop"] < len(self.p.code)
            and not any(x.op == self.opcode for x in self.p.code[clock["stop"] :]),
            "invalid clock interval",
        )
        for q, idx in enumerate(a["exits"]):
            require(
                target(self.p, self.p.code[self.doc["steps"][q][0] - 1]) == idx,
                "exit drift",
            )
            coverage = Counter()
            pc = idx
            while pc < clock["stop"]:
                x = self.p.code[pc]
                if x.op == self.opcode:
                    op = self.ops[pc]
                    require(op["sub"] == coverage[op["cell"]], "tail K order")
                    coverage[op["cell"]] += 1
                nxt = target(self.p, x) if x.op == "s_branch" else pc + 1
                require(pc < nxt <= clock["stop"], "tail does not reach clock stop")
                pc = nxt
            require(
                coverage == Counter(dict.fromkeys(range(m * n), self.slices)),
                "tail coverage",
            )

    def walk(self, tiles, order):
        yield from ((-1, i) for i in order[: self.steady.start])
        for k in range(tiles - 1):
            lo, hi = self.doc["steps"][k % self.period]
            yield from ((k, i) for i in order[lo:hi])
        pc = self.doc["attributes"]["exits"][(tiles - 1) % self.period]
        while pc < len(order):
            x = self.p.code[pc]
            yield (
                (tiles - 1 if pc < self.doc["attributes"]["clock"]["stop"] else tiles),
                pc,
            )
            nxt = target(self.p, x) if x.op == "s_branch" else pc + 1
            require(nxt > pc, "nonterminating tail")
            pc = nxt

    def check(self, order, *, refill_paths=None):
        if refill_paths is not None:
            from asm_opt.micro.refill import validate_order
            validate_order(self.p, order, refill_paths, repair=True)
        p = self.p
        orig = list(range(len(p.code)))
        start, end = self.steady.start, self.steady.stop
        require(
            order[:start] == orig[:start] and order[end:] == orig[end:],
            "changed loop boundary",
        )
        for lo, hi in self.doc["steps"]:
            ids = orig[lo:hi]
            seq = order[lo:hi]
            require(
                seq[0] == lo
                and sorted(seq) == ids
                and all(order[i] == i for i in ids if target(p, p.code[i]) is not None),
                "phase or branch drift",
            )
            if seq != ids:
                require(
                    versions(p.code, seq) == versions(p.code, ids), "register hazard"
                )
                replay_epochs(p, self.graph, ids, seq, refill=refill_paths is not None)
        return [
            dict(tiles=n, tail=(n - 1) % self.period, wmma=n * self.wmma_per_tile)
            for n in sorted({self.base.pipe["tiles"], *range(1, 2 * self.period + 2)})
        ]


def mapping_for(program, baseline, doc):
    """All producers, including imported templates, supply a bound contract."""
    require(isinstance(doc, dict), "missing semantic contract")
    return SemanticMapping(program, baseline, doc)
