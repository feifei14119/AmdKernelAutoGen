from dataclasses import replace

import pytest

from asm_opt.depctr import DRAIN
from asm_opt.frontend import parse
from asm_opt.micro import bridge, witness
from asm_opt.micro.coordinates import Frame
from asm_opt.test.test_causal_war import source, U, V, L


def test_wait_view_cannot_strip_the_causal_abi():
    p = parse(source(U, V, DRAIN, L))
    _, q, _ = next(witness.variants(p, range(1, 5)))
    assert bridge.wait_view(q, fifo=True) == bridge._view(q, True)
    with pytest.raises(ValueError):
        bridge.wait_view(replace(q, source=""), fifo=True)


def test_repeat_nested_and_tail():
    f = Frame.initial(6).apply([0, 2, 1, 3, 4, 5], [3, 4])
    f = f.apply(list(range(8)), [1])
    p = parse(source(DRAIN, V, U, DRAIN, L, DRAIN, U))
    base = [dict(positions=[1, 2, 3] * 2)]
    loops = [dict(positions=[1, 2, 3, 4, 5] * 2)]
    idx, regions = f.verify(p, loops, base, [[1, 2, 3]])
    assert idx[2] == 2 and idx[1] == 3 and regions == [[1, 2, 3, 4, 5]]
    with pytest.raises(ValueError, match="path drift"):
        f.verify(p, [dict(positions=[2, 3, 4, 5] * 2)], base, [[1, 2, 3]])
    with pytest.raises(ValueError, match="scopes"):
        f.verify(p, loops, base, [[1], [2, 3]])
    with pytest.raises(ValueError):
        f.apply(list(range(9)), [3, 3])
    with pytest.raises(ValueError):
        f.apply([0] * 9)
