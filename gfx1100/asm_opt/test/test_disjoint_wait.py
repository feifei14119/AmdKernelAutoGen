import pytest

from asm_opt.test.test_duplex import case, change, d, S, L, B, UB


def test_verified_nonalias_is_local_to_the_issued_rank():
    p, loops = case(S, L, B, L, UB)
    z = change(p, 2, 3)
    with pytest.raises(ValueError, match="new pending"):
        d.replay(p, loops, z)
    kw = dict(disjoint=frozenset({(1, 3)}))
    child = d.replay(p, loops, z, **kw)
    assert child.code[2].text == B
    assert any(q.code[2].text == B for _, q, _ in d.variants(p, loops, **kw))
    # The same static writer inherited at entry must not use this occurrence's proof.
    with pytest.raises(ValueError, match="new pending"):
        d.verify(p, range(2, 5), ((), (frozenset({1}),)), [3, 2, 4], {}, **kw)


def test_no_register_or_store_alias_permission():
    for op in (S, B.replace("v2,", "v41,")):
        p, loops = case(S, L, op, L)
        with pytest.raises(ValueError):
            d.replay(p, loops, change(p, 2, 3), disjoint={(1, 3)})
