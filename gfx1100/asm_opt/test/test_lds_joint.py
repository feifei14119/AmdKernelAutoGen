from copy import deepcopy
import pytest

from asm_opt.micro import lds_order as lo
from asm_opt.test.test_lds_order import sample, S, L, B, UB, loop
from asm_opt.depctr import DRAIN


def test_read_guard_and_wait_projection():
    p, loops, kw = sample(["v_mov_b32 v2, v12", S, L, DRAIN, B, L, UB], (2, 5))
    model = loop()[2]
    rows = list(lo.joint(p, loops, model, extra=(), **kw))
    assert rows and any(name.startswith("protect") for name, _, _ in rows)
    for name, q, z in rows:
        mid, q2 = lo.replay_joint(p, loops, model, z, extra=(), **kw)
        assert q == q2
        assert [p.code[j].text for j in z["order"]] == [x.text for x in mid.code]
        with pytest.raises(ValueError):
            lo.replay_joint(p, loops, model, z, extra=(), **(kw | {"disjoint": set()}))
        bad = deepcopy(z)
        bad["order"].reverse()
        with pytest.raises(ValueError):
            lo.replay_joint(p, loops, model, bad, extra=(), **kw)
