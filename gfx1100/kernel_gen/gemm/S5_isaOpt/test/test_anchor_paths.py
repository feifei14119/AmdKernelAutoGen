"""Operator edges do not become optional because they resemble a VA guard."""

from copy import deepcopy

import pytest
from asm_opt_plugin import anchors as plugin
from asm_opt_plugin.fragments import guarded_edges

from asm_opt.analysis import dependencies
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import anchors


def test_release_guard_provenance_and_replay():
    code = [
        MODE2,
        "v_mov_b32 v20, v3",
        "v_mul_f32 v21, v4, v5",
        DRAIN,
        DRAIN,
        "ds_load_b32 v3, v0",
        "ds_load_b32 v4, v1",
        "s_waitcnt lgkmcnt(0)",
        "s_endpgm",
    ]
    p = parse("\n".join(code))
    ids = list(range(1, len(code) - 1))
    scope = [ids]
    allowed = set(ids)
    loops = [{"positions": ids}]
    edges = tuple(guarded_edges(p, dependencies(p), ids, refill=True))
    filtered = tuple(plugin.constraints(p, edges, fifo=True))
    expected = next(e for e in edges if (e.src, e.dst) == (4, 5))
    assert type(expected) is plugin.DrainGuard and expected not in filtered
    hard = Edge(4, 5, expected.kind, expected.reason, origin=expected.origin)
    rows = anchors.variants(
        p, loops, allowed=allowed, scopes=scope, extra=filtered, fifo=True
    )
    _, q, z = next(
        row
        for row in rows
        if row[1].code[3].text == code[5] and row[1].code[5].text == DRAIN
    )
    plugin.replay(p, q, z, edges, allowed, scope, loops=loops)
    with pytest.raises(ValueError, match="operator edge"):
        plugin.replay(p, q, z, (*edges, hard), allowed, scope, loops=loops)
    with pytest.raises(ValueError):
        plugin.replay(p, q, z, edges, allowed - {2}, scope, loops=loops)
    with pytest.raises(ValueError):
        plugin.replay(p, q, z, edges, allowed, [ids[:3], ids[3:]], loops=loops)
    with pytest.raises(ValueError):
        plugin.replay(p, p, z, edges, allowed, scope, loops=loops)
    bad = deepcopy(z)
    bad["allocation"] = {}
    with pytest.raises(ValueError):
        plugin.replay(p, q, bad, edges, allowed, scope, loops=loops)
