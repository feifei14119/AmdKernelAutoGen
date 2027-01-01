import pytest

from asm_opt.core import Edge
from asm_opt.test.test_local_release import sample, U, L, A, W, DRAIN, local

NEXT = "v_add_nc_u32 v15, v18, v19"
LOAD = "ds_load_b32 v6, v20"


def test_later_protected_reader_is_available():
    p, loops, kw = sample(U, DRAIN, A, L, NEXT, W, LOAD)
    name, q, edit = next(local.variants(p, loops, **kw))
    assert name.startswith("cfg") and edit["moves"] == [[2, 3]]
    assert q.code[2].text == A and q.code[3].text == W
    assert local.replay(p, loops, **kw, moves=edit["moves"]) == (q, edit)
    for constraint in (
        dict(extra=[Edge(2, 3, "Semantic", "pinned")]),
        dict(scopes=[[1, 2], [3, 4, 5, 6, 7]]),
    ):
        assert not list(local.variants(p, loops, **(kw | constraint)))
        with pytest.raises(ValueError):
            local.replay(p, loops, **(kw | constraint), moves=edit["moves"])


def test_unprotected_reader_cannot_be_borrowed():
    with pytest.raises(ValueError):
        sample(U, DRAIN, A, L, W, LOAD)
    p, loops, kw = sample(U, DRAIN, LOAD, "s_waitcnt lgkmcnt(0)", A, L)
    assert not list(local.variants(p, loops, **kw))
