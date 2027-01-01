"""Small exact interval oracles and hostile schedule replays."""

from copy import deepcopy
import itertools
import json
import pytest
from asm_opt.core import Edge
from asm_opt.depctr import war_proof
from asm_opt.micro import ready_gap as ready, gap_cover
from asm_opt.test.test_local_release import sample, A
from asm_opt.test.test_causal_war import U, L, W, V
from asm_opt.test.test_duplex import L as WAIT
from asm_opt.test.test_edge_lead import loop

F = "v_xor_b32 v11, v12, v14"
R = "v_add_nc_u32 v19, v3, v7"


def test_hall_edf_matches_all_small_interval_assignments():
    # Place three arithmetic jobs in the gaps around two fixed events.
    for windows in itertools.product(
        list(itertools.combinations_with_replacement(range(3), 2)), repeat=3
    ):
        s = range(5)
        ops = [0, 1, 2]
        fixed = [3, 4]
        win = (
            s,
            ops,
            fixed,
            {v: set() for v in ops},
            dict(enumerate(x for x, y in windows)),
            dict(enumerate(y for x, y in windows)),
        )
        slots = {}
        arcs = []
        ready._hall(win, slots, arcs)
        legal = set()
        for order in itertools.permutations(ops):
            for x, y in itertools.combinations_with_replacement(range(4), 2):
                row = (*order[:x], 3, *order[x:y], 4, *order[y:])
                if all(
                    windows[v][0]
                    <= sum(row.index(i) < row.index(v) for i in fixed)
                    <= windows[v][1]
                    for v in ops
                ):
                    legal.add((x, y))
        for x, y in itertools.combinations_with_replacement(range(4), 2):
            pos = {3: x, 4: y}
            diff = {i: v - slots[i][2] for i, v in pos.items()}
            allowed = all(
                slots[i][0] <= d <= slots[i][1] for i, d in diff.items()
            ) and all(diff[i] + k <= diff[j] for i, j, k in arcs)
            assert allowed == ((x, y) in legal)
            if allowed:
                row = ready._place(win, pos, {})
                assert row.index(3) == x and row.index(4) == y + 1


def test_partial_guard_and_independent_followers():
    p, l, kw = sample(U, V, W, L, "s_barrier", WAIT, R, A, F)
    model = loop()[2]
    assert not list(gap_cover.variants(p, l, model, **kw))
    ((_, q, z),) = ready.variants(p, l, model, **kw)
    assert z["before"] == [4, 2] and z["after"] == [2, 1]
    assert z["order"][5:10] == [8, 5, 9, 6, 7]
    assert war_proof(q) == war_proof(p) and war_proof(q)
    assert ready.replay(p, l, model, json.loads(json.dumps(z)), **kw) == q
    for patch in (
        dict(scopes=[[1, 2, 3, 4, 5, 6], [7, 8, 9]]),
        dict(allowed=set(range(1, 8))),
        dict(extra=[Edge(7, 8, "Semantic", "hard")]),
    ):
        with pytest.raises(ValueError):
            ready.replay(p, l, model, z, **(kw | patch))
    for key in ("parent", "order", "loss", "after", "slack"):
        bad = deepcopy(z)
        bad[key] = None
        with pytest.raises(ValueError):
            ready.replay(p, l, model, bad, **kw)
    # Moving the causal successor after D1 must fail the concrete proof.
    bad = deepcopy(z)
    bad["order"][2:4] = [3, 2]
    with pytest.raises(ValueError):
        ready.replay(p, l, model, bad, **kw)
    bad = deepcopy(z)
    bad["order"][5], bad["order"][9] = bad["order"][9], bad["order"][5]
    with pytest.raises(ValueError):
        ready.replay(p, l, model, bad, **kw)


def test_unsupported_threshold_and_budget():
    p, l, kw = sample(W.replace("(1)", "(2)"), L, WAIT, R, F)
    assert not list(ready.variants(p, l, loop()[2], **kw))
    assert not list(ready.variants(p, l, None, **kw))
    assert not list(ready.variants(p, l, loop()[2], limit=0, **kw))


def test_crossing_d1_retains_the_actual_consumer():
    p, l, kw = sample(U, V, A, F, W, L, "s_barrier", WAIT, R)
    model = loop()[2]
    _, q, z = next(ready.variants(p, l, model, **kw))
    assert z["order"][3] == 5 and q.code[3].text == W
    assert z["order"].index(3) > 3 and z["order"].index(4) > 3
    assert war_proof(q)[0]["witnesses"][0]["consumer"] == 2
    assert ready.replay(p, l, model, z, **kw) == q
