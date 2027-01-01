"""Independent interval enumeration, metadata, proof and budget controls."""

from itertools import product
from random import Random
from types import SimpleNamespace

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import anchors
from asm_opt.micro import lead_cut as cut
from gpu_sim.fast import Model
from gpu_sim.profile import load


def test_interval_cut_vs_enumeration():
    rng = Random(23)
    for n, m in product(range(1, 7), range(2, 6)):
        for _ in range(10):
            jobs = list(range(n))
            lo = {i: rng.randrange(m + 1) for i in jobs}
            hi = {i: rng.randint(lo[i], m) for i in jobs}
            pred = {
                i: {
                    j
                    for j in range(i)
                    if lo[j] <= lo[i] and hi[j] <= hi[i] and rng.randrange(3) == 0
                }
                for i in jobs
            }
            fixed = list(range(n, n + m))
            w = anchors.Window(jobs, fixed, [], [], pred, lo, hi, {})
            graph = cut._Cut(cut._Budget(None))
            at, render = cut._window(graph, w, anchors._layout(w, []))
            terms = []
            for _ in range(2 * m):
                a, b = rng.sample(fixed, 2)
                gap = rng.randint(-2 * n, 2 * n)
                cost = rng.randint(1, 5)
                terms.append((a, b, gap, cost))
                graph.arc(at[a], at[b], gap, cost)

            def score(positions, terms=terms):
                return sum(
                    c * max(0, positions[a] - positions[b] + g) for a, b, g, c in terms
                )

            row = render(graph.solve())
            assert all(row.index(i) > row.index(j) for i in pred for j in pred[i])
            assert all(
                lo[i] <= sum(row.index(j) < row.index(i) for j in fixed) <= hi[i]
                for i in jobs
            )
            actual = score({i: row.index(i) - (i - n) for i in fixed})
            assert actual == min(
                score({i: sum(v <= i - n for v in slots) for i in fixed})
                for slots in product(*(range(lo[j], hi[j] + 1) for j in jobs))
                if all(slots[j] <= slots[i] for i in jobs for j in pred[i])
            )


def program(*ops):
    p = parse("\n".join((MODE2, *ops, "s_endpgm")))
    return p, [{"positions": list(range(1, len(p.code) - 1))}]


A = "v_mov_b32 v20, v3"
B = "v_add_f32 v21, v4, v5"
RA = "ds_load_b32 v3, v0"
RB = "ds_load_b32 v4, v1"
WAIT = "s_waitcnt lgkmcnt(0)"


@pytest.mark.parametrize(
    ("load_op", "wait", "compute", "unit"),
    [
        (RA, WAIT, B, "vector"),
        (
            "global_load_b32 v3, v0, s[0:1]",
            "s_waitcnt vmcnt(0)",
            "v_wmma_f32_16x16x16_bf16 v[48:55], v[8:15], v[24:31], v[48:55]",
            "matrix",
        ),
    ],
)
def test_real_metadata_and_cold_replay(load_op, wait, compute, unit):
    p, loops = program(load_op, wait, compute, A)
    model = Model(load())
    opts = list(cut.variants(p, loops, model, units={unit}, limit=1))
    name, q, z = opts[0]
    assert name == "anchors_hall_pinned"
    assert q.code[2].text == compute and q.code[3].text == wait
    assert anchors.replay(parse(p.source), loops, z).source == q.source
    assert opts == list(cut.variants(p, loops, model, units={unit}, limit=1))
    assert not list(cut.variants(p, loops, model, units=set()))
    for kwargs in (
        {"limit": 0},
        {"allowed": [1, 2]},
        {"deadline": 0},
        {"scopes": [[1, 2], [3, 4]]},
        {"extra": [Edge(2, 3, "Semantic", "hard")]},
    ):
        assert not list(cut.variants(p, loops, model, **kwargs))
    with pytest.raises(ValueError):
        anchors.replay(p, loops, z, extra=[Edge(2, 3, "Semantic", "hard")])


def test_reuse_guards_and_protect_counter():
    p, loops = program(A, DRAIN, RA, WAIT, B, DRAIN, RB, WAIT)
    rows = list(cut.variants(p, loops, Model(load()), fifo=True))
    assert rows
    for _, q, z in rows:
        assert q.source == anchors.replay(p, loops, z).source
        assert [i.text for i in q.code if i.memory or i.op == "s_waitcnt"] == [
            RA,
            WAIT,
            RB,
            WAIT,
        ]
        assert [i.text for i in q.code].count(DRAIN) == 2
        assert q.code[1].text == A


def test_partial_and_periodic_terms_and_limits():
    p, loops = program(WAIT, RA, RB, "s_waitcnt lgkmcnt(1)", B)
    assert cut._requests(p.code, loops, {5}, {2: 5, 3: 4}) == {(2, 4, 5): 1}
    loops[0]["period"] = 1
    assert cut._requests(p.code, loops, {5}, {2: 5, 3: 4}) == {
        (2, 4, 5): 1,
        (3, 1, 3): 1,
    }
    for service in (0, float("nan"), float("inf")):
        m = SimpleNamespace(
            compile=lambda _, s=service: SimpleNamespace(service=s, latency=2)
        )
        assert not list(cut.variants(p, loops, m))
    with pytest.raises(cut._Stop):
        cut._Cut(cut._Budget(None)).var(0, 12000)
    with pytest.raises(cut._Stop):
        cut._Budget(None).check(2_000_001)
