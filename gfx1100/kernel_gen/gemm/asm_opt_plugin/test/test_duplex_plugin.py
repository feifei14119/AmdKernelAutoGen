from dataclasses import asdict

import pytest
from asm_opt.analysis import dependencies
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import duplex
from asm_opt.micro.coordinates import Frame
from asm_opt_plugin import duplex as plugin
from asm_opt_plugin.continuation import project
from asm_opt_plugin.fragments import CounterGuard, guarded_edges
from asm_opt_plugin.generations import RELEASE_GUARD


def example():
    p = parse(
        "\n".join(
            (
                MODE2,
                "global_load_b32 v1, v50, s[2:3]",
                "s_waitcnt vmcnt(0)",
                "ds_load_b32 v2, v51",
                "ds_load_b32 v3, v52",
                "global_load_b32 v4, v53, s[4:5]",
                "v_add_f32 v71, v1, v32",
                "s_waitcnt lgkmcnt(0)",
                "v_xor_b32 v72, v2, v33",
                "v_mov_b32 v73, v3",
                DRAIN,
                "s_endpgm",
            )
        )
    )
    ids = list(range(1, 11))
    allowed = set(ids)
    loops = [{"positions": ids}]
    edges = list(guarded_edges(p, dependencies(p), ids, refill=True))
    extra = tuple(plugin.constraints(p, edges))
    _, q, r = next(
        duplex.variants(p, loops, allowed=allowed, scopes=[ids], extra=extra)
    )
    return p, q, r, edges, allowed, [ids], loops


def test_counter_guard_preserves_plain_twin_and_replays_in_parent_coordinates():
    p, q, r, edges, allowed, groups, l = example()
    plugin.replay(p, q, r, edges, allowed, groups, loops=l)
    order = r["duplex"]["order"]
    frame = Frame.initial(len(order)).apply(order)
    _, _, after = project(q, frame, allowed, groups, l, l, edges)
    e = next(
        e
        for e in edges
        if type(e) is CounterGuard and order.index(e.src) > order.index(e.dst)
    )
    assert any(
        type(x) is CounterGuard
        and (x.src, x.dst) == (order.index(e.dst), order.index(e.src))
        for x in after
    )
    plain = Edge(**asdict(e))
    assert list(plugin.constraints(p, [e, plain])) == [plain]
    with pytest.raises(ValueError, match="operator edge"):
        plugin.replay(p, q, r, edges + [plain], allowed, groups, loops=l)
    with pytest.raises(ValueError, match="inverted mandatory"):
        project(q, frame, allowed, groups, l, l, edges + [plain])
    legacy = Edge(e.src, e.dst, "Semantic", RELEASE_GUARD, origin="gemm")
    with pytest.raises(ValueError, match="inverted mandatory"):
        project(q, frame, allowed, groups, l, l, [legacy])
    with pytest.raises(ValueError, match="outside step"):
        plugin.replay(p, q, r, edges, allowed, [], loops=l)
    with pytest.raises(ValueError, match="escaped core"):
        plugin.replay(p, q, r, edges, allowed - {e.src}, groups, loops=l)
    with pytest.raises(ValueError, match="replay drift"):
        plugin.replay(p, p, r, edges, allowed, groups, loops=l)


def test_continuation_requires_real_counter_endpoint():
    p, _q, _r, _edges, allowed, groups, l = example()
    e = CounterGuard(3, 4, "Semantic", "ordinary wait", origin="gemm")
    seq = list(range(len(p.code)))
    seq[3], seq[4] = seq[4], seq[3]
    with pytest.raises(ValueError, match="inverted mandatory"):
        project(p, Frame.initial(len(seq)).apply(seq), allowed, groups, l, l, [e])


def test_edge_relocation_preserves_guard_types_and_distance():
    from asm_opt_plugin.continuation import _relocate
    from dataclasses import replace

    edge = CounterGuard(1, 2, "Semantic", "same description", origin="gemm")
    for original in (edge, Edge(**asdict(edge)), replace(edge, distance=1)):
        moved = _relocate(original, 5, 4)
        assert type(moved) is type(original)
        assert moved == replace(original, src=5, dst=4)
