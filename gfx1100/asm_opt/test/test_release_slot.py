"""Release position is independent of arithmetic opcode and memory order."""

import json
import pytest

from asm_opt.core import digest, Edge
from asm_opt.depctr import DRAIN, war_proof
from asm_opt.micro import release_slot as slot
from asm_opt.test.test_va_window import case, S, Q, WAIT, U, V, W, L

B = "s_barrier"
X = "v_xor_b32 v20, v21, v22"


@pytest.mark.parametrize("guard", [W, DRAIN])
def test_shift_across_fixed_frontier(guard):
    p, loops, kw = case(U, V, WAIT, X, B, guard, L)
    variants = list(slot.variants(p, loops, **kw))
    assert variants and not list(slot.variants(p, loops, **kw, limit=0))
    assert {e["order"].index(6) for _, _, e in variants} >= {4, 5}
    for _, q, e in variants:
        assert slot.replay(p, loops, json.loads(json.dumps(e)), **kw) == q
        assert [i for i in e["order"] if i != 6] == [0, 1, 2, 3, 4, 5, 7, 8]
        if guard == W:
            assert war_proof(q)[0]["witnesses"][0]["wait"] == e["order"].index(6)
        for bad in (
            dict(extra=[Edge(5, 6, "Semantic", "hard")]),
            dict(allowed=kw["allowed"] - {5}),
            dict(scopes=[[1, 2, 3, 4, 5], [6, 7]]),
        ):
            with pytest.raises(ValueError):
                slot.replay(p, loops, e, **(kw | bad))
        with pytest.raises(ValueError):
            slot.replay(p, loops, dict(e, parent="stale"), **kw)


@pytest.mark.parametrize("stop", [Q, W, "s_nop 0", "s_getreg_b32 s4, hwreg(23)"])
def test_no_crossing_other_events(stop):
    p, loops, kw = case(S, stop, DRAIN)
    assert all(e["order"].index(3) == 3 for _, _, e in slot.variants(p, loops, **kw))
    with pytest.raises(ValueError):
        slot.replay(p, loops, dict(parent=digest(p.source), order=[0, 1, 3, 2, 4]), **kw)


def test_partial_guard_cannot_lose_its_only_witness():
    p, loops, kw = case(U, V, B, W, L)
    rows = list(slot.variants(p, loops, **kw))
    assert rows and all(e["order"].index(4) == 3 for _, _, e in rows)
    with pytest.raises(ValueError):
        slot.replay(p, loops, dict(parent=digest(p.source), order=[0, 1, 4, 2, 3, 5, 6]), **kw)
