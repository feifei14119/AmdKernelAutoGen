"""Rebuild, verify and assemble program states in a gfx1100 search.

Client metadata is opaque. The binding supplies additional operand/path
proofs, re-parses rendered permutations and certifies algorithm equivalence.
Candidate names encode replay steps only; changes must always be witnessed
again on a cold space, including all intermediate states of a composition.
"""

from abc import ABC, abstractmethod
from pathlib import Path

from gpu_sim.fast.bounds import path_evidence
from .. import bursts, harness
from ..core import digest, require
from ..frontend import parse
from . import allocation, depctr, ladder, layered, lgkm, refill, release, vmcnt
from . import composite as composed
from .lineages import interleave
from .proof import certify
from .domain import Domain
from .tiered import advice, compile_paths, proposal_model


class ReplaySpace(ABC):
    """Client proof obligations for an admitted Flat program.

    Subclasses bind transforms (independent proof adapters), mapped (opaque
    semantic context), and the covered program, paths and scopes. Only claim
    capabilities whose dynamic boundaries the client has actually certified.
    """

    timed_prefix = 0  # Optional client proof of fully executed steps in the clock interval.
    transforms = None
    has_steady = False
    has_exits = False

    @abstractmethod
    def prove_semantics(self, order, *, refill):
        """Validate the projected source permutation on all client paths."""

    @staticmethod
    @abstractmethod
    def readback(original, source, order):
        """Reparse the rendered ISA and match instruction identities."""

    @property
    @abstractmethod
    def periods(self):
        """Number of simulated periods for the measured objective."""

    def bind(self, program, contract, model, cfg, symbol, *, waves=4):
        """Start a new search from a verified, versioned ISA contract."""
        self.program = program
        self.ids = list(range(len(program.code)))
        self.cfg, self.symbol = cfg, symbol
        self.contract = contract
        self.state = self.contract.initial(program)
        self.graph = self.state.graph
        self.allowed = set(contract.allowed)
        self.scopes = [list(scope) for scope in contract.scopes]
        self.loops = list(contract.paths)
        self.groups = list(contract.groups)
        self.domain = Domain(
            program, self.graph, self.allowed, self.scopes, self.groups,
            wait_level=cfg["wait_level"],
        )
        self.model = model
        self.launch_waves = waves
        self.paths = compile_paths(program, self.loops, proposal_model(self))
        self.imported = []
        self.initialize_controls()

    def initialize_controls(self):
        """Rebuild the unmodified program and non-positional initial trials."""
        f, cfg = self.program, self.cfg
        self.controls = {}
        for fam, child, proof in bursts.stronger_waits(f, self.loops):
            self.controls[fam] = child, proof, self.loops
        for fam, source, proof in bursts.variants(f, self.loops):
            self.controls[fam] = (
                parse(source),
                proof,
                bursts.remap_loops(self.loops, proof),
            )
        if (
            cfg.get("strategy", "full") not in ("legacy", "random")
            and cfg["wait_level"] >= 2
        ):
            for fam, child, proof in bursts.wait_neighbors(f, self.loops):
                self.controls[fam] = child, proof, self.loops
        self.base = self.spec("asm", self.ids, None)

    def bridge_streams(self, parent, loops, extra, allowed, scopes, *, fixed_only=False, scheduler=None):
        from asm_opt.micro import bridge
        plugin = self.transforms.generations

        options = dict(allowed=allowed, scopes=scopes, fixed_only=fixed_only, scheduler=scheduler,
                       model=proposal_model(self) if hasattr(self, "model") else None)
        yield bridge.variants(parent, loops, extra=extra, **options)
        if not fixed_only:
            yield bridge.variants(parent, loops, extra=extra, rotation=True, **options)
            yield bridge.variants(parent, loops, extra=extra, shelter=True, **options)
        if parent.code[0].dep_mode != 2:
            return
        narrowed = tuple(plugin.fifo_constraints(parent, extra))
        if len(narrowed) == len(extra):
            return
        guards = set(extra).difference(narrowed)

        def fifo_bridges(rotation=False, shelter=False):
            for proposal in bridge.variants(parent, loops, extra=narrowed, fifo=True, rotation=rotation, shelter=shelter, **options):
                seq = proposal[2]["depctr"]["merged_order"]
                pos = {j: i for i, j in enumerate(seq)}
                if any(pos[e.src] > pos[e.dst] for e in guards):
                    yield proposal

        yield fifo_bridges()
        if not fixed_only:
            yield fifo_bridges(True)
            yield fifo_bridges(shelter=True)

    def frontiers(self, order):
        return self.generations(order, frontier_plan=True)

    def periodic_controls(self, order, *, target=None):
        from functools import partial
        from ..preschedule.periodic import merge_orders
        schedule = partial(merge_orders, timing=getattr(self, "timing", None), parent=order, target=target)
        return self.generations(order, frontier_plan=True, scheduler=schedule)

    def generations(self, order, *, frontier_plan=False, scheduler=None):
        """Merge only after independently certifying the permutation parent."""
        from asm_opt.micro import generations
        plugin = self.transforms.generations

        family = "asm" if order == self.ids else "permutation"
        parent, proof = self.prove(dict(family=family, order=order))
        # Use the admitted graph. Operator edges already include any extra
        # path restrictions supplied by the adapter.
        original = (e for e in self.graph["edges"] if e.origin != "isa" or e.kind == "Semantic")
        extra = tuple(plugin.constraints(parent, order, original))
        from asm_opt.micro import frontier

        generator = frontier.variants if frontier_plan else generations.variants
        policies = ({},) if frontier_plan else ({}, {"grouped": True}, {"borrow": True})
        variants = [] if scheduler else [
            generator(
                parent, self.loops, allowed=self.allowed, scopes=self.scopes, extra=extra, **policy
            )
            for policy in policies
        ]
        if frontier_plan:
            variants.extend(self.bridge_streams(
                parent, self.loops, extra, self.allowed, self.scopes,
                fixed_only=bool(scheduler), scheduler=scheduler,
            ))
        seen = set()
        for name, child, change in interleave(variants):
            key = digest(child.source)
            if key in seen:
                continue
            seen.add(key)
            replay = plugin.replay(
                parent, child, change, extra, self.allowed, self.scopes, loops=self.loops
            )
            tag = name + "@" + digest(order)[:16]
            record = dict(change, permutation=proof, order=order, generation_replay=replay)
            self.controls[tag] = child, record, self.loops
            yield tag

    def renamed(self, order):
        parent, proof = self.prove(dict(family="asm" if order == self.ids else "permutation", order=order))
        from itertools import chain
        for name, child, change in chain(
            allocation.repeated(parent, self.loops), allocation.variants(parent, self.loops)
        ):
            tag = name + "@" + digest(order)[:16]
            self.controls[tag] = (child, dict(change, permutation=proof, order=order), self.loops)
            yield tag

    def continue_control(self, source, order):
        """Rebuild the permutation and control independently. Never copy stale sites."""
        from asm_opt.micro.continuation import matching

        controls = self.control_generator(source["family"])
        variants = ((tag, self.controls[tag][1]) for tag in controls(order))
        return matching(source, order, variants)

    def after_schedule(self, order, source):
        require(self.cfg["wait_level"] >= 2, "secondary wait layer disabled")
        require(source.startswith(("rename_", "depctr_", "refill_", "frontier_", "lgkm_", "vmcnt_", "ladder_"))
                and "@" not in source and "+" not in source, "unknown layer source")
        suffix = "@" + digest(order)[:16]
        family = source if source.startswith("refill_") else source + suffix
        if not family.startswith("refill_"):
            self.restore_control(family, order)
            require(family in self.controls, "missing layer parent")
        parent, base = self.prove(dict(family=family, order=order))
        loops = bursts.remap_loops(self.loops, base)
        previous = base.get("ladder", {}).get("counter")
        if "vmcnt" in base or "lgkm" in base:
            previous = "vm" if "vmcnt" in base else "lgkm"
        for name, child, change, paths in layered.variants(parent, loops, previous=previous):
            tag = "layer+" + source + "+" + name + suffix
            record = dict(order=order, layer=change, prefix=family, prefix_proof=base)
            self.controls[tag] = child, record, paths
            yield tag

    def queue_domain(self, order, source):
        """Keep a proven wait edit while rebuilding legal compute intervals."""
        plugin = self.transforms.generations

        parts = source.split("+")
        stacked = len(parts) == 3 and parts[0] == "layer"
        require(self.cfg["wait_level"] >= 2 and "@" not in source
                and (stacked or len(parts) == 1)
                and all(x.startswith(("lgkm_", "vmcnt_", "ladder_"))
                        for x in (parts[1:] if stacked else parts)),
                "invalid scheduling prefix")
        suffix = "@" + digest(order)[:16]
        family = source + suffix
        parent, base = self.prove(dict(family=family, order=order))
        stages = [(parent, base)]
        if stacked:
            mid, first = self.prove(dict(family=base["prefix"], order=order))
            require(first == base["prefix_proof"] and "layer" not in first, "first wait drift")
            stages = [(mid, first), (parent, base["layer"])]
        loops, allowed, scopes = self.loops, self.allowed, self.scopes
        extra = (e for e in self.graph["edges"] if e.origin != "isa" or e.kind == "Semantic")
        positions = order
        for program, edit in stages:
            loops = bursts.remap_loops(loops, edit)
            allowed, scopes, extra = plugin.reindex_after_waits(
                program, positions, edit, allowed, scopes, extra
            )
            positions = list(range(len(program.code)))
        require(loops == self.controls[family][2], "post-wait path drift")
        return family, parent, base, loops, allowed, scopes, extra

    def after_waits(self, order, source):
        plugin = self.transforms.generations

        family, parent, base, loops, allowed, scopes, extra = self.queue_domain(order, source)
        suffix = "@" + digest(order)[:16]
        streams = self.bridge_streams(parent, loops, extra, allowed, scopes, fixed_only=True)
        for name, child, change in interleave(list(streams)):
            replay = plugin.replay(parent, child, change, extra, allowed, scopes, loops=loops)
            tag = "weave+" + source + "+" + name + suffix
            record = dict(order=order, layer=change, prefix=family, prefix_proof=base,
                          generation_replay=replay)
            self.controls[tag] = child, record, loops
            yield tag

    def slides(self, order, source, marker, edits, *, seed=None):
        """A positional edit retains the complete certified wait prefix."""
        from asm_opt.micro import slide
        plugin = self.transforms.generations

        family, parent, base, loops, allowed, scopes, extra = self.queue_domain(order, source)
        suffix = "@" + digest(order)[:16]
        seq = list(range(len(parent.code)))
        if marker != "plain":
            require(marker.startswith("frontier_bridge_") and "@" not in marker, "bad slide start")
            start = "weave+" + source + "+" + marker + suffix
            self.restore_control(start, order)
            seq = self.controls[start][1]["layer"]["depctr"]["merged_order"]
        args = (parent, loops, allowed, scopes, tuple(plugin.fifo_constraints(parent, extra)))
        steps = []
        for token in edits:
            a,b = token.removeprefix("*").split(".")
            steps.append((int(a),int(b)) + ((True,) if token.startswith("*") else ()))
        require(len(steps) <= 8, "slide depth exceeded")
        if steps:
            child, change = slide.replay(*args, seq, steps)
            seq = change["depctr"]["merged_order"]
        if seed is None:
            require(steps, "missing slide edit")
            options = [(None, child, change)]
        elif len(steps) < 8:
            options = interleave([
                slide.candidates(*args, seq, seed, limit=8),
                slide.candidates(*args, seq, seed, limit=4, repeated=True),
            ])
        else:
            return
        for edit, child, change in options:
            replay = plugin.replay(parent, child, change, extra, allowed, scopes, loops=loops)
            actions = steps + ([edit] if edit else [])
            name = "~".join([marker] + [
                ("*" if len(step)==3 else "") + f"{step[0]}.{step[1]}" for step in actions
            ])
            tag = "slide+" + source + "+" + name + suffix
            record = dict(order=order, layer=change, prefix=family, prefix_proof=base,
                          generation_replay=replay)
            self.controls[tag] = child, record, loops
            yield tag

    def terminal(self, order, source):
        from asm_opt.micro import bridge
        terminal = self.transforms.terminal

        require(not source.startswith("terminal+") and self.cfg["wait_level"] >= 2,
                "invalid terminal prefix")
        parent, proof = self.prove(dict(family=source, order=order))
        paths, allowed, scopes = terminal.domain(self.mapped, parent)
        if source in self.controls:
            loops = self.controls[source][2]
        else:
            loops = bursts.remap_loops(self.loops, proof)
        for name, child, change in bridge.variants(
            parent, paths, allowed=allowed, scopes=scopes, fixed_only=True,
            fifo=True, model=proposal_model(self)
        ):
            replay = terminal.certify(self.mapped, parent, child, change)
            tag = "terminal+" + name + "+" + source + "@" + digest(order)[:16]
            record = dict(order=order, terminal=change, prefix=source,
                          prefix_proof=proof, terminal_replay=replay)
            self.controls[tag] = child, record, loops
            yield tag

    def addresses(self, order):
        from ..actions.address_space import proposals
        require(order == self.ids, "invalid address parent")
        # A cold request may seek many tags on one identity parent. Reuse
        # the iterator, never a serialized permit or another Space's graph.
        if not hasattr(self, "_address_tags") or not all(
                tag in self.controls for tag in self._address_tags):
            self._address_tags = []
            self._address_stream = proposals(self, order)
        yield from self._address_tags
        for tag in self._address_stream:
            self._address_tags.append(tag)
            yield tag

    def anchors(self, order, *, cycle=False, hall=False, color=False):
        """Recreate guards from the admitted baseline and its dynamic boundaries."""
        from asm_opt.micro import anchors
        plugin = self.transforms.anchors

        require(order == self.ids and self.cfg["wait_level"] >= 2, "invalid guard parent")
        p, base = self.prove(dict(family="asm", order=order))
        edges = tuple(e for e in self.graph["edges"] if e.origin != "isa" or e.kind == "Semantic")
        extra = tuple(plugin.constraints(p, edges, fifo=True))
        kwargs = dict(allowed=self.allowed, scopes=self.scopes, extra=extra, fifo=True)
        suffix = "@" + digest(order)[:16]
        seen = set()
        from asm_opt.micro import coverage
        if hall or color:
            from asm_opt.micro import lead_cut
            flag = "lead_color" if color else "lead_cut"
            require(self.cfg.get(flag) is True, "lead cut disabled")
            generate = lead_cut.colored if color else lead_cut.variants
            choices = generate(
                p, self.loops, proposal_model(self), **kwargs
            )
        else:
            choices = coverage.variants(p, self.loops, **kwargs) if cycle else interleave([
                anchors.variants(p, self.loops, **kwargs),
                anchors.rotated(p, self.loops, **kwargs),
            ])
        for name, child, change in choices:
            if child.source in seen:
                continue
            seen.add(child.source)
            replay = plugin.replay(p, child, change, edges, self.allowed, self.scopes, loops=self.loops)
            tag = name + suffix
            proof = dict(change, permutation=base, order=order, anchor_replay=replay)
            self.controls[tag] = child, proof, bursts.remap_loops(self.loops, change)
            yield tag

    def duplex(self, order):
        from asm_opt.micro import duplex
        plugin = self.transforms.duplex

        require(order == self.ids and self.cfg["wait_level"] >= 2, "invalid duplex parent")
        p, base = self.prove(dict(family="asm", order=order))
        edges = tuple(e for e in self.graph["edges"] if e.origin != "isa" or e.kind == "Semantic")
        extra = tuple(plugin.constraints(p, edges))
        for name, child, change in duplex.variants(
            p, self.loops, allowed=self.allowed, scopes=self.scopes, extra=extra
        ):
            stamp = plugin.replay(p, child, change, edges, self.allowed, self.scopes, loops=self.loops)
            tag = name + "@" + digest(order)[:16]
            proof = dict(change, permutation=base, order=order, duplex_replay=stamp)
            self.controls[tag] = child, proof, self.loops
            yield tag

    def colorings(self, order):
        """Keep the exact admitted PC order and recheck every changed operand."""
        from asm_opt.micro import coloring

        require(order == self.ids and self.cfg["wait_level"] >= 2, "invalid coloring parent")
        p, base = self.prove(dict(family="asm", order=order))
        kwargs = dict(allowed=self.allowed, scopes=self.scopes)
        for name, child, change in coloring.variants(p, self.loops, **kwargs):
            edits = sorted(map(int, change["depctr"]["limits"]))
            expected, record = coloring.replay(
                p, self.loops, change["allocation"]["batch"], edits, **kwargs
            )
            require(record == change and expected.source == child.source and expected.code == child.code,
                    "coloring replay drift")
            tag = name + "@" + digest(order)[:16]
            proof = dict(change, permutation=base, order=order,
                         coloring_replay=digest([record, child.source, self.loops]))
            self.controls[tag] = child, proof, self.loops
            yield tag

    def alternations(self, order):
        """Open request slots with independently replayed input lifetimes."""
        from asm_opt.micro import alternation
        plugin = self.transforms.anchors

        require(order == self.ids and self.cfg["wait_level"] >= 2, "invalid alternation parent")
        p, base = self.prove(dict(family="asm", order=order))
        edges = tuple(e for e in self.graph["edges"] if e.origin != "isa" or e.kind == "Semantic")
        extra = tuple(plugin.constraints(p, edges, fifo=True))
        suffix = "@" + digest(order)[:16]
        for name, child, change in alternation.variants(
            p, self.loops, allowed=self.allowed, scopes=self.scopes, extra=extra
        ):
            replay = plugin.replay(p, child, change, edges, self.allowed, self.scopes, loops=self.loops)
            tag = name + suffix
            proof = dict(change, permutation=base, order=order, anchor_replay=replay)
            self.controls[tag] = child, proof, bursts.remap_loops(self.loops, change)
            yield tag

    def lookahead(self, order, *, joint=False, chain=False):
        from asm_opt.micro import lookahead, matching
        plugin = self.transforms.anchors

        require(order == self.ids and self.cfg["wait_level"] >= 2, "invalid independent parent")
        p, base = self.prove(dict(family="asm", order=order))
        edges = tuple(e for e in self.graph["edges"] if e.origin != "isa" or e.kind == "Semantic")
        extra = tuple(plugin.constraints(p, edges, fifo=True))
        generate = matching.variants if joint else lookahead.variants
        if chain:
            from asm_opt.micro import carry
            require(not joint and self.cfg.get("carry_release") is True, "disabled carry release")
            generate = carry.variants
        for name, child, change in generate(
            p, self.loops, allowed=self.allowed, scopes=self.scopes, extra=extra
        ):
            stamp = plugin.replay(p, child, change, edges, self.allowed, self.scopes, loops=self.loops)
            tag = name + "@" + digest(order)[:16]
            record = dict(change, permutation=base, order=order, anchor_replay=stamp)
            self.controls[tag] = child, record, self.loops
            yield tag

    def consumers(self, order):
        """Use current data flow to propose full-wait parents before any timing."""
        from asm_opt.micro import lead, relay
        plugin = self.transforms.anchors

        require(order == self.ids and self.cfg["wait_level"] >= 2, "invalid consumer parent")
        p, base = self.prove(dict(family="asm", order=order))
        edges = tuple(e for e in self.graph["edges"] if e.origin != "isa" or e.kind == "Semantic")
        for module, fifo in ((lead, False), (relay, True)):
            extra = tuple(plugin.constraints(p, edges, fifo=fifo))
            for name, child, change in module.variants(
                p, self.loops, allowed=self.allowed, scopes=self.scopes, extra=extra
            ):
                stamp = plugin.replay(p, child, change, edges, self.allowed, self.scopes, loops=self.loops)
                tag = name + "@" + digest(order)[:16]
                record = dict(change, permutation=base, order=order, anchor_replay=stamp)
                self.controls[tag] = child, record, bursts.remap_loops(self.loops, change)
                yield tag

    def witnessed(self, order, source):
        from asm_opt.micro import witness
        plugin = self.transforms.witness

        require(self.cfg["wait_level"] >= 2 and
                not source.startswith(("witness+", "terminal+", "refill_", "retire+", "polish+") + composed.NO_WITNESS), "unsupported witness parent")
        parent, base = self.prove(dict(family=source, order=order))
        loops, allowed = self.loops, self.allowed
        layers = ()
        if source.startswith("bundle_"):
            from ..actions.continuation import coordinates
            require(base.get("bundle"), "missing bundle proof")
            layers = (base["prefix_proof"].get("guards", []),)
            loops = self.controls[source][2]
            frame = coordinates(order, base)
            frame.verify(parent, loops, self.loops, self.scopes)
            allowed = {i for i, owner in enumerate(frame.owner) if owner in self.allowed}
        elif source.startswith("relay_"):
            require(base["depctr"]["repair"] is True and base["anchor_replay"], "missing relay replay")
            guards = base["guards"]
            layers = (guards,)
            loops = bursts.remap_loops(self.loops, base)
            require(loops == self.controls[source][2] and set(guards) <= self.allowed,
                    "relay scope drift")
            from bisect import bisect_left
            allowed = {i + bisect_left(guards, i) + int(i in guards) for i in self.allowed}
            allowed.update(i + k for k, i in enumerate(guards))
        elif len(parent.code) != len(self.program.code):
            # Only accept independently replayed single or stacked queue
            # edits. A family string or a total length delta cannot map a PC.
            stem = source.rsplit("@", 1)[0]
            family, q, proof, loops, allowed, _, _ = self.queue_domain(order, stem)
            require(family == source and proof == base and q.source == parent.source,
                    "witness parent projection drift")
            stages = (base["prefix_proof"], base["layer"]) if "layer" in base else (base,)
            layers = tuple(stage.get("guards", []) for stage in stages)
        active = plugin.window(self.mapped, parent, allowed, loops, layers=layers)
        for kind, child, change in witness.variants(parent, active):
            paths, stamp = plugin.certify(
                self.mapped, parent, child, allowed, loops, change, layers=layers
            )
            tag = "witness+" + kind + "+" + source + "@" + digest(order)[:16]
            record = dict(order=order, witness=change, prefix=source,
                          prefix_proof=base, witness_replay=stamp)
            self.controls[tag] = child, record, paths
            yield tag

    def after_release(self, order, source):
        """Rebuild queue waits in the proven partial-release coordinates."""
        require(source.startswith(("witness+", "bundle_")) and self.cfg["wait_level"] >= 2,
                "invalid post-release parent")
        parent, proof = self.prove(dict(family=source, order=order))
        require(proof.get("bundle") or proof.get("witness_replay") and "witness" in proof,
                "unverified post-release parent")
        loops = self.controls[source][2]
        suffix = "@" + digest(order)[:16]
        for counter, prefix in (("lgkm", True), ("lgkm", False), ("vm", False)):
            for name, child, change in ladder.variants(
                parent, loops, limit=2, counter=counter, indexed_writes=prefix
            ):
                tag = "retire+" + name + "+" + source + suffix
                record = dict(order=order, layer=change, prefix=source, prefix_proof=proof)
                self.controls[tag] = child, record, bursts.remap_loops(loops, change)
                yield tag

    def control_generator(self, family):
        if family.startswith(composed.PREFIXES):
            return composed.restore(self, family)
        if family.startswith("scalarflow_") and "@" in family:
            from functools import partial
            from ..actions.scalars import variants
            return partial(variants, self, source=family.rsplit("@", 1)[0].split("+", 1)[1])
        if family.startswith("bundle_"):
            from functools import partial
            from ..actions.bundles import variants
            return partial(variants, self, source=family.rsplit("@", 1)[0].split("+", 1)[1])
        if family.startswith("polish+"):
            from ..actions.continuation import extend
            from functools import partial
            _, edits, source = family.rsplit("@", 1)[0].split("+", 2)
            return partial(extend, self, source=source, tokens=edits.split("~"))
        if family.startswith("retire+"):
            from functools import partial
            source = family.rsplit("@", 1)[0].split("+", 2)[2]
            return partial(self.after_release, source=source)
        if family.startswith("witness+"):
            from functools import partial
            return partial(self.witnessed, source=family.rsplit("@",1)[0].split("+",2)[2])
        if family.startswith(("anchors_lead_consumer_", "relay_")):
            return self.consumers
        if family.startswith("carry_"):
            from functools import partial
            return partial(self.lookahead, chain=True)
        if family.startswith("matching_"):
            from functools import partial
            return partial(self.lookahead, joint=True)
        if family.startswith("lookahead_"):
            return self.lookahead
        if family.startswith("lead_queue+"):
            from functools import partial
            from ..actions.queue_lead import variants
            return partial(variants, self, source=family.split("+", 2)[1])
        if family.startswith("anchors_color_"):
            from functools import partial
            return partial(self.anchors, color=True)
        if family.startswith("anchors_hall_"):
            from functools import partial
            return partial(self.anchors, hall=True)
        if family.startswith("anchors_cycle_"):
            from functools import partial
            return partial(self.anchors, cycle=True)
        if family.startswith("duplex_"):
            return self.duplex
        if family.startswith("coloring_"):
            return self.colorings
        if family.startswith("alternate_"):
            return self.alternations
        if family.startswith("anchors_"):
            return self.anchors
        if family.startswith(("addr+", "addr_wait+", "addr_motion+")):
            return self.addresses
        if family.startswith("terminal+"):
            from functools import partial
            return partial(self.terminal, source=family.rsplit("@",1)[0].split("+",2)[2])

        if family.startswith("slide+"):
            from functools import partial
            source, spec = family.split("@")[0][6:].rsplit("+",1)
            marker, *edits = spec.split("~")
            return partial(self.slides, source=source, marker=marker, edits=edits)

        if family.startswith("weave+"):
            from functools import partial
            return partial(self.after_waits, source=family.split("+", 1)[1].rsplit("+", 1)[0])

        if family.startswith("layer+"):
            from functools import partial
            return partial(self.after_schedule, source=family.split("+")[1])
        if family.startswith("ladder_"):
            return self.ladders
        if family.startswith("vmcnt_"):
            return self.partial_vm
        if family.startswith("lgkm_"):
            return self.partial
        if family.startswith(("frontier_bridge_periodic_", "frontier_bridge_fifo_periodic_")):
            # Replay exactly the recorded policy. Continuing one parent
            # must not expand every sibling on every positional edit.
            from functools import partial
            recipe = family.rsplit("@", 1)[0].removeprefix("frontier_bridge_")
            return partial(self.periodic_controls, target=recipe.removeprefix("fifo_"))
        if family.startswith("frontier_"):
            return self.frontiers
        if family.startswith("rename_generations_"):
            return self.generations
        if family.startswith("rename_"):
            return self.renamed
        if family.startswith("depctr_join_"):
            return self.joined
        return self.retimed if family.startswith("depctr_") else self.compound

    def ladders(self, order):
        require(self.cfg["wait_level"] >= 2, "staged waits disabled")
        parent, proof = self.prove(dict(family="asm" if order == self.ids else "permutation", order=order))
        for name, child, change in interleave([
            ladder.variants(parent, self.loops, limit=4, counter="lgkm"),
            ladder.variants(parent, self.loops, limit=4, counter="vm"),
            ladder.variants(parent, self.loops, limit=4, counter="lgkm", indexed_writes=True),
        ]):
            tag = name + "@" + digest(order)[:16]
            self.controls[tag] = (
                child, dict(change, permutation=proof, order=order),
                bursts.remap_loops(self.loops, change),
            )
            yield tag

    def partial_vm(self, order):
        return self.partial(order, policy=vmcnt)

    def partial(self, order, *, policy=lgkm):
        require(self.cfg["wait_level"] >= 2, "partial wait disabled")
        parent, proof = self.prove(dict(family="asm" if order == self.ids else "permutation", order=order))
        for name, child, change in interleave([
            policy.variants(parent, self.loops), policy.split_variants(parent, self.loops)
        ]):
            tag = name + "@" + digest(order)[:16]
            self.controls[tag] = (
                child, dict(change, permutation=proof, order=order),
                bursts.remap_loops(self.loops, change),
            )
            yield tag

    def joined(self, order):
        return self.retimed(order, joins=release.frontiers(self.domain, self.loops, order))

    def retimed(self, order, *, joins=None):
        parent, proof = self.prove(dict(family="asm" if order == self.ids else "permutation", order=order))
        for name, child, change in depctr.variants(parent, self.loops, joins=joins):
            tag = name + "@" + digest(order)[:16]
            self.controls[tag] = (child, dict(change, permutation=proof, order=order), self.loops)
            yield tag

    def compound(self, order):
        """Prove permutation first. Then apply only independent monotone fixes."""
        control, proof = self.prove(dict(family="permutation", order=order))
        suffix = "@" + digest(order)[:16]
        for name, text, hints in bursts.variants(control, self.loops):
            tag = name + suffix
            self.controls[tag] = (
                parse(text),
                dict(hints, permutation=proof, order=order),
                bursts.remap_loops(self.loops, hints),
            )
            yield tag
        if self.cfg["wait_level"] >= 2:
            for name, child, metadata in bursts.stronger_waits(control, self.loops):
                # Binary checker keys are original instruction IDs, not new PCs.
                fixes = {
                    str(order[int(i)]): v for i, v in metadata["stronger_waits"].items()
                }
                tag = name + suffix
                self.controls[tag] = (
                    child,
                    dict(stronger_waits=fixes, permutation=proof, order=order),
                    self.loops,
                )
                yield tag

    def restore_control(self, family, order):
        require("prune_wait+" not in family.removeprefix("prune_wait+"), "wait deletion must be final")
        if "@" in family and family not in self.controls:
            generator = self.control_generator(family)
            require(family in generator(order), "unknown composed control")

    def spec(self, family, order, parent):
        self.restore_control(family, order)
        control = family in self.controls
        key = digest([self.symbol, order, family if control else None])
        if family.startswith("refill_"):
            child, proof = self.prove(dict(family=family, order=order))
            loops = bursts.remap_loops(self.loops, proof)
            paths = compile_paths(child, loops, proposal_model(self))
            seq = list(range(len(child.code)))
        elif control:
            child, _, loops = self.controls[family]
            paths = compile_paths(child, loops, proposal_model(self))
            seq = list(range(len(child.code)))
        else:
            paths, seq = self.paths, order
        estimate = advice(paths, seq)
        if self.cfg.get("sim_filter"):
            estimate.update(path_evidence(paths, seq, self.periods, self.timed_prefix))
        return dict(
            id=key,
            order=order,
            family=family,
            parent=parent,
            prediction=estimate["period"] * self.periods if estimate["advisory_rank"] else None,
            model_assessment=estimate,
            symbol=self.symbol,
        )

    def prove(self, row):
        f, order, family = self.program, row["order"], row["family"]
        refilling = family.startswith("refill_")
        self.restore_control(family, order)
        if family in self.controls:
            child, proof, _ = self.controls[family]
            require(order == proof.get("order", self.ids), "control drift")
            proof = dict(proof, control=digest([self.symbol, order, None]))
        elif family == "asm":
            require(order == self.ids, "baseline order")
            child, proof = f, {}
        else:
            proof = certify(
                f,
                self.graph,
                order,
                {},
                self.allowed,
                self.cfg["wait_level"],
                self.scopes,
                refill_paths=self.loops if refilling else None,
            )
            if refilling:
                child, guards = refill.validate_order(f, order, self.loops, repair=True)
                require(guards == proof["guards"], "extra drain drift")
            else:
                if hasattr(self, "state"):  # old direct proof fixtures bypass bind()
                    self.state.verify_permutation(order)
                child = self.readback(f, f.render(order, flat=True), order)
        path_proof = proof["prefix_proof"] if "terminal" in proof else proof
        if refilling or proof.get("prefix", "").startswith("refill_") or path_proof.get("prefix","").startswith("refill_"):
            paths = self.prove_semantics(order, refill=True)
        else:
            paths = self.prove_semantics(order, refill=False)
        return child, dict(proof, paths=digest(paths))

    def _assemble(self, d, row, child, proof, original):
        if row["family"].startswith("lead_queue+"):
            from ..actions.queue_lead import assemble
            return assemble(self, d, row, child, proof, original)
        edits = composed.BY_NAME.keys() & proof.keys()
        if edits:
            require(len(edits) == 1, "ambiguous composite proof")
            adapter = composed.BY_NAME[next(iter(edits))].adapter
            return adapter.assemble(self, d, row, child, proof, original)
        if "duplex" in proof:
            from asm_opt.micro import duplex
            require(original is not None and proof["duplex_replay"], "missing duplex baseline")
            order = proof["duplex"]["order"]
            built = harness.build(d / "build", child.source, self.name, order)
            duplex.check_binary(original, built, proof)
            return built
        if "scalar_flow" in proof:
            from ..actions.scalars import assemble
            return assemble(self, d, row, child, proof, original)
        if "bundle" in proof:
            from ..actions.bundles import assemble
            return assemble(self, d, row, child, proof, original)
        if "polish" in proof:
            require(original is not None, "missing polish baseline")
            prefix = dict(family=proof["prefix"], order=row["order"])
            parent, base = self.prove(prefix)
            require(base == proof["prefix_proof"] and "polish" not in base,
                    "polish parent drift")
            subdir = d / "polish"
            subdir.mkdir()
            control = self._assemble(subdir, prefix, parent, base, original)
            order, fixes = depctr.binary_order(list(range(len(parent.code))), proof["polish"])
            require(not fixes, "polish changed wait")
            built = harness.build(d / "build", child.source, self.name, order)
            harness.check_binary(control, built, {})
            return built
        if "witness" in proof:
            from asm_opt.micro import witness
            require(original is not None,"missing witness parent")
            prefix = dict(family=proof["prefix"],order=row["order"])
            parent, base = self.prove(prefix)
            require(base == proof["prefix_proof"] and "witness" not in base,"witness prefix drift")
            subdir = d / "witness"
            subdir.mkdir()
            control = self._assemble(subdir, prefix, parent, base, original)
            ids = witness.order(parent,proof["witness"])
            built = harness.build(d / "build", child.source,self.name,ids)
            witness.check_binary(control,built,proof["witness"])
            return built
        if "address" in proof:
            from asm_opt.micro import address
            require(original is not None and row["order"] == self.ids, "address control missing")
            built = harness.build(d / "build", child.source, self.name, proof["address"]["order"])
            address.check_binary(original, built, proof)
            return built
        if "terminal" in proof:
            require(original is not None, "missing terminal control")
            prefix = dict(family=proof["prefix"], order=row["order"])
            parent, base = self.prove(prefix)
            require(base == proof["prefix_proof"] and "terminal" not in base,
                    "terminal control drift")
            subdir = d / "terminal"
            subdir.mkdir()
            control = self._assemble(subdir, prefix, parent, base, original)
            order, fixes = depctr.binary_order(list(range(len(parent.code))), proof["terminal"])
            require(not fixes, "terminal wait drift")
            built = harness.build(d / "build", child.source, self.name, order)
            harness.check_binary(control, built, {})
            return built
        if "layer" in proof:
            require(original is not None, "missing original binary for wait layer")
            prefix = dict(family=proof["prefix"], order=row["order"])
            parent, base = self.prove(prefix)
            require(base == proof["prefix_proof"] and (
                "layer" not in base or (row["family"].startswith(("weave+", "slide+", "addr_motion+"))
                and proof["prefix"].startswith(("layer+", "addr_wait+")) and "depctr" in proof["layer"])
            ), "wait prefix drift")
            subdir = d / "intermediate"
            subdir.mkdir()
            control = self._assemble(subdir, prefix, parent, base, original)
            if "depctr" in proof["layer"]:
                require(row["family"].startswith(("weave+", "slide+", "addr_motion+")) and "allocation" not in proof["layer"],
                        "unexpected post-wait transform")
                order, fixes = depctr.binary_order(list(range(len(parent.code))), proof["layer"])
                require(not fixes, "post-wait edit changed limits")
                built = harness.build(d / "build", child.source, self.name, order)
                harness.check_binary(control, built, {})
                return built
            order = layered.mapping(parent, proof["layer"])
            built = harness.build(d / "build", child.source, self.name, order)
            layered.check_binary(control, built, proof["layer"])
            return built
        mapped, wait_fixes = depctr.binary_order(row["order"], proof)
        inserted = [dict(start=i) for i in proof.get("guards", [])]
        order = bursts.expanded_order(mapped, inserted or proof.get("clauses", []))
        built = harness.build(Path(d) / "build", child.source, self.name, order)
        if original and "allocation" in proof:
            a = proof["allocation"]
            if a["before"] != a["after"]:
                # Compare against a separately assembled control with only
                # the two audited VGPR declarations changed.
                control = allocation.resize(self.program.source, a["before"], a["after"])
                enlarged = harness.build(Path(d) / "resized", control, self.name, self.ids)
                require([x["encoding"] for x in enlarged["pcs"]] == [x["encoding"] for x in original["pcs"]], "resize changed ISA")
                original = enlarged
            wait_fixes.update(allocation.binary_fixes(original, row["order"], a))
            require(all(len(x["encoding"]) == len(original["pcs"][x["id"]]["encoding"]) for x in built["pcs"]), "rename changed width")
        if original:
            if "ladder" in proof:
                ladder.check_binary(original, built, proof, row["order"])
            elif "vmcnt" in proof:
                vmcnt.check_binary(original, built, proof, row["order"])
            elif "lgkm" in proof:
                lgkm.check_binary(original, built, proof, row["order"])
            elif inserted:
                bursts.check_hints(original, built, inserted, drains=True)
            elif proof.get("clauses"):
                bursts.check_hints(original, built, proof["clauses"])
            else:
                harness.check_binary(
                    original,
                    built,
                    {int(i): v for i, v in proof.get("stronger_waits", {}).items()} | wait_fixes,
                )
        return built
