"""Inversions, stronger waits and all-path faults on non-matrix LDS streams."""

from copy import deepcopy
import json
import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, war_proof
from asm_opt.frontend import parse
from asm_opt.micro import lds_order as lo
from asm_opt.test.test_causal_war import source, U, V as NEXT, W, L as LOAD
from asm_opt.test.test_duplex import A, B, C, S, L, T, UB, UC, V
from asm_opt.test.test_edge_lead import F, loop

P = L.replace("(0)", "(1)")


def sample(ops, *pairs):
    p = parse(source(*ops))
    ids = list(range(1, len(p.code) - 1))
    return (
        p,
        [dict(positions=ids)],
        dict(allowed=set(ids), scopes=[ids], disjoint=frozenset(pairs)),
    )


def test_full_group_hoist_and_cold_replay():
    p, l, kw = sample([S, F, L, B, L, UB], (1, 4))
    model = loop()[2]
    ((_, q, z),) = lo.variants(p, l, model, **kw)
    assert z["order"] == [0, 4, 1, 2, 3, 5, 6, 7]
    assert [x.text for x in q.code[1:-1]] == [B, S, F, L, L, UB]
    reg = z["regions"][0]
    assert reg["inversions"] == reg["overlap"] == [[1, 4]]
    assert reg["waits"] == [[3, "lgkm", [1], [4, 1]], [5, "lgkm", [4], []]]
    assert [1, "lgkm", 4, 4] in reg["exposures"]
    assert lo.replay(p, l, model, json.loads(json.dumps(z)), **kw) == q
    for patch in (
        dict(disjoint=set()),
        dict(extra=[Edge(1, 4, "Semantic", "operator")]),
        dict(extra=[Edge(3, 4, "Semantic", "fixed wait")]),
        dict(scopes=[[1, 2, 3], [4, 5, 6]]),
        dict(allowed={1, 3, 4, 5, 6}),
    ):
        assert not list(lo.variants(p, l, model, **(kw | patch)))
        with pytest.raises(ValueError):
            lo.replay(p, l, model, z, **(kw | patch))
    for k in z:
        with pytest.raises(ValueError):
            lo.replay(p, l, model, z | {k: None}, **kw)
    bad = deepcopy(z)
    bad["regions"][0]["exposures"].clear()
    with pytest.raises(ValueError):
        lo.replay(p, l, model, bad, **kw)
    assert not list(lo.variants(p, l, model, limit=0, **kw))


def test_unchanged_order_does_not_imply_safe_pending_store():
    p, l, kw = sample([S, S, L, B, C, L, UB, UC], (1, 4), (2, 4), (1, 5), (2, 5))
    early, near = lo.variants(p, l, None, **kw)
    assert early[2]["order"][1:6] == [4, 5, 1, 2, 3]
    assert near[2]["order"][1:6] == [1, 4, 5, 2, 3]
    r = near[2]["regions"][0]
    assert [1, 4] not in r["inversions"] and [1, 4] in r["overlap"]
    with pytest.raises(ValueError, match="pending LDS"):
        lo.replay(p, l, None, near[2], **(kw | dict(disjoint={(2, 4), (2, 5)})))


def test_dual_fifo_and_pending_return():
    p, l, kw = sample([A, S, T, B, L, UB], (2, 4))
    _, q, z = next(lo.variants(p, l, None, **kw))
    assert [x.text for x in q.code[1:-1]] == [A, B, S, T, L, UB]
    assert [4, "vm", 1, 1] in z["regions"][0]["exposures"]
    # Same schedule would consume a pending VM register before its wait.
    p, l, kw = sample([A, S, T, B.replace("v51", "v1"), L, UB], (2, 4))
    assert not list(lo.variants(p, l, None, **kw))


def test_d1_real_causal_proof():
    p, l, kw = sample([U, NEXT, W, S, L, LOAD, L, UC], (4, 6))
    _, q, z = next(lo.variants(p, l, None, **kw))
    assert war_proof(q) and q.code[4].text == LOAD
    assert war_proof(q)[0]["witnesses"][0]["overwrite"] == 4
    assert lo.replay(p, l, None, z, **kw) == q
    p, l, kw = sample([U, NEXT, S, W, L, LOAD, L, UC], (3, 6))
    assert not list(lo.variants(p, l, None, **kw))


@pytest.mark.parametrize(
    "rows,pair",
    [
        ([S, "s_barrier", B, L], (1, 3)),
        ([S, "s_cbranch_scc1 .Lx", ".Lx:", B, L], (1, 3)),
        ([S, ".Lx:", B, L], (1, 2)),
        ([S, "s_nop 1", B, L], (1, 3)),
        ([S, B, P, L, UB], (1, 2)),
        ([S, B], (1, 2)),
        ([S, L, B.replace("v2", "v41"), L], (1, 3)),
        ([S, "v_mov_b32 v51, 1", DRAIN, L, B, L], (1, 5)),
        ([S, L, A, V], (1, 3)),
    ],
)
def test_invalid_or_unsupported(rows, pair):
    p, l, kw = sample(rows, pair)
    assert not list(lo.variants(p, l, None, **kw))


def test_same_group_and_post_cut_release():
    p, l, kw = sample([S, B, L, UB], (1, 2))
    _, q, z = next(lo.variants(p, l, None, **kw))
    assert [x.text for x in q.code[1:-1]] == [B, S, L, UB]
    p, l, kw = sample([S, L, B, "s_barrier", L, UB], (1, 3))
    _, q, z = next(lo.variants(p, l, None, **kw))
    assert z["regions"][0]["exit"] == [[3], []]
    with pytest.raises(ValueError):
        lo.replay(p, l + [dict(positions=[3, 4])], None, z, **kw)


def test_inherited_store_on_alternate_path_cannot_borrow_same_step_fact():
    p, l, kw = sample(
        ["s_cbranch_scc1 .Lmerge", S, ".Lmerge:", S, L, B, L, UB], (2, 5), (3, 5)
    )
    assert not list(lo.variants(p, l, None, **kw))


def test_backedge_and_partial_exposure():
    p, l, kw = sample([".Ltop:", S, P, B, L, UB, DRAIN, "s_cbranch_scc1 .Ltop"], (1, 3))
    _, q, z = next(lo.variants(p, l, None, **kw))
    assert q.labels == p.labels and q.code[1].text == B
    assert lo.replay(p, l, None, z, **kw) == q


def test_real_co_roundtrip(tmp_path):
    from asm_opt import harness
    from asm_opt.test.kernels.generate import HEADER, FOOTER

    if not (harness.ROCM / "llvm/bin/clang").exists():
        pytest.skip("requires ROCm LLVM, no device")
    body = [
        "v_mov_b32 v9, 0",
        "v_mov_b32 v10, 128",
        DRAIN,
        ".Lentry:",
        "ds_store_b32 v9, v4",
        L,
        "ds_load_b32 v8, v10",
        L,
        "s_cbranch_scc1 .Lentry",
    ]
    p = parse((HEADER + "\n".join(body) + "\n" + FOOTER).format(name="trial"))
    i = next(x.id for x in p.code if x.memory == "ds:W")
    ids = list(range(i, i + 5))
    loops = [dict(positions=ids)]
    kw = dict(allowed=set(ids), scopes=[ids], disjoint={(i, i + 2)})
    _, q, z = next(lo.variants(p, loops, None, **kw))
    assert q.labels == p.labels and z["order"][i : i + 4] == [i + 2, i, i + 1, i + 3]
    orig = harness.build(tmp_path / "orig", p.source, "trial", list(range(len(p.code))))
    trial = harness.build(tmp_path / "trial", q.source, "trial", z["order"])
    harness.check_binary(orig, trial, {})
    trial["pcs"][i + 2]["encoding"] = "not original"
    with pytest.raises(ValueError, match="encoding"):
        harness.check_binary(orig, trial, {})


def test_unknown_domain_and_wait():
    p, l, kw = sample([S, L, B, L], (1, 3))
    _, _, z = next(lo.variants(p, l, None, **kw))
    with pytest.raises(ValueError):
        lo.replay(p, l + l, None, z, **kw)
    for bad in [
        dict(disjoint=[[]]),
        dict(disjoint=None),
        dict(scopes=None),
        dict(allowed=[1, 2, 3, 4, False]),
        dict(disjoint={(1, 3), (-1, 3)}),
    ]:
        assert not list(lo.variants(p, l, None, **(kw | bad)))
        with pytest.raises(ValueError):
            lo.replay(p, l, None, z, **(kw | bad))
    p, l, kw = sample([S, DRAIN.replace("(0)", "(2)"), L, B, L], (1, 4))
    assert not list(lo.variants(p, l, None, **kw))


def test_reject_same_pc_prior_occurrence():
    # A full wait is separating this read from two earlier writes. Even
    # with a separation proof for both in this step, one might still be
    # pending from an older iteration, with a different dynamic address.
    p, _, kw = sample([S, L, B, L], (1, 3))
    with pytest.raises(ValueError, match="pending LDS"):
        lo._ledger(
            p.code, range(1, 5), [3, 1, 2, 4], ((), (frozenset([1]),)), kw["disjoint"]
        )


def test_short_fifo_oracle():
    """Enumerate stable two-read merges under zero/partial drains.

    Use issue ordinals and a retired prefix, independent of the queue
    implementation in the verifier.
    """
    from itertools import product, combinations

    checked = 0
    for a, b, c in product((L, P, L.replace("(0)", "(2)")), repeat=3):
        p, _, _ = sample([S, a, S, b, B, C, c])
        ids = range(1, 8)
        pairs = {(s, r) for s in (1, 3) for r in (5, 6)}

        def trace(order):
            started = []
            cursor = 0
            before = {}
            for i in order:
                before[i] = set(started[cursor:])
                if i in (2, 4, 7):
                    cursor = max(cursor, len(started) - int(p.code[i].text[-2]))
                else:
                    started.append(i)
            return before, started[cursor:]

        orig, tail = trace(ids)
        for first, second in combinations(ids, 2):
            fixed = iter((1, 2, 3, 4, 7))
            row = [5 if i == first else 6 if i == second else next(fixed) for i in ids]
            try:
                reg = lo._ledger(p.code, ids, row, ((), ()), pairs)
            except ValueError:
                continue
            checked += 1
            new, final = trace(row)
            assert len(final) <= len(tail) and final == tail[len(tail) - len(final) :]
            inversions = {(s, r) for s, r in pairs if row.index(s) > row.index(r)}
            assert inversions == set(map(tuple, reg["inversions"]))
            moved = {r for _, r in inversions}
            seen = {(i, j) for i in ids for j in new[i] - orig[i]}
            assert seen == {(i, j) for i, _, _, j in reg["exposures"]}
            assert all(i in moved or j in moved and i < j for i, j in seen)
            overlap = {
                (min(i, j), max(i, j))
                for i, j in seen
                if i in (1, 3, 5, 6)
                and j in (1, 3, 5, 6)
                and (i in (1, 3) or j in (1, 3))
            }
            assert overlap == set(map(tuple, reg["overlap"]))
            for pair in inversions | overlap:
                with pytest.raises(ValueError):
                    lo._ledger(p.code, ids, row, ((), ()), pairs - {pair})
    assert checked > 50


def test_retime_only_rebuilds_real_pending_overlap():
    p, l, kw = sample([S, F, L, B, L, UB], (1, 4))
    name, q, z = next(lo.joint(p, l, None, **kw))
    assert name.startswith("overlap_") and z["motion"] is None
    assert [x.text for x in q.code[1:-1]] == [S, F, B, L, L, UB]
    assert lo.replay_joint(p, l, None, json.loads(json.dumps(z)), **kw) == (p, q)
    for patch in (
        dict(disjoint=set()),
        dict(extra=[Edge(3, 4, "Semantic", "fixed wait")]),
        dict(allowed={1, 2, 4, 5, 6}),
        dict(scopes=[[1, 2, 3], [4, 5, 6]]),
    ):
        with pytest.raises(ValueError):
            lo.replay_joint(p, l, None, z, **(kw | patch))
    for k in ("gate", "queue", "order"):
        with pytest.raises(ValueError):
            lo.replay_joint(p, l, None, z | {k: None}, **kw)


def test_fixed_order_never_borrows_proof_across_barrier():
    p, l, kw = sample([S, L, "s_barrier", B, L, UB], (1, 4))
    assert not list(lo.joint(p, l, None, **kw))
