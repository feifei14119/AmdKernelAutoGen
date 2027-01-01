"""One closed registry for replayable edits on a certified parent.

Only names declared here can resolve to modules. The hardware legality,
algorithm mapping and binary validation stay with the original adapters.
"""

from dataclasses import dataclass
from functools import partial
from importlib import import_module

from asm_opt.core import require


@dataclass(frozen=True)
class Edit:
    name: str
    frame: str
    needs_history: bool = False
    optional: bool = True
    supports_witness: bool = False

    @property
    def adapter(self):
        return import_module("asm_opt.actions." + self.name)


# Registration order is part of deterministic budget allocation.
EDITS = (
    Edit("demand_wait", "queue_insert"),
    Edit("braid", "order", True),
    Edit("lds_order", "motion_queue"),
    Edit("gap_cover", "motion"),
    Edit("ready_gap", "order", True),
    Edit("entry_wait", "consumer_queue", True),
    Edit("edge_lead", "motion"),
    Edit("reuse_tail", "order", True),
    Edit("va_window", "order", True),
    Edit("local_release", "motion"),
    Edit("requeue", "queue", True, False, True),
    Edit("repaint", "identity", True, False),
    Edit("barrier_slot", "order", True),
    Edit("release_slot", "order", True),
    Edit("prune_wait", "final", True),
)
BY_NAME = {edit.name: edit for edit in EDITS}
PREFIXES = tuple(edit.name + "+" for edit in EDITS)
NO_WITNESS = tuple(edit.name + "+" for edit in EDITS if not edit.supports_witness)
OPTIONS = {edit.name: False for edit in EDITS if edit.optional}


def restore(space, family):
    name, _, parent = family.rsplit("@", 1)[0].partition("+")
    _, sep, source = parent.partition("+")
    require(name in BY_NAME and sep and source, "invalid composite family")
    return partial(BY_NAME[name].adapter.variants, space, source=source)


def propose(name, space, hist, stats):
    """Combine with verified parents of any lineage, subject to action proofs.

    Control-dependent edits need the previous program in physical coordinates.
    A partial history may not carry embedded proof records (replay tools).
    """
    rule = BY_NAME[name]
    def usable(row):
        if not row.get("confirmed"):
            return False
        proof = row.get("proof", {})
        if rule.needs_history and not ("control" in proof or "@" in row["family"]):
            return False
        while proof:
            if name in proof:
                return False
            proof = proof.get("prefix_proof")
        return name + "+" not in row["family"]

    from .lineages import parent_priority, reserve_sibling

    parents = sorted(filter(usable, hist), key=parent_priority(hist))
    # Keep the primary stream intact. A competitive sibling can reuse
    # one existing secondary parent slot, subject to the same proof rules.
    waves = getattr(space, "launch_waves", None)
    simds = getattr(space, "model", {}).get("simds_per_wgp")
    sibling = reserve_sibling(hist, model_diversity=bool(waves and simds and waves <= simds))
    if sibling is not None and usable(sibling):
        parents = [r for r in parents if r["id"] != sibling["id"]]
        parents.insert(1, sibling)
    variants = rule.adapter.variants
    if rule.frame == "queue":
        from .lineages import parent_streams
        sources = [(r["order"], r["family"], r["id"]) for r in parents[:5]]
        yield from parent_streams(lambda order, source: variants(space, order, source),
                                  sources, stats["rejected"])
        return
    if not parents and not rule.needs_history:
        parents = [space.base]
    for row in parents[:3]:
        try:
            for tag in variants(space, row["order"], row["family"]):
                yield tag, row["order"], row["id"]
        except ValueError as exc:
            stats["rejected"].append(str(exc))


def streams(space, cfg, hist, stats):
    for edit in EDITS:
        if (hist or not edit.needs_history) and (not edit.optional or cfg.get(edit.name) is True):
            yield edit.name + "+", edit.adapter.proposals(space, hist, stats)


def project(parent, edit, name):
    ids = list(range(len(parent.source)))
    kind = BY_NAME[name].frame
    if kind == "motion_queue":
        mid = parent.apply(edit["order"])
        return mid if edit["queue"] is None else mid.apply(edit["queue"]["duplex"]["order"])
    if kind == "final":
        return BY_NAME[name].adapter.coordinates(parent, edit)
    if kind == "consumer_queue":
        return parent.apply(edit["order"], edit["sites"]).apply(edit["schedule"]["duplex"]["order"])
    if kind == "queue_insert":
        return parent.apply(ids, edit["sites"]).apply(edit["schedule"]["duplex"]["order"])
    if kind == "motion":
        return parent.apply(edit["motion"]["depctr"]["merged_order"])
    if kind == "order":
        return parent.apply(edit["order"])
    if kind == "queue" and "duplex" in edit:
        return parent.apply(edit["duplex"]["order"])
    require(kind in ("queue", "identity"), "unknown composite projection")
    return None  # Existing indexed insertions and same-PC edits use binary_order.
