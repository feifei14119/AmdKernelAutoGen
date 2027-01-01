"""Continue a measured program without losing its intermediate proofs."""

from asm_opt.micro import composite
from asm_opt.core import digest, require
from asm_opt.micro import depctr, slide
from asm_opt.micro.coordinates import Frame


def coordinates(order, proof):
    if "prefix_proof" in proof:
        parent = coordinates(order, proof["prefix_proof"])
        kinds = ("layer", "terminal", "witness", "bundle", "scalar_flow", "polish")
        edits = [k for k in (*kinds, *composite.BY_NAME) if k in proof]
        require(len(edits) == 1, "unknown parent stage")
        name = edits[0]
        edit = proof[name]
        ids = list(range(len(parent.source)))
        if name in composite.BY_NAME:
            projected = composite.project(parent, edit, name)
            if projected is not None:
                return projected
        if name in ("bundle", "scalar_flow"):
            return parent.apply(edit["order"])
        if name == "witness":
            return parent.apply(ids, edit["inserted"])
        order = depctr.binary_order(ids, edit)[0]
    else:
        edit = proof
        parent = Frame.initial(len(order))
        if "duplex" in proof:
            order = proof["duplex"]["order"]
        elif "address" in proof:
            order = proof["address"]["order"]
        else:
            order = depctr.binary_order(order, proof)[0]
    guards = edit.get("guards", [])
    if edit.get("clauses"):
        require(not guards, "ambiguous parent inserts")
        guards = [x["start"] for x in edit["clauses"]]
    return parent.apply(order, guards)


def extend(space, order, source, tokens, *, seed=None, hot=None):
    from asm_opt.micro.lineages import interleave

    require(
        space.cfg["wait_level"] >= 2
        and not source.startswith("polish+")
        and len(tokens) <= 16,
        "invalid polish parent",
    )
    p, proof = space.prove(dict(family=source, order=order))
    require(source in space.controls, "unregistered parent")
    loops = space.controls[source][2]
    frame = coordinates(order, proof)
    edges = (
        e for e in space.graph["edges"] if e.origin != "isa" or e.kind == "Semantic"
    )
    active, groups, extra = space.transforms.continuation.project(
        p, frame, space.allowed, space.scopes, loops, space.loops, edges
    )
    state = space.state.project(p, frame, extra) if hasattr(space, "state") else None
    args = (p, loops, active, groups, extra)
    steps = []
    for t in tokens:
        a, b = t.removeprefix("*").split(".")
        steps.append((int(a), int(b)) + ((True,) if t.startswith("*") else ()))
    seq = list(range(len(p.code)))
    if steps:
        q, change = slide.replay(*args, seq, steps)
        seq = change["depctr"]["merged_order"]
    if seed is None:
        require(steps, "empty polish")
        choices = [(None, q, change)]
    elif len(steps) < 16:
        weights = {i: hot[key][1] for i, key in enumerate(frame.source) if hot and key in hot}
        choices = interleave(
            [
                slide.candidates(*args, seq, seed, limit=8, weights=weights),
                slide.candidates(*args, seq, seed, limit=4, repeated=True, weights=weights),
            ]
        )
    else:
        return
    for action, q, change in choices:
        if state is not None:
            state.verify_permutation(change["depctr"]["merged_order"])
        stamp = space.transforms.generations.replay(p, q, change, extra, active, groups, loops=loops)
        ops = steps + ([action] if action else [])
        text = "~".join(("*" if len(t) == 3 else "") + f"{t[0]}.{t[1]}" for t in ops)
        tag = "polish+" + text + "+" + source + "@" + digest(order)[:16]
        record = dict(
            order=order,
            prefix=source,
            prefix_proof=proof,
            polish=change,
            polish_replay=stamp,
        )
        space.controls[tag] = q, record, loops
        yield tag


def proposals(space, history, stats, seed):
    """Interleave the leader, exploration peer and newly displaced incumbent."""
    from asm_opt.micro.feedback import refinement_seed
    from asm_opt.micro.lineages import displaced_incumbent, exploration_peer, interleave, parent_priority

    eligible = {}
    for row in history:
        if not row.get("confirmed") or "@" not in row["family"]:
            continue
        source, tokens = row["family"], []
        if source.startswith("polish+"):
            _, spec, source = source.rsplit("@", 1)[0].split("+", 2)
            tokens = spec.split("~")
        if len(tokens) < 16:
            eligible[row["id"]] = (row, source, tokens)
    if not eligible:
        return

    def lane(row, source, tokens):
        feedback = getattr(space, "trace_feedback", None)
        hot = feedback.get("hot") if feedback and feedback["parent"] == row["id"] else None
        try:
            for tag in extend(space, row["order"], source, tokens,
                              seed=refinement_seed(seed, row["id"]), hot=hot):
                yield tag, row["order"], row["id"]
        except ValueError as exc:
            stats["rejected"].append(str(exc))

    primary = min((item[0] for item in eligible.values()), key=parent_priority(history))
    former = displaced_incumbent(history)
    lanes = [lane(*eligible.pop(primary["id"]))]
    if eligible:
        peer = exploration_peer(primary, [item[0] for item in eligible.values()],
                                handoff=former is not None)
        lanes.append(lane(*eligible.pop(peer["id"])))
    if former and former["id"] in eligible:
        lanes.append(lane(*eligible[former["id"]]))
    yield from interleave(lanes)
