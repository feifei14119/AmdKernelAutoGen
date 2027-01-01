"""Stable streams, isolated slots, hostile replay, and linked Mode 2 code."""

from dataclasses import replace
import json
from itertools import combinations
import pytest

from asm_opt.analysis import cfg
from asm_opt.core import digest, Edge
from asm_opt.depctr import DRAIN, war_proof
from asm_opt.frontend import parse
from asm_opt.micro import barrier_slot as bs
from asm_opt.test.test_causal_war import M, N, source
from asm_opt.test.test_va_window import case, U, V, W, S, L, WAIT, Q
from asm_opt.test.test_duplex import A, UA

B = "s_barrier"


def edit(p, *pairs):
    order = list(range(len(p.code)))
    for a, b in pairs:
        order[a], order[b] = order[b], order[a]
    return dict(parent=digest(p.source), order=order)


def test_unit_steps_and_full_slot_coverage():
    p, l, kw = case(U, V, S, B, U, V, S, S)
    proposals = list(bs.variants(p, l, **kw, limit=100))
    assert [n for n, *_ in proposals[:4]] == ["early", "late", "prev", "next"]
    assert len(proposals) == 7
    assert {z["order"].index(4) for _, q, z in proposals} == set(range(1, 9)) - {4}
    for _, q, z in proposals:
        assert set(z) == {"order", "parent"}
        assert [x.text for x in q.code if x.text != B] == [
            x.text for x in p.code if x.text != B
        ]
        assert bs.replay(p, l, json.loads(json.dumps(z)), **kw) == q
    assert list(bs.variants(p, l, **kw, limit=2)) == proposals[:2]
    assert not list(bs.variants(p, l, **kw, limit=0))


def test_multiple_windows_and_war_proof():
    p, l, kw = case(U, B, V, W, L, WAIT, B, S, U, DRAIN)
    variants = list(bs.variants(p, l, **kw, limit=100))
    name, q, z = next(x for x in variants if x[0] == "late")
    assert z["order"] == [0, 1, 3, 2, 4, 5, 6, 8, 9, 7, 10, 11]
    assert war_proof(q)[0]["witnesses"][0] == dict(
        consumer=2, wait=4, overwrite=5, sources=[3]
    )
    assert bs.replay(p, l, z, **kw) == q
    assert any(
        r["order"].index(2) == 2 and r["order"].index(7) == 8 for _, _, r in variants
    )
    # No reordering a pair of otherwise legal arithmetic instructions.
    with pytest.raises(ValueError, match="payload"):
        bs.replay(p, l, edit(p, (8, 9)), **kw)
    with pytest.raises(ValueError, match="stream"):
        bs.replay(p, l, edit(p, (2, 7)), **kw)


def test_barrier_identity_and_adjacent_overlapping_intervals():
    p, l, kw = case(U, B, V, S, B, S)
    proposals = list(bs.variants(p, l, **kw, limit=100))
    slots = set()
    for _, q, z in proposals:
        a, b = (z["order"].index(i) for i in (2, 5))
        assert 1 <= a <= 4 and 3 <= b <= 6 and a < b
        assert bs.replay(p, l, z, **kw) == q
        slots.add((a, b))
    assert len(slots) == len(proposals)
    assert {(1, 3), (4, 6), (1, 5), (3, 5), (2, 4), (2, 6)} <= slots
    # Replay also accepts legal combinations beyond the heuristic generators.
    for a, b in combinations(range(1, 7), 2):
        seq = iter([1, 3, 4, 6])
        order = (
            [0]
            + [2 if i == a else 5 if i == b else next(seq) for i in range(1, 7)]
            + [7]
        )
        z = dict(parent=digest(p.source), order=order)
        if (a, b) == (2, 5) or a > 4 or b < 3:
            with pytest.raises(ValueError):
                bs.replay(p, l, z, **kw)
        else:
            assert bs.replay(p, l, z, **kw).code[a].text == B


def test_hard_edges_bound_slots_and_proof_is_untrusted():
    p, l, kw = case(S, U, B, V, S)
    hard = [
        Edge(1, 3, "Semantic", "left"),
        Edge(3, 5, "Semantic", "right"),
        Edge(5, 1, "Semantic", "back", distance=1),
    ]
    vals = list(bs.variants(p, l, **kw, limit=100, extra=iter(hard)))
    assert {z["order"].index(3) for _, _, z in vals} == {2, 4}
    far = next(bs.variants(p, l, **kw))[2]
    with pytest.raises(ValueError, match="semantic"):
        bs.replay(p, l, far, extra=hard, **kw)
    for z in [
        far | dict(parent="stale"),
        far | dict(gain=12),
        edit(p),
        far | dict(order=[False, *far["order"][1:]]),
        far | dict(order=[0, 1, 2]),
        None,
    ]:
        with pytest.raises(ValueError):
            bs.replay(p, l, z, **kw)
    with pytest.raises(ValueError):
        bs.replay(replace(p, source=source(S, U, B, S, V)), l, far, **kw)
    for e in [Edge(-1, 3, "Semantic", "invalid"), Edge(3, 1, "Semantic", "inverted")]:
        assert not list(bs.variants(p, l, **kw, extra=[e]))


def test_scope_holes_cuts_and_every_occurrence():
    p, l, kw = case(U, B, V)
    both = [dict(positions=[1, 2, 3] * 2)]
    _, q, z = next(bs.variants(p, both, **kw))
    assert bs.replay(p, both, z, **kw) == q
    for patch in [
        dict(scopes=[[1], [2, 3]]),
        dict(scopes=[[1, 3], [2]]),
        dict(scopes=[]),
        dict(allowed={2, 3}),
        dict(allowed=None),
        dict(scopes=[[1, 2, 3], [2]]),
        dict(allowed={1, 3}),
    ]:
        with pytest.raises(ValueError):
            bs.replay(p, l, z, **(kw | patch))
    for paths in [
        both + [dict(positions=[2, 3])],
        [],
        [dict(positions=[1, 3])],
        [dict(positions=[1, -1, 2])],
    ]:
        with pytest.raises(ValueError):
            bs.replay(p, paths, z, **kw)


@pytest.mark.parametrize(
    "middle",
    [
        (W,),
        (DRAIN,),
        (WAIT,),
        ("s_waitcnt vmcnt(1)",),
        ("s_waitcnt_vscnt null, 0",),
        (A,),
        (Q,),
        ("ds_store_b32 v2, v9",),
        ("s_nop 0",),
        ("s_getreg_b32 s7, hwreg(23)",),
        ("s_mov_b32 s106, 0",),
        ("s_mov_b32 m0, 1",),
        ("v_mov_b32 v8, src_vccz",),
        ("v_rcp_f32 v8, v9",),
        ("s_delay_alu 1",),
        ("s_cbranch_scc1 .end", ".end:"),
        (".end:",),
        ("s_clause 1", A, A.replace("v1,", "v5,")),
    ],
)
def test_no_crossing_non_arithmetic_or_branch_entry(middle):
    p, l, kw = case(B, *middle, S)
    assert not list(bs.variants(p, l, **kw))
    z = edit(p)
    z["order"].insert(len(p.code) - 2, z["order"].pop(1))
    with pytest.raises(ValueError):
        bs.replay(p, l, z, **kw)


def test_unknown_or_pending_register_from_other_incoming_path():
    for load, consumer in [
        (A, UA),
        ("flat_load_b32 v11, v[4:5]", S),
        ("s_load_b32 s8, s[4:5], 0", S),
    ]:
        p, l, kw = case("s_cbranch_scc1 .join", load, ".join:", B, consumer)
        assert not list(bs.variants(p, l, **kw))
        with pytest.raises(ValueError):
            bs.replay(p, l, edit(p, (3, 4)), **kw)
    # Async validation is global even if the fault is after a loop exit.
    p, l, kw = case(A, ".top:", B, S, "s_cbranch_scc1 .top", UA)
    assert not list(bs.variants(p, l, **kw))
    p, l, kw = case(Q, B, S, WAIT)
    assert next(bs.variants(p, l, **kw))[2]["order"] == [0, 1, 3, 2, 4, 5]


def test_matrix_operation_preserves_ordinary_causal_checks():
    p, l, kw = case(
        M, B, N, W, "global_load_b128 v[8:11], v1, s[4:5]", "s_waitcnt vmcnt(0)"
    )
    a, b = bs.variants(p, l, **kw)
    for _, q, z in (a, b):
        assert war_proof(q)
        assert bs.replay(p, l, z, **kw) == q


def test_llvm_roundtrip_branch_and_full_cfg(tmp_path):
    from asm_opt import harness
    from asm_opt.test.kernels.generate import HEADER, FOOTER

    if not (harness.ROCM / "llvm/bin/clang").exists():
        pytest.skip("requires ROCm LLVM, no device")
    rows = [".Lagain:", U, B, V, W, L, WAIT, DRAIN, "s_cbranch_scc1 .Lagain"]
    p = parse((HEADER + "\n".join(rows) + "\n" + FOOTER).format(name="trial"))
    first = p.labels[".Lagain"]
    ids = list(range(first, first + 8))
    l = [dict(positions=ids * 2)]
    kw = dict(allowed=set(ids), scopes=[ids])
    src = harness.build(tmp_path / "orig", p.source, "trial", list(range(len(p.code))))
    vals = list(bs.variants(p, l, **kw))
    assert len(vals) == 2
    for name, q, z in vals:
        assert cfg(p) == cfg(q) and q.labels == p.labels and war_proof(q)
        dst = harness.build(tmp_path / name, q.source, "trial", z["order"])
        harness.check_binary(src, dst, {})
