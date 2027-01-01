from copy import deepcopy

import pytest

from asm_opt.depctr import DRAIN
from asm_opt.frontend import parse
from asm_opt.micro import witness as w
from asm_opt.test.test_causal_war import U, V, L, M, N, R, source


@pytest.mark.parametrize("reader, consumer, load", [(U, V, L), (M, N, R)])
def test_edit_and_replay(reader, consumer, load):
    p = parse(source(reader, consumer, DRAIN, load))
    ((label, child, proof),) = w.variants(p, range(1, 5))
    assert label == "simple"
    assert child.code[3].text == w.ONE
    assert w.replay(p, range(1, 5), proof["changed"], proof["inserted"]) == (
        child,
        proof,
    )
    assert not list(w.variants(p, [1, 2, 4]))
    with pytest.raises(ValueError):
        w.replay(p, range(1, 5), [3], [1])
    with pytest.raises(ValueError):
        w.replay(p, range(1, 5), [2], [])
    with pytest.raises(ValueError):
        w.replay(p, range(1, 5), [3, 3], [])


def test_proof_covers_new_wait_after_another_consumer():
    other = "v_add_nc_u32 v13, v6, v7"
    use = "v_xor_b32 v14, v13, v0"
    read = "ds_load_b32 v6, v2"
    p = parse(source(U, V, other, DRAIN, L, use, read))
    ((label, q, change),) = w.variants(p, range(1, 8))
    assert label == "guarded" and change["inserted"] == [7]
    assert w.order(p, change)[7] == -1
    assert not list(w.variants(p, range(1, 7)))
    assert [x.text for x in q.code].count(w.ONE) == 2


def test_binary_guards_and_relocations():
    def code(words, order):
        return dict(
            metadata="m",
            pcs=[
                dict(pc=4 * j, id=i, encoding=v, asm="s_branch .x" if j == 0 else "x")
                for j, (i, v) in enumerate(zip(order, words, strict=True))
            ],
        )

    parent = code(["BF820002", "BF880F9F", "00000000", "00000001"], [2, 1, 0, 3])
    child = code(
        ["BF820003", "BF881F9F", "BF881F9F", "00000000", "00000001"], [0, 1, -1, 2, 3]
    )
    proof = dict(changed=[1], inserted=[2])
    w.check_binary(parent, child, proof)
    for i in range(5):
        bad = deepcopy(child)
        bad["pcs"][i]["encoding"] = "BF880F9F"
        with pytest.raises(ValueError):
            w.check_binary(parent, bad, proof)
