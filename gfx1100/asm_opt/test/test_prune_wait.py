"""No matrix layout or scheduling heuristic is needed to justify a deletion."""

from copy import deepcopy
import json
import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, war_proof
from asm_opt.micro import prune_wait as pw
from asm_opt.test.test_causal_war import U, V as NEXT, W, L as LOAD, M
from asm_opt.test.test_duplex import A, B, C, UA, UB, L, V, T
from asm_opt.test.test_edge_lead import F
from asm_opt.test.test_local_release import sample


def test_separate_fields_and_partial_dominance():
    p, l, kw = sample(A, V, B, L, T, F, V.replace("(0)", "(2)"), C, T)
    _, q, z, paths = next(pw.variants(p, l, **kw))
    assert z["removed"] == [5, 7]
    assert z["witnesses"] == [{"vm": 2, "lgkm": 4}, {"vm": 2}]
    assert [x.text for x in q.code[1:-1]] == [A, V, B, L, F, C, T]
    assert pw.replay(p, l, json.loads(json.dumps(z)), **kw) == (q, paths)
    for k in z:
        with pytest.raises(ValueError):
            pw.replay(p, l, z | {k: None}, **kw)
    for patch in (
        dict(allowed=set(range(1, 6))),
        dict(scopes=[range(1, 5), range(5, 10)]),
        dict(extra=[Edge(5, 6, "Semantic", "hard")]),
    ):
        with pytest.raises(ValueError):
            pw.replay(p, l, z, **(kw | patch))
    bad = deepcopy(z)
    bad["witnesses"][1]["vm"] = 5
    with pytest.raises(ValueError):
        pw.replay(p, l, bad, **kw)


def test_causal_successor_preserved_and_mixed_strength():
    p, l, kw = sample(U, NEXT, W, LOAD, W, L, DRAIN, A, W, DRAIN, V, UA)
    _, q, z, _ = next(pw.variants(p, l, **kw))
    assert z["removed"] == [5, 9, 10] and z["witnesses"] == [
        {"va": 3},
        {"va": 7},
        {"va": 7},
    ]
    assert war_proof(q) == war_proof(p) and war_proof(q)
    assert [x.text for x in q.code[1:-1]] == [U, NEXT, W, LOAD, L, DRAIN, A, V, UA]


@pytest.mark.parametrize(
    "rows",
    [
        (V, A, V),
        (L, B, L),
        (L, B, T),
        (V.replace("(0)", "(1)"), V),
        (W, "s_barrier", W),
        (T, "s_barrier", V),
        (V, "s_cbranch_scc1 .Ljoin", F, ".Ljoin:", V),
        (W, ".Ljoin:", W),
        (W, "s_nop 1", W),
        (V, "s_waitcnt 0", V),
        (W, W.replace("(1)", "(2)")),
        (W, "s_clause 1", A, A.replace("v1,", "v4,"), W, V),
    ],
)
def test_no_bypass(rows):
    p, l, kw = sample(*rows)
    assert not list(pw.variants(p, l, **kw))


def test_repeated_dynamic_positions_and_hard_edges():
    p, l, kw = sample(W, F, DRAIN, W, B, DRAIN, L, UB)
    body = l[0]["positions"]
    loops = [dict(positions=body * 2, period=2)]
    _, q, z, paths = next(pw.variants(p, loops, **kw))
    assert z["removed"] == [4, 6] and paths == [
        dict(positions=list(range(1, 7)) * 2, period=2)
    ]
    edge = Edge(4, 6, "Semantic", "operator", origin="gemm")
    for patch in [
        dict(extra=[edge]),
        dict(allowed=kw["allowed"] - {4, 6}),
        dict(scopes=[[1, 2, 3], [4, 5], [6, 7, 8]]),
    ]:
        # Wait 1 can still be covered by wait 3. Neither blocked endpoint may disappear.
        ((name, _, edit, _),) = pw.variants(p, l, **(kw | patch))
        assert name == "later_va" and edit["removed"] == [1]
    cut = loops + [dict(positions=[4, 5]), dict(positions=[6, 7])]
    ((name, _, edit, _),) = pw.variants(p, cut, **kw)
    assert name == "later_va" and edit["removed"] == [1]


def _binary(p, ids):
    from asm_opt.depctr import MODE2

    words = {W: "BF881F9F", DRAIN: "BF880F9F", MODE2: "B980081A 00000002"}
    pcs = []
    pc = 256
    for i, x in zip(ids, p.code, strict=True):
        word = words.get(x.text, "00000000")
        pcs.append(dict(id=i, pc=pc, asm=x.text, encoding=word))
        pc += 4 * len(word.split())
    for row in pcs:
        if row["asm"].startswith("s_cbranch"):
            dest = pcs[p.labels[row["asm"].split()[-1]]]["pc"]
            delta = (dest - row["pc"]) // 4 - 1
            row["encoding"] = f"BF84{delta&65535:04X}"
    return dict(pcs=pcs, metadata="fixed")


def test_relocate_forward_and_backward_and_check_encoded_wait():
    p, l, kw = sample(
        "s_cbranch_scc1 .Lout",
        ".Lloop:",
        DRAIN,
        W,
        W,
        F,
        "s_cbranch_scc1 .Lloop",
        ".Lout:",
        F,
    )
    l = [dict(positions=list(range(1, len(p.code) - 1)))]
    kw = dict(allowed=set(l[0]["positions"]), scopes=[l[0]["positions"]])
    _, q, z, _ = next(pw.variants(p, l, **kw))
    assert z["removed"] == [3, 4]
    src = _binary(p, range(len(p.code)))
    dst = _binary(q, pw.kept(len(p.code), z))
    pw.check_binary(p, src, dst, z)
    for key, pos, value in [
        ("id", 0, 1),
        ("pc", 1, 260),
        ("encoding", 1, src["pcs"][1]["encoding"]),
        ("encoding", 4, src["pcs"][6]["encoding"]),
        ("encoding", 3, "12345678"),
        ("encoding", 2, "BF881F9F"),
    ]:
        bad = deepcopy(dst)
        bad["pcs"][pos][key] = value
        with pytest.raises(ValueError):
            pw.check_binary(p, src, bad, z)
    for i in (2, 3, 4):
        bad = deepcopy(src)
        bad["pcs"][i]["encoding"] = "00000000"
        with pytest.raises(ValueError):
            pw.check_binary(p, bad, dst, z)


@pytest.mark.parametrize(
    "rows",
    [
        (W, F, W),
        (W, M, W),
        (DRAIN, F, DRAIN),
        (W, DRAIN),
        (W, "s_add_u32 s4, s5, 1", DRAIN),
        (W, "s_cmp_ge_u32 s6, s7", F, W),
    ],
)
def test_later_va_only(rows):
    p, l, kw = sample(*rows)
    ((name, q, z, paths),) = pw.variants(p, l, **kw)
    assert name == "later_va" and z["later_va"] == z["removed"] == [1]
    assert z["witnesses"] == [{"va": len(rows)}]
    assert pw.replay(p, l, json.loads(json.dumps(z)), **kw) == (q, paths)
    assert [x.text for x in q.code[1:-1]] == list(rows[1:])
    with pytest.raises(ValueError):
        pw.replay(p, l, z | {"later_va": []}, **kw)


def test_retained_targets_and_legacy_forward_proof():
    p, l, kw = sample(W, F, W, F, DRAIN, W)
    (first, old, orig, oldpaths), (name, q, z, paths) = pw.variants(p, l, **kw)
    assert first == "all" and set(orig) == {
        "parent",
        "child",
        "paths",
        "removed",
        "witnesses",
    }
    assert orig["removed"] == [6] and orig["witnesses"] == [{"va": 5}]
    assert [x.text for x in old.code[1:-1]] == [W, F, W, F, DRAIN]
    assert pw.replay(p, l, orig, **kw) == (old, oldpaths)
    assert name == "later_va" and z["later_va"] == [1, 3] and z["removed"] == [1, 3, 6]
    assert z["witnesses"] == [{"va": 5}] * 3
    assert pw.replay(p, l, z, **kw) == (q, paths)
    src = _binary(p, range(len(p.code)))
    dst = _binary(q, pw.kept(len(p.code), z))
    pw.check_binary(p, src, dst, z)
    for patch in [
        dict(later_va=[]),
        dict(later_va=[1, 3, 6]),
        dict(later_va=[1]),
        dict(witnesses=[{"va": 3}, {"va": 5}, {"va": 5}]),
        dict(witnesses=[{"va": True}, {"va": 5}, {"va": 5}]),
    ]:
        with pytest.raises(ValueError):
            pw.check_binary(p, src, dst, z | patch)
    for i in (1, 3, 5, 6):
        bad = deepcopy(src)
        bad["pcs"][i]["encoding"] = "BF882F9F"
        with pytest.raises(ValueError):
            pw.check_binary(p, bad, dst, z)
    # An earlier all witness is never removed underneath an existing proof.
    p, l, kw = sample(W, W, F, W)
    ((name, _, z, _),) = pw.variants(p, l, **kw)
    assert name == "all" and z["witnesses"] == [{"va": 1}]


def test_reprove_real_war_and_counter_saturation():
    p, l, kw = sample(U, NEXT, W, F, W, LOAD, L)
    ((_, q, z, _),) = pw.variants(p, l, **kw)
    assert z["witnesses"] == [{"va": 5}]
    assert war_proof(p)[0]["witnesses"][0]["wait"] == 3
    assert war_proof(q)[0]["witnesses"][0]["wait"] == 4
    # Parent has 31 VALUs at its first D1. Removing that one would put
    # the only causal witness at 32, outside the proven counter range.
    rows = [F] * 29 + [U, NEXT, W, F, W, LOAD, L]
    p, l, kw = sample(*rows)
    assert war_proof(p)
    with pytest.raises(ValueError, match="va_vdst"):
        war_proof(sample(*rows[:31], *rows[32:])[0])
    assert not list(pw.variants(p, l, **kw))
    # Async failures must suppress the new proposal even without VA hazards.
    p, l, kw = sample(A, W, UA, W, V)
    assert not list(pw.variants(p, l, **kw))


@pytest.mark.parametrize(
    "rows",
    [
        (DRAIN, F, W),
        (W, A, F, W, V),
        (W, L, F, W),
        (W, F, "s_barrier", W),
        (W, F, "s_nop 0", W),
        (W, F, "v_rcp_f32 v10, v11", W),
        (W, F, "s_delay_alu 1", W),
        (W, F, "s_mov_b32 s106, 1", W),
        (W, F, "s_mov_b32 m0, 1", W),
        (W, F, "v_mov_b32 v2, src_vccz", W),
        (W, F, W.replace("(1)", "(2)"), W),
        (W, F, "s_cbranch_scc1 .Lx", ".Lx:", W),
        (W, F, ".Lx:", W),
        (".Lx:", W, F, W),
        (W, F, "s_clause 1", A, A.replace("v1,", "v4,"), W, V, L),
    ],
)
def test_later_stops(rows):
    p, _, _ = sample(*rows)
    ids = list(range(1, len(p.code) - 1))
    assert not list(
        pw.variants(p, [dict(positions=ids)], allowed=set(ids), scopes=[ids])
    )


def test_later_replay_requires_one_dynamic_scope_and_no_hard_edge():
    p, l, kw = sample(W, F, W)
    loops = [dict(positions=l[0]["positions"] * 2, period=2)]
    _, q, z, paths = next(pw.variants(p, loops, **kw))
    assert paths == [dict(positions=[1, 2] * 2, period=2)]
    for patch in [
        dict(allowed={1, 3}),
        dict(scopes=[[1, 2], [3]]),
        dict(extra=iter([Edge(1, 2, "Semantic", "hard")])),
        dict(extra=[Edge(2, 1, "Semantic", "carried", distance=1)]),
    ]:
        with pytest.raises(ValueError):
            pw.replay(p, loops, z, **(kw | patch))
    assert not list(pw.variants(p, loops + [dict(positions=[2, 3])], **kw))


def test_check_binary_rejects_later_memory_or_weaker_target():
    for rows in [(W, A, F, W, V), (DRAIN, F, W), (W, F, "s_barrier", W)]:
        p, _, _ = sample(*rows)
        q, _, _ = sample(*rows[1:])
        target = rows.index(W, 1) + 1
        fake = dict(later_va=[1], removed=[1], witnesses=[{"va": target}])
        src = _binary(p, range(len(p.code)))
        dst = _binary(q, pw.kept(len(p.code), fake))
        with pytest.raises(ValueError, match="later VA interval"):
            pw.check_binary(p, src, dst, fake)


def test_llvm_later_va_relocated_loop(tmp_path):
    from asm_opt import harness
    from asm_opt.frontend import parse
    from asm_opt.test.kernels.generate import HEADER, FOOTER

    if not (harness.ROCM / "llvm/bin/clang").exists():
        pytest.skip("requires ROCm LLVM, no device")
    rows = [".Lloop:", U, NEXT, W, F, W, LOAD, L, DRAIN, "s_cbranch_scc1 .Lloop"]
    p = parse((HEADER + "\n".join(rows) + "\n" + FOOTER).format(name="trial"))
    a = p.labels[".Lloop"]
    ids = list(range(a, a + 5))
    ((name, q, z, _),) = pw.variants(
        p, [dict(positions=ids)], scopes=[ids], allowed=set(ids)
    )
    assert name == "later_va" and z["later_va"] == [a + 2]
    assert war_proof(q)
    src = harness.build(tmp_path / "orig", p.source, "trial", list(range(len(p.code))))
    dst = harness.build(tmp_path / "trial", q.source, "trial", pw.kept(len(p.code), z))
    pw.check_binary(p, src, dst, z)
    assert src["pcs"][a + 8]["encoding"] != dst["pcs"][a + 7]["encoding"]
