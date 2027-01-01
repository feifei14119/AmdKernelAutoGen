"""Freeze an expanded, assemblable L2 input and its parent instruction identities."""

from ..core import digest, require, save, sha
from ..frontend import parse


def materialize(folder, parent, origins, annotations, *, audit=False):
    """Return the parsed flat source. Preserve macro provenance separately, indexed by PC order."""
    ids = list(range(len(parent.code)))
    require(
        sorted(origins) == ids and len(annotations) == len(ids),
        "flat identity mismatch",
    )
    text = parent.render(ids, flat=True)
    source = folder / "kernel.flat.s"
    if not audit:
        folder.mkdir(parents=True, exist_ok=True)
        source.write_text(text)
    require(sha(source) == digest(text.encode()), "flat source drift")
    p = parse(source.read_text())
    require(
        p.lines == parent.lines
        and p.labels == parent.labels
        and p.boundaries == parent.boundaries
        and [x.text for x in p.code] == [x.text for x in parent.code],
        "flattening changed instructions, labels or directives",
    )
    rows = []
    for i, x in enumerate(parent.code):
        rows.append(
            dict(
                id=i,
                origin=origins[i],
                line=x.line,
                stack=x.stack,
                flat_line=p.code[i].line,
                annotations=annotations[i],
            )
        )
    data = dict(
        schema="gfx1100-flat-v1",
        parent_sha256=digest(parent.source.encode()),
        flat_sha256=sha(source),
        labels=p.labels,
        instructions=rows,
    )
    index = folder / "instructions.json"
    if audit:
        from ..core import read

        require(digest(read(index)) == digest(data), "flat provenance drift")
    else:
        save(index, data)
    return p
