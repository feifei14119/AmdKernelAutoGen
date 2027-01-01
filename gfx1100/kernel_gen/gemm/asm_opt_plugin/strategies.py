"""Discover maximal contiguous Design operations in a common scheduling region."""

from itertools import product

from asm_opt.core import digest, require
from asm_opt.frontend import parse
from asm_opt.group.macros import definition, specialize
from asm_opt.group.proof import certify
from asm_opt.group.schedule import repeated_orders, schedules
from asm_opt.reorder import edit

from asm_opt_plugin.semantics import check


def windows(mapping, graph, width):
    result = []
    for idx, groups in mapping.by_step.items():
        for r in graph["regions"]:
            selected = [
                g
                for g in groups
                if g.ids[0] in r and mapping.meta[g.name]["tag"].startswith(("read_", "acc"))
            ]
            # Fixed, branch-separated portions of an accumulator are
            # never independent L1 groups. Keep the original ASM cut.
            if any("split_offset" in mapping.meta[g.name] for g in selected):
                continue
            if len(selected) < 2:
                continue
            ids = [i for g in selected for i in g.ids]
            if ids != list(range(ids[0], ids[-1] + 1)):
                continue
            nodes = {g.name: mapping.meta[g.name]["node"] for g in selected}
            if not any(n[0].startswith("read_") for n in nodes.values()):
                continue
            owner = {i: g.name for g in selected for i in g.ids}
            edges = {
                (owner[e.src], owner[e.dst])
                for e in graph["edges"]
                if not e.distance
                and e.kind != "Memory"
                and e.src in owner
                and e.dst in owner
                and owner[e.src] != owner[e.dst]
            }
            for a, b in product(nodes, repeat=2):
                if any(list(nodes[a]) in mapping.design[nodes[b]].get(dep, []) for dep in ("after", "after_issue")):
                    edges.add((a, b))
            w = {k: mapping.windows[n] for k, n in nodes.items()}
            opts = schedules(list(nodes), edges, w, width) if width is not None else {}
            result.append(
                dict(step=idx, nodes=nodes, ids=ids, edges=sorted(edges), windows=w, **opts)
            )
    return result


def render(mapping, choices):
    lines = mapping.p.source.splitlines(keepends=True)
    a, b = definition(lines, "read_k16")
    split = [i for i in range(a, b) if lines[i].strip().startswith(".irp i,")]
    require(len(split) == 2, "operand group boundary not found")
    helpers = "\n"
    for side, begin, end in [("A", a + 1, split[1]), ("B", split[1], b)]:
        helpers += (
            lines[a].replace("read_k16", "read_k16_" + side) + "".join(lines[begin:end]) + lines[b]
        )
    edits = {}
    for window, names in choices:
        if tuple(window["nodes"]) == tuple(names):
            continue
        step = mapping.steps[window["step"]]
        changes = edits.setdefault(step, {})
        body = []
        locations = set()
        for name in names:
            m = mapping.meta[name]
            line = m["location"]
            locations.add(line)
            stmt = lines[line - 1]
            if m["tag"].startswith("read_"):
                stmt = stmt.replace("read_k16", "read_k16_" + m["tag"][-1], 1)
            body.append(stmt)
        changes.update({line: "" for line in locations})
        changes[min(locations)] = "".join(body)
    return specialize(mapping.p.source, "step", edits, helpers)


def publication_conflicts(mapping):
    """Describe computation between release and publication of a reused slot."""
    for step, groups in mapping.by_step.items():
        events = [(g.ids[0], mapping.meta[g.name].get("node")) for g in groups]
        releases = {}
        for pc, node in events:
            if not node:
                continue
            if node[0] == "release":
                releases[node[1:]] = pc
            if node[0] != "published" or node[1:] not in releases:
                continue
            start = releases.pop(node[1:])
            blocked = [op for i, op in events if start < i < pc and op and op[0] == "acc"]
            reads = [op for i, op in events if i > pc and op and op[0].startswith("read_")
                     and list(node) in mapping.design[op]["after"]]
            if blocked and reads:
                yield dict(
                    step=step, pattern=f"{reads} before {blocked}",
                    reason="single slot: computation precedes required publication",
                    barrier=pc,
                )


def generate(mapping, graph, width):
    ws = windows(mapping, graph, width)
    rejects = list(publication_conflicts(mapping))
    accepted = []
    for row in repeated_orders(ws, mapping.lookup):
        choices = row.pop("choices")
        window, names = choices[0]
        row["steps"] = [w["step"] for w, _ in choices]
        row["pattern"] = " ".join(
            f"{tag}{tile}.{sub}" for tag, tile, sub in (window["nodes"][g] for g in names)
        )
        try:
            order, _ = edit(len(mapping.p.code), row["actions"], "L1", mapping.groups)
            proof = certify(mapping.p, graph, mapping.groups, order)
            proof["paths"] = digest(check(mapping, order))
            macro = render(mapping, choices)
            parsed = parse(macro)
            # Macro expansion counter changes local label suffixes. Compare edges
            # by destination rather than spelling. Code generation checks encodings.
            for x, i in zip(parsed.code, order, strict=True):
                y = mapping.p.code[i]
                if y.op.startswith(("s_branch", "s_cbranch")):
                    require(
                        y.op == x.op
                        and parsed.labels[x.text.split()[-1]]
                        == mapping.p.labels[y.text.split()[-1]],
                        "branch target changed",
                    )
                else:
                    require(x.text == y.text, "macro expansion changed instruction")
            row.update(id=digest(order)[:16], order=order, proof=proof, source=macro)
            accepted.append(row)
        except ValueError as e:
            rejects.append(dict(pattern=row["pattern"], steps=row["steps"], reason=str(e)))
    return ws, accepted, rejects
