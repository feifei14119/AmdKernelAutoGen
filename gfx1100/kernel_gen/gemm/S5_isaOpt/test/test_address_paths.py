"""Only a typed, independently reverified address guard can be removed."""

from copy import deepcopy

import pytest
from asm_opt_plugin import address as plugin
from asm_opt_plugin.fragments import guarded_edges

from asm_opt.analysis import dependencies
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import address


def test_address_guards_and_step_bounds():
    body = [
        MODE2,
        "s_mov_b64 s[8:9], s[0:1]",
        "global_load_b32 v2, v0, s[8:9]",
        "global_load_b32 v3, v0, s[8:9] offset:4",
        "s_cmp_ge_u32 s2, s3",
        DRAIN,
        "s_mov_b64 s[8:9], s[4:5]",
        "global_load_b32 v5, v1, s[8:9]",
        "s_waitcnt vmcnt(1)",
        "v_mov_b32 v7, v2",
        "s_waitcnt vmcnt(0)",
        "v_add_f32 v6, v2, v5",
        "v_mov_b32 v7, v3",
        DRAIN,
        "s_endpgm",
        ".amdhsa_next_free_sgpr 32",
        ".amdgpu_metadata",
        ".sgpr_count: 32",
        ".end_amdgpu_metadata",
    ]
    p = parse("\n".join(body))
    ids = list(range(1, len(p.code) - 1))
    loops = [{"positions": ids}]
    extra = list(guarded_edges(p, dependencies(p), ids, refill=True))
    # Recognized comparisons no longer produce an opaque memory fence.
    # Exercise both the current graph and an explicitly supplied typed guard.
    assert (3, 4) not in {(e.src, e.dst) for e in extra}
    compare = plugin.AddressGuard(3, 4, "Semantic", "scalar guard", origin="gemm")
    assert tuple(plugin.constraints(p, [compare])) == ()
    shortened = tuple(plugin.constraints(p, extra))
    waived = set(extra) - set(shortened)
    assert {(3, 5), (3, 7)} <= {(e.src, e.dst) for e in waived}
    assert not list(address.variants(p, loops, extra=extra))
    _, q, proof = next(
        address.variants(p, loops, extra=shortened, allowed=set(ids), scopes=[ids])
    )
    plugin.replay(p, q, proof, extra, set(ids), [ids], loops=loops)
    # An uninstrumented parent can be ISA-legal while landing on timer scratch.
    wide = parse(p.source.replace(".amdhsa_next_free_sgpr 32", ".amdhsa_next_free_sgpr 48")
                 .replace(".sgpr_count: 32", ".sgpr_count: 48"))
    _, overlap, edit = next(address.variants(
        wide, loops, extra=shortened, allowed=set(ids), scopes=[ids],
        reserved_sgprs=range(38),
    ))
    assert edit["address"]["runs"][0]["target"] == 38
    with pytest.raises(ValueError):
        plugin.replay(wide, overlap, edit, extra, set(ids), [ids], loops=loops)
    for edge in [*waived, compare]:
        if edge.src != 3 or edge.dst not in (4, 5, 7):
            continue
        hard = Edge(edge.src, edge.dst, edge.kind, edge.reason, origin=edge.origin)
        with pytest.raises(ValueError, match="operator edge"):
            plugin.replay(p, q, proof, extra + [hard], set(ids), [ids], loops=loops)
    with pytest.raises(ValueError):
        plugin.replay(p, q, proof, extra, set(ids), [ids[:3], ids[3:]], loops=loops)
    with pytest.raises(ValueError):
        plugin.replay(p, q, proof, extra, set(ids) - {1}, [ids], loops=loops)
    bad = deepcopy(proof)
    bad["address"]["runs"][0]["target"] = 4
    with pytest.raises(ValueError):
        plugin.replay(p, q, bad, extra, set(ids), [ids], loops=loops)
    with pytest.raises(ValueError):
        plugin.replay(p, p, proof, extra, set(ids), [ids], loops=loops)
