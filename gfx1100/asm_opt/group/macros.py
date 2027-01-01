"""Specialize selected macro calls without editing shared definitions."""

import re

from ..core import require


def definition(lines, name):
    start = next(
        i for i, s in enumerate(lines) if re.match(r"\s*\.macro\s+" + re.escape(name) + r"\b", s)
    )
    end = next(i for i in range(start + 1, len(lines)) if lines[i].strip() == ".endm")
    return start, end


def specialize(source, name, edits, helpers):
    # edits[1-based call line][1-based definition line] = replacement lines
    lines = source.splitlines(keepends=True)
    a, b = definition(lines, name)
    variants = {}
    extra = []
    for call, replacements in sorted(edits.items()):
        require(lines[call - 1].strip().split()[0] == name, "not a macro call")
        require(all(a + 1 < k < b + 1 for k in replacements), "edit outside macro")
        body = "".join(replacements.get(k + 1, lines[k]) for k in range(a + 1, b))
        if body not in variants:
            label = f"{name}_L1_{len(variants)}"
            variants[body] = label
            extra.extend(["\n", lines[a].replace(name, label, 1), body, lines[b]])
        lines[call - 1] = lines[call - 1].replace(name, variants[body], 1)
    lines[b + 1 : b + 1] = [helpers, *extra]
    return "".join(lines)
