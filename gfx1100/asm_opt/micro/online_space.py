"""Bounded, proof-carrying search across measured and generated lineages.

The client supplies semantic proofs and measured paths. All operator-independent
policy (generators, budgets, selection and parent feedback) lives here. A
proposal is never promoted by the cost model. Every selected edit must pass
proof, assembly and runtime validation before it has a measurement.
"""

from abc import abstractmethod
from dataclasses import replace
from itertools import chain, islice
from random import Random
from time import monotonic

from ..core import require, digest
from ..reorder import edit
from . import agenda, cyclic, phase, refill, release
from . import composite as composed
from .lineages import parent_priority, rotate, interleave, plain_sources, parent_streams, joint_priority
from .online_replay import ReplaySpace
from .positions import proposals, nominate
from .cuts import sweep
from .quotas import reserve
from .directions import constraints, directions, external
from .feedback import (
    descendants,
    refinement_seed,
    elites,
    directions_prior,
    neighbors,
    signature,
    trace_competition,
    trace_misses,
    choose,
    quality,
)
from .neighborhood import Limits
from .screening import screen, trusted


class OnlineSpace(ReplaySpace):
    """One admitted program, with externally supplied dynamic paths."""

    @abstractmethod
    def portfolio(self, seed, limits):
        """Return general proposals scored with the client's execution paths."""

    def generate(self, hist, round_id, n, seed, fast_budget, advisor=None):
        cfg = self.cfg
        if cfg.get("periodic_seeds"):
            if not round_id:
                from ..preschedule.warm_start import prepare
                require(not hist, "periodic pass requires a fresh baseline")
                return prepare(self, min(n, cfg["periodic_seeds"]), fast_budget)
            round_id -= 1
        rng = Random(seed)
        seen = {r["id"] for r in hist} | {self.base["id"]}
        # A control transformation can undo a proposed permutation. Its
        # recipe ID still changes, even when the resulting Flat program is
        # byte-for-byte identical to a measured parent from this run.
        measured_sources = {r["source_sha256"] for r in hist if r.get("source_sha256")}
        if cfg.get("static_proposals"):
            # Ablation only: retain deduplication but no measured parents or rewards.
            hist = []
        # A compacted program remains eligible to win but has no child stream.
        hist = [r for r in hist if not r["family"].startswith("prune_wait+")]
        pool = []
        stats = dict(fast=0, rejected=[], duplicate=0)
        weight = quality(hist)["weight"]
        strategy = cfg.get("strategy", "full")
        available = [
            r
            for r in hist
            if r["order"] != self.ids and not r.get("proof", {}).get("allocation") and self.domain.accepts(r["order"])
        ]
        elite = (
            elites(available, cfg["elite"])
            if strategy != "legacy"
            else sorted(available, key=lambda r: r["cycles"])[: cfg["elite"]]
        )
        records_by_move = {}
        strong = cfg.get("references", {}).get(self.symbol)
        if strong:
            require(
                strong["base"] == self.base["source_sha256"], "reference ASM changed"
            )
            ref = self.spec(strong["family"], strong["order"], self.base["id"])
            require(
                ref["id"] == strong["id"]
                and digest(self.prove(ref)[0].source.encode())
                == strong["source_sha256"],
                "reference replay mismatch",
            )
            if not round_id and self.domain.accepts(ref["order"]):
                elite = [ref]
        preferred = directions_prior(hist) + cfg.get("hints", [])
        # Search both sides of a promising displacement, never an exact cut only.
        for kind, anchor, offset in preferred.copy():
            preferred.extend([[kind, anchor, n] for n in (offset - 1, offset + 1) if n])
        stats.update(pressure=[], parents=[r["id"] for r in elite])
        if strategy == "random":
            weight = 0

        use_cuts = (
            strategy in ("full", "feedback", "structural")
            and cfg.get("cut_attempts", 0) > 0
        )
        attempts = {}
        by_id = {}
        stats.update(cuts=[], reservations=[], positions=[])
        use_positions = (
            strategy in ("full", "feedback")
            and cfg.get("position_attempts", 0) > 0
            and cfg["position_share"] > 0
        )
        if use_positions:
            # Edits describe a permutation, not a mutation to clauses or wait values.
            # Never silently strip a control change from a positional parent.
            eligible = [
                r
                for r in available
                if "@" not in r["family"]
                and not r.get("proof", {}).get("prefix")
                and not r.get("proof", {}).get("clauses")
                and not r.get("proof", {}).get("stronger_waits")
                and not r.get("proof", {}).get("depctr")
                and not r.get("proof", {}).get("lgkm")
                and not r.get("proof", {}).get("vmcnt")
                and not r.get("proof", {}).get("ladder")
                and not r.get("proof", {}).get("layer")
                and not r.get("proof", {}).get("terminal")
                and not r.get("proof", {}).get("witness")
                and not r.get("proof", {}).get("address")
            ]
            leader = next(
                (r for r in reversed(eligible) if r.get("advance")), self.base
            )
            branches = [leader] + [
                r for r in elite if r in eligible and r["id"] != leader["id"]
            ]
            if leader != self.base:
                branches.append(self.base)
            # A promoted register split or wait retiming otherwise becomes
            # a dead end. Share positional trials with the plain branches.
            incumbent = next((r for r in reversed(hist) if r.get("advance")), None)
            from asm_opt.micro.continuation import supports
            composite = None
            if (incumbent is not None and cfg["position_parents"] > 1
                    and supports(incumbent.get("proof", {}))
                    and self.domain.accepts(incumbent["order"])):
                composite = incumbent
                branches.insert(0, composite)
            branches = branches[: cfg["position_parents"]]

        share = cfg.get("depctr_share", 0) if strategy in ("full", "feedback", "structural") and cfg["wait_level"] >= 2 else 0

        joint = cfg.get("release_share", 0) if share < 1 and strategy in ("full","structural","feedback") and cfg["wait_level"] >= 2 else 0

        parents = []
        if joint:
            for source in elite[:1] + [self.base]:
                if any(source["order"] == r["order"] for r in parents):
                    continue
                order = source["order"]
                projected = dict(
                    id=digest([self.symbol, order, None]),
                    family="asm" if order == self.ids else "permutation",
                    order=order,
                )
                self.prove(projected)
                parents.append(dict(projected, source=source["id"]))

        def waits():
            sources = ([ref] if strong and not round_id and self.domain.accepts(ref["order"]) else []) + elite[:2] + [self.base]
            for source in plain_sources(sources, self.controls):
                for tag in self.retimed(source["order"]):
                    yield tag, source["order"], source["id"]

        def cyclic_orders():
            for source in parents:
                order = source["order"]
                key = source["id"]
                if key != source["source"]:
                    yield "projection", order, source["source"]
                for j, (tag, seq, action) in enumerate(cyclic.schedule(self.domain, self.loops, order)):
                    records_by_move[tag, tuple(seq)] = action
                    yield tag, seq, key
                    if j < 2:
                        try:
                            child_tag = next(self.renamed(seq), None)
                        except ValueError as exc:
                            stats["rejected"].append(str(exc))
                            continue
                        if child_tag:
                            records_by_move[child_tag, tuple(seq)] = dict(
                                action, mechanism="cyclic_split", layout=tag, layout_parent=key
                            )
                            yield child_tag, seq, digest([self.symbol, seq, None])

        def joined_orders():
            for source in parents:
                order = source["order"]
                key = source["id"]
                # A contiguous reader prefix may already be in place, even
                # beyond the radius of the single-wait neighborhood.
                layouts = release.layouts(self.domain, self.loops, order, limit=2)
                for seq in chain(layouts, (order,)):
                    stats["joins"]["layouts"] += 1
                    before = stats["joins"]["proposed"]
                    try:
                        # Prove the permutation and replay its paths first. A
                        # measured parent is not required to test the union.
                        for tag in self.joined(seq):
                            moves = self.controls[tag][1]["depctr"]["moves"]
                            records_by_move[tag, tuple(seq)] = dict(
                                mechanism="joint_drain", layout_parent=key, moves=moves,
                            )
                            stats["joins"]["proposed"] += 1
                            yield tag, seq, digest([self.symbol, seq, None])
                    except ValueError as exc:
                        stats["joins"]["rejected"] += 1
                        stats["rejected"].append(str(exc))
                        continue
                    if seq != order:
                        yield "release_layout", seq, key
                    # Keep one certified layout per lineage. Fall back to
                    # the asymmetric edit only if the union was unavailable.
                    if stats["joins"]["proposed"] > before:
                        break

        # The same already-certified parent can feed several mechanisms.
        # Keep only immutable layout inputs in this invocation's local cache.
        agendas = {}

        def layouts_for(order):
            key = tuple(order)
            if key not in agendas:
                agendas[key] = list(agenda.proposals(self.domain, self.paths, order))
            return agendas[key]

        streams = {
            "cyclic_": cyclic_orders(),
            "phase_": (
                (tag, seq, r["id"])
                for r in parents
                for tag, seq in phase.shifts(self.domain, r["order"], min(64, max(12, n * 2)))
            ),
            "release_": (
                (tag, order, self.base["id"])
                for tag, order in release.orders(self.program, self.graph, self.allowed)
            ),
            "rename_": (
                (tag, r["order"], r["id"])
                for r in parents if r["id"] == r["source"]
                for tag in self.renamed(r["order"])
            ),
        }
        stats["joins"] = dict(layouts=0, proposed=0, rejected=0)
        if share and joint:
            streams["depctr_join_"] = joined_orders()
            if self.has_steady:
                def refills():
                    advanced = next((r for r in reversed(hist) if r.get("advance")
                                     and r["family"].startswith("refill_")), None)
                    if advanced:
                        for name, seq in refill.neighbors(
                            self.domain, self.loops, advanced["order"], offset=round_id
                        ):
                            yield name, seq, advanced["id"]
                    for name, seq in refill.propose(self.domain, self.loops):
                        yield name, seq, self.base["id"]

                def mixed_refills():
                    for name, seq in refill.compose(
                        self.domain, self.loops, layouts_for(self.ids)[:4]
                    ):
                        yield name, seq, self.base["id"]

                streams["refill_"] = refills()
                streams["refill_mix_"] = mixed_refills()
        if joint:
            def path_orders():
                for r in parents:
                    for tag, seq in layouts_for(r["order"]):
                        yield tag, seq, r["id"]

            def partial_orders(generate):
                for r in parents:
                    layouts = layouts_for(r["order"])[:2]
                    for name, seq in chain([("parent", r["order"])], layouts):
                        try:
                            for tag in generate(seq):
                                records_by_move[tag, tuple(seq)] = dict(
                                    mechanism=tag.split("@")[0], layout=name, layout_parent=r["id"]
                                )
                                yield tag, seq, digest([self.symbol, seq, None])
                        except ValueError as exc:
                            stats["rejected"].append(str(exc))

            streams["agenda_"] = path_orders()
            streams["coloring_"] = ((tag, self.ids, self.base["id"]) for tag in self.colorings(self.ids))
            # A client may have no additional semantic replay adapter. Keep
            # the complete ISA-only lanes active, but never infer permission
            # to change address, generation or terminal coordinates.
            if self.transforms is not None:
                streams["alternate_"] = ((tag, self.ids, self.base["id"]) for tag in self.alternations(self.ids))
                streams["anchors_"] = ((tag, self.ids, self.base["id"]) for tag in self.anchors(self.ids))
                streams["addr+"] = ((tag, self.ids, self.base["id"]) for tag in self.addresses(self.ids))
                if cfg.get("lead_queue") is True:
                    from ..actions.queue_lead import proposals as queue_lead
                    streams["lead_queue+"] = queue_lead(self, stats)
                if cfg.get("lead_color") is True:
                    streams["anchors_color_"] = (
                        (tag, self.ids, self.base["id"])
                        for tag in self.anchors(self.ids, color=True)
                    )
                if cfg.get("lead_cut") is True:
                    streams["anchors_hall_"] = (
                        (tag, self.ids, self.base["id"])
                        for tag in self.anchors(self.ids, hall=True)
                    )
                streams["anchors_cycle_"] = ((tag, self.ids, self.base["id"]) for tag in self.anchors(self.ids, cycle=True))
                streams["duplex_"] = ((tag, self.ids, self.base["id"]) for tag in self.duplex(self.ids))
            streams["ladder_"] = partial_orders(self.ladders)
            streams["lgkm_"] = partial_orders(self.partial)
            streams["vmcnt_"] = partial_orders(self.partial_vm)
            if self.transforms is not None:
                streams["frontier_"] = (
                    (tag, r["order"], r["id"])
                    for r in parents for tag in self.frontiers(r["order"])
                )
                streams["rename_generations_"] = (
                    (tag, r["order"], r["id"])
                    for r in parents for tag in self.generations(r["order"])
                )
            def combine(weave=False):
                used = set()
                sources = []
                # A promoted composite stays eligible. Also try the current
                # measured winner from each independent transformation family.
                prior = [r for r in hist if r["family"].startswith(
                    ("rename_", "depctr_", "refill_", "frontier_", "lgkm_", "vmcnt_", "ladder_", "layer+"))]
                for row in sorted(prior, key=parent_priority(hist)):
                    source = row.get("proof", {}).get("prefix", row["family"]).split("@")[0]
                    if weave:
                        if not source.startswith(("lgkm_", "vmcnt_", "ladder_")):
                            continue
                        source = row["family"].split("@")[0]
                    group = source.split("_")[0]
                    if source.startswith("layer+"):
                        group = "paired_waits"
                    if source.startswith("frontier_bridge_"):
                        group = "frontier_bridge"
                        if "_cover_" in source:
                            group = "frontier_cover"
                        elif "_rotate" in source:
                            group = "frontier_rotation"
                        elif "_spread_" in source or "_timed_" in source:
                            group = "frontier_cadence"
                    if group == "ladder":
                        group = source.split("_")[1] + "_ordered"
                    if group in used:
                        continue
                    used.add(group)
                    sources.append((row["order"], source, row["id"]))
                generate = self.after_waits if weave else self.after_schedule
                yield from parent_streams(generate, sources, stats["rejected"])

            def slide_motions():
                used = set()
                for row in sorted(hist, key=parent_priority(hist)):
                    label = row["family"].split("@")[0]
                    if label.startswith(("slide+", "weave+")):
                        source, spec = label[6:].rsplit("+",1)
                        marker, *edits = spec.split("~")
                    elif label.startswith(("lgkm_", "vmcnt_", "ladder_",
                                           "layer+lgkm_", "layer+vmcnt_", "layer+ladder_")):
                        source, marker, edits = label, "plain", []
                    else:
                        continue
                    lane = label.split("+")[0].split("_")[0]
                    if lane in used:
                        continue
                    used.add(lane)
                    seq = row["order"]
                    try:
                        for tag in self.slides(seq, source, marker, edits, seed=refinement_seed(seed, row["id"])):
                            yield tag, seq, row["id"]
                    except ValueError as exc:
                        stats["rejected"].append(str(exc))
                    if len(used) >= 3:
                        break

            def independent(match=False, chain=False):
                for source in self.lookahead(self.ids, joint=match, chain=chain):
                    try:
                        for tag in self.witnessed(self.ids, source):
                            if tag.startswith("witness+ordered_"):
                                yield tag, self.ids, self.base["id"]
                    except ValueError as exc:
                        stats["rejected"].append(str(exc))

            def causal():
                # Periodic seeds may already carry a WAR proof. Extend the
                # measured releases with staged queue waits instead of trying
                # to release the same VALU dependencies a second time.
                seeds = sorted((r for r in hist if r.get("confirmed")
                                and r.get("origin") == "periodic"
                                and r["family"].startswith("witness+")),
                               key=parent_priority(hist))
                for seed_row in seeds:
                    try:
                        for tag in self.after_release(seed_row["order"], seed_row["family"]):
                            yield tag, seed_row["order"], seed_row["id"]
                    except ValueError as exc:
                        stats["rejected"].append(str(exc))

                prior = sorted((r for r in hist if r.get("confirmed") and
                                not r["family"].startswith(("witness+", "refill_", "terminal+", "retire+") + composed.NO_WITNESS)),
                               key=parent_priority(hist))
                def ready():
                    yield self.base
                    yield from prior[:3]
                    for tag in self.consumers(self.ids):
                        yield dict(family=tag, order=self.ids, id=self.base["id"])
                    # Test freshly generated parents too. Full waits can mask
                    # useful schedules before the first timing is observed.
                    for generate in (self.ladders, self.frontiers):
                        for tag in islice(generate(self.ids), 3):
                            yield dict(family=tag, order=self.ids, id=self.base["id"])

                visited = set()
                for row in ready():
                    key = row["family"], tuple(row["order"])
                    if key in visited:
                        continue
                    visited.add(key)
                    try:
                        for tag in self.witnessed(row["order"],row["family"]):
                            yield tag,row["order"],row["id"]
                            if tag.split("+", 2)[2].startswith(("relay_", "anchors_lead_consumer_")):
                                for variant in self.after_release(row["order"], tag):
                                    yield variant, row["order"], row["id"]
                    except ValueError as exc:
                        stats["rejected"].append(str(exc))

            def last_step():
                prior = [r for r in hist if not r["family"].startswith(("terminal+","witness+")) and r.get("confirmed")]
                for row in sorted(prior, key=parent_priority(hist))[:2]:
                    try:
                        for tag in self.terminal(row["order"],row["family"]):
                            yield tag,row["order"],row["id"]
                    except ValueError as exc:
                        stats["rejected"].append(str(exc))

            if self.transforms is not None:
                if self.has_exits:
                    from ..actions.bundles import proposals as bundle_proposals
                    streams["witness+"] = causal()
                    streams["independent_release"] = independent()
                    streams["matching_release"] = independent(True)
                    if cfg.get("carry_release") is True:
                        streams["carry_release"] = independent(chain=True)
                    streams["bundle_"] = bundle_proposals(self,hist,stats)
                    from ..actions.scalars import proposals as scalar_proposals
                    streams["scalarflow_"] = scalar_proposals(self, hist, stats)
                if hist and self.has_exits:
                    streams["terminal+"] = last_step()
                streams.update(composed.streams(self, cfg, hist, stats))
                if hist:
                    from ..actions.continuation import proposals as continuations
                    streams["polish+"] = continuations(self, hist, stats, seed)
                    streams["slide+"] = slide_motions()
                    streams["layer+"] = combine()
                    streams["weave+"] = combine(True)

        def belongs(row, prefix):
            family = row["family"]
            if family.startswith("anchors_color_"):
                return prefix == "anchors_color_"
            if family.startswith("anchors_hall_"):
                return prefix == "anchors_hall_"
            if family.startswith("anchors_cycle_"):
                return prefix == "anchors_cycle_"
            if family.startswith("anchors_") and "_rotate" in family:
                return prefix == "anchor_rotation"
            if family.startswith("witness+ordered_"):
                if family.split("+", 2)[2].startswith("lookahead_"):
                    return prefix == "independent_release"
                if family.split("+", 2)[2].startswith("matching_"):
                    return prefix == "matching_release"
                if family.split("+", 2)[2].startswith("carry_"):
                    return prefix == "carry_release"
                return prefix == "ordered_release"
            if family.startswith("witness+") and family.split("+", 2)[2].startswith(
                ("relay_", "anchors_lead_consumer_")
            ):
                return prefix == "consumer_release"
            if family.startswith("slide+") and "~*" in family:
                return prefix == "slide_repeat"
            if family.startswith("frontier_bridge_"):
                if "_cover_" in family:
                    return prefix == "frontier_cover_"
                if "_rotate" in family:
                    return prefix == "frontier_rotation_"
                if "_spread_" in family or "_timed_" in family:
                    return prefix == "frontier_cadence_"
                return prefix == "frontier_bridge_"
            return family.startswith(prefix) and not (
                prefix == "rename_" and family.startswith("rename_generations_")
                or prefix == "refill_" and family.startswith("refill_mix_")
                or prefix == "frontier_" and family.startswith("frontier_bridge_")
            )

        # One shared generator, two proof domains. Crossing a fence should
        # compete separately from moving work strictly inside one interval.
        families = list(streams)
        if "frontier_" in streams:
            families.extend(("addr_wait+", "addr_motion+", "anchor_rotation"))
            if "slide+" in streams:
                families.insert(families.index("slide+")+1, "slide_repeat")
            offset = families.index("frontier_") + 1
            families[offset:offset] = ["frontier_bridge_", "frontier_cadence_", "frontier_rotation_", "frontier_cover_"]
        if "witness+" in families:
            families.extend(("consumer_release", "retire+", "ordered_release"))
        families = rotate(families, round_id)
        if hist:
            families.sort(key=lambda f: sum(belongs(r, f) for r in hist))

        feedback = getattr(self, "trace_feedback", None)
        if feedback:
            observed_parent = self.base if feedback["parent"] == self.base["id"] else next(
                (r for r in hist if r["id"] == feedback["parent"]), None)
            misses = trace_misses(r for r in hist if r.get("parent") == feedback["parent"])
            # One loss per measured round, not per candidate or capture.
            decay = misses // cfg["trace_policy"].get("patience", 1)
            stats["trace"] = dict(receipt=feedback["receipt"], proposed=0, selected=0,
                                  misses=misses, reserved=0, compared=0, predicted_faster=0)

        def raw():
            if strong and not round_id:
                yield ref["family"], ref["order"], self.base["id"]
            if feedback and feedback.get("direct", True):
                from ..trace_feedback import proposals as traced
                trace_cfg = cfg["trace_policy"]
                cap = min(fast_budget // 8, trace_cfg["proposals"])
                if cap:
                    cap = max(1, round(cap * feedback.get("scale", 1)) >> decay)
                variants = (self.retimed, self.partial, self.partial_vm, self.ladders)
                edits = traced(self.domain, feedback, cap, round_id)
                for j, (seq, action) in enumerate(edits):
                    if stats["trace"]["proposed"] >= cap:
                        break
                    tag = "trace_move"
                    control = feedback.get("control")
                    if control:
                        # Charge even failed attempts. Do not substitute a
                        # bare permutation for a failed control continuation.
                        if j >= min(cap, max(1, round(n * trace_cfg["share"]))):
                            break
                        try:
                            tag = self.continue_control(control, seq)
                        except ValueError as error:
                            stats["rejected"].append(str(error))
                            continue
                        if tag is None:
                            continue
                        action["continued_control"] = control["family"]
                    records_by_move[tag, tuple(seq)] = action
                    stats["trace"]["proposed"] += 1
                    yield tag, seq, feedback["parent"]
                    # A standalone displacement cannot change a fixed wait.
                    # Pair it with a separately certified counter transform.
                    if (not control and "trace_edits" not in action and cfg["wait_level"] >= 2
                            and j < len(variants)
                            and stats["trace"]["proposed"] < cap):
                        try:
                            name = next(variants[(round_id + j) % len(variants)](seq), None)
                        except ValueError as error:
                            stats["rejected"].append(str(error))
                            continue
                        if name:
                            records_by_move[name, tuple(seq)] = dict(action, counter_edit=True)
                            stats["trace"]["proposed"] += 1
                            yield name, seq, feedback["parent"]
            lanes = list(streams.values()) if joint else []
            if share:
                lanes.append(waits())
            if lanes:
                # Leave room for positions, cuts and portfolio under small
                # fast budgets. Unused slots flow back to general search.
                cap = min(fast_budget, max(n, round(fast_budget * (share + joint))))
                for item in interleave(rotate(lanes, round_id)):
                    yield item
                    if stats["fast"] >= cap:
                        break
            if share == 1:
                return
            if strategy == "random":
                for _ in range(min(fast_budget, 16 * n)):
                    acts = self.domain.samples(rng, {}, "free")
                    yield (
                        "random_order",
                        edit(len(self.ids), acts, "L2", [])[0],
                        self.base["id"],
                    )
                return
            if not round_id:
                for family, order in self.imported:
                    yield family, order, self.base["id"]
                if self.imported and n <= len(self.imported) + bool(strong):
                    return
                for family, (_, proof, _) in self.controls.items():
                    if "order" not in proof:
                        yield family, self.ids, self.base["id"]
            if strategy != "legacy":
                if use_positions:
                    cap = min(max(1, fast_budget // 4), max(32, n * 10))
                    begin = stats["fast"]
                    # Re-proofs are expensive. Charge failed attempts too,
                    # and keep uncontested space for plain positional edits.
                    control_budget = min(cap // 2, max(1, n // 2))
                    for tag, seq, parent, action, entry in proposals(
                        self.domain,
                        branches,
                        hist,
                        seed,
                        cfg["position_attempts"],
                        stats["positions"], feedback=feedback,
                    ):
                        if composite is not None and parent == composite["id"]:
                            if not control_budget:
                                entry.update(status="budget")
                                continue
                            control_budget -= 1
                            try:
                                tag = self.continue_control(composite, seq)
                            except ValueError as exc:
                                entry.update(status="proof", reason=str(exc))
                                continue
                            if tag is None:
                                entry.update(status="proof", reason="control identity changed")
                                continue
                            action["continued_control"] = composite["family"]
                        token = tag, tuple(seq)
                        records_by_move[token] = action
                        attempts[token] = entry
                        yield tag, seq, parent
                        if stats["fast"] - begin >= cap:
                            break
                if use_cuts:
                    # Bound both rejected proposals and expensive model evaluations.
                    cap = min(
                        max(1, fast_budget // 3), max(cfg["cut_threshold"], 16 * n)
                    )
                    before = stats["fast"]
                    for tag, seq, action, entry in sweep(
                        self.domain,
                        hist,
                        cfg["cut_threshold"],
                        cfg["cut_attempts"],
                        stats["cuts"],
                    ):
                        token = (tag, tuple(seq))
                        records_by_move[token] = action
                        attempts[token] = entry
                        yield tag, seq, self.base["id"]
                        if stats["fast"] - before >= cap:
                            break
                parents = elite or [self.base]
                if strategy == "structural":
                    parents = [self.base]
                for i, source in enumerate(parents):
                    order = source["order"]
                    events = []
                    if strategy == "full":
                        events = sorted(
                            constraints(self.paths, order), key=lambda x: -x["stall"]
                        )[:16]
                        stats["pressure"].append(
                            dict(parent=source["id"], events=events)
                        )
                    limit = max(1, min(8 * n, fast_budget // 3) // len(parents))
                    for tag, seq, action in chain(
                        external(self.domain, order, advisor, limit),
                        directions(
                            self.domain,
                            order,
                            seed + i,
                            limit,
                            events,
                            radius=4 + round_id,
                            preferred=preferred,
                        ),
                    ):
                        records_by_move[tag, tuple(seq)] = action
                        yield tag, seq, source["id"]
            if round_id and strategy in ("full", "feedback"):
                for source in elite[:2]:
                    for tag in self.compound(source["order"]):
                        yield tag, source["order"], source["id"]
            if round_id:
                yield from neighbors(
                    self.domain, elite, rng, min(64 * n, fast_budget // 2)
                )
            if stats["fast"] >= fast_budget or (
                not round_id and n == len(self.imported)
            ):
                return
            if not round_id or round_id % 3 == 0 or len(pool) < n:
                mode = cfg["search_mode"]
                limits = Limits.preset(mode, **cfg["search_limits"])
                cap = min(limits.fast, max(1, (fast_budget - stats["fast"]) // 2))
                limits = replace(
                    limits,
                    fast=cap,
                    steady=min(cap, limits.steady),
                    detail=min(cap, cfg["detail"]) if weight >= 0.2 else 0,
                )
                for family, actions, meta in self.portfolio(seed, limits):
                    if meta:
                        stats["model"] = meta["counts"]
                        if stats["fast"] + stats["model"].get("fast", 0) >= fast_budget:
                            return
                    yield (
                        family,
                        edit(len(self.ids), actions, "L2", [])[0],
                        self.base["id"],
                    )
            for j in range(n):
                acts = self.domain.samples(
                    rng, {}, rng.choice(["ordered", "targeted", "free"])
                )
                yield "restart", edit(len(self.ids), acts, "L2", [])[0], self.base["id"]

        start = monotonic()
        policy = cfg.get("sim_filter") if strategy in ("full", "feedback") else None

        def with_walk():
            # A CPU-only intermediate can lose the measurement competition
            # and still lead to a profitable second edit. Its child is always
            # re-proved from the admitted baseline, never from an unproved edit.
            source = raw()
            if not policy:
                yield from source
                return
            limit = int(policy["walk"] * fast_budget)
            for proposal in source:
                yield proposal
                if stats["fast"] + stats.get("model", {}).get("fast", 0) >= fast_budget - limit:
                    break
            # Also run when the source exhausted before the reservation.
            # Compare with the entire scored pool, as measurement admission
            # does. Only a plain permutation may seed a plain local edit.
            cutoff = min((r["prediction"] for r in pool if trusted(r)),
                         default=float("inf")) * policy["bands"][1]
            slow = [r for r in pool if trusted(r) and r["prediction"] > cutoff
                    and r["family"] not in self.controls and r["order"] != self.ids]
            walk_rng = Random(seed + 1)
            walk_rng.shuffle(slow)
            seeds = []
            for r in slow:
                if self.domain.accepts(r["order"]):
                    seeds.append(r)
                    if len(seeds) >= limit:
                        break
            stats["cpu_seeds"] = len(seeds)
            for tag, seq, via in islice(neighbors(self.domain, seeds, walk_rng, 8 * limit), limit):
                tag = "walk_" + tag
                records_by_move[tag, tuple(seq)] = dict(mechanism=tag, via=via)
                yield tag, seq, self.base["id"]
            yield from source

        proposals_iter = with_walk()
        control_seen = {
            digest([r["order"], r["proof"]["depctr"]])
            for r in hist if r["family"].startswith("depctr_") and "depctr" in r.get("proof", {})
        }
        while stats["fast"] + stats.get("model", {}).get("fast", 0) < fast_budget:
            proposal = next(proposals_iter, None)
            if proposal is None or stats["fast"] + stats.get("model", {}).get("fast", 0) >= fast_budget:
                break
            family, order, parent = proposal
            if family.startswith("depctr_") and family in self.controls:
                # A joint and a historical shift can emit identical ISA.
                # Keep the original family ID for replay, score only once.
                token = digest([order, self.controls[family][1]["depctr"]])
                if token in control_seen:
                    trial = attempts.get((family, tuple(order)))
                    if trial is not None:
                        trial.update(status="duplicate")
                    stats["duplicate"] += 1
                    continue
                control_seen.add(token)
            key = digest(
                [self.symbol, order, family if family in self.controls else None]
            )
            trial = attempts.get((family, tuple(order)))
            if trial is not None:
                trial.update(id=key, status="duplicate" if key in seen else "budget")
                if key not in seen:
                    by_id[key] = trial
            if key in seen:
                stats["duplicate"] += 1
                continue
            seen.add(key)
            if (measured_sources and family in self.controls
                    and digest(self.controls[family][0].source.encode()) in measured_sources):
                stats["duplicate"] += 1
                stats["source_duplicates"] = stats.get("source_duplicates", 0) + 1
                if trial is not None:
                    trial["status"] = "duplicate"
                continue
            stats["fast"] += 1
            try:
                row = self.spec(family, order, parent)
                row["action"] = records_by_move.get(
                    (family, tuple(order)),
                    dict(
                        mechanism=family.split("_")[0]
                        if family.startswith("tighten_")
                        else family.split("@")[0]
                    ),
                )
                if trial is not None:
                    trial["prediction"] = row["prediction"]
                if "via" in row["action"]:
                    stats["cpu_walk"] = stats.get("cpu_walk", 0) + 1
                a = row["action"]
                if "anchor" in a:
                    row["priority"] = [
                        a["mechanism"],
                        a["anchor"],
                        a["distance"],
                    ] in preferred
                if family in self.controls:
                    child, _, loops = self.controls[family]
                    features = signature(
                        child, {i for loop in loops for i in loop["positions"]}
                    )
                else:
                    features = signature(
                        replace(
                            self.program, code=[self.program.code[i] for i in order]
                        ),
                        self.allowed,
                    )
                if feedback and observed_parent and a.get("mechanism") == "trace_move":
                    from ..trace_feedback import counterfactual
                    comparison = counterfactual(
                        observed_parent, row, proxy=self.launch_waves > self.model["simds_per_wgp"])
                    if comparison is not None:
                        a["counterfactual"] = comparison
                        stats["trace"]["compared"] += 1
                        stats["trace"]["predicted_faster"] += int(comparison["gain"] > 0)
                if feedback and parent == feedback["parent"] and feedback.get("hot"):
                    from ..trace_feedback import changed_context
                    proof = self.controls[family][1] if family in self.controls else {}
                    context_weight = changed_context(feedback["hot"], order, proof)
                    if context_weight:
                        row["trace_weight"] = context_weight
                pool.append(dict(row, features=features))
            except ValueError as exc:
                if trial is not None:
                    trial.update(status="score_error", reason=str(exc))
                stats["rejected"].append(str(exc))
        stats["candidate_scores"] = stats["fast"]
        stats["model_scope"] = dict(
            waves=self.launch_waves,
            shared_simd_proxy=self.launch_waves > self.model["simds_per_wgp"],
            heuristic=sum(r["model_assessment"]["coverage"] == "heuristic" for r in pool),
            converged=sum(r["model_assessment"]["converged"] for r in pool),
            promotion=sum(r["model_assessment"]["promotion"] for r in pool),
        )
        # Portfolio search and rescoring consume the same fast budget.
        stats["fast"] += stats.get("model", {}).get("fast", 0)
        stats.update(pool=len(pool), weight=weight, seconds=monotonic() - start)
        for rank, proposal in enumerate(
            sorted((p for p in pool if p["prediction"]), key=lambda p: p["prediction"]),
            1,
        ):
            if proposal["id"] in by_id:
                by_id[proposal["id"]]["model_rank"] = rank
        stats["joins"]["scored"] = sum(r["family"].startswith("depctr_join_") for r in pool)
        selected = []
        if strong and not round_id:
            r = next(r for r in pool if r["id"] == strong["id"])
            pool.remove(r)
            r.pop("features")
            selected.append(dict(r, origin="reference"))
        if not round_id and len(self.imported) <= n - len(selected):
            keys = {(family, tuple(order)) for family, order in self.imported}
            selected += [
                dict(r, origin="offline")
                for r in pool
                if (r["family"], tuple(r["order"])) in keys
            ]
            ids = {r["id"] for r in selected}
            pool = [r for r in pool if r["id"] not in ids]
            for row in selected:
                row.pop("features", None)
        stats["offline_replayed"] = sum(r["origin"] == "offline" for r in selected)
        if policy and pool and len(selected) < n:
            pool, audits, evidence = screen(
                pool, hist, n - len(selected), seed, policy,
                proxy=stats["model_scope"]["shared_simd_proxy"])
            stats["screening"] = evidence
            for key, _ in evidence["issue"]["excluded"]:
                if key in by_id:
                    by_id[key]["status"] = "issue_floor"
            for reason in ("excluded", "deferred"):
                for key in evidence[reason]:
                    if key in by_id:
                        by_id[key]["status"] = "sim_" + reason
            for row in audits:
                try:
                    self.prove(row)
                except ValueError as exc:
                    stats["rejected"].append(str(exc))
                    continue
                row.pop("features")
                selected.append(dict(row, origin="sim_audit"))
        if feedback and len(selected) < n:
            # Only compete within the existing budget, after common screening.
            quota = min(n - len(selected), round(n * cfg["trace_policy"]["share"]))
            if quota:
                quota = max(1, round(quota * feedback.get("scale", 1)))
            if not feedback.get("direct", True):
                quota = 0
            quota >>= decay
            stats["trace"]["reserved"] = quota
            for row in trace_competition(pool, quota):
                if not quota:
                    break
                pool.remove(row)
                try:
                    self.prove(row)
                except ValueError as exc:
                    stats["rejected"].append(str(exc))
                    continue
                row.pop("features")
                origin = "trace" if row["action"]["mechanism"] == "trace_move" else "model"
                selected.append(dict(row, origin=origin))
                quota -= 1
        if share and len(selected) < n and not (joint and n - len(selected) == 1 and round_id % 2):
            capacity = min(n - len(selected), max(1, round(n * share)))
            candidates = [r for r in pool if r["family"].startswith("depctr_") and not r["family"].startswith("depctr_join_")]
            candidates.sort(key=lambda r: (r["parent"] == self.base["id"], r["prediction"] or float("inf")))
            for row in candidates[:capacity]:
                pool.remove(row)
                row.pop("features")
                self.prove(row)
                selected.append(dict(row, origin="depctr"))
        if joint and len(selected) < n:
            capacity = min(n - len(selected), max(1, round(n * joint)))
            while capacity:
                before = capacity
                for prefix in families:
                    options = [r for r in pool if belongs(r, prefix)]
                    previous = [r for r in hist if belongs(r, prefix)]
                    def rank(r):
                        rank = joint_priority(r, selected, prefix, self.base["id"], previous)
                        return (*rank, -r.get("trace_weight", 0))

                    for row in sorted(options, key=rank):
                        pool.remove(row)
                        try:
                            self.prove(row)
                        except ValueError as exc:
                            stats["rejected"].append(str(exc))
                            continue
                        row.pop("features")
                        selected.append(dict(row, origin="release"))
                        capacity -= 1
                        break
                    if not capacity:
                        break
                if before == capacity:
                    break
        reserved = 0
        if use_positions and len(selected) < n:
            reserved = max(1, round((n - len(selected)) * cfg["position_share"]))
        stats["position_target"] = reserved
        if joint and hist and strategy in ("full", "feedback"):
            # Protect ordinary exploration, positional sweeps and the first
            # round. Only measured, direct follow-ups compete here.
            budget = min(n // 5, n - len(selected) - reserved - 1)
            eligible = (
                r for r in pool if r["family"] in self.controls
                and r["family"].startswith(("polish+", "slide+", "scalarflow_") + composed.PREFIXES)
            )
            for row in descendants(hist, eligible, budget, seed, diversify=True,
                                   covered={r.get("parent") for r in selected},
                                   model_diversity=not stats["model_scope"]["shared_simd_proxy"]):
                pool.remove(row)
                try:
                    self.prove(row)
                except ValueError as exc:
                    stats["rejected"].append(str(exc))
                    continue
                row.pop("features")
                selected.append(dict(row, origin="refine"))
        while pool and len(selected) < n:
            pending = reserved - sum(x["origin"] == "position" for x in selected)
            forced = (
                nominate(pool, min(n - len(selected), pending), hist)
                if pending > 0
                else []
            )
            if forced:
                batch = forced
            elif strategy == "random":
                batch = [
                    dict(r, origin="random")
                    for r in rng.sample(pool, min(n - len(selected), len(pool)))
                ]
            elif use_cuts:
                report = {}
                stats["reservations"].append(report)
                batch = reserve(
                    pool,
                    n - len(selected),
                    rng.getrandbits(32),
                    weight,
                    hist,
                    cfg["shares"],
                    report,
                )
            else:
                batch = choose(
                    pool, n - len(selected), rng.getrandbits(32), weight, hist
                )
            used = {r["id"] for r in batch}
            pool = [r for r in pool if r["id"] not in used]
            for row in batch:
                row.pop("features")
                entry = by_id.get(row["id"])
                try:
                    self.prove(row)
                    selected.append(row)
                except ValueError as exc:
                    if entry is not None:
                        entry.update(status="proof", reason=str(exc))
                    stats["rejected"].append(str(exc))
        # Every selection lane can promote an edit, including a continued
        # control transformation reserved by the register or wait lane.
        for row in selected:
            entry = by_id.get(row["id"])
            if entry is not None:
                entry.update(status="selected", origin=row["origin"])
        stats["joins"]["selected"] = sum(r["family"].startswith("depctr_join_") for r in selected)
        if feedback:
            stats["trace"]["selected"] = sum(r.get("action", {}).get("mechanism") == "trace_move" for r in selected)
        return selected, stats
