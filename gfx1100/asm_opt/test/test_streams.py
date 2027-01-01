from itertools import permutations

import pytest
from asm_opt.analysis import dependencies
from asm_opt.core import Edge
from asm_opt.depctr import MODE2, DRAIN
from asm_opt.frontend import parse
from asm_opt.micro.domain import Domain
from asm_opt.micro.proof import certify
from asm_opt.micro.streams import stream

G = "global_load_b32 v2, v10, s[0:1]"
R = "ds_load_b64 v[4:5], v20 offset:16"
S = "ds_store_b128 v21, v[8:11] offset:32"
VM = "s_waitcnt vmcnt(2)"
LG = "s_waitcnt lgkmcnt(1)"


def domain(code, extra=(), scopes=None):
    p = parse("\n".join(code))
    ids = list(range(len(p.code)))
    return Domain(p, dependencies(p, extra), ids, scopes or [ids])


def check(d, seq):
    return certify(d.p, d.graph, list(seq), {}, d.allowed, d.level, d.scopes)


def reject(d, seq):
    assert not d.accepts(seq)
    with pytest.raises(ValueError):
        check(d, seq)


@pytest.mark.parametrize("ds", [R, S])
def test_two_streams_exhaustive(ds):
    # Independent streams of two requests followed by partial waits. The
    # waits themselves keep their order. Check every order, including waits.
    d = domain([G, G.replace("v2,", "v3,"), ds, "ds_store_b32 v60, v61", VM, LG])
    expected = set()
    for seq in permutations(d.ids):
        idx = seq.index
        legal = idx(0) < idx(1) < idx(4) < idx(5) and idx(2) < idx(3) < idx(5)
        assert d.accepts(seq) == legal
        if legal:
            expected.add(seq)
            if list(seq) != d.ids:
                proof = check(d, seq)
                assert proof["streams"] == [{"vm": [0, 1, 4], "lgkm": [2, 3, 5]}]
        else:
            with pytest.raises(ValueError):
                check(d, seq)
    traversal = d.enumerate(100)
    assert traversal["complete"] and set(traversal["orders"]) == expected


@pytest.mark.parametrize("a,b", [(G, R), (S, G), (R, VM), (S, VM), (G, LG)])
def test_cross_both_directions(a, b):
    for pair in ([a, b], [b, a]):
        d = domain(pair)
        assert d.accepts([1, 0])
        assert check(d, [1, 0])["streams"]
        reject(domain(pair, scopes=[[0], [1]]), [1, 0])
        reject(
            domain(pair, [Edge(0, 1, "Memory", "semantic", origin="plugin")]), [1, 0]
        )


@pytest.mark.parametrize(
    "v",
    [
        "global_load_b128 v[4:7], v10, s[0:1]",
        "global_load_b96 v[4:6], v10, s[0:1] offset:-16",
        "global_load_b64 v[4:5], v[10:11], off",
        "global_load_b32 v4,v10,s[0:1]",
    ],
)
def test_normal_vm_widths(v):
    assert stream(parse(v).code[0]) == "vm"


@pytest.mark.parametrize(
    "op",
    [
        "global_store_b32 v10, v2, s[0:1]",
        "flat_load_b32 v2, v[10:11]",
        "global_load_lds_b32 v10, s[0:1]",
        "global_atomic_add v10, v2, s[0:1]",
        "scratch_load_b32 v2, v10, off",
        G + " glc",
        G + " dlc",
        G + " tfe",
        G + " lds",
        G + " sc0",
        "global_load_b32 v2, v10, s[0:3]",
        "global_load_b128 v2, v10, s[0:1]",
        "ds_bpermute_b32 v4, v2, v3",
        R + " gds",
        S + " gds",
        "ds_add_u32 v4, v3",
        "ds_fake_b128 v4, v3",
    ],
)
def test_opaque(op):
    assert stream(parse(op).code[0]) is None
    other = G if op.startswith("ds_") else R
    reject(domain([other, op]), [1, 0])
    reject(domain([LG if other == R else VM, op]), [1, 0])


@pytest.mark.parametrize(
    "a,b",
    [
        (G, "ds_store_b32 v60, v2"),
        (G, "ds_load_b32 v2, v4"),
        (G, "ds_load_b32 v10, v4"),
        (G, VM),
        (S, LG),
        (R, LG),
        (R, "s_waitcnt 0"),
        (G, VM + " lgkmcnt(0)"),
        (G, "s_waitcnt expcnt(0)"),
        (G, "s_barrier"),
        (S, "s_barrier"),
        (S, DRAIN),
        (S, R),
        (S, S),
    ],
)
def test_dependent_or_fixed(a, b):
    for pair in ([a, b], [b, a]):
        reject(domain(pair), [1, 0])


def test_mixed_with_same_counter_reversal_refused():
    d = domain([G, R, G.replace("v2,", "v3,"), "s_waitcnt vmcnt(0)"])
    reject(d, [2, 1, 0, 3])
    assert d.accepts([1, 0, 2, 3])
    check(d, [1, 0, 2, 3])


def test_pending_consumer_and_backedge():
    for op in ["ds_load_b32 v10, v12", "ds_store_b32 v12, v2"]:
        reject(domain([G, VM, op]), [0, 2, 1])
        d = domain([".loop:", VM, op, G, "s_branch .loop"])
        reject(d, [1, 0, 2, 3])
    flat = "flat_load_b32 v7, v[30:31]"
    d = domain([flat, VM, R])
    reject(d, [0, 2, 1])
    d = domain([flat, "s_waitcnt 0", VM, R])
    assert d.accepts([0, 1, 3, 2])
    check(d, [0, 1, 3, 2])


def test_mode2_and_cfg():
    d = domain([MODE2, "v_mov_b32 v4, v2", DRAIN, G, R, "s_endpgm"])
    check(d, [0, 1, 2, 4, 3, 5])
    reject(d, [0, 1, 3, 2, 4, 5])
    reject(domain([G, ".L:", R]), [1, 0])
    reject(domain([G, "s_barrier", R]), [2, 1, 0])


def test_structural_sources_and_scope_hoists():
    from asm_opt.micro.scoped import structural
    from asm_opt.micro.hoist import hoists
    from asm_opt.reorder import edit

    d = domain([G, G.replace("v2,", "v3,"), S, VM, LG])
    for proposals in (
        structural(d.p, d.graph, d.allowed, d.scopes, 3),
        hoists(d.p, d.graph, d.scopes, d.allowed),
    ):
        assert any(
            order.index(2) < order.index(1) and check(d, order)["streams"]
            for _, actions in proposals
            for order, _ in [edit(len(d.ids), actions, "L2", [])]
        )


def test_opaque_join_and_recurrent_partial_wait():
    d = domain(["s_cbranch_scc0 .join", "flat_load_b32 v2, v[10:11]", ".join:", VM, R])
    reject(d, [0, 1, 3, 2])
    # A previous VM load may still be pending, but the LGKM wait is not
    # responsible for completing it. VM order remains exactly the same.
    d = domain([".loop:", LG, G, VM, "s_branch .loop"])
    check(d, [1, 0, 2, 3])


@pytest.mark.parametrize(
    "lines",
    [
        [G, R, G.replace("v2,", "v3,"), "s_waitcnt vmcnt(0)"],
        [R, VM, R.replace("4:5", "6:7"), "s_waitcnt lgkmcnt(0)"],
    ],
)
def test_failed_joint_repair_does_not_abort_search(lines):
    from asm_opt.micro.directions import directions, repair
    from asm_opt.micro.positions import proposals
    from asm_opt.reorder import edit

    d = domain(lines)
    bad = [1, 2, 0, 3]
    with pytest.raises(ValueError, match="repair failed"):
        repair(d, bad)
    assert repair(d, bad, optional=True) is None
    with pytest.raises(ValueError, match="repair crosses boundary"):
        repair(d, bad[1:], optional=True)
    rows = list(directions(d, d.ids, 42, 42))
    assert rows and all(d.accepts(seq) for _, seq, _ in rows)
    for _, actions in d.inversions(strict=False):
        order, _ = edit(len(d.ids), actions, "L2", [])
        assert d.accepts(order)
    parent = dict(id="base", order=d.ids)
    for _, seq, _, _, _ in proposals(d, [parent], [], 42, 200, []):
        assert d.accepts(seq)
    from random import Random

    for mode in ("ordered", "targeted", "free"):
        for seed in range(25):
            actions = d.samples(Random(seed), {}, mode)
            order, _ = edit(len(d.ids), actions, "L2", [])
            assert d.accepts(order, strict=mode == "ordered")
